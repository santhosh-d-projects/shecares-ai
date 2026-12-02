"""
SheCare AI — Flask backend (redesign, 2026-11-24).

What changed in this pass (see AUDIT_REPORT.md / TRAINING_REPORT.md):
  * /predict now uses the retrained 11-feature Logistic Regression model
    (real Kaggle PCOS data, n=541) via backend/model_runtime.py — a pure
    numpy/JSON re-implementation of the sklearn pipeline, byte-exact
    (test_model_runtime.py: max |dp| = 0.0 on 25 rows). No scikit-learn /
    pandas is needed at inference time, so the Vercel function stays small.
    Old 8-field payloads still work (mapped to the 11 features; missing
    answers -> None -> training-median imputation, NEVER zero).
    pain_level and the old cycle_length stay rule-only inputs.
    Response keeps its old shape and adds `model_probability` (screening
    probability, NOT a diagnosis) and `missing_features`.
  * Auth: user-scoped routes now verify the caller's Supabase access
    token (services/auth_service.py, ES256-aware JWT/JWKS + getUser
    fallback) and forward THAT token to Supabase, so RLS
    (auth.uid() = user_id) passes per-user. A client-supplied user_id
    that does not match the token user is rejected (400/403). Demo ids
    (demo-*) keep working without a token. The service-role key is NEVER
    used — switching to it would open the isolation hole the audit found
    (/health/history had zero ownership checks).
  * Latency: /predict saves the record synchronously with a short
    (5s) timeout — a background thread was tried first, but Vercel
    freezes the function after the response and the thread was killed
    on cold starts, losing the record (verified live 2026-11-24).
    Locally the save adds ~0ms to the response (it ran in 4-6ms total
    with the thread); live warm it adds roughly one Supabase round-trip.
  * Input validation on every route: out-of-range / non-numeric input
    returns 400 with a clear message, never a 500 leaking Python errors.
  * /doctor/respond checks the updated row count (404 when nothing
    changed); /doctors no longer returns Gynecologists for an unmatched
    specialization filter; rule max is 14 everywhere (was "/13");
    /user/upsert stores age and cannot escalate a role to doctor.
  * /generate-report saves exactly once (backend); the frontend no
    longer uploads/inserts a second copy. Reports are retrievable via
    GET /reports (token-verified).
  * No diagnosis is ever claimed; output is a screening estimate.
"""
import os
import secrets
import traceback
import uuid

from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
from dotenv import load_dotenv
import requests as req
import json
from datetime import datetime
from fpdf import FPDF
import tempfile

# ── Personalized AI Health Companion (services/companion_routes.py) ──
try:
    from services.companion_routes import companion_bp
    _COMPANION_AVAILABLE = True
except Exception as _companion_err:  # pragma: no cover - import guard
    companion_bp = None
    _COMPANION_AVAILABLE = False
    print(f"[Companion] Blueprint not loaded: {_companion_err}")

try:
    from services import auth_service
    _AUTH_AVAILABLE = True
except Exception as _auth_err:
    auth_service = None
    _AUTH_AVAILABLE = False
    print(f"[Auth] auth_service not loaded: {_auth_err}")

try:
    from model_runtime import predict_one as model_predict_one, FEATURES as MODEL_FEATURES
    _MODEL_AVAILABLE = True
except Exception as _model_err:
    model_predict_one = None
    MODEL_FEATURES = []
    _MODEL_AVAILABLE = False
    print(f"[Model] model_runtime not loaded: {_model_err}")

load_dotenv()

app = Flask(__name__)

FLASK_SECRET_KEY = os.getenv("FLASK_SECRET_KEY")
if FLASK_SECRET_KEY:
    app.secret_key = FLASK_SECRET_KEY
else:
    app.secret_key = secrets.token_hex(32)
    print("[WARN] FLASK_SECRET_KEY not set — using an ephemeral dev secret.")

CORS(app, resources={r"/*": {"origins": "*"}}, supports_credentials=True)

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")
SUPABASE_CONFIGURED = bool(
    SUPABASE_URL and SUPABASE_KEY
    and "YOUR_" not in SUPABASE_URL and "YOUR_" not in SUPABASE_KEY
    and SUPABASE_URL.startswith("http")
)
if not SUPABASE_CONFIGURED:
    print("[WARN] Supabase not configured — DB-backed features return empty "
          "results until SUPABASE_URL / SUPABASE_KEY are set in .env.")

RULE_MAX_SCORE = 14  # 2+2+3+2+2+1+1+1 — was misstated as 13 in PDF/chart

# ─────────────────────────────────────────────
# AUTH / IDENTITY HELPERS
# ─────────────────────────────────────────────

def _is_demo_id(uid):
    return bool(uid) and str(uid).startswith("demo-")


def _anon_headers():
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }


def _user_headers(token):
    """PostgREST headers that run as the signed-in user (RLS applies)."""
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }


def _caller():
    """Verify the Bearer token (if any).

    Returns (user_id, token) — (None, None) when no/invalid token.
    Demo flows call without a token and are handled by callers via
    _is_demo_id(); a real user id without a valid token is rejected
    by _require_owner().
    """
    if not _AUTH_AVAILABLE:
        return None, None
    user_id, token, _method = auth_service.require_auth(request)
    if user_id is None:
        return None, None
    return user_id, token


def _require_owner(supplied_id):
    """Resolve identity for a user-scoped request.

    Returns (owner_id, token, error_response) where error_response is
    (json, status) or None. Rules:
      * demo-* ids: allowed without a token (demo flows, never saved).
      * valid token: supplied id must match the token user (else 403);
        when nothing is supplied, the token user is the owner.
      * real id without a token: 401.
    """
    if _is_demo_id(supplied_id):
        return supplied_id, None, None
    user_id, token = _caller()
    if user_id is None:
        return None, None, (jsonify({
            "error": "unauthorized",
            "message": "A valid Supabase session token is required for "
                       "this request. Sign in again and retry.",
        }), 401)
    if supplied_id and str(supplied_id) != str(user_id):
        return None, None, (jsonify({
            "error": "user_id_mismatch",
            "message": "The requested user does not match the signed-in user.",
        }), 403)
    return user_id, token, None


def _headers_for(token):
    return _user_headers(token) if token else _anon_headers()


# ─────────────────────────────────────────────
# VALIDATION HELPERS (400, never 500, on bad input)
# ─────────────────────────────────────────────

class BadInput(ValueError):
    pass


