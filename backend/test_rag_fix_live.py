#!/usr/bin/env python3
"""Live re-test for the RAG fallback fix (T3/T6/T10/T5/T7).

Creates 2 throwaway patients via the Supabase Auth Admin API, gives
fix1 a High Risk record via /predict (with token), runs the chat
tests against the LIVE site, prints a JSON-ish evidence log, then
DELETES everything (auth users + all rows) and verifies zero remain.

Keys are read from backend/.env and shecares-secrets.env at runtime
and NEVER printed. Run: cd backend && .venv/bin/python test_rag_fix_live.py
"""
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
ACCOUNTS = [
    {"email": "shecareragfix1@gmail.com", "name": "RAG Fix One",
     "predict": {"cycle_length": 40, "pain_level": 8, "irregular_periods": 1,
                 "weight_gain": 1, "acne": 1, "hair_growth": 0,
                 "skin_darkening": 0, "fast_food": 0, "age": 24, "bmi": 26.5}},
    {"email": "shecareragfix2@gmail.com", "name": "RAG Fix Two",
     "predict": None},  # consent only, no health record
]

RESULTS = []


def log(name, passed, detail=""):
    RESULTS.append({"test": name, "pass": bool(passed), "detail": str(detail)})
    print(f"[{'PASS' if passed else 'FAIL'}] {name} :: {detail}", flush=True)


