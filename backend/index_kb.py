"""Index the SheCare KB v1.0 into Supabase pgvector (kb_chunks).

Usage:
    python3 index_kb.py [--key-file PATH] [--provider openrouter|huggingface]
                        [--model MODEL] [--dims N]

- Chunking comes from kb_chunking.py (imported, never duplicated).
- Embeddings come from the provider confirmed in Step 0 and recorded in
  kb_embedding.json. Defaults are read from that file; --provider/--model/
  --dims override it.
- OpenRouter key: env OPENROUTER_API_KEY or --key-file (a 0600 temp file).
  The key is never printed or logged. HF fallback: env HF_TOKEN (optional).
- DB: the Supabase Management API helper
  (~/workspace/custom-connectors/custom.supabase/bin/mgmt.py, `query`
  subcommand). Direct psycopg2 connections are BLOCKED in this sandbox
  (the egress proxy breaks Postgres SSL negotiation on both the direct
  host and the pooler — verified 2026-11-25), so the script shells out
  to mgmt.py, one query per chunk upsert plus a verification SELECT.
  No DB password is needed for this transport (Management API OAuth).
- Idempotent: upserts by chunk_id. Verifies with SELECT count(*) and
  exits non-zero on any failure.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

from kb_chunking import SOURCE_VERSION, build_chunks  # noqa: E402

KB_MD = ROOT / "knowledge-base" / "shecare_womens_health_knowledge_base_v1.0.md"
EMBEDDING_JSON = HERE / "kb_embedding.json"
MGMT_PY = Path.home() / "workspace" / "custom-connectors" / "custom.supabase" / "bin" / "mgmt.py"
PROJECT_REF = "tdtpiupntjatwvtexqju"

OPENROUTER_URL = "https://openrouter.ai/api/v1/embeddings"
HF_URL = "https://router.huggingface.co/hf-inference/models/{model}"

BATCH_SIZE = 10


def _db_exec(sql: str) -> list[dict]:
    """Run one SQL statement via the Supabase Management API helper.

    Returns the parsed JSON rows. The helper prints only the last
    statement's result for multi-statement input, so callers send one
    statement at a time (except the migration file, applied separately).
    """
    proc = subprocess.run(
        [sys.executable, str(MGMT_PY), "query", "--ref", PROJECT_REF, "--sql", sql],
        capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(f"mgmt.py query failed: {proc.stdout[:400]}{proc.stderr[:200]}")
    try:
        rows = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"mgmt.py returned non-JSON output: {proc.stdout[:300]}")
    if isinstance(rows, dict) and "error" in rows:
        raise RuntimeError(f"DB error: {rows}")
    return rows


def _sql_lit(value: str) -> str:
    """Escape a string for use as a SQL literal (single quotes doubled)."""
    return "'" + value.replace("'", "''") + "'"


def _load_embedding_config(args) -> dict:
    cfg = {}
    if EMBEDDING_JSON.exists():
        cfg = json.loads(EMBEDDING_JSON.read_text(encoding="utf-8"))
    provider = args.provider or cfg.get("provider")
    model = args.model or cfg.get("model")
    dims = args.dims or cfg.get("dimensions")
    if not provider or provider in ("pending-step-0", "UNCONFIRMED"):
        raise RuntimeError(
            "No confirmed embedding provider. kb_embedding.json says the "
            "Step 0 provider test is still pending — run it first and "
            "update kb_embedding.json (provider/model/dimensions).")
    if not model or not dims:
        raise RuntimeError("kb_embedding.json must record model and dimensions.")
    return {"provider": provider, "model": model, "dimensions": int(dims)}


def _embed_openrouter(texts: list[str], model: str, key: str) -> list[list[float]]:
    vectors: list[list[float]] = []
    for i in range(0, len(texts), BATCH_SIZE):
        batch = texts[i:i + BATCH_SIZE]
        resp = requests.post(
            OPENROUTER_URL,
            headers={"Authorization": f"Bearer {key}",
                     "Content-Type": "application/json"},
            json={"model": model, "input": batch},
            timeout=120)
        if resp.status_code != 200:
            raise RuntimeError(
                f"OpenRouter embeddings failed: HTTP {resp.status_code}: "
                f"{resp.text[:300]}")
        data = resp.json()["data"]
        vectors.extend([d["embedding"] for d in sorted(data, key=lambda d: d["index"])])
    return vectors


def _embed_huggingface(texts: list[str], model: str, token: str | None) -> list[list[float]]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    vectors: list[list[float]] = []
    for text in texts:
        resp = requests.post(HF_URL.format(model=model), headers=headers,
                             json={"inputs": text}, timeout=120)
        if resp.status_code != 200:
            raise RuntimeError(
                f"HuggingFace inference failed: HTTP {resp.status_code}: "
                f"{resp.text[:300]}")
        vec = resp.json()
        if isinstance(vec, list) and vec and isinstance(vec[0], list):
            vec = vec[0]  # some endpoints wrap in an extra list
        vectors.append(vec)
    return vectors


def _embed(chunks, cfg: dict, key: str | None) -> list[list[float]]:
    texts = [c["chunk_text"] for c in chunks]
    if cfg["provider"] == "openrouter":
        if not key:
            raise RuntimeError("OpenRouter needs OPENROUTER_API_KEY or --key-file.")
        vectors = _embed_openrouter(texts, cfg["model"], key)
    elif cfg["provider"] == "huggingface":
        vectors = _embed_huggingface(texts, cfg["model"], key)
    else:
        raise RuntimeError(f"Unknown provider: {cfg['provider']!r}")
    for chunk, vec in zip(chunks, vectors):
        if len(vec) != cfg["dimensions"]:
            raise RuntimeError(
                f"Dim mismatch for {chunk['chunk_id']}: got {len(vec)}, "
                f"expected {cfg['dimensions']}")
    return vectors


UPSERT_SQL_TEMPLATE = """
INSERT INTO public.kb_chunks
    (chunk_id, chunk_text, metadata, embedding, source_version, review_status)