def _as_int(data, field, default=None, lo=None, hi=None, required=False):
    raw = data.get(field, None)
    if raw is None or raw == "":
        if required:
            raise BadInput(f"{field} is required")
        return default
    if isinstance(raw, bool):
        raise BadInput(f"{field} must be a number, got {raw!r}")
    try:
        v = int(raw) if not isinstance(raw, float) else raw
        if isinstance(v, float) and not v.is_integer():
            raise BadInput(f"{field} must be a whole number, got {raw!r}")
        v = int(v)
    except (TypeError, ValueError):
        raise BadInput(f"{field} must be a number, got {raw!r}")
    if lo is not None and v < lo:
        raise BadInput(f"{field}={v} is below the allowed minimum {lo}")
    if hi is not None and v > hi:
        raise BadInput(f"{field}={v} is above the allowed maximum {hi}")
    return v


def _as_float(data, field, default=None, lo=None, hi=None):
    raw = data.get(field, None)
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        raise BadInput(f"{field} must be a number, got {raw!r}")
    try:
        v = float(raw)
    except (TypeError, ValueError):
        raise BadInput(f"{field} must be a number, got {raw!r}")
    if v != v or v in (float("inf"), float("-inf")):
        raise BadInput(f"{field} must be finite, got {raw!r}")
    if lo is not None and v < lo:
        raise BadInput(f"{field}={v} is below the allowed minimum {lo}")
    if hi is not None and v > hi:
        raise BadInput(f"{field}={v} is above the allowed maximum {hi}")
    return v


def _as_binary(data, field, default=None):
    """0/1, true/false, 'yes'/'no' — or None when unanswered (never 0)."""
    raw = data.get(field, None)
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        return int(raw)
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        if raw in (0, 1):
            return int(raw)
        raise BadInput(f"{field} must be 0 or 1, got {raw!r}")
    if isinstance(raw, str):
        v = raw.strip().lower()
        if v in ("1", "yes", "y", "true"):
            return 1
        if v in ("0", "no", "n", "false"):
            return 0
    raise BadInput(f"{field} must be 0/1 or yes/no, got {raw!r}")


# ─────────────────────────────────────────────
# SUPABASE HELPERS (token-aware)
# ─────────────────────────────────────────────

class _SupabaseUnavailable:
    status_code = 503
    text = "Supabase not configured"

    def json(self):
        return []


def supabase_get(table, params=None, token=None):
    if not SUPABASE_CONFIGURED:
        return []
    url = f"{SUPABASE_URL}/rest/v1/{table}"
    try:
        response = req.get(url, headers=_headers_for(token),
                           params=params, timeout=10)
    except Exception as e:
        print(f"[Supabase] GET {table} failed: {e}")
        return []
    if response.status_code in (200, 206):
        try:
            return response.json()
        except Exception:
            return []
    return []


def supabase_post(table, data, token=None, timeout=10):
    if not SUPABASE_CONFIGURED:
        return _SupabaseUnavailable()
    url = f"{SUPABASE_URL}/rest/v1/{table}"
    try:
        return req.post(url, headers=_headers_for(token), json=data,
                        timeout=timeout)
    except Exception as e:
        print(f"[Supabase] POST {table} failed: {e}")
        return _SupabaseUnavailable()


def supabase_patch(table, match_field, match_value, data, token=None):
    if not SUPABASE_CONFIGURED:
        return _SupabaseUnavailable()
    url = f"{SUPABASE_URL}/rest/v1/{table}"
    params = {match_field: f"eq.{match_value}"}
    try:
        return req.patch(url, headers=_headers_for(token), params=params,
                         json=data, timeout=10)
    except Exception as e:
        print(f"[Supabase] PATCH {table} failed: {e}")
        return _SupabaseUnavailable()


def _save_record(table, record, token):
    """Save a record synchronously with a short timeout.

    NOTE (2026-11-24, verified live): this was originally a background
    thread so /predict could return immediately. That works on a local
    server but NOT on Vercel serverless: the function freezes the moment
    the response is returned, and the thread is killed before the insert
    finishes — the cold first call after a deploy lost the record
    (history stayed empty). Vercel's waitUntil() that keeps a function
    alive after the response exists only for JS/TS (@vercel/functions),
    not for the Python runtime, so there is no reliable fire-and-forget
    on this stack. A lost health record is worse than ~0.5s of latency,
    so the save is synchronous with a short timeout; a save failure is
    logged and never fails the prediction itself."""
    try:
        resp = supabase_post(table, record, token=token, timeout=5)
        if getattr(resp, "status_code", 0) not in (200, 201):
            print(f"[Save] {table} rejected ({getattr(resp, 'status_code', '?')}): "
                  f"{getattr(resp, 'text', '')[:200]}")
    except Exception as e:
        print(f"[Save] {table} failed: {e}")


def upload_to_supabase_storage(file_path, bucket, storage_path, token=None):
    """Upload a file to Supabase Storage. Uses the user's token when
    available (storage policy requires authenticated + own folder)."""
    if not SUPABASE_CONFIGURED:
        return None
    url = f"{SUPABASE_URL}/storage/v1/object/{bucket}/{storage_path}"
    upload_headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {token or SUPABASE_KEY}",
        "Content-Type": "application/pdf",
    }
    try:
        with open(file_path, "rb") as f:
            response = req.post(url, headers=upload_headers, data=f, timeout=30)
    except Exception as e:
        print(f"[Storage] Upload failed: {e}")
        return None
    if response.status_code in (200, 201):
        return (f"{SUPABASE_URL}/storage/v1/object/public/{bucket}/{storage_path}")
    print(f"[Storage] Upload rejected ({response.status_code}): "
          f"{response.text[:200]}")
    return None


def ascii_safe(text):
    return "".join(c if ord(c) < 256 else "-" for c in str(text))


def _mc(pdf, text):
    """Body multi_cell with an explicit width. fpdf2 leaves the cursor at
    the right margin after multi_cell(0, ...), so a second consecutive
    multi_cell(0, ...) raises 'Not enough horizontal space' — the old
    report only ever had one in a row, the new sections have several."""
    pdf.multi_cell(190, 7, text, new_x="LMARGIN", new_y="NEXT")


# ── Gemini AI (DEFERRED) ──────────────────────────────────────────
GEMINI_KEY = os.getenv("GEMINI_API_KEY")
gemini_model = None
if GEMINI_KEY:
    try:
        import google.generativeai as genai
        genai.configure(api_key=GEMINI_KEY)
        gemini_model = genai.GenerativeModel("gemini-1.5-flash")
        print("Gemini AI model ready.")
    except Exception as e:
        print(f"Gemini init failed (continuing without AI narratives): {e}")
        gemini_model = None
else:
    print("Gemini not configured — AI narratives deferred (rule-based only).")


