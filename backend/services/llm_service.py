"""LLM Integration Service — OpenRouter (primary), Gemini (alternative),
rule-based fallback.

Priority (first configured provider wins; a failed call cascades to the
next option, chat never hard-fails on an LLM error):
  1. "openrouter" — OPENROUTER_API_KEY set in the environment. Calls
     the OpenRouter chat-completions endpoint
     (https://openrouter.ai/api/v1/chat/completions) with the key in
     the Authorization header, server-side only. Model from
     OPENROUTER_MODEL, default ``google/gemma-4-31b-it:free`` — a free
     model verified present in OpenRouter's live models listing on
     2026-11-24. The free pool rotates: set OPENROUTER_MODEL to any
     ``:free`` model id from https://openrouter.ai/models if the
     default stops being free/available. Free-tier requests are routed
     to whichever provider serves that model for free, and that
     provider's data policy applies to the prompts.
  2. "gemini" — GEMINI_API_KEY set in the environment AND
     google-generativeai imports and initialises. The key is read
     server-side only and never sent to the frontend.
  3. "rule-based" — the default (no key in this workspace). A
     transparent responder built on (1) the current question, (2) the
     user's own records, (3) previous conversation turns, (4) general
     health knowledge, (5) the safety rules. Every rule-based reply is
     explicitly labelled as rule-based and never pretends to be an LLM.
     It never claims a diagnosis.

Keys are read from the environment only, server-side. No key is ever
hardcoded, committed, or sent to the frontend. (A value pasted in chat
on 2026-11-24 labelled GEMINI_API_KEY starts with ``vck_`` — that is
a Vercel API token, NOT a Gemini key, and must never be used as one.)

If a configured provider's call fails, the service falls back to the
next provider / the rule-based responder for that message and reports
mode "rule-based (<provider>-error)" — the chat never hard-fails on
LLM error.
"""
import os
import re

import requests

from services import kb_service as kb
from services import safety_service as safety

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
# Free model verified present in OpenRouter's live models listing
# (fetched 2026-11-24). Free pool rotates — override via env.
DEFAULT_OPENROUTER_MODEL = "google/gemma-4-31b-it:free"
OPENROUTER_SITE_URL = os.getenv(
    "SHECARE_SITE_URL", "https://shecares-ai-santud9844-4834.vercel.app")

_gemini_model = None
_gemini_error = None
_gemini_tried = False
# NOTE: provider keys are read lazily at call time, not at import time
# — app.py imports this module before load_dotenv() runs.


def _openrouter_key():
    return os.getenv("OPENROUTER_API_KEY", "") or ""


def _openrouter_model():
    return os.getenv("OPENROUTER_MODEL", "") or DEFAULT_OPENROUTER_MODEL


def _gemini_key():
    return os.getenv("GEMINI_API_KEY", "") or ""

RULE_BASED_LABEL = (
    "Note: I’m answering from your SheCare records with a built-in "
    "rule-based assistant (no AI model is connected right now)."
)

GENERAL_KNOWLEDGE = {
    "cycle": (
        "A typical menstrual cycle is about 21–35 days. Cycles that are "
        "regularly much shorter, much longer, or very unpredictable are "
        "worth mentioning to a doctor, especially alongside pain or other "
        "symptoms."
    ),
    "pain": (
        "Mild period pain is common, but pain that regularly interferes "
        "with daily life, needs strong painkillers, or is getting worse "
        "is worth discussing with a doctor. Rest, warmth on the lower "
        "abdomen and gentle movement help some people."
    ),
    "pcos": (
        "PCOS is a common hormonal condition linked with irregular "
        "periods, acne, excess hair growth and weight changes. It can "
        "only be diagnosed by a doctor, usually with blood tests and an "
        "ultrasound, and it is managed with lifestyle changes and, when "
        "needed, medicines a doctor prescribes."
    ),
    "diet": (
        "Regular meals with vegetables, whole grains and protein, less "
        "frequent fast food and sugary drinks, regular movement and "
        "steady sleep are general habits that support hormonal health."
    ),
    "exercise": (
        "About 150 minutes a week of moderate movement (brisk walking, "
        "cycling, dance) is the general guidance for adults, plus "
        "strength work a couple of times a week — build up gradually."
    ),
    "sleep": (
        "Most adults need 7–9 hours of sleep. A regular sleep schedule "
        "supports hormone balance and mood."
    ),
    "stress": (
        "Stress can affect cycles and pain. Regular sleep, movement, "
        "and talking to someone you trust can help; if stress feels "
        "overwhelming, a doctor or counsellor can help."
    ),
    "acne": (
        "Hormonal acne often appears around the jawline and chin. Gentle "
        "cleansing, avoiding picking, and not starting strong treatments "
        "without advice are sensible basics — a dermatologist can advise "
        "on treatments."
    ),
}

