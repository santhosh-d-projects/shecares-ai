"""Knowledge-base (RAG) retrieval for the Companion.

Embeds the user's question and fetches the most similar approved KB
chunks via the ``match_kb_chunks`` PostgREST RPC (approved-only
filter enforced in the DB). Retrieval never raises and never blocks
chat: any embedding or RPC failure returns an empty chunk list with
an error string, so the caller can fall back to the deterministic
no-coverage refusal.

Embedding provider is read from the environment (never hardcoded):
  EMBEDDING_PROVIDER    "openrouter" (default) or "huggingface"
  EMBEDDING_MODEL       default "openai/text-embedding-3-small"
  EMBEDDING_DIMENSIONS  default 1536
  KB_SIMILARITY_THRESHOLD  default 0.35
When backend/kb_embedding.json exists (written by the indexing
script), its provider/model/dimensions are used as the defaults
underneath any explicit env var.
"""
import json
import os
import time

import requests

from services.supabase_rest import rpc_post

OPENROUTER_EMBEDDINGS_URL = "https://openrouter.ai/api/v1/embeddings"
HF_INFERENCE_URL = "https://router.huggingface.co/hf-inference/models/{model}"
EMBEDDING_TIMEOUT_S = 15

DEFAULT_PROVIDER = "openrouter"
DEFAULT_MODEL = "openai/text-embedding-3-small"
DEFAULT_DIMENSIONS = 1536
DEFAULT_THRESHOLD = 0.35

NO_COVERAGE_TEXT = (
    "The SheCare knowledge base doesn't contain enough verified "
    "information on that topic to give you a reliable answer. Please "
    "speak to a qualified clinician (gynaecologist) about this."
)

# Words that mark a question as general health information (eligible
# for KB retrieval). Greetings and questions about the user's own
# records/memory are excluded by _PERSONAL_PATTERNS first.
_HEALTH_KEYWORDS = [
    "pcos", "pcod", "polycystic", "period", "menstru", "bleed",
    "pain", "cramp", "fertility", "endometriosis", "hormone",
    "cycle", "symptom", "diet", "acne", "hair", "weight", "sleep",
    "pregnan", "medicine", "medication", "supplement", "discharge",
    "nausea", "irregular", "ovulat", "thyroid", "diabet", "anemia",
    "anemic", "stress", "anxiet", "anxious", "mood", "skin",
    "pimple", "food", "eat", "exercise", "workout", "yoga",
    "fatigue", "headache", "dizz", "infertil", "contracept",
    "vitamin", "iron", "uterus", "ovary", "ovarian", "cervi",
    "vagina", "breast", "menopause", "puberty", "hygiene",
    "sanitary", "infection", "cyst", "fibroid", "migraine",
    "appetite", "bloat", "constipat",
]

# Phrasings that ask about the user's own records, memory or a fact
# they just stated — answered from personal context, never the KB.
import re as _re
_PERSONAL_PATTERNS = [
    _re.compile(r"\bwhat (is|was) my\b", _re.I),
    _re.compile(r"\bwhat did i\b", _re.I),
    _re.compile(r"\bwhat have i\b", _re.I),
    _re.compile(r"\bdo i have\b.*\b(in my|record)", _re.I),
    _re.compile(r"\bmy (latest |last )?(assessment|result|report|record|score)\b", _re.I),
    _re.compile(r"\bwhat am i (allergic|taking)\b", _re.I),
    _re.compile(r"\bdo you remember\b", _re.I),
    _re.compile(r"\bwhat do you remember\b", _re.I),
    _re.compile(r"\bmy (allergy|allergies|medication|medications)\b", _re.I),
    # Fact statements the user just shared (memory extraction handles them).
    _re.compile(r"\bmy cycle (is|=)\s*\d", _re.I),
    _re.compile(r"\bpain (level |is |is at )?\d", _re.I),
    _re.compile(r"\ballerg\w*( to|ic to)\b", _re.I),
    _re.compile(r"\bi take [a-z]", _re.I),
    _re.compile(r"\bi prefer\b", _re.I),
]

_manifest_cache = None


def _load_manifest():
    """Read backend/kb_embedding.json when the indexing script has
    written it. Returns {} when absent/unreadable (never raises)."""
    global _manifest_cache
    if _manifest_cache is not None:
        return _manifest_cache
    _manifest_cache = {}
    try:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "..", "kb_embedding.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            _manifest_cache = data
    except Exception:
        _manifest_cache = {}
    return _manifest_cache