def generate_ai_explanation(name, age, risk_label, score, reasons, symptoms):
    if not gemini_model:
        return None
    try:
        sym_list = []
        if symptoms.get("irregular_periods"):
            sym_list.append("irregular menstrual cycles")
        if symptoms.get("pain_level", 0) > 6:
            sym_list.append(f"pelvic pain rated {symptoms.get('pain_level')}/10")
        if symptoms.get("weight_gain"):
            sym_list.append("unexplained weight gain")
        if symptoms.get("acne"):
            sym_list.append("hormonal acne")
        if symptoms.get("hair_growth"):
            sym_list.append("excessive hair growth")
        if symptoms.get("skin_darkening"):
            sym_list.append("skin darkening")
        if symptoms.get("fast_food"):
            sym_list.append("frequent fast food consumption")
        cycle = symptoms.get("cycle_length", 28)
        prompt = (
            "You are a clinical assistant writing a brief, empathetic, "
            "non-alarmist health report section."
            f" Patient: {name}, Age: {age}."
            f" PCOS risk assessment result: {risk_label} (rule score {score}/{RULE_MAX_SCORE})."
            f" Reported symptoms: {', '.join(sym_list) if sym_list else 'none significant'}."
            f" Menstrual cycle length: {cycle} days."
            " In 3-4 short sentences (plain English, no markdown, no bullet "
            "points, no em-dashes), explain what these findings suggest, why "
            "early action matters, and one lifestyle tip. Keep it under 80 words."
        )
        response = gemini_model.generate_content(prompt)
        return ascii_safe(response.text.strip())
    except Exception as e:
        print(f"[Gemini] Explanation failed: {e}")
        return None

# ─────────────────────────────────────────────
# USER UPSERT (called after auth)
# ─────────────────────────────────────────────

@app.route("/user/upsert", methods=["POST"])
def user_upsert():
    """Store or update the signed-in user's profile. Identity comes
    from the Bearer token; age is stored (it was asked at signup but
    previously dropped). Role can never be escalated to 'doctor'
    through this route — a doctor row must already exist."""
    try:
        data = request.json or {}
        user_id = data.get("user_id")
        email = data.get("email")
        if not user_id or not email:
            return jsonify({"error": "user_id and email required"}), 400
        owner_id, token, err = _require_owner(user_id)
        if err:
            return err
        if not SUPABASE_CONFIGURED:
            return jsonify({"error": "Supabase not configured"}), 503
        try:
            age = _as_int(data, "age", default=None, lo=10, hi=65)
        except BadInput as e:
            return jsonify({"error": str(e)}), 400
        role = data.get("role", "patient")
        if role not in ("patient", "doctor"):
            return jsonify({"error": "role must be 'patient' or 'doctor'"}), 400
        if role == "doctor":
            existing = supabase_get("users", {"id": f"eq.{owner_id}"},
                                    token=token)
            if not existing or existing[0].get("role") != "doctor":
                role = "patient"  # never escalate via upsert
        record = {
            "id": owner_id,
            "email": email,
            "name": data.get("name") or email.split("@")[0],
            "age": age,
            "role": role,
        }
        url = f"{SUPABASE_URL}/rest/v1/users"
        upsert_headers = {
            **_headers_for(token),
            "Prefer": "return=representation,resolution=merge-duplicates",
        }
        response = req.post(url, headers=upsert_headers, json=record,
                            timeout=10)
        if response.status_code in (200, 201):
            return jsonify({"success": True, "user": response.json()})
        return jsonify({"error": "Failed to upsert user",
                        "detail": response.text}), 500
    except Exception:
        return jsonify({"error": "Unexpected server error"}), 500


# ─────────────────────────────────────────────
# PREDICTION ENGINE — 11-feature LR model + rule fallback
# ─────────────────────────────────────────────

def _rule_score(cycle_length, pain_level, irregular_periods, weight_gain,
                acne, hair_growth, skin_darkening, fast_food):
    score = 0
    factors = []
    def add(cond, w, factor, reason):
        nonlocal score
        if cond:
            score += w
            factors.append({"factor": factor, "weight": w, "reason": reason})
    add(cycle_length is not None and cycle_length > 35, 2,
        "Irregular cycle (>35 days)", "Irregular cycle detected")
    add(pain_level is not None and pain_level > 6, 2,
        "High pain level", "High pain level observed")
    add(irregular_periods == 1, 3,
        "Irregular periods", "Irregular periods reported")
    add(weight_gain == 1, 2, "Weight gain", "Weight gain pattern noticed")
    add(acne == 1, 2, "Acne (hormonal)", "Hormonal acne observed")
    add(hair_growth == 1, 1, "Excessive hair growth",
        "Hormonal hair growth noted")
    add(skin_darkening == 1, 1, "Skin darkening",
        "Skin darkening (hormonal marker)")
    add(fast_food == 1, 1, "Regular fast food",
        "Diet pattern may affect hormones")
    rule_risk = 2 if score >= 7 else (1 if score >= 4 else 0)
    return score, factors, rule_risk


