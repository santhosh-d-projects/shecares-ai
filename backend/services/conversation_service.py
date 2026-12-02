"""Conversation orchestration for the Companion.

Flow for one user message (send_message):
  1. auth (done by the route — user_id + token arrive verified)
  2. consent check (403 until the user opts in)
  3. resolve/create the conversation (must belong to this user)
  4. save the user's message
  5. retrieve personal context (own records + memory + recent turns)
  6. urgent-symptom safety check -> urgent response, no LLM call
  7. LLM (Gemini when configured) or labelled rule-based reply
  8. safety-sanitise the reply
  9. save the assistant message (+ context_used) and extract/update
     memory facts from the user's message
"""
import re

from services import context_service as ctx
from services import health_data_service as hds
from services import kb_service as kb
from services import llm_service as llm
from services import memory_service as mem
from services import safety_service as safety
from services.supabase_rest import rest_get, rest_get_one, rest_patch, rest_post

DEFAULT_TITLE = "New conversation"

# Deterministic fact extraction from the user's own message.
# Conservative patterns only; each match upserts one fact (a repeat
# with a new value UPDATES the existing row — see memory_service).
_FACT_PATTERNS = [
    # ("fact_key template", regex, value group, confidence, source)
    ("allergy:{g1}", re.compile(r"allerg\w*(?: to|ic to)\s+([a-z][a-z ]{1,30}?)(?:\.|,|$)", re.I), 1, 0.85, "chat"),
    ("condition:{g1}", re.compile(r"\bi have (pcos|diabetes|thyroid|asthma|anemia|endometriosis|hypertension)\b", re.I), 1, 0.85, "chat"),
    ("cycle_length", re.compile(r"cycle(?: length)? (?:is|=)\s*(\d{2})\s*days?", re.I), 1, 0.85, "chat"),
    ("pain_level", re.compile(r"pain (?:level |is |is at )?(\d{1,2})(?:\s*/\s*10)?", re.I), 1, 0.80, "chat"),
    ("medication:{g1}", re.compile(r"\bi take ([a-z][a-z ]{1,30}?)(?: daily| every day|\.|,|$)", re.I), 1, 0.75, "chat"),
    ("preference", re.compile(r"\bi prefer ([a-z][a-z ,]{2,60}?)(?:\.|$)", re.I), 1, 0.75, "chat"),
]

# Normalised keys for facts whose value is free text.
_KEY_ALIASES = {
    "allergy": "allergy",
}


def extract_facts(message):
    """Return a list of (fact_key, fact_value, confidence) found in the
    user's message. Empty list when nothing matches."""
    found = []
    for key_template, pattern, group, confidence, _source in _FACT_PATTERNS:
        m = pattern.search(message or "")
        if not m:
            continue
        value = m.group(group).strip().lower()
        value = re.sub(r"\s+", " ", value).strip(" .")
        if not value or len(value) > 60:
            continue
        if "{g1}" in key_template:
            fact_key = key_template.format(g1=value.replace(" ", "_"))
            fact_value = value
        else:
            fact_key = key_template
            fact_value = value
        found.append((fact_key, fact_value, confidence))
    return found


def _source_entry(chunk):
    """One KB chunk reduced to what the frontend shows / audit needs."""
    meta = chunk.get("metadata") or {}
    return {"chunk_id": chunk.get("chunk_id"),
            "source_title": meta.get("source_title"),
            "section": meta.get("section")}


def _no_coverage_reply():
    """Deterministic grounded refusal — never an LLM medical answer
    when the KB has no coverage. Standard disclaimer appended."""
    return kb.NO_COVERAGE_TEXT + "\n\n" + safety.DISCLAIMER


def create_conversation(token, user_id, title=None):
    row = rest_post(token, "companion_conversations", {
        "user_id": user_id,
        "title": (title or DEFAULT_TITLE)[:120],
    })
    return row


def list_conversations(token, user_id, limit=20):
    return rest_get(token, "companion_conversations", {
        "user_id": f"eq.{user_id}",
        "select": "id,title,created_at,updated_at",
        "order": "updated_at.desc",
        "limit": str(limit),
    })


def get_conversation(token, user_id, conversation_id):
    """Return the conversation only when it belongs to this user."""
    return rest_get_one(token, "companion_conversations", {
        "id": f"eq.{conversation_id}",
        "user_id": f"eq.{user_id}",
        "select": "id,title,created_at,updated_at",
    })


def get_messages(token, user_id, conversation_id, limit=100):
    """History of one conversation — 404-style empty when the
    conversation is not the caller's (ownership is checked first)."""
    if get_conversation(token, user_id, conversation_id) is None:
        return None
    return rest_get(token, "companion_messages", {
        "conversation_id": f"eq.{conversation_id}",
        "user_id": f"eq.{user_id}",
        "select": "id,role,content,context_used,created_at",
        "order": "created_at.asc",
        "limit": str(limit),
    })