_TOPIC_KEYWORDS = {
    "cycle": ["cycle", "period", "menstru", "bleed", "spotting"],
    "pain": ["pain", "cramp", "ache", "hurt"],
    "pcos": ["pcos", "polycystic", "ovary", "ovarian", "hormone"],
    "diet": ["diet", "food", "eat", "weight", "fast food"],
    "exercise": ["exercise", "workout", "walk", "yoga", "gym"],
    "sleep": ["sleep", "insomnia", "tired"],
    "stress": ["stress", "anxious", "anxiety", "mood"],
    "acne": ["acne", "pimple", "skin"],
}


def _get_gemini_model():
    """Lazy Gemini initialisation, read from the environment at call
    time (not import time — app.py imports this module before
    load_dotenv() runs). Returns the model or None; import/init
    failures are remembered so we do not retry on every message."""
    global _gemini_model, _gemini_error, _gemini_tried
    if _gemini_tried:
        return _gemini_model
    _gemini_tried = True
    key = _gemini_key()
    if not key:
        return None
    try:
        import google.generativeai as genai

        genai.configure(api_key=key)
        _gemini_model = genai.GenerativeModel("gemini-1.5-flash")
    except Exception as e:  # pragma: no cover - import-time only
        _gemini_error = str(e)
        _gemini_model = None
    return _gemini_model


def _format_knowledge_chunk(chunk):
    """One KB chunk as a labelled block: source title, section and
    last-reviewed date stay attached to its text."""
    meta = chunk.get("metadata") or {}
    title = meta.get("source_title") or "SheCare knowledge base"
    section = meta.get("section") or ""
    reviewed = (meta.get("last_reviewed") or meta.get("reviewed_date")
                or "unknown")
    header = f"[Source: {title}"
    if section:
        header += f" | Section: {section}"
    header += f" | Last reviewed: {reviewed}]"
    return header + "\n" + (chunk.get("chunk_text") or "")


def _build_prompt(question, context):
    """Shared system+context prompt for both LLM providers.

    Three sources stay visibly distinct: KNOWLEDGE (reviewed KB
    chunks, when present), the user's own records (personal_context)
    and recent conversation (conversation_context)."""
    chunks = context.get("knowledge_chunks") or []
    system = (
        "You are SheCare AI, a friendly women's health companion. "
        "Answer in plain, empathetic English. Rules: never claim a "
        "diagnosis; never prescribe a drug or dose; if information is "
        "insufficient, ask a follow-up question; encourage seeing a "
        "doctor for anything worrying; keep the answer under 180 words."
    )
    if chunks:
        system += (
            " You answer ONLY from the provided knowledge_context "
            "(reviewed educational content) and personal_context (this "
            "user's own records). Cite every medical claim inline as "
            "[Source: <source_title>]. If the knowledge does not cover "
            "the question, say so. Never invent a medical fact or "
            "dosage. Never prescribe, never suggest starting/stopping/"
            "changing any medicine, supplement or treatment. Never "
            "present a screening score or ML probability as a "
            "diagnosis. Keep the answer under 180 words. End with: "
            "'This is educational information only, not a diagnosis — "
            "the content is pending clinician review.'"
        )
    knowledge_block = ""
    if chunks:
        knowledge_block = (
            "KNOWLEDGE (SheCare reviewed KB — each chunk shows source "
            "title and last-reviewed date):\n"
            + "\n\n".join(_format_knowledge_chunk(c) for c in chunks)
            + "\n\n"
        )
    user = (
        f"{knowledge_block}"
        f"User's own records (personal_context):\n{context.get('summary', '')}\n\n"
        "Recent conversation (conversation_context):\n"
        + "\n".join(f"{t.get('role')}: {t.get('content', '')[:200]}"
                    for t in (context.get("recent_turns") or []))
        + f"\n\nUser's question: {question}\n\nAnswer:"
    )
    return system, user