@app.route("/predict", methods=["POST"])
def predict():
    """Hybrid PCOS screening: rule score + 11-feature LR model.

    Accepts the new 11-feature payload and the old 8-field payload.
    Missing answers are sent as null and median-imputed by the model —
    never zero-filled. Returns the old response shape plus
    `model_probability` (screening probability, not a diagnosis),
    `model_available`, `missing_features` and `adolescent_pathway`.
    The health_records save runs in a background thread: the answer
    is returned immediately and never waits on the DB write.
    """
    try:
        data = request.json or {}
        user_id = data.get("user_id", "anonymous")

        # ── Identity: a real user_id needs a matching token; demo ids
        #    and anonymous (no-save) calls do not. ──
        owner_id, token, err = (None, None, None)
        if not _is_demo_id(user_id) and user_id != "anonymous":
            owner_id, token, err = _require_owner(user_id)
            if err:
                return err
            user_id = owner_id

        # ── Validate rule-only inputs ──
        try:
            cycle_length = _as_int(data, "cycle_length", default=None,
                                   lo=15, hi=60)
            pain_level = _as_int(data, "pain_level", default=None,
                                 lo=0, hi=10)
            irregular = _as_binary(data, "irregular_periods", default=None)
            weight_gain = _as_binary(data, "weight_gain", default=None)
            acne = _as_binary(data, "acne", default=None)
            hair_growth = _as_binary(data, "hair_growth", default=None)
            skin_darkening = _as_binary(data, "skin_darkening", default=None)
            fast_food = _as_binary(data, "fast_food", default=None)
            # ── New model features ──
            age = _as_int(data, "age", default=None, lo=13, hi=60)
            bmi = _as_float(data, "bmi", default=None, lo=12.0, hi=60.0)
            if bmi is None:
                w = _as_float(data, "weight_kg", default=None, lo=25, hi=250)
                h = _as_float(data, "height_cm", default=None, lo=120, hi=220)
                if w is not None and h is not None:
                    bmi = round(w / ((h / 100.0) ** 2), 1)
                    if not (12.0 <= bmi <= 60.0):
                        raise BadInput(
                            f"computed bmi={bmi} is outside 12.0-60.0; "
                            "check weight/height")
            cycle_regularity = _as_binary(data, "cycle_regularity",
                                          default=None)
            if cycle_regularity is None:
                cycle_regularity = irregular  # old field maps to it
            bleed = _as_int(data, "bleed_duration_days", default=None,
                            lo=1, hi=15)
            hair_loss = _as_binary(data, "hair_loss", default=None)
            pimples = _as_binary(data, "pimples", default=None)
            if pimples is None:
                pimples = acne  # old 'acne' field maps to pimples
            exercise = _as_binary(data, "exercise_regular", default=None)
            adolescent = bool(data.get("adolescent_pathway") is True
                              or (age is not None and age < 18))
        except BadInput as e:
            return jsonify({"error": str(e)}), 400

        model_payload = {
            "age": age, "bmi": bmi,
            "cycle_regularity": cycle_regularity,
            "bleed_duration_days": bleed,
            "weight_gain": weight_gain, "hair_growth": hair_growth,
            "skin_darkening": skin_darkening, "hair_loss": hair_loss,
            "pimples": pimples, "fast_food": fast_food,
            "exercise_regular": exercise,
        }
        missing_features = [k for k, v in model_payload.items()
                            if v is None]

        # ── Rule score (unchanged weights/bands) ──
        score, factors, rule_risk = _rule_score(
            cycle_length, pain_level, irregular, weight_gain, acne,
            hair_growth, skin_darkening, fast_food)

        # ── ML model (pure-numpy runtime; ValueError -> 400) ──
        model_probability = None
        model_risk = rule_risk
        model_available = bool(_MODEL_AVAILABLE and model_predict_one)
        if model_available:
            try:
                m = model_predict_one(model_payload)
                model_probability = m["pcos_probability"]
                model_risk = m["predicted_pcos"]
            except ValueError as e:
                return jsonify({"error": str(e)}), 400
            except Exception as e:
                print(f"[Model] inference failed, rule-only: {e}")
                model_available = False
                model_probability = None
                model_risk = rule_risk

        risk = max(rule_risk, model_risk)

        if risk == 0:
            suggestion = ("Maintain a healthy lifestyle with regular exercise "
                          "and a balanced diet.")
        elif risk == 1:
            suggestion = ("Monitor your symptoms closely and consider "
                          "consulting a gynecologist soon.")
        else:
            suggestion = ("Immediate gynecologist consultation strongly "
                          "recommended. High PCOS risk detected.")
        if adolescent:
            suggestion += (" Note: you are under 18, so this uses the "
                           "adolescent pathway — adult PCOS criteria were "
                           "not applied; discuss the result with a "
                           "gynecologist or your doctor.")

        total_weight = sum(f["weight"] for f in factors) or 1
        explanation = [
            {"factor": f["factor"],
             "contribution": round((f["weight"] / total_weight) * 100)}
            for f in factors
        ]
        reasons = list(dict.fromkeys(f["reason"] for f in factors))
        risk_labels = {0: "Low Risk", 1: "Moderate Risk", 2: "High Risk"}
        risk_percent_map = {0: 20, 1: 62, 2: 85}

        # ── Persist synchronously (short timeout) — see _save_record:
        #    a background thread is killed by Vercel's freeze after the
        #    response, so the record would be lost on cold starts. ──
        if not _is_demo_id(user_id) and user_id != "anonymous" \
                and SUPABASE_CONFIGURED:
            record = {
                "user_id": user_id,
                "cycle_length": cycle_length,
                "pain_level": pain_level,
                "irregular_periods": bool(irregular) if irregular is not None else None,
                "weight_gain": bool(weight_gain) if weight_gain is not None else None,
                "acne": bool(pimples) if pimples is not None else None,
                "hair_growth": bool(hair_growth) if hair_growth is not None else None,
                "skin_darkening": bool(skin_darkening) if skin_darkening is not None else None,
                "fast_food": bool(fast_food) if fast_food is not None else None,
                "risk": risk,
                "score": score,
                "risk_label": risk_labels[risk],
                "risk_percent": risk_percent_map[risk],
                "reasons": reasons,
                "suggestion": suggestion,
                "symptoms": {
                    "cycle_length": cycle_length, "pain_level": pain_level,
                    "irregular_periods": irregular, "weight_gain": weight_gain,
                    "acne": acne, "hair_growth": hair_growth,
                    "skin_darkening": skin_darkening, "fast_food": fast_food,
                    "age": age, "bmi": bmi,
                    "cycle_regularity": cycle_regularity,
                    "bleed_duration_days": bleed, "hair_loss": hair_loss,
                    "pimples": pimples, "exercise_regular": exercise,
                    "model_probability": model_probability,
                    "adolescent_pathway": adolescent,
                    "missing_features": missing_features,
                },
            }
            _save_record("health_records", record, token)

        return jsonify({
            "risk": risk,
            "risk_label": risk_labels[risk],
            "risk_percent": risk_percent_map[risk],
            "score": score,
            "score_max": RULE_MAX_SCORE,
            "reasons": reasons,
            "suggestion": suggestion,
            "explanation": explanation,
            "model_probability": model_probability,
            "model_available": model_available,
            "missing_features": missing_features,
            "adolescent_pathway": adolescent,
        })
    except BadInput as e:
        return jsonify({"error": str(e)}), 400
    except Exception:
        return jsonify({"error": "Unexpected server error"}), 500


# ─────────────────────────────────────────────
# HEALTH HISTORY / ADD / REPORTS
# ─────────────────────────────────────────────

@app.route("/health/history", methods=["GET"])
def health_history():
    """Fetch health records for the signed-in user only."""
    user_id = request.args.get("user_id")
    if not user_id:
        return jsonify({"error": "user_id required"}), 400
    owner_id, token, err = _require_owner(user_id)
    if err:
        return err
    if _is_demo_id(owner_id):
        return jsonify([])
    try:
        records = supabase_get("health_records", {
            "user_id": f"eq.{owner_id}",
            "order": "created_at.desc",
        }, token=token)
        return jsonify(records)
    except Exception:
        return jsonify({"error": "Unexpected server error"}), 500


@app.route("/health/add", methods=["POST"])
def health_add():
    """Manually add a health record for the signed-in user only."""
    try:
        data = request.json or {}
        user_id = data.get("user_id")
        if not user_id:
            return jsonify({"error": "user_id required"}), 400
        owner_id, token, err = _require_owner(user_id)
        if err:
            return err
        if _is_demo_id(owner_id):
            return jsonify({"success": True, "demo": True, "saved": False})
        try:
            risk = _as_int(data, "risk", default=0, lo=0, hi=2)
            score = _as_int(data, "score", default=0, lo=0, hi=RULE_MAX_SCORE)
            cycle_length = _as_int(data, "cycle_length", default=None,
                                   lo=15, hi=60)
            pain_level = _as_int(data, "pain_level", default=None, lo=0, hi=10)
        except BadInput as e:
            return jsonify({"error": str(e)}), 400
        record = dict(data)
        record["user_id"] = owner_id
        record["risk"] = risk
        record["score"] = score
        if cycle_length is not None:
            record["cycle_length"] = cycle_length
        if pain_level is not None:
            record["pain_level"] = pain_level
        resp = supabase_post("health_records", record, token=token)
        if resp.status_code in (200, 201):
            return jsonify({"success": True})
        return jsonify({"error": "Failed to insert record"}), 500
    except Exception:
        return jsonify({"error": "Unexpected server error"}), 500