VALUES ({chunk_id}, {chunk_text}, {metadata}::jsonb, {embedding}::vector, {version}, 'approved')
ON CONFLICT (chunk_id) DO UPDATE SET
    chunk_text = EXCLUDED.chunk_text,
    metadata = EXCLUDED.metadata,
    embedding = EXCLUDED.embedding,
    source_version = EXCLUDED.source_version,
    review_status = EXCLUDED.review_status
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Index SheCare KB v1.0 into kb_chunks.")
    ap.add_argument("--key-file", help="0600 file holding the embedding API key")
    ap.add_argument("--provider", choices=["openrouter", "huggingface"])
    ap.add_argument("--model")
    ap.add_argument("--dims", type=int)
    args = ap.parse_args(argv)

    try:
        cfg = _load_embedding_config(args)
        print(f"provider={cfg['provider']} model={cfg['model']} dims={cfg['dimensions']}")

        key = None
        if args.key_file:
            key = Path(args.key_file).read_text(encoding="utf-8").strip()
        elif os.environ.get("OPENROUTER_API_KEY"):
            key = os.environ["OPENROUTER_API_KEY"]
        elif os.environ.get("HF_TOKEN"):
            key = os.environ["HF_TOKEN"]

        chunks = build_chunks(KB_MD)
        print(f"chunks parsed: {len(chunks)}")
        vectors = _embed(chunks, cfg, key)
        print(f"chunks embedded: {len(vectors)}")

        # Fail fast if the migration has not been applied yet.
        exists = _db_exec(
            "SELECT to_regclass('public.kb_chunks') AS t;")
        if not exists or not exists[0].get("t"):
            raise RuntimeError(
                "public.kb_chunks does not exist — apply backend/kb_schema.sql "
                "first (via mgmt.py query) after the Step 0 dims are confirmed.")
        upserted = 0
        for chunk, vec in zip(chunks, vectors):
            sql = UPSERT_SQL_TEMPLATE.format(
                chunk_id=_sql_lit(chunk["chunk_id"]),
                chunk_text=_sql_lit(chunk["chunk_text"]),
                metadata=_sql_lit(json.dumps(chunk["metadata"], ensure_ascii=False)),
                embedding=_sql_lit("[" + ",".join(repr(float(x)) for x in vec) + "]"),
                version=_sql_lit(SOURCE_VERSION),
            )
            _db_exec(sql)
            upserted += 1
        print(f"chunks upserted: {upserted}")
        rows = _db_exec(
            "SELECT count(*) AS n FROM public.kb_chunks "
            f"WHERE source_version = {_sql_lit(SOURCE_VERSION)};")
        db_count = int(rows[0]["n"])
        print(f"verified DB count (source_version='{SOURCE_VERSION}'): {db_count}")
        if db_count != len(chunks):
            print(f"ERROR: DB count {db_count} != chunk count {len(chunks)}",
                  file=sys.stderr)
            return 1
        print("OK: indexed and verified.")
        return 0
    except Exception as e:  # noqa: BLE001 - top-level failure report, non-zero exit
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