def mode():
    """Current LLM mode: 'openrouter', 'gemini' or 'rule-based'."""
    if _openrouter_key():
        return "openrouter"
    if _get_gemini_model() is not None:
        return "gemini"
    return "rule-based"


def _rule_based_reply(question, context):
    """Compose a reply from the user's own records + general knowledge.
    Never diagnoses; asks a follow-up when information is insufficient.
    """
    q = (question or "").lower()
    latest = context.get("latest_record")
    facts = context.get("facts") or []
    turns = context.get("recent_turns") or []
    profile = context.get("profile") or {}
    name = profile.get("name") or "there"

    # 1) KB-grounded answer — this runs BEFORE the memory-fact,
    # assessment and symptom branches below. When the LLM is
    # unavailable and reviewed KB chunks were retrieved for a
    # general-health question, the fallback answers FROM the chunk
    # text (first 1-2 chunks, paraphrased tightly, cited), never
    # from records alone or generic knowledge. (A symptom-worded
    # question previously fell through to the symptom branch and the
    # retrieved chunks were silently dropped; a repeat question
    # previously fell through to the memory branch and was answered
    # from a fact inferred from an earlier question instead.)
    # When no chunks were retrieved this branch is a no-op and the
    # branches below still run.
    chunks = context.get("knowledge_chunks") or []
    if chunks:
        parts = []
        for chunk in chunks[:2]:
            meta = chunk.get("metadata") or {}
            title = meta.get("source_title") or "SheCare knowledge base"
            text = (chunk.get("chunk_text") or "").strip()
            if text:
                parts.append(f"{text} [Source: {title}]")
        if parts:
            return (
                "From the SheCare knowledge base: " + " ".join(parts) +
                " This is educational information only, not a "
                "diagnosis — the content is pending clinician review. "
                "Would you like me to explain any part of this in more "
                "detail, or help you note a symptom for your next "
                "assessment?"
            )

    # 2) Question about their own assessment / risk / symptoms.
    if any(w in q for w in ["risk", "assessment", "my result", "my report",
                            "my cycle", "my pain", "my symptoms", "how am i",
                            "my health", "last assessment", "score"]):
        if latest:
            from services.health_data_service import describe_latest_record
            return (
                f"Based on your records, {name}: your latest assessment "
                f"shows {describe_latest_record(latest)}. "
                f"This is a risk-awareness estimate from your assessment "
                f"answers, not a diagnosis. "
                f"Would you like me to explain what any of these factors "
                f"usually mean, or help you note a new symptom for your "
                f"next assessment?"
            )
        return (
            f"I don’t have an assessment on your records yet, {name}, so "
            f"there’s nothing personal I can summarise. If you complete "
            f"the Symptoms assessment, I’ll be able to talk about your "
            f"own results. In the meantime, is there a general question "
            f"I can help with?"
        )

    # 3) Question about a remembered fact — answer from memory.
    # Only reached when no KB chunks were retrieved (branch 1
    # above), so personal questions — which never have chunks —
    # still answer from memory here.
    # Match on word stems (e.g. "allergy" ~ "allergic") so a question
    # phrased differently from the stored key still finds the fact.
    q_words = set(re.findall(r"[a-z]{3,}", q))
    for fact in facts:
        key = fact.get("fact_key", "").lower()
        value = fact.get("fact_value", "")
        key_words = [w for w in re.split(r"[:_ ]+", key) if len(w) > 2]
        stems = {w[:5] for w in key_words}
        q_stems = {w[:5] for w in q_words}
        if stems and (stems & q_stems) and (
                "remember" in q or "what" in q or "my" in q or "do i" in q
                or "am i" in q):
            if key.startswith("allergy:"):
                detail = f"you're allergic to {value}"
            elif key.startswith("condition:"):
                detail = f"you have {value}"
            else:
                detail = f"{key.replace('_', ' ')} is {value}"
            return (
                f"Yes — from what you’ve told me, {detail}. "
                f"I keep this in your memory so I can use it in future chats. "
                f"If that has changed, just tell me and I’ll update it."
            )

    # 4) Symptom question — check whether it is in their records.
    symptom_words = ["pain", "bleed", "cramp", "acne", "hair", "weight",
                     "nausea", "headache", "fatigue", "dizzy", "discharge",
                     "irregular"]
    if any(w in q for w in symptom_words):
        if latest:
            from services.health_data_service import describe_latest_record
            rec_text = describe_latest_record(latest).lower()
            mentioned = [w for w in symptom_words if w in q and w in rec_text]
            if mentioned:
                return (
                    f"Yes — your latest assessment does mention "
                    f"{', '.join(mentioned)}. In full: "
                    f"{describe_latest_record(latest)}. "
                    f"Has this changed since that assessment? If you tell "
                    f"me your current level or frequency, I’ll remember it "
                    f"and you can log a fresh assessment too. If it is "
                    f"getting worse, please speak to a doctor promptly."
                )
            return (
                f"I checked your latest assessment and I don’t see "
                f"{' / '.join(w for w in symptom_words if w in q)} in it. "
                f"Your latest assessment shows "
                f"{describe_latest_record(latest)}. "
                f"Could you tell me more — when did it start, how strong "
                f"is it (1–10), and how often does it happen? That will "
                f"help me give you more relevant information, and you can "
                f"log it in a new assessment. If it is severe or sudden, "
                f"please seek medical care promptly."
            )
        return (
            "I don’t have an assessment on your records yet, so I can’t "
            "say whether this symptom is already recorded for you. Could "
            "you tell me more — when it started, how strong it is (1–10), "
            "and how often it happens? And if it is severe or sudden, "
            "please seek medical care promptly."
        )

    # 5) Health question with no KB coverage: the deterministic
    # refusal. The fallback must never invent a medical answer.
    if kb.is_health_related(question):
        return kb.NO_COVERAGE_TEXT

    # 6) General topic — general knowledge + personal tie-in.
    for topic, keywords in _TOPIC_KEYWORDS.items():
        if any(kw in q for kw in keywords):
            personal = ""
            if latest:
                from services.health_data_service import describe_latest_record
                personal = (" For context, your latest assessment shows "
                            f"{describe_latest_record(latest)}.")
            follow = (
                " Is there something specific about this you’d like me to "
                "explain, or a symptom you want to record?"
            )
            return GENERAL_KNOWLEDGE[topic] + personal + follow

    # 7) Greeting / small talk.
    if any(w in q for w in ["hello", "hi", "hey", "good morning", "good evening"]):
        return (
            f"Hello {name}! I’m your SheCare companion — I can talk about "
            f"your assessment results, symptoms you’ve recorded, and "
            f"general women’s health topics. What would you like to ask "
            f"about today?"
        )

    # 8) Fallback — not enough information to answer specifically.
    if turns:
        last_user = next((t.get("content", "") for t in reversed(turns)
                          if t.get("role") == "user"), "")
        if last_user:
            return (
                "I don’t have enough detail in your records to answer "
                "that specifically. You mentioned earlier: "
                f"“{last_user[:120]}”. Could you tell me a bit more about "
                "what you’d like to know — for example, is it about a "
                "symptom, your last assessment, or general information?"
            )
    return (
        "I don’t have enough detail in your records to answer that "
        "specifically yet. Could you tell me a bit more — for example, "
        "is it about a symptom you’re experiencing, your last "
        "assessment result, or a general health question? The more you "
        "share, the more personal my answers can be."
    )


