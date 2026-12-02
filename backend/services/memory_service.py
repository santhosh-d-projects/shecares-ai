"""Long-term memory (user_memory) for the Companion.

One row per (user_id, fact_key) — enforced by a UNIQUE constraint.
Upsert = reconciliation: when the user corrects a fact, the row is
UPDATED in place (new value, source, confidence, updated_at); a
duplicate/contradictory row is never stored alongside the old one.
"""
from services.supabase_rest import rest_delete, rest_get, rest_patch, rest_upsert

MAX_FACTS = 50


def list_facts(token, user_id, limit=MAX_FACTS):
    return rest_get(token, "user_memory", {
        "user_id": f"eq.{user_id}",
        "select": "id,fact_key,fact_value,source,confidence,created_at,updated_at",
        "order": "updated_at.desc",
        "limit": str(limit),
    })


def get_fact(token, user_id, fact_key):
    rows = rest_get(token, "user_memory", {
        "user_id": f"eq.{user_id}",
        "fact_key": f"eq.{fact_key}",
        "select": "id,fact_key,fact_value,source,confidence,created_at,updated_at",
    })
    return rows[0] if rows else None


def upsert_fact(token, user_id, fact_key, fact_value, source="chat", confidence=0.80):
    """Create or update a fact. Returns (row, was_updated). A correction
    updates the existing row instead of creating a second one."""
    existing = get_fact(token, user_id, fact_key)
    row = rest_upsert(token, "user_memory", {
        "user_id": user_id,
        "fact_key": fact_key,
        "fact_value": fact_value,
        "source": source,
        "confidence": confidence,
    }, on_conflict="user_id,fact_key")
    return row, bool(existing)


def update_fact(token, user_id, fact_id, fact_value=None, fact_key=None):
    """Edit one fact by id — but only if it belongs to this user.
    Returns True on success, False when the fact does not exist or is
    not the caller's."""
    existing = rest_get(token, "user_memory", {
        "id": f"eq.{fact_id}",
        "user_id": f"eq.{user_id}",
        "select": "id",
    })
    if not existing:
        return False
    data = {}
    if fact_value is not None:
        data["fact_value"] = fact_value
    if fact_key is not None:
        data["fact_key"] = fact_key
    if not data:
        return True
    return rest_patch(token, "user_memory", "id", fact_id, data)


def delete_fact(token, user_id, fact_id):
    """Delete one fact by id — only if it belongs to this user.
    Returns True on success (including already-gone), False when the
    fact belongs to someone else. The ownership check is done by
    scoping the delete to user_id as well as id."""
    rows = rest_get(token, "user_memory", {
        "id": f"eq.{fact_id}",
        "user_id": f"eq.{user_id}",
        "select": "id",
    })
    if not rows:
        # Either it never existed, or it is another user's fact — in
        # both cases we report "not found" and delete nothing.
        return False
    return rest_delete(token, "user_memory", "id", fact_id)
