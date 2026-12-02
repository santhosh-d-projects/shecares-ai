"""Health-data access for the Companion.

Reads ONLY the authenticated user's own rows, via PostgREST with the
user's Bearer token (RLS enforces auth.uid() = user_id as well).
Sources, in priority order for the companion's context:
  1. users profile (name/age)
  2. latest health_records rows (assessment answers + risk)
  3. reports rows (generated report summaries)
"""
from services.supabase_rest import rest_get, rest_get_one, rest_upsert

MAX_RECORDS = 3
MAX_REPORTS = 3


def get_profile(token, user_id):
    row = rest_get_one(token, "users", {
        "id": f"eq.{user_id}",
        "select": "id,name,email,age,role",
    })
    return row or {}


def get_latest_records(token, user_id, limit=MAX_RECORDS):
    return rest_get(token, "health_records", {
        "user_id": f"eq.{user_id}",
        "select": ("id,cycle_length,pain_level,irregular_periods,weight_gain,"
                   "acne,hair_growth,skin_darkening,fast_food,risk,score,"
                   "risk_label,risk_percent,reasons,suggestion,created_at"),
        "order": "created_at.desc",
        "limit": str(limit),
    })


def get_reports(token, user_id, limit=MAX_REPORTS):
    return rest_get(token, "reports", {
        "user_id": f"eq.{user_id}",
        "select": "id,risk_level,risk_score,summary,pdf_url,created_at",
        "order": "created_at.desc",
        "limit": str(limit),
    })


def get_consent(token, user_id):
    """True only when a companion_consent row exists with consented=true."""
    row = rest_get_one(token, "companion_consent", {
        "user_id": f"eq.{user_id}",
        "select": "user_id,consented",
    })
    return bool(row and row.get("consented"))


def set_consent(token, user_id, consented):
    """Upsert the consent flag (PK user_id). Returns the row or None."""
    return rest_upsert(token, "companion_consent", {
        "user_id": user_id,
        "consented": bool(consented),
    }, on_conflict="user_id")


def describe_latest_record(record):
    """One-line human summary of a health_records row, for prompts and
    for the rule-based responder."""
    if not record:
        return ""
    symptoms = []
    if record.get("irregular_periods"):
        symptoms.append("irregular periods")
    if (record.get("pain_level") or 0) > 6:
        symptoms.append(f"pain {record.get('pain_level')}/10")
    if record.get("weight_gain"):
        symptoms.append("weight gain")
    if record.get("acne"):
        symptoms.append("acne")
    if record.get("hair_growth"):
        symptoms.append("excess hair growth")
    if record.get("skin_darkening"):
        symptoms.append("skin darkening")
    if record.get("fast_food"):
        symptoms.append("frequent fast food")
    cycle = record.get("cycle_length")
    parts = []
    if record.get("risk_label"):
        parts.append(f"{record['risk_label']} (score {record.get('score', '?')}/14)")
    if cycle:
        parts.append(f"cycle {cycle} days")
    if symptoms:
        parts.append("symptoms: " + ", ".join(symptoms))
    date = (record.get("created_at") or "")[:10]
    if date:
        parts.append(f"recorded {date}")
    return "; ".join(parts)