def _openrouter_reply(question, context, post_fn=None):
    """Call OpenRouter chat-completions with the retrieved context.
    The API key travels only in the server-side Authorization header.
    Any failure raises so the caller can cascade to Gemini/fallback.
    ``post_fn`` is a test injection (defaults to requests.post)."""
    post = post_fn or requests.post
    key = _openrouter_key()
    if not key:
        raise RuntimeError("OpenRouter API key not configured")
    system, user = _build_prompt(question, context)
    resp = post(
        OPENROUTER_URL,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "HTTP-Referer": OPENROUTER_SITE_URL,
            "X-Title": "SheCare AI",
        },
        json={
            "model": _openrouter_model(),
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.7,
            "max_tokens": 1000,
        },
        timeout=30,
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"OpenRouter HTTP {resp.status_code}: "
            f"{getattr(resp, 'text', '')[:200]}")
    try:
        text = resp.json()["choices"][0]["message"]["content"]
    except Exception:
        raise RuntimeError("OpenRouter returned an unexpected response")
    text = (text or "").strip()
    if not text:
        raise RuntimeError("OpenRouter returned an empty response")
    return text


def _gemini_reply(question, context, model=None):
    """Call Gemini with the retrieved context. Any failure raises so
    the caller can fall back to the rule-based responder."""
    model = model or _get_gemini_model()
    if model is None:
        raise RuntimeError("Gemini model not initialised")
    system, user = _build_prompt(question, context)
    response = model.generate_content(system + "\n\n" + user)
    text = (response.text or "").strip()
    if not text:
        raise RuntimeError("Gemini returned an empty response")
    return text