def _embedding_config():
    """(provider, model, dimensions). Env wins; the indexing manifest
    is the default when present; hardcoded values are the last resort."""
    manifest = _load_manifest()
    provider = (os.getenv("EMBEDDING_PROVIDER", "") or
                manifest.get("provider") or DEFAULT_PROVIDER)
    model = (os.getenv("EMBEDDING_MODEL", "") or
             manifest.get("model") or DEFAULT_MODEL)
    raw_dims = (os.getenv("EMBEDDING_DIMENSIONS", "") or
                manifest.get("dimensions") or DEFAULT_DIMENSIONS)
    try:
        dimensions = int(raw_dims)
    except (TypeError, ValueError):
        dimensions = DEFAULT_DIMENSIONS
    return provider.strip().lower(), model.strip(), dimensions


def _similarity_threshold():
    try:
        return float(os.getenv("KB_SIMILARITY_THRESHOLD", "") or
                     DEFAULT_THRESHOLD)
    except ValueError:
        return DEFAULT_THRESHOLD


def _extract_embedding(payload):
    """Normalise the embedding payload from either provider into a
    flat list of floats, or None."""
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, list) and data:
            first = data[0]
            if isinstance(first, dict):
                return first.get("embedding")
            return first
        if isinstance(payload.get("embedding"), list):
            return payload["embedding"]
        return None
    if isinstance(payload, list) and payload:
        first = payload[0]
        if isinstance(first, list):
            return first
        return payload
    return None


def embed_query(text, _post_fn=None):
    """Embed one query string. Returns a list of floats, or None on
    any failure (never raises). Keys travel server-side only."""
    if not (text or "").strip():
        return None
    provider, model, dimensions = _embedding_config()
    post = _post_fn or requests.post
    try:
        if provider == "huggingface":
            key = (os.getenv("HF_API_KEY", "") or
                   os.getenv("HUGGINGFACE_API_KEY", ""))
            resp = post(
                HF_INFERENCE_URL.format(model=model),
                headers={"Authorization": f"Bearer {key}",
                         "Content-Type": "application/json"},
                json={"inputs": text}, timeout=EMBEDDING_TIMEOUT_S)
        else:  # openrouter (default)
            key = os.getenv("OPENROUTER_API_KEY", "")
            if not key:
                return None
            resp = post(
                OPENROUTER_EMBEDDINGS_URL,
                headers={"Authorization": f"Bearer {key}",
                         "Content-Type": "application/json"},
                json={"model": model, "input": text},
                timeout=EMBEDDING_TIMEOUT_S)
        if resp.status_code != 200:
            return None
        embedding = _extract_embedding(resp.json())
        if not isinstance(embedding, list) or not embedding:
            return None
        if len(embedding) != dimensions:
            print(f"[KB] embedding dims {len(embedding)} != "
                  f"configured {dimensions} (model {model})")
        return [float(v) for v in embedding]
    except Exception:
        return None


def retrieve_chunks(question, token, top_k=5, threshold=None, _post_fn=None):
    """Embed + RPC. Returns {"chunks": [...], "retrieval_ms": int,
    "error": str|None}; never raises. Each chunk: {chunk_id,
    chunk_text, metadata, similarity}."""
    started = time.monotonic()
    if threshold is None:
        threshold = _similarity_threshold()
    embedding = embed_query(question, _post_fn=_post_fn)
    if embedding is None:
        return {"chunks": [],
                "retrieval_ms": int((time.monotonic() - started) * 1000),
                "error": "embedding failed"}
    rows = rpc_post(token, "match_kb_chunks", {
        "query_embedding": embedding,
        "match_threshold": threshold,
        "match_count": top_k,
    }, _post_fn=_post_fn)
    if rows is None:
        return {"chunks": [],
                "retrieval_ms": int((time.monotonic() - started) * 1000),
                "error": "knowledge-base lookup failed"}
    chunks = []
    for row in (rows if isinstance(rows, list) else []):
        chunks.append({
            "chunk_id": row.get("chunk_id"),
            "chunk_text": row.get("chunk_text") or "",
            "metadata": row.get("metadata") or {},
            "similarity": row.get("similarity"),
        })
    return {"chunks": chunks,
            "retrieval_ms": int((time.monotonic() - started) * 1000),
            "error": None}


def is_health_related(question):
    """Keyword heuristic. False for greetings and for questions about
    the user's own records/memory/facts just stated."""
    q = (question or "").lower()
    for pattern in _PERSONAL_PATTERNS:
        if pattern.search(q):
            return False
    return any(kw in q for kw in _HEALTH_KEYWORDS)