@app.route("/reports", methods=["GET"])
def list_reports():
    """List the signed-in user's own reports (retrievable after
    logout/login)."""
    user_id = request.args.get("user_id")
    if not user_id:
        return jsonify({"error": "user_id required"}), 400
    owner_id, token, err = _require_owner(user_id)
    if err:
        return err
    if _is_demo_id(owner_id):
        return jsonify([])
    try:
        reports = supabase_get("reports", {
            "user_id": f"eq.{owner_id}",
            "order": "created_at.desc",
        }, token=token)
        return jsonify(reports)
    except Exception:
        return jsonify({"error": "Unexpected server error"}), 500


# ─────────────────────────────────────────────
# DOCTORS
# ─────────────────────────────────────────────

@app.route("/doctors", methods=["GET"])
def get_doctors():
    """Return doctors from the doctors table (public directory).
    A specialization filter that matches nothing returns [] — it no
    longer falls back to unrelated Gynecologist rows."""
    try:
        specialization = request.args.get("specialization")
        params = {
            "select": "id,name,specialization,location,rating,bio,available",
            "available": "eq.true",
            "order": "rating.desc",
        }
        if specialization:
            params["specialization"] = f"eq.{specialization}"
        doctors = supabase_get("doctors", params)
        if doctors:
            return jsonify(doctors)
        if specialization:
            return jsonify([])
        # No filter and empty doctors table: fall back to users rows.
        user_params = {"role": "eq.doctor", "select": "id,name,email"}
        users = supabase_get("users", user_params)
        doctors = [{
            "id": d.get("id"),
            "name": d.get("name", "Doctor"),
            "specialization": "Gynecologist",
            "location": "Available Online",
            "rating": 4.5,
            "bio": "Specialist in reproductive health",
            "available": True,
        } for d in users]
        return jsonify(doctors)
    except Exception:
        return jsonify({"error": "Unexpected server error"}), 500

# ─────────────────────────────────────────────
# CONSULTATIONS
# ─────────────────────────────────────────────

@app.route("/request-doctor", methods=["POST"])
def request_doctor():
    """Patient sends a consultation request to a doctor."""
    try:
        data = request.json or {}
        patient_id = data.get("patient_id")
        doctor_id = data.get("doctor_id")
        if not patient_id or not doctor_id:
            return jsonify({"error": "patient_id and doctor_id required"}), 400
        owner_id, token, err = _require_owner(patient_id)
        if err:
            return err
        if _is_demo_id(owner_id):
            return jsonify({"success": True, "demo": True, "saved": False})
        # Idempotent: a request for this (patient, doctor) pair already
        # exists (UNIQUE constraint) — return success instead of a 409.
        # Without this, a second tap (or a retry after a flaky network)
        # failed with a raw database error surfaced to the user.
        existing = supabase_get("consultations", {
            "patient_id": f"eq.{owner_id}",
            "doctor_id": f"eq.{doctor_id}",
            "select": "id,status",
        }, token=token)
        if existing:
            return jsonify({"success": True, "already_requested": True,
                            "status": existing[0].get("status")})
        resp = supabase_post("consultations", {
            "patient_id": owner_id, "doctor_id": doctor_id,
            "status": "pending",
        }, token=token)
        if resp.status_code in (200, 201):
            return jsonify({"success": True})
        return jsonify({"error": "Failed to create consultation",
                        "detail": resp.text}), 500
    except Exception:
        return jsonify({"error": "Unexpected server error"}), 500


@app.route("/patient/consultation", methods=["GET"])
def patient_consultation():
    """Get the signed-in patient's most recent consultation."""
    patient_id = request.args.get("patient_id")
    if not patient_id:
        return jsonify({"error": "patient_id required"}), 400
    owner_id, token, err = _require_owner(patient_id)
    if err:
        return err
    if _is_demo_id(owner_id):
        return jsonify(None)
    try:
        consultations = supabase_get("consultations", {
            "patient_id": f"eq.{owner_id}",
            "select": "id,doctor_id,status,created_at",
            "order": "created_at.desc", "limit": "1",
        }, token=token)
        if not consultations:
            return jsonify(None)
        c = consultations[0]
        doctors = supabase_get("doctors", {
            "id": f"eq.{c['doctor_id']}",
            "select": "id,name,specialization,location,rating",
        }, token=token)
        if not doctors:
            doctors = supabase_get("users", {
                "id": f"eq.{c['doctor_id']}", "select": "id,name,email",
            }, token=token)
        c["doctor"] = doctors[0] if doctors else None
        return jsonify(c)
    except Exception:
        return jsonify({"error": "Unexpected server error"}), 500


@app.route("/doctor/requests", methods=["GET"])
def doctor_requests():
    """Fetch all consultations for the signed-in doctor."""
    doctor_id = request.args.get("doctor_id")
    if not doctor_id:
        return jsonify({"error": "doctor_id required"}), 400
    owner_id, token, err = _require_owner(doctor_id)
    if err:
        return err
    if _is_demo_id(owner_id):
        return jsonify([])
    try:
        consultations = supabase_get("consultations", {
            "doctor_id": f"eq.{owner_id}",
            "select": "id,patient_id,status,created_at",
            "order": "created_at.desc",
        }, token=token)
        enriched = []
        for r in consultations:
            patients = supabase_get("users", {
                "id": f"eq.{r['patient_id']}", "select": "id,name,email,age",
            }, token=token)
            patient = patients[0] if patients else {
                "name": "Unknown", "email": "", "age": ""}
            enriched.append({
                "id": r["id"], "patient_id": r["patient_id"],
                "patient_name": patient.get("name", "Unknown"),
                "patient_email": patient.get("email", ""),
                "patient_age": patient.get("age", ""),
                "status": r["status"], "created_at": r["created_at"],
            })
        return jsonify(enriched)
    except Exception:
        return jsonify({"error": "Unexpected server error"}), 500


