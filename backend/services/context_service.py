"""Context retrieval for the Companion.

For one question, gathers ONLY the authenticated user's own data:
  * profile (users)
  * latest health_records rows (assessment answers — primary source)
  * reports rows
  * user_memory facts (keyword-matched to the question first, then
    most recent — capped)
  * recent turns of the current conversation (same user only)

Nothing from any other user is ever retrieved, and the amounts are
capped so prompts stay small and no full history is shipped around.
"""
import re
from concurrent.futures import ThreadPoolExecutor

from services import health_data_service as hds
from services import memory_service as mem
from services.supabase_rest import rest_get

MAX_MEMORY_FACTS = 10
MAX_RECENT_TURNS = 6  # turns = messages; 3 exchanges
MAX_RECORDS = 3
MAX_REPORTS = 3

_STOPWORDS = {
    "what", "when", "where", "which", "whose", "whom", "that", "this",
    "with", "about", "have", "has", "been", "does", "doing", "should",
    "could", "would", "there", "their", "them", "then", "than", "your",
    "yours", "feel", "feeling", "feelings", "know", "tell", "please",
    "like", "just", "very", "much", "more", "also", "from", "into",
    "over", "under", "after", "before", "because", "really", "still",
}


def _keywords(text):
    words = re.findall(r"[a-z][a-z\-]{2,}", (text or "").lower())
    return [w for w in words if w not in _STOPWORDS]


def _fact_matches(fact, keywords):
    hay = f"{fact.get('fact_key', '')} {fact.get('fact_value', '')}".lower()
    return sum(1 for kw in keywords if kw in hay)


def get_recent_turns(token, user_id, conversation_id, limit=MAX_RECENT_TURNS):
    """Most recent messages of one conversation, oldest-first, only
    when the conversation belongs to this user."""
    if not conversation_id:
        return []
    convs = rest_get(token, "companion_conversations", {
        "id": f"eq.{conversation_id}",
        "user_id": f"eq.{user_id}",
        "select": "id",
    })
    if not convs:
        return []
    rows = rest_get(token, "companion_messages", {
        "conversation_id": f"eq.{conversation_id}",
        "user_id": f"eq.{user_id}",
        "select": "id,role,content,created_at",
        "order": "created_at.desc",
        "limit": str(limit),
    })
    return list(reversed(rows))


def build_context(token, user_id, question, conversation_id=None):
    """Assemble the retrieval bundle for one question. Returns a dict
    with raw rows plus a short text summary for prompts. The five
    independent reads run in parallel (each is a separate PostgREST
    round-trip; sequential reads made chat take ~10s)."""
    with ThreadPoolExecutor(max_workers=5) as pool:
        fut_profile = pool.submit(hds.get_profile, token, user_id)
        fut_records = pool.submit(hds.get_latest_records, token, user_id,
                                  MAX_RECORDS)
        fut_reports = pool.submit(hds.get_reports, token, user_id, MAX_REPORTS)
        fut_facts = pool.submit(mem.list_facts, token, user_id, 50)
        fut_turns = pool.submit(get_recent_turns, token, user_id,
                                conversation_id)
        profile = fut_profile.result()
        records = fut_records.result()
        reports = fut_reports.result()
        all_facts = fut_facts.result()
        recent_turns = fut_turns.result()

    keywords = _keywords(question)
    scored = sorted(
        all_facts,
        key=lambda f: (_fact_matches(f, keywords), f.get("updated_at", "")),
        reverse=True,
    )
    matched = [f for f in scored if _fact_matches(f, keywords) > 0]
    # Keyword matches first, then most recent facts, capped.
    facts = (matched + [f for f in scored if f not in matched])[:MAX_MEMORY_FACTS]

    summary_lines = []
    if profile.get("name"):
        summary_lines.append(f"Name: {profile['name']}" + (f", age {profile['age']}" if profile.get("age") else ""))
    if records:
        summary_lines.append("Latest assessment: " + hds.describe_latest_record(records[0]))
        if len(records) > 1:
            summary_lines.append("Earlier assessment: " + hds.describe_latest_record(records[1]))
    else:
        summary_lines.append("No assessment records yet.")
    if reports:
        summary_lines.append("Latest report: " + (reports[0].get("summary") or reports[0].get("risk_level") or ""))
    if facts:
        summary_lines.append("Remembered facts: " + "; ".join(
            f"{f['fact_key']} = {f['fact_value']}" for f in facts))

    context_used = {
        "profile": bool(profile),
        "record_ids": [r.get("id") for r in records],
        "report_ids": [r.get("id") for r in reports],
        "memory_keys": [f.get("fact_key") for f in facts],
        "recent_turns": len(recent_turns),
    }

    return {
        "profile": profile,
        "records": records,
        "latest_record": records[0] if records else None,
        "reports": reports,
        "facts": facts,
        "recent_turns": recent_turns,
        "summary": "\n".join(summary_lines),
        "context_used": context_used,
    }