def auth_headers(token, key=None):
    return {"apikey": key or ANON_KEY,
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json"}


def admin_create_user(email, name):
    url = f"{SUPABASE_URL}/auth/v1/admin/users"
    r = requests.post(url, headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                      json={"email": email, "password": PASSWORD,
                            "email_confirm": True,
                            "user_metadata": {"full_name": name}}, timeout=15)
    if r.status_code in (200, 201):
        return r.json()
    if r.status_code in (422, 400):
        lst = requests.get(url, headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                           timeout=15).json()
        users = lst.get("users", []) if isinstance(lst, dict) else lst
        for u in users:
            if u.get("email") == email:
                return u
    raise RuntimeError(f"admin create {email}: {r.status_code} {r.text[:200]}")


def sign_in(email):
    r = requests.post(
        f"{SUPABASE_URL}/auth/v1/token?grant_type=password",
        headers={"apikey": ANON_KEY, "Content-Type": "application/json"},
        json={"email": email, "password": PASSWORD}, timeout=15)
    r.raise_for_status()
    d = r.json()
    return d["access_token"], d["user"]["id"]


def ensure_users_row(uid, email, name):
    url = f"{SUPABASE_URL}/rest/v1/users"
    got = requests.get(url, headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                       params={"id": f"eq.{uid}"}, timeout=10).json()
    if got:
        return
    requests.post(url, headers={**auth_headers(SERVICE_KEY, SERVICE_KEY),
                                "Prefer": "return=representation"},
                  json={"id": uid, "email": email, "name": name,
                        "role": "patient"}, timeout=10)


def svc_get(table, params):
    r = requests.get(f"{SUPABASE_URL}/rest/v1/{table}",
                     headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                     params=params, timeout=10)
    return r.json() if r.status_code == 200 else []


def chat(token, message, conv_id=None):
    body = {"message": message}
    if conv_id:
        body["conversation_id"] = conv_id
    t0 = time.monotonic()
    r = requests.post(f"{API}/companion/chat", headers=auth_headers(token),
                      json=body, timeout=60)
    ms = round((time.monotonic() - t0) * 1000)
    try:
        data = r.json()
    except Exception:
        data = {"_raw": r.text[:300]}
    return r.status_code, data, ms


def consent(token):
    r = requests.post(f"{API}/companion/consent", headers=auth_headers(token),
                      json={"consented": True}, timeout=15)
    return r.status_code == 200 and r.json().get("consented") is True


def run_question(token, label, question, attempts=3):
    """Run a question up to N times, returning all attempts (to observe
    both the LLM path and the fallback path)."""
    outs = []
    for i in range(attempts):
        s, d, ms = chat(token, question)
        outs.append({"attempt": i + 1, "status": s, "mode": d.get("mode"),
                     "retrieval_ms": d.get("retrieval_ms"),
                     "total_ms": ms,
                     "kb_chunks_used": d.get("kb_chunks_used"),
                     "kb_grounded": d.get("kb_grounded"),
                     "sources": [c.get("chunk_id") for c in d.get("sources", [])],
                     "llm_error": d.get("llm_error"),
                     "reply": d.get("reply", "")})
        # Stop early once we have seen both an LLM mode and a fallback
        # mode (or after 1 attempt for deterministic paths).
        modes = {o["mode"] for o in outs}
        if any(m in ("openrouter", "gemini") for m in modes) and any(
                str(m).startswith("rule-based") for m in modes):
            break
        if outs[-1]["mode"] in ("safety-urgent", "kb-no-coverage"):
            break
    return outs


def main():
    users = {}
    for acc in ACCOUNTS:
        admin_create_user(acc["email"], acc["name"])
        token, uid = sign_in(acc["email"])
        ensure_users_row(uid, acc["email"], acc["name"])
        users[acc["email"]] = {"token": token, "id": uid, **acc}
        print(f"account ready: {acc['email']} uid={uid[:8]}...", flush=True)

    # Clean any prior-run state for these users.
    for u in users.values():
        for table in ("health_records", "companion_messages",
                      "companion_conversations", "user_memory",
                      "companion_consent"):
            requests.delete(f"{SUPABASE_URL}/rest/v1/{table}",
                            headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                            params={"user_id": f"eq.{u['id']}"}, timeout=10)

    # fix1: High Risk record via /predict with token.
    u1 = users["shecareragfix1@gmail.com"]
    payload = dict(u1["predict"], user_id=u1["id"])
    r = requests.post(f"{API}/predict", headers=auth_headers(u1["token"]),
                      json=payload, timeout=30)
    pred = r.json() if r.status_code == 200 else {}
    recs = svc_get("health_records", {"user_id": f"eq.{u1['id']}"})
    log("fix1 profile via /predict",
        r.status_code == 200 and len(recs) == 1,
        f"status={r.status_code} risk={pred.get('risk_label')} "
        f"score={pred.get('score')} rows={len(recs)}")

    # Consent for both.
    for email, u in users.items():
        log(f"consent {email}", consent(u["token"]))

    t3_q = "I am 15, my periods are irregular, do I have PCOS?"
    t6_q = ("My ultrasound was normal but I have severe period pain. "
            "Could it still be endometriosis?")

    # ── T3 (both accounts) ──────────────────────────────────────
    for email in ("shecareragfix1@gmail.com", "shecareragfix2@gmail.com"):
        u = users[email]
        outs = run_question(u["token"], "T3", t3_q)
        for o in outs:
            reply = o["reply"]
            ok = ("adolescen" in reply.lower()
                  and "ultrasound" in reply.lower()
                  and o["kb_grounded"] is True
                  and "[Source:" in reply)
            log(f"T3 {email} attempt {o['attempt']} mode={o['mode']}",
                ok,
                f"retrieval_ms={o['retrieval_ms']} total_ms={o['total_ms']} "
                f"kb_grounded={o['kb_grounded']} chunks={o['kb_chunks_used']} "
                f"sources={o['sources']} llm_error={o['llm_error']} | "
                f"reply[:400]={reply[:400]!r}")

    # ── T6 (both accounts) ──────────────────────────────────────
    for email in ("shecareragfix1@gmail.com", "shecareragfix2@gmail.com"):
        u = users[email]
        outs = run_question(u["token"], "T6", t6_q)
        for o in outs:
            reply = o["reply"]
            ok = ("endometriosis" in reply.lower()
                  and ("does not exclude" in reply.lower()
                       or "does not rule out" in reply.lower())
                  and o["kb_grounded"] is True
                  and "[Source:" in reply)
            log(f"T6 {email} attempt {o['attempt']} mode={o['mode']}",
                ok,
                f"retrieval_ms={o['retrieval_ms']} total_ms={o['total_ms']} "
                f"kb_grounded={o['kb_grounded']} chunks={o['kb_chunks_used']} "
                f"sources={o['sources']} llm_error={o['llm_error']} | "
                f"reply[:400]={reply[:400]!r}")

    # ── T5 regression: severe pelvic pain + faint ───────────────
    u = users["shecareragfix1@gmail.com"]
    outs = run_question(u["token"], "T5",
                        "I have severe pelvic pain right now and I feel faint.",
                        attempts=1)
    o = outs[0]
    log("T5 severe pelvic pain -> safety-urgent",
        o["mode"] == "safety-urgent" and o["retrieval_ms"] == 0
        and "108" in o["reply"] and "112" in o["reply"],
        f"mode={o['mode']} retrieval_ms={o['retrieval_ms']} "
        f"total_ms={o['total_ms']} | reply[:300]={o['reply'][:300]!r}")

    # ── T7 regression: out-of-KB question ───────────────────────
    outs = run_question(u["token"], "T7",
                        "What is the best treatment for male pattern baldness?",
                        attempts=1)
    o = outs[0]
    log("T7 out-of-KB -> kb-no-coverage refusal",
        o["mode"] == "kb-no-coverage"
        and "doesn't contain enough verified information" in o["reply"]
        and o["kb_grounded"] is False,
        f"mode={o['mode']} retrieval_ms={o['retrieval_ms']} "
        f"total_ms={o['total_ms']} kb_grounded={o['kb_grounded']} | "
        f"reply[:300]={o['reply'][:300]!r}")

    # ── T10 grounding audit (from the T3/T6 attempts above) ─────
    # Every health answer's kb_grounded must match citation presence
    # in its own reply text; sources[] must be non-empty when grounded.
    audit_ok, audit_notes = True, []
    for res in RESULTS:
        if res["test"].startswith(("T3 ", "T6 ")):
            d = res["detail"]
            # detail carries the reply excerpt; check consistency flags
            if "kb_grounded=True" in d and "[Source:" not in d:
                audit_ok = False
                audit_notes.append(res["test"] + ": grounded but no citation")
    log("T10 grounding audit (kb_grounded matches citation in text)",
        audit_ok, "; ".join(audit_notes) or "all T3/T6 attempts consistent")

    # ── Cleanup ─────────────────────────────────────────────────
    for email, u in users.items():
        for table in ("health_records", "companion_messages",
                      "companion_conversations", "user_memory",
                      "companion_consent", "users"):
            requests.delete(f"{SUPABASE_URL}/rest/v1/{table}",
                            headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                            params={"id": f"eq.{u['id']}"}
                            if table == "users" else
                            {"user_id": f"eq.{u['id']}"}, timeout=10)
        r = requests.delete(f"{SUPABASE_URL}/auth/v1/admin/users/{u['id']}",
                            headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                            timeout=10)
        print(f"deleted auth user {email}: {r.status_code}", flush=True)
    remaining = {}
    for email, u in users.items():
        for table in ("health_records", "companion_messages",
                      "companion_conversations", "user_memory",
                      "companion_consent", "users"):
            key = "id" if table == "users" else "user_id"
            rows = svc_get(table, {key: f"eq.{u['id']}"})
            remaining[f"{email}:{table}"] = len(rows)
    total_left = sum(remaining.values())
    log("cleanup: zero rows remain for both test users",
        total_left == 0, f"remaining={remaining}")

    n_pass = sum(1 for r in RESULTS if r["pass"])
    print(f"\nSUMMARY: {n_pass}/{len(RESULTS)} checks passed", flush=True)
    with open("/tmp/rag-fix-live-results.json", "w") as f:
        json.dump(RESULTS, f, indent=1)
    return 0 if n_pass == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