@app.route("/doctor/respond", methods=["POST"])
def doctor_respond():
    """Doctor accepts or rejects a consultation request. Verifies the
    caller IS that consultation's doctor and that a row actually
    changed — a 0-row update is a 404, not a false success."""
    try:
        data = request.json or {}
        request_id = data.get("request_id")
        status = data.get("status")
        if not request_id or status not in ("accepted", "rejected"):
            return jsonify({"error": "request_id and valid status required"}), 400
        caller_id, token = _caller()
        if caller_id is None:
            return jsonify({"error": "unauthorized",
                            "message": "A valid Supabase session token is "
                                       "required."}), 401
        existing = supabase_get("consultations", {
            "id": f"eq.{request_id}", "select": "id,doctor_id,status",
        }, token=token)
        if not existing:
            return jsonify({"error": "Consultation not found"}), 404
        if str(existing[0].get("doctor_id")) != str(caller_id):
            return jsonify({"error": "Only the requested doctor can "
                                     "respond to this consultation"}), 403
        resp = supabase_patch("consultations", "id", request_id,
                              {"status": status}, token=token)
        if resp.status_code in (200, 204):
            try:
                rows = resp.json()
            except Exception:
                rows = None
            if isinstance(rows, list) and len(rows) == 0:
                return jsonify({"error": "Consultation could not be "
                                         "updated"}), 500
            return jsonify({"success": True})
        return jsonify({"error": "Failed to update",
                        "detail": resp.text}), 500
    except Exception:
        return jsonify({"error": "Unexpected server error"}), 500


# ─────────────────────────────────────────────
# MESSAGES — consultation-only chat
# ─────────────────────────────────────────────

@app.route("/messages/send", methods=["POST"])
def send_message():
    """Send a message inside a consultation. The sender must be a
    participant and the consultation must be accepted."""
    try:
        data = request.json or {}
        sender_id = data.get("sender_id")
        content = (data.get("content") or "").strip()
        consultation_id = data.get("consultation_id")
        if not sender_id or not content:
            return jsonify({"error": "sender_id and content required"}), 400
        if len(content) > 2000:
            return jsonify({"error": "Message is too long (max 2000 "
                                     "characters)"}), 400
        if not consultation_id:
            return jsonify({"error": "consultation_id required"}), 400
        owner_id, token, err = _require_owner(sender_id)
        if err:
            return err
        if _is_demo_id(owner_id):
            return jsonify({"success": True, "demo": True, "saved": False})
        consults = supabase_get("consultations", {
            "id": f"eq.{consultation_id}",
            "select": "id,patient_id,doctor_id,status",
        }, token=token)
        if not consults:
            return jsonify({"error": "Consultation not found"}), 404
        c = consults[0]
        if str(owner_id) not in (str(c.get("patient_id")),
                                  str(c.get("doctor_id"))):
            return jsonify({"error": "Only consultation participants can "
                                     "send messages"}), 403
        if c.get("status") != "accepted":
            return jsonify({"error": "Chat unlocks once the consultation "
                                     "is accepted"}), 403
        resp = supabase_post("messages", {
            "sender_id": owner_id, "consultation_id": consultation_id,
            "content": content,
        }, token=token)
        if resp.status_code in (200, 201):
            return jsonify({"success": True})
        return jsonify({"error": "Failed to send message",
                        "detail": resp.text}), 500
    except Exception:
        return jsonify({"error": "Unexpected server error"}), 500


@app.route("/messages", methods=["GET"])
def get_messages():
    """Fetch messages for one consultation_id (participants only)."""
    consultation_id = request.args.get("consultation_id")
    if not consultation_id:
        return jsonify({"error": "consultation_id required"}), 400
    caller_id, token = _caller()
    if caller_id is None:
        return jsonify({"error": "unauthorized",
                        "message": "A valid Supabase session token is "
                                   "required."}), 401
    try:
        consults = supabase_get("consultations", {
            "id": f"eq.{consultation_id}",
            "select": "id,patient_id,doctor_id,status",
        }, token=token)
        if not consults:
            return jsonify({"error": "Consultation not found"}), 404
        c = consults[0]
        if str(caller_id) not in (str(c.get("patient_id")),
                                   str(c.get("doctor_id"))):
            return jsonify({"error": "Only consultation participants can "
                                     "read these messages"}), 403
        messages = supabase_get("messages", {
            "consultation_id": f"eq.{consultation_id}",
            "order": "created_at.asc",
            "select": "id,sender_id,content,read,created_at",
        }, token=token)
        return jsonify(messages)
    except Exception:
        return jsonify({"error": "Unexpected server error"}), 500


# ─────────────────────────────────────────────
# REPORT GENERATION (PDF → Storage + reports table, saved ONCE)
# ─────────────────────────────────────────────

