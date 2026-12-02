#!/usr/bin/env python3
"""Live verification for the SheCare wizard redesign deployment.

Checks (against the LIVE site, throwaway patient deleted afterwards):
 1. home 200, GET /api/ 200 (model_loaded, companion_available),
    GET /api/doctors 200 with 4 doctors incl. Dr. Nisha Verma.
 2. Served files byte-identical to local: wizard.js,
    patient_dashboard.html, styles.css.
 3. New wizard strings present in the live wizard.js (welcome copy,
    lotus progress, warm chips, pain descriptor, stage titles, stable
    demo draft key) and old clinical strings gone.
 4. Live /predict with a throwaway real patient (high-risk profile in
    the wizard's 11-feature payload shape): 200 in <2s, High Risk,
    exactly 1 health_records row.
 5. Cleanup: zero rows remain for the test user; auth user deleted.

Keys are read from backend/.env and shecares-secrets.env at runtime
and NEVER printed. Run: cd backend && .venv/bin/python test_wizard_live.py
"""
import hashlib
import json
import os
import sys
import time

import requests

BASE = "https://shecares-ai-santud9844-4834.vercel.app"
API = BASE + "/api"


def load_env(path):
    env = {}
    for line in open(path):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k] = v.strip().strip('"').strip("'")
    return env


HERE = os.path.dirname(os.path.abspath(__file__))
ENV = load_env(os.path.join(HERE, ".env"))
SECRETS = load_env(os.path.expanduser("~/workspace/shecares-secrets.env"))
SUPABASE_URL = ENV["SUPABASE_URL"]
ANON_KEY = ENV["SUPABASE_KEY"]
SERVICE_KEY = SECRETS["SUPABASE_SERVICE_ROLE_KEY"]

PASSWORD = "Test@12345"
EMAIL = "shecarewizard1@gmail.com"
NAME = "Wizard Test One"

RESULTS = []


def log(name, passed, detail=""):
    RESULTS.append({"test": name, "pass": bool(passed), "detail": str(detail)})
    print(f"[{'PASS' if passed else 'FAIL'}] {name} :: {detail}", flush=True)