def _kb_used_in_text(text, context):
    """True only when the answer text visibly uses retrieved KB
    content — i.e. it cites a chunk as ``[Source: ...]``. The KB
    fallback branch and the LLM system prompt (which requires inline
    ``[Source: <title>]`` citations for every medical claim) are the
    only producers of that marker, so a reply that was built from
    records alone, from general knowledge, or that merely had chunks
    retrieved alongside it reports False. Retrieved-but-unused must
    report False."""
    chunks = context.get("knowledge_chunks") or []
    return bool(chunks) and "[Source:" in (text or "")


def generate_reply(question, context, _model_override=None, _post_fn=None):
    """Generate the companion's reply.

    Provider priority: OpenRouter (OPENROUTER_API_KEY) → Gemini
    (GEMINI_API_KEY) → labelled rule-based fallback. A failed provider
    cascades to the next one; chat never hard-fails on LLM error.
    ``_model_override`` / ``_post_fn`` are test-only injections (a
    fake Gemini model / fake HTTP post) — never set in production.

    Returns dict: {text, mode, based_on_records, kb_used, llm_error?}.
    ``text`` is already safety-sanitised. The rule-based path is
    labelled in the text itself so it never pretends to be an LLM.
    ``kb_used`` is True only when the answer text visibly cites
    retrieved KB content (see _kb_used_in_text) — retrieved-but-unused
    reports False.
    """
    used_records = bool(context.get("latest_record") or context.get("facts"))

    # Test injection: a fake Gemini-style model takes precedence so
    # unit tests can exercise the Gemini path without a real key.
    if _model_override is not None:
        try:
            text = _gemini_reply(question, context, _model_override)
            return {
                "text": safety.sanitize_reply(text),
                "mode": "gemini",
                "based_on_records": used_records,
                "kb_used": _kb_used_in_text(text, context),
            }
        except Exception as e:
            return _fallback(question, context, used_records,
                             "gemini", str(e))

    errors = []
    if _openrouter_key():
        try:
            text = _openrouter_reply(question, context, _post_fn)
            return {
                "text": safety.sanitize_reply(text),
                "mode": "openrouter",
                "based_on_records": used_records,
                "kb_used": _kb_used_in_text(text, context),
            }
        except Exception as e:
            errors.append(("openrouter", str(e)))
    if _gemini_key():
        try:
            text = _gemini_reply(question, context)
            return {
                "text": safety.sanitize_reply(text),
                "mode": "gemini",
                "based_on_records": used_records,
                "kb_used": _kb_used_in_text(text, context),
            }
        except Exception as e:
            errors.append(("gemini", str(e)))

    failed = errors[-1][0] if errors else None
    detail = "; ".join(f"{p}: {m}" for p, m in errors)
    return _fallback(question, context, used_records, failed, detail)


def _fallback(question, context, used_records, failed_provider, detail):
    """Labelled rule-based reply, used when no key is configured or
    every configured provider failed."""
    text = _rule_based_reply(question, context)
    labelled = text + "\n\n_" + RULE_BASED_LABEL + "_"
    sanitized = safety.sanitize_reply(labelled)
    result = {
        "text": sanitized,
        "mode": "rule-based",
        "based_on_records": used_records,
        "kb_used": _kb_used_in_text(sanitized, context),
    }
    if failed_provider:
        result["mode"] = f"rule-based ({failed_provider}-error)"
        result["llm_error"] = detail or "LLM call failed; answered with the rule-based responder."
        if failed_provider == "gemini":
            result["gemini_error"] = result["llm_error"]
    return result