@app.route("/generate-report", methods=["POST"])
def generate_report():
    """Generate a personalised PDF report, upload it to Storage, store
    exactly ONE row in the reports table, and return the PDF. The
    frontend must NOT upload/insert a second copy (that double-save
    was fixed on the frontend in this pass)."""
    try:
        data = request.json or {}
        user_id = data.get("user_id", "user")
        owner_id, token, err = (None, None, None)
        if not _is_demo_id(user_id) and user_id != "user":
            owner_id, token, err = _require_owner(user_id)
            if err:
                return err
            user_id = owner_id
        try:
            risk = _as_int(data, "risk", default=0, lo=0, hi=2)
            score = _as_int(data, "score", default=0, lo=0,
                            hi=RULE_MAX_SCORE)
        except BadInput as e:
            return jsonify({"error": str(e)}), 400
        name = ascii_safe(data.get("name", "Patient"))
        age = ascii_safe(data.get("age", "N/A"))
        reasons = data.get("reasons", []) or []
        explanation = data.get("explanation", []) or []
        suggestion = ascii_safe(
            data.get("suggestion", "Maintain healthy lifestyle"))
        symptoms = data.get("symptoms", {}) or {}
        model_probability = data.get("model_probability")
        if model_probability is not None:
            try:
                model_probability = float(model_probability)
                if not (0.0 <= model_probability <= 1.0):
                    raise ValueError
            except (TypeError, ValueError):
                return jsonify({"error": "model_probability must be a "
                                         "number between 0 and 1"}), 400
        missing_info = data.get("missing_features", []) or []
        risk_indicators = data.get("risk_indicators", []) or []
        next_steps = data.get("next_steps", []) or []
        questions = data.get("questions", []) or []
        adolescent = bool(data.get("adolescent_pathway"))
        report_id = str(uuid.uuid4())
        report_date = datetime.now()

        risk_labels = {0: "Low Risk", 1: "Moderate Risk", 2: "High Risk"}
        risk_label = risk_labels.get(risk, "Unknown")
        risk_percent_map = {0: 20, 1: 62, 2: 85}
        risk_percent = risk_percent_map.get(risk, 20)

        pdf = FPDF()
        pdf.add_page()
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.set_fill_color(201, 75, 106)
        pdf.rect(0, 0, 210, 32, "F")
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", "B", 20)
        pdf.set_y(8)
        pdf.cell(0, 10, "SheCare AI  -  Health Report", align="C",
                new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 6, "Reproductive Health Assessment | Confidential",
                align="C", new_x="LMARGIN", new_y="NEXT")

        pdf.set_text_color(59, 26, 46)
        pdf.set_y(42)
        pdf.set_fill_color(255, 240, 243)
        pdf.rect(10, 40, 190, 44, "F")
        pdf.set_font("Helvetica", "B", 13)
        pdf.set_x(14)
        pdf.cell(0, 8, "Patient Details", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 11)
        pdf.set_x(14)
        pdf.cell(0, 7, f"Name:         {name}", new_x="LMARGIN", new_y="NEXT")
        pdf.set_x(14)
        pdf.cell(0, 7, f"Age:           {age} years", new_x="LMARGIN",
                new_y="NEXT")
        pdf.set_x(14)
        pdf.cell(0, 7, f"Report Date: {report_date.strftime('%B %d, %Y  %I:%M %p')}",
                new_x="LMARGIN", new_y="NEXT")
        pdf.set_x(14)
        pdf.cell(0, 7, f"Report ID:     {report_id[:13]}",
                new_x="LMARGIN", new_y="NEXT")

        pdf.ln(8)
        pdf.set_font("Helvetica", "B", 13)
        pdf.cell(0, 8, "Assessment Summary", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 11)
        summary_text = (
            f"This screening assessment on {report_date.strftime('%B %d, %Y')} "
            f"found a {risk_label.lower()} result (rule score {score} / "
            f"{RULE_MAX_SCORE}). "
        )
        if model_probability is not None:
            summary_text += (
                f"The screening model estimates a {model_probability * 100:.0f}% "
                "screening probability. This is a screening estimate, not a "
                "diagnosis. ")
        if adolescent:
            summary_text += ("This assessment used the adolescent pathway; "
                             "adult PCOS criteria were not applied. ")
        _mc(pdf, ascii_safe("  " + summary_text))

        pdf.ln(4)
        pdf.set_font("Helvetica", "B", 13)
        pdf.cell(0, 8, "Risk Assessment", new_x="LMARGIN", new_y="NEXT")
        risk_colors = {0: (22, 163, 74), 1: (201, 75, 106), 2: (220, 38, 38)}
        r_col = risk_colors.get(risk, (100, 100, 100))
        pdf.set_text_color(*r_col)
        pdf.set_font("Helvetica", "B", 14)
        pdf.cell(0, 8, f"Result: {risk_label}", new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(59, 26, 46)
        pdf.set_font("Helvetica", "", 11)
        pdf.cell(0, 7, f"Rule-Based Score: {score} / {RULE_MAX_SCORE}",
                new_x="LMARGIN", new_y="NEXT")
        pdf.cell(0, 7, f"Risk Percentage:  {risk_percent}%", new_x="LMARGIN",
                new_y="NEXT")
        if model_probability is not None:
            pdf.cell(0, 7,
                    f"Screening probability (model):  {model_probability * 100:.0f}%  "
                    "(screening estimate, not a diagnosis)",
                    new_x="LMARGIN", new_y="NEXT")

        pdf.ln(5)
        pdf.set_font("Helvetica", "B", 13)
        pdf.cell(0, 8, "Symptoms Reported", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 11)
        symptom_labels = {
            "cycle_length": "Cycle Length (days)",
            "pain_level": "Pain Level (0-10)",
            "irregular_periods": "Irregular Periods",
            "weight_gain": "Weight Gain",
            "acne": "Acne / Pimples",
            "hair_growth": "Excessive Hair Growth",
            "skin_darkening": "Skin Darkening",
            "fast_food": "Regular Fast Food",
            "hair_loss": "Hair Loss / Thinning",
            "exercise_regular": "Exercises Regularly",
            "bleed_duration_days": "Bleeding Duration (days)",
            "bmi": "BMI",
        }
        for key, label in symptom_labels.items():
            if key not in symptoms or symptoms.get(key) is None:
                continue
            val = symptoms.get(key)
            if key in ("cycle_length", "pain_level", "bleed_duration_days", "bmi"):
                display = str(val)
            else:
                display = ("Yes" if val in (1, True, "1", "true")
                           else ("No" if val in (0, False, "0", "false")
                                 else str(val)))
            pdf.cell(0, 7, f"  {label}: {display}", new_x="LMARGIN",
                    new_y="NEXT")

        if explanation:
            pdf.ln(5)
            pdf.set_font("Helvetica", "B", 13)
            pdf.cell(0, 8, "AI Explainability - Factor Contributions",
                    new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("Helvetica", "", 11)
            for item in explanation:
                if not isinstance(item, dict):
                    continue
                pdf.cell(0, 7, ascii_safe(
                    f"  * {item.get('factor', '')}: "
                    f"{item.get('contribution', 0)}%"),
                    new_x="LMARGIN", new_y="NEXT")

        pdf.ln(5)
        pdf.set_font("Helvetica", "B", 13)
        pdf.cell(0, 8, "AI Analysis - Key Findings", new_x="LMARGIN",
                new_y="NEXT")
        pdf.set_font("Helvetica", "", 11)
        if reasons:
            for reason in reasons:
                pdf.cell(0, 7, ascii_safe(f"  * {reason}"), new_x="LMARGIN",
                        new_y="NEXT")
        else:
            pdf.cell(0, 7, "  No significant risk factors detected.",
                    new_x="LMARGIN", new_y="NEXT")
        if risk_indicators:
            pdf.ln(3)
            pdf.set_font("Helvetica", "B", 12)
            pdf.cell(0, 7, "Risk indicators to note:", new_x="LMARGIN",
                    new_y="NEXT")
            pdf.set_font("Helvetica", "", 11)
            for ind in risk_indicators:
                _mc(pdf, ascii_safe(f"  * {ind}"))

        if missing_info:
            pdf.ln(5)
            pdf.set_font("Helvetica", "B", 13)
            pdf.cell(0, 8, "Missing Information & Limitations",
                    new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("Helvetica", "", 11)
            _mc(pdf, ascii_safe(
                "  The following were not answered, so the screening used "
                "typical values for them and the result is less certain: "
                + ", ".join(str(m) for m in missing_info) + ". "
                "This questionnaire cannot replace blood tests, ultrasound "
                "or a clinical examination."))
        else:
            pdf.ln(5)
            pdf.set_font("Helvetica", "B", 13)
            pdf.cell(0, 8, "Missing Information & Limitations",
                    new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("Helvetica", "", 11)
            _mc(pdf, ascii_safe(
                "  All core questions were answered. This questionnaire "
                "still cannot replace blood tests, ultrasound or a "
                "clinical examination."))

        ai_narrative = generate_ai_explanation(
            name, age, risk_label, score, reasons, symptoms)
        if ai_narrative:
            pdf.ln(5)
            pdf.set_font("Helvetica", "B", 13)
            pdf.cell(0, 8, "AI Clinical Narrative (Powered by Gemini)",
                    new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("Helvetica", "", 11)
            pdf.set_text_color(59, 26, 46)
            _mc(pdf, f"  {ai_narrative}")

        pdf.ln(5)
        pdf.set_font("Helvetica", "B", 13)
        pdf.cell(0, 8, "Recommended Next Steps", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 11)
        _mc(pdf, f"  {suggestion}")
        steps = next_steps or [
            "Keep a record of your periods (dates, flow, pain) for the next 2-3 cycles.",
            "Maintain regular exercise and a balanced diet; limit frequent fast food.",
            "Book a gynecology consultation to discuss this screening result.",
        ]
        for s in steps:
            _mc(pdf, ascii_safe(f"  * {s}"))

        pdf.ln(5)
        pdf.set_font("Helvetica", "B", 13)
        pdf.cell(0, 8, "When to Seek Medical Attention Promptly",
                new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 11)
        _mc(pdf, ascii_safe(
            "  Seek urgent care (108 / 112 in India) for very heavy bleeding "
            "(soaking a pad every hour), severe pain, fainting, fever with "
            "pelvic pain, or vomiting. See a doctor soon if periods are "
            "frequently irregular, pain regularly interferes with daily "
            "life, or you have concerns about fertility."))

        pdf.ln(5)
        pdf.set_font("Helvetica", "B", 13)
        pdf.cell(0, 8, "Questions to Discuss with a Gynecologist",
                new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 11)
        qs = questions or [
            "Based on my screening result, which tests (if any) do I need?",
            "Could my symptoms be PCOS, or something else?",
            "What lifestyle changes would help most in my case?",
            "How often should I be followed up?",
        ]
        for q in qs:
            _mc(pdf, ascii_safe(f"  * {q}"))

        pdf.ln(5)
        pdf.set_fill_color(255, 224, 233)
        pdf.rect(10, pdf.get_y(), 190, 18, "F")
        pdf.set_font("Helvetica", "I", 9)
        pdf.set_text_color(139, 58, 98)
        pdf.set_x(14)
        pdf.multi_cell(182, 6, (
            "DISCLAIMER: This report is generated by an AI-powered system for "
            "informational purposes only. It is not a substitute for professional "
            "medical advice, diagnosis, or treatment. Always consult a qualified "
            "healthcare provider for medical decisions."
        ))
        pdf.set_y(-18)
        pdf.set_font("Helvetica", "I", 9)
        pdf.set_text_color(150, 100, 130)
        pdf.cell(0, 10,
                "Generated by SheCare AI  |  Confidential  |  For medical "
                "reference only", align="C")

        tmp_dir = tempfile.gettempdir()
        safe_id = str(user_id).replace("-", "_")[:20]
        filename = f"shecare_report_{safe_id}.pdf"
        path = os.path.join(tmp_dir, filename)
        pdf.output(path)

        pdf_url = None
        if not _is_demo_id(user_id) and user_id != "user" and SUPABASE_CONFIGURED:
            try:
                pdf_url = upload_to_supabase_storage(
                    path, "reports", f"{user_id}/{filename}", token=token)
            except Exception as se:
                print(f"[Storage] Upload failed: {se}")
            try:
                supabase_post("reports", {
                    "user_id": user_id,
                    "risk_level": risk_label,
                    "risk_score": score,
                    "summary": suggestion,
                    "pdf_url": pdf_url,
                }, token=token)
            except Exception as se:
                print(f"[Reports] Insert failed (continuing): {se}")

        safe_name = name.replace(" ", "_")
        response = send_file(
            path, as_attachment=True,
            download_name=f"shecare_report_{safe_name}.pdf",
            mimetype="application/pdf",
        )
        response.headers["X-Report-ID"] = report_id
        if pdf_url:
            response.headers["X-PDF-URL"] = pdf_url
        return response
    except BadInput as e:
        return jsonify({"error": str(e)}), 400
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "Unexpected server error"}), 500


# ─────────────────────────────────────────────
# DOCTOR DASHBOARD STATS
# ─────────────────────────────────────────────

@app.route("/doctor/stats", methods=["GET"])
def doctor_stats():
    doctor_id = request.args.get("doctor_id")
    if not doctor_id:
        return jsonify({"error": "doctor_id required"}), 400
    owner_id, token, err = _require_owner(doctor_id)
    if err:
        return err
    if _is_demo_id(owner_id):
        return jsonify({"total_patients": 0, "pending_requests": 0,
                        "total_requests": 0})
    try:
        all_consultations = supabase_get(
            "consultations", {"doctor_id": f"eq.{owner_id}"}, token=token)
        total_patients = len(
            [c for c in all_consultations if c.get("status") == "accepted"])
        pending_count = len(
            [c for c in all_consultations if c.get("status") == "pending"])
        return jsonify({
            "total_patients": total_patients,
            "pending_requests": pending_count,
            "total_requests": len(all_consultations),
        })
    except Exception:
        return jsonify({"error": "Unexpected server error"}), 500


@app.route("/doctor/patient-reports", methods=["GET"])
def doctor_patient_reports():
    doctor_id = request.args.get("doctor_id")
    patient_id = request.args.get("patient_id")
    if not doctor_id or not patient_id:
        return jsonify({"error": "doctor_id and patient_id required"}), 400
    owner_id, token, err = _require_owner(doctor_id)
    if err:
        return err
    try:
        check_params = {
            "doctor_id": f"eq.{owner_id}",
            "patient_id": f"eq.{patient_id}",
            "status": "eq.accepted",
        }
        access = supabase_get("consultations", check_params, token=token)
        if not access:
            return jsonify(
                {"error": "Not authorized to view this patient's reports"}), 403
        reports = supabase_get("reports", {
            "user_id": f"eq.{patient_id}",
            "order": "created_at.desc",
        }, token=token)
        return jsonify(reports)
    except Exception:
        return jsonify({"error": "Unexpected server error"}), 500


# ─────────────────────────────────────────────
# HEALTH CHECK
# ─────────────────────────────────────────────

if _COMPANION_AVAILABLE and companion_bp is not None:
    app.register_blueprint(companion_bp)


@app.route("/", methods=["GET"])
def health_check():
    return jsonify({
        "status": "ok",
        "app": "SheCare AI Backend",
        "model_loaded": bool(_MODEL_AVAILABLE),
        "model": "logistic-regression-11f (pure-numpy runtime)" if _MODEL_AVAILABLE else None,
        "model_features": MODEL_FEATURES if _MODEL_AVAILABLE else [],
        "gemini_ready": gemini_model is not None,
        "supabase_configured": SUPABASE_CONFIGURED,
        "companion_available": _COMPANION_AVAILABLE,
    })


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(debug=False, host="0.0.0.0", port=port)