def send_message(token, user_id, message, conversation_id=None):
    """Full send pipeline. Returns (result_dict, http_status).

    result_dict: {conversation_id, reply, mode, based_on_records,
    context_used, memory_updated, urgent, sources, retrieval_ms,
    kb_chunks_used, kb_grounded}
    Wiring order: consent -> context -> safety-urgent (no retrieval,
    no LLM) -> KB retrieval for health questions -> LLM with
    knowledge, or deterministic kb-no-coverage refusal.
    """
    message = (message or "").strip()
    if not message:
        return {"error": "message is required"}, 400
    if len(message) > 4000:
        return {"error": "message is too long (max 4000 characters)"}, 400

    if not hds.get_consent(token, user_id):
        return {
            "error": "consent_required",
            "message": ("Please turn on 'Use my health records' for the "
                        "companion first — it needs your permission to "
                        "read your assessment records and remember facts."),
        }, 403

    if conversation_id:
        conv = get_conversation(token, user_id, conversation_id)
        if conv is None:
            return {"error": "conversation not found"}, 404
    else:
        conv = create_conversation(token, user_id)
        if conv is None:
            return {"error": "could not create conversation"}, 500
        conversation_id = conv["id"]

    # Save the user's turn first, so it is never lost if reply fails.
    user_row = rest_post(token, "companion_messages", {
        "conversation_id": conversation_id,
        "user_id": user_id,
        "role": "user",
        "content": message,
        "context_used": {},
    })
    if user_row is None:
        return {"error": "could not save message"}, 500

    # Retrieve personal context (own data only).
    context = ctx.build_context(token, user_id, message, conversation_id)

    # Urgent symptoms bypass retrieval and the LLM entirely.
    urgent = safety.check_urgent(message)
    if urgent:
        reply_text = safety.urgent_response(urgent)
        result = {
            "conversation_id": conversation_id,
            "reply": reply_text,
            "mode": "safety-urgent",
            "based_on_records": bool(context.get("latest_record")),
            "context_used": context["context_used"],
            "memory_updated": [],
            "urgent": urgent,
            "sources": [],
            "retrieval_ms": 0,
            "kb_chunks_used": 0,
            "kb_grounded": False,
        }
    else:
        # RAG: general health questions retrieve approved KB chunks
        # BEFORE any LLM call; personal/memory/greeting questions keep
        # the existing personal-context flow untouched.
        sources, retrieval_ms, kb_chunks_used = [], 0, 0
        kb_grounded, no_coverage = False, False
        if kb.is_health_related(message):
            retrieval = kb.retrieve_chunks(message, token)
            chunks = retrieval.get("chunks") or []
            retrieval_ms = int(retrieval.get("retrieval_ms") or 0)
            context["knowledge_chunks"] = chunks
            context["kb_retrieval"] = {
                "retrieval_ms": retrieval_ms,
                "error": retrieval.get("error"),
            }
            context["context_used"]["kb_chunk_ids"] = [
                c.get("chunk_id") for c in chunks]
            sources = [_source_entry(c) for c in chunks]
            kb_chunks_used = len(chunks)
            # NOTE: kb_grounded is NOT set from retrieval here. It is
            # set below from generate_reply's kb_used flag — True only
            # when KB content was actually used in the answer text.
            # Retrieved-but-unused must report False.
            no_coverage = not chunks
        if no_coverage:
            # No KB coverage: deterministic refusal, no LLM call.
            result = {
                "conversation_id": conversation_id,
                "reply": _no_coverage_reply(),
                "mode": "kb-no-coverage",
                "based_on_records": bool(context.get("latest_record")),
                "context_used": context["context_used"],
                "memory_updated": [],
                "urgent": None,
            }
        else:
            generated = llm.generate_reply(message, context)
            result = {
                "conversation_id": conversation_id,
                "reply": generated["text"],
                "mode": generated["mode"],
                "based_on_records": generated["based_on_records"],
                "context_used": context["context_used"],
                "memory_updated": [],
                "urgent": None,
            }
            if generated.get("llm_error"):
                # Preserve the provider's own error detail (HTTP status +
                # error body only — it never contains key material) so a
                # failed LLM call can actually be diagnosed from the
                # response / server log instead of a generic message.
                result["llm_error"] = str(generated["llm_error"])[:300]
                print(f"[Companion] LLM error: {result['llm_error']}")
            # kb_grounded: True only when the answer text actually used
            # retrieved KB content (generate_reply's kb_used flag).
            kb_grounded = bool(generated.get("kb_used", False))
        result["sources"] = sources
        result["retrieval_ms"] = retrieval_ms
        result["kb_chunks_used"] = kb_chunks_used
        result["kb_grounded"] = kb_grounded

    # Extract / reconcile memory facts from the user's message.
    memory_updated = []
    for fact_key, fact_value, confidence in extract_facts(message):
        row, was_updated = mem.upsert_fact(
            token, user_id, fact_key, fact_value,
            source="chat", confidence=confidence)
        if row:
            memory_updated.append({
                "fact_key": fact_key,
                "fact_value": fact_value,
                "updated": was_updated,
            })
    result["memory_updated"] = memory_updated

    # Save the assistant turn with what informed it.
    rest_post(token, "companion_messages", {
        "conversation_id": conversation_id,
        "user_id": user_id,
        "role": "assistant",
        "content": result["reply"],
        "context_used": result["context_used"],
    })

    # Title the conversation from its first user message.
    if conv.get("title") in (None, DEFAULT_TITLE):
        title = message[:60].strip()
        rest_patch(token, "companion_conversations", "id", conversation_id,
                   {"title": title})

    return result, 200