def auth_headers(token, key=None):
    return {"apikey": key or ANON_KEY,
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json"}


def main():
    # ── 1. Live endpoints ──────────────────────────────────────
    try:
        r = requests.get(BASE + "/", timeout=20)
        log("live home 200", r.status_code == 200, f"status={r.status_code}")
    except Exception as e:
        log("live home 200", False, str(e)[:200])

    try:
        r = requests.get(API + "/", timeout=20)
        d = r.json() if r.status_code == 200 else {}
        log("live GET /api/ 200 model_loaded",
            r.status_code == 200 and d.get("model_loaded") is True,
            f"status={r.status_code} model={d.get('model')} "
            f"companion={d.get('companion_available')}")
    except Exception as e:
        log("live GET /api/ 200 model_loaded", False, str(e)[:200])

    try:
        r = requests.get(API + "/doctors", timeout=20)
        d = r.json() if r.status_code == 200 else []
        names = [x.get("name") for x in d] if isinstance(d, list) else []
        log("live GET /api/doctors 200 (4 incl. Nisha)",
            r.status_code == 200 and len(names) == 4
            and any("Nisha" in (n or "") for n in names),
            f"status={r.status_code} doctors={names}")
    except Exception as e:
        log("live GET /api/doctors 200 (4 incl. Nisha)", False, str(e)[:200])

    # ── 2. Served files byte-identical to local ────────────────
    for rel, url_path in (("frontend/wizard.js", "/wizard.js"),
                          ("frontend/patient_dashboard.html",
                           "/patient_dashboard.html"),
                          ("frontend/styles.css", "/styles.css")):
        try:
            local = open(os.path.join(os.path.dirname(HERE), rel), "rb").read()
            r = requests.get(BASE + url_path, timeout=20)
            live = r.content if r.status_code == 200 else b""
            same = (r.status_code == 200
                    and hashlib.sha256(local).hexdigest()
                    == hashlib.sha256(live).hexdigest())
            log(f"live {url_path} byte-identical to local", same,
                f"status={r.status_code} local={len(local)}B live={len(live)}B")
        except Exception as e:
            log(f"live {url_path} byte-identical to local", False, str(e)[:200])

    # ── 3. New wizard strings live ─────────────────────────────
    try:
        r = requests.get(BASE + "/wizard.js", timeout=20)
        js = r.text if r.status_code == 200 else ""
        for needle, label in (
                ("Hi, I", "welcome greeting"),
                ("Your answers stay in your account", "privacy promise"),
                ("Begin when you", "begin button"),
                ("wizard-lotus", "lotus progress"),
                ("Why do we ask?", "why expander"),
                ("Thank you for sharing that", "thank-you microcopy"),
                ("Strong — plans get cancelled", "pain descriptor (7)"),
                ("Do your periods usually come when you expect them?",
                 "rewritten cycle question"),
                ("Metabolism & lifestyle", "stage 5 title"),
                ("Weight & BMI", "stage 6 title"),
                ("shecare_wizard_draft_demo", "stable demo draft key"),
                ("Skip this one", "per-question skip"),
                ("adolescent pathway", "adolescent notice")):
            log(f"live wizard.js: {label}", needle in js)
        for needle, label in (
                ("Stage ' + (state.stage + 1) + ' of ' + total + ' — '",
                 "old cold stage bar"),
                ("Are your periods regular?", "old clinical wording"),
                ("Have you ever been pregnant?", "old pregnancy wording"),
                ("Do you have dark, velvety patches",
                 "old skin wording")):
            log(f"live wizard.js: old text gone ({label})", needle not in js)
    except Exception as e:
        log("live wizard.js strings", False, str(e)[:200])

    # ── 4. Live /predict, throwaway real patient ───────────────
    uid = None
    try:
        url = f"{SUPABASE_URL}/auth/v1/admin/users"
        r = requests.post(url, headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                          json={"email": EMAIL, "password": PASSWORD,
                                "email_confirm": True,
                                "user_metadata": {"full_name": NAME}},
                          timeout=15)
        if r.status_code in (200, 201):
            uid = r.json()["id"]
        else:
            lst = requests.get(url, headers=auth_headers(SERVICE_KEY,
                                                          SERVICE_KEY),
                               timeout=15).json()
            users = lst.get("users", []) if isinstance(lst, dict) else lst
            for u in users:
                if u.get("email") == EMAIL:
                    uid = u["id"]
        assert uid, f"create user failed: {r.status_code} {r.text[:150]}"
        r = requests.post(
            f"{SUPABASE_URL}/auth/v1/token?grant_type=password",
            headers={"apikey": ANON_KEY, "Content-Type": "application/json"},
            json={"email": EMAIL, "password": PASSWORD}, timeout=15)
        r.raise_for_status()
        token = r.json()["access_token"]
        # users row (handle_new_user trigger usually creates it)
        got = requests.get(f"{SUPABASE_URL}/rest/v1/users",
                           headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                           params={"id": f"eq.{uid}"}, timeout=10).json()
        if not got:
            requests.post(f"{SUPABASE_URL}/rest/v1/users",
                          headers={**auth_headers(SERVICE_KEY, SERVICE_KEY),
                                   "Prefer": "return=representation"},
                          json={"id": uid, "email": EMAIL, "name": NAME,
                                "role": "patient"}, timeout=10)
        # High-risk profile in the wizard's 11-feature payload shape.
        payload = {
            "user_id": uid, "age": 28, "bmi": 25.7,
            "weight_kg": 70, "height_cm": 165,
            "cycle_regularity": 1, "bleed_duration_days": 5,
            "weight_gain": 1, "hair_growth": 1, "skin_darkening": 1,
            "hair_loss": 0, "pimples": 1, "fast_food": 1,
            "exercise_regular": 0, "cycle_length": 40, "pain_level": 7,
            "adolescent_pathway": False,
            "irregular_periods": 1, "acne": 1,
        }
        t0 = time.monotonic()
        r = requests.post(f"{API}/predict", headers=auth_headers(token),
                          json=payload, timeout=30)
        ms = round((time.monotonic() - t0) * 1000)
        pred = r.json() if r.status_code == 200 else {}
        recs = requests.get(
            f"{SUPABASE_URL}/rest/v1/health_records",
            headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
            params={"user_id": f"eq.{uid}"}, timeout=10).json()
        log("live /predict high-risk (wizard payload)",
            r.status_code == 200 and pred.get("risk_label") == "High Risk"
            and ms < 2000 and len(recs) == 1,
            f"status={r.status_code} risk={pred.get('risk_label')} "
            f"prob={pred.get('model_probability')} score={pred.get('score')} "
            f"latency={ms}ms rows={len(recs) if isinstance(recs, list) else recs}")
    except Exception as e:
        log("live /predict high-risk (wizard payload)", False, str(e)[:300])

    # ── 5. Cleanup ─────────────────────────────────────────────
    if uid:
        for table in ("health_records", "companion_messages",
                      "companion_conversations", "user_memory",
                      "companion_consent", "users"):
            key = "id" if table == "users" else "user_id"
            requests.delete(f"{SUPABASE_URL}/rest/v1/{table}",
                            headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                            params={key: f"eq.{uid}"}, timeout=10)
        r = requests.delete(f"{SUPABASE_URL}/auth/v1/admin/users/{uid}",
                            headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                            timeout=10)
        print(f"deleted auth user {EMAIL}: {r.status_code}", flush=True)
        remaining = {}
        for table in ("health_records", "companion_messages",
                      "companion_conversations", "user_memory",
                      "companion_consent", "users"):
            key = "id" if table == "users" else "user_id"
            rows = requests.get(
                f"{SUPABASE_URL}/rest/v1/{table}",
                headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                params={key: f"eq.{uid}"}, timeout=10).json()
            remaining[table] = len(rows) if isinstance(rows, list) else rows
        log("cleanup: zero rows remain for test user",
            sum(v for v in remaining.values() if isinstance(v, int)) == 0,
            f"remaining={remaining}")

    n_pass = sum(1 for r in RESULTS if r["pass"])
    print(f"\nSUMMARY: {n_pass}/{len(RESULTS)} checks passed", flush=True)
    with open("/tmp/wizard-live-results.json", "w") as f:
        json.dump(RESULTS, f, indent=1)
    return 0 if n_pass == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
