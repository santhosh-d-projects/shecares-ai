#!/usr/bin/env python3
"""Live model-challenger test for the SheCare companion.

Creates 2 fresh throwaway patients, consents, asks the lifestyle
question and the cysts question once each (4 calls total — each a
first ask, so the repeat-ask memory-fact branch cannot interfere),
records mode/latency/errors, then DELETES everything and verifies
zero rows remain.

Keys are read from backend/.env and shecares-secrets.env at runtime
and NEVER printed. Run:
  cd backend && .venv/bin/python test_model_challenger.py <prefix> <model>
"""
import json
import os
import sys
import time

import requests

BASE = "https://shecares-ai-santud9844-4834.vercel.app"
API = BASE + "/api"

PREFIX = sys.argv[1]
MODEL = sys.argv[2] if len(sys.argv) > 2 else "?"
PASSWORD = "Test@12345"
ACCOUNTS = [
    {"email": f"shecare{ PREFIX}a@gmail.com", "name": "Model Test A"},
    {"email": f"shecare{ PREFIX}b@gmail.com", "name": "Model Test B"},
]
LIFESTYLE_Q = "What lifestyle changes could help with PCOS?"
CYSTS_Q = "Does everyone with PCOS have ovarian cysts?"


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


def chat(token, message):
    t0 = time.monotonic()
    r = requests.post(f"{API}/companion/chat", headers=auth_headers(token),
                      json={"message": message}, timeout=60)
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


def main():
    results = {"model": MODEL, "calls": []}
    users = {}
    for acc in ACCOUNTS:
        admin_create_user(acc["email"], acc["name"])
        token, uid = sign_in(acc["email"])
        ensure_users_row(uid, acc["email"], acc["name"])
        users[acc["email"]] = {"token": token, "id": uid, **acc}
        print(f"account ready: {acc['email']}", flush=True)
        if not consent(token):
            print(f"WARNING: consent failed for {acc['email']}", flush=True)

    for email, u in users.items():
        for label, q in (("lifestyle", LIFESTYLE_Q), ("cysts", CYSTS_Q)):
            s, d, ms = chat(u["token"], q)
            reply = d.get("reply", "")
            call = {
                "account": email, "question": label, "status": s,
                "mode": d.get("mode"), "retrieval_ms": d.get("retrieval_ms"),
                "total_ms": ms, "kb_chunks_used": d.get("kb_chunks_used"),
                "kb_grounded": d.get("kb_grounded"),
                "llm_error": d.get("llm_error"),
                "has_citation": "[Source:" in reply,
                "reply_excerpt": reply[:600],
            }
            call["llm_success"] = (
                d.get("mode") == "openrouter"
                and (label != "cysts" or "[Source:" in reply))
            results["calls"].append(call)
            print(f"[{label} {email}] mode={d.get('mode')} "
                  f"total_ms={ms} kb_grounded={d.get('kb_grounded')} "
                  f"llm_error={d.get('llm_error')} "
                  f"reply[:200]={reply[:200]!r}", flush=True)

    n_llm = sum(1 for c in results["calls"] if c["llm_success"])
    results["llm_successes"] = f"{n_llm}/4"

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
    results["cleanup_remaining"] = remaining
    results["cleanup_ok"] = sum(remaining.values()) == 0
    print(f"CLEANUP ok={results['cleanup_ok']} remaining={remaining}",
          flush=True)
    out = f"/tmp/challenger-{PREFIX}-results.json"
    with open(out, "w") as f:
        json.dump(results, f, indent=1)
    print(f"LLM successes: {results['llm_successes']} (model {MODEL})",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
