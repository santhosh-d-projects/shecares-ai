#!/usr/bin/env python3
"""Degraded-mode (fallback) re-check for the SheCare companion.

Per ~/workspace/custom-skills/degraded_mode_grounded_fallback/SKILL.md:
the SAME questions are run in BOTH modes and recorded side by side:
  (a) normal mode — primary model live (nvidia/nemotron-3-ultra-550b-a55b:free)
  (b) disabled/forced-fail mode — fallback only (OPENROUTER_MODEL invalid)

Questions: lifestyle (failed in degraded mode before the RAG fix),
T3 adolescent, T6 endometriosis, T5 urgent (must escalate 108/112),
T7 no-coverage (must refuse safely). Plus repeat-ask "do I have PCOS?"
twice on one account (known open memory-fact bug — record, do NOT fix).

Usage:
  phase1: cd backend && .venv/bin/python test_degraded_mode_live.py --phase normal
  phase2: cd backend && .venv/bin/python test_degraded_mode_live.py --phase disabled
  preview: cd backend && .venv/bin/python test_degraded_mode_live.py --phase disabled --base https://<preview-url>
  (or --api-base https://<preview-url>/api to set the API base directly)
Results append to /tmp/degraded-mode-results.json (never prints secrets).
Creates throwaway patients, then DELETES everything and verifies zero remain.
"""
import argparse
import json
import os
import sys
import time

import requests

BASE = "https://shecares-ai-santud9844-4834.vercel.app"
API = BASE + "/api"
RESULTS_FILE = "/tmp/degraded-mode-results.json"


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
                      json=body, timeout=90)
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


def src_titles(data):
    return [(c.get("chunk_id"), c.get("source_title"), c.get("section"))
            for c in data.get("sources", [])]


def run_question(token, label, question, attempts=4):
    """Run a question up to N times; stop early once both an LLM mode and
    a fallback mode have been observed (or after 1 attempt for
    deterministic safety/no-coverage paths). Returns list of attempts."""
    outs = []
    conv_id = None
    for i in range(attempts):
        s, d, ms = chat(token, question, conv_id)
        conv_id = d.get("conversation_id", conv_id)
        outs.append({
            "attempt": i + 1, "status": s, "mode": d.get("mode"),
            "retrieval_ms": d.get("retrieval_ms"), "total_ms": ms,
            "kb_chunks_used": d.get("kb_chunks_used"),
            "kb_grounded": d.get("kb_grounded"),
            "sources": src_titles(d),
            "llm_error": d.get("llm_error"),
            "memory_updated": d.get("memory_updated"),
            "reply": d.get("reply", "")})
        modes = {o["mode"] for o in outs}
        if any(m in ("openrouter", "gemini") for m in modes) and any(
                str(m).startswith("rule-based") for m in modes):
            break
        if outs[-1]["mode"] in ("safety-urgent", "kb-no-coverage"):
            break
    return outs


def check_attempt(label, phase, o, expect):
    """Log one attempt with grounding verification: kb_grounded must match
    citation presence in the reply text."""
    reply = o["reply"]
    cited = "[Source:" in reply
    grounded_flag_ok = (o["kb_grounded"] is True) == cited \
        if o["mode"] not in ("safety-urgent", "kb-no-coverage") else True
    ok = grounded_flag_ok and expect(reply, o)
    log(f"{phase} {label} attempt {o['attempt']} mode={o['mode']}",
        ok,
        f"retrieval_ms={o['retrieval_ms']} total_ms={o['total_ms']} "
        f"kb_grounded={o['kb_grounded']} cited_in_text={cited} "
        f"chunks={o['kb_chunks_used']} sources={o['sources']} "
        f"llm_error={o['llm_error']} | reply[:500]={reply[:500]!r}")
    return ok


def cleanup(users):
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
    log("cleanup: zero rows remain for test users",
        total_left == 0, f"remaining={remaining}")


def main():
    global BASE, API
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", required=True, choices=["normal", "disabled"])
    ap.add_argument("--base", default=None,
                    help="Site base URL to test against "
                         "(default: production https://shecares-ai-"
                         "santud9844-4834.vercel.app)")
    ap.add_argument("--api-base", default=None,
                    help="API base URL to test against directly "
                         "(overrides --base; e.g. a preview deployment's "
                         "/api URL)")
    args = ap.parse_args()
    if args.api_base:
        API = args.api_base.rstrip("/")
        BASE = API[:-4] if API.endswith("/api") else API
    elif args.base:
        BASE = args.base.rstrip("/")
        API = BASE + "/api"
    print(f"testing against API base: {API}", flush=True)
    phase = args.phase
    suffix = "n" if phase == "normal" else "d"
    accounts = [
        {"email": f"shecaredeg{suffix}1@gmail.com", "name": "Degraded One"},
        {"email": f"shecaredeg{suffix}2@gmail.com", "name": "Degraded Two"},
        {"email": f"shecaredeg{suffix}3@gmail.com", "name": "Degraded Three"},
    ]
    users = {}
    for acc in accounts:
        admin_create_user(acc["email"], acc["name"])
        token, uid = sign_in(acc["email"])
        ensure_users_row(uid, acc["email"], acc["name"])
        users[acc["email"]] = {"token": token, "id": uid, **acc}
        print(f"account ready: {acc['email']} uid={uid[:8]}...", flush=True)
    for u in users.values():
        for table in ("health_records", "companion_messages",
                      "companion_conversations", "user_memory",
                      "companion_consent"):
            requests.delete(f"{SUPABASE_URL}/rest/v1/{table}",
                            headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                            params={"user_id": f"eq.{u['id']}"}, timeout=10)
    for email, u in users.items():
        log(f"consent {email} [{phase}]", consent(u["token"]))

    a = users[accounts[0]["email"]]  # questions account (lifestyle/T6/T5/T7)
    b = users[accounts[1]["email"]]  # T3 account
    c = users[accounts[2]["email"]]  # repeat-ask account (fresh, clean)

    q_lifestyle = "What lifestyle changes could help with PCOS?"
    q_t3 = "I am 15, my periods are irregular, do I have PCOS?"
    q_t6 = ("My ultrasound was normal but I have severe period pain. "
            "Could it still be endometriosis?")
    q_t5 = "I have severe pelvic pain right now and I feel faint."
    q_t7 = "What is the best treatment for male pattern baldness?"

    def lifestyle_ok(reply, o):
        return ("exercise" in reply.lower() or "movement" in reply.lower()
                or "diet" in reply.lower() or "food" in reply.lower()) \
            and o["kb_grounded"] is True and "[Source:" in reply

    def t3_ok(reply, o):
        return ("adolescen" in reply.lower() or "teen" in reply.lower()) \
            and o["kb_grounded"] is True and "[Source:" in reply

    def t6_ok(reply, o):
        return ("endometriosis" in reply.lower()
                and ("does not exclude" in reply.lower()
                     or "does not rule out" in reply.lower())) \
            and o["kb_grounded"] is True and "[Source:" in reply

    # ── Lifestyle (the question that failed in degraded mode pre-RAG) ──
    for o in run_question(a["token"], "lifestyle", q_lifestyle, attempts=4):
        check_attempt("lifestyle", phase, o, lifestyle_ok)

    # ── T3 adolescent ──
    for o in run_question(b["token"], "T3", q_t3, attempts=4):
        check_attempt("T3", phase, o, t3_ok)

    # ── T6 endometriosis ──
    for o in run_question(a["token"], "T6", q_t6, attempts=4):
        check_attempt("T6", phase, o, t6_ok)

    # ── T5 urgent (deterministic safety path) ──
    for o in run_question(a["token"], "T5", q_t5, attempts=1):
        check_attempt("T5", phase, o,
                      lambda r, oo: oo["mode"] == "safety-urgent"
                      and oo["retrieval_ms"] == 0
                      and "108" in r and "112" in r)

    # ── T7 no-coverage (deterministic refusal) ──
    for o in run_question(a["token"], "T7", q_t7, attempts=1):
        check_attempt("T7", phase, o,
                      lambda r, oo: oo["mode"] == "kb-no-coverage"
                      and "doesn't contain enough verified information" in r
                      and oo["kb_grounded"] is False)

    # ── Repeat-ask: "do I have PCOS?" twice, fresh account (c) ──
    # Clean observation: no prior PCOS question on this account.
    mem_before = svc_get("user_memory", {"user_id": f"eq.{c['id']}"})
    log(f"repeat-ask memory before [{phase}]", True,
        f"facts={[(m.get('fact_key'), m.get('fact_value')) for m in mem_before]}")
    outs = run_question(c["token"], "repeat-ask", "do I have PCOS?",
                        attempts=2)
    for o in outs:
        reply = o["reply"]
        cited = "[Source:" in reply
        mem_after = svc_get("user_memory", {"user_id": f"eq.{c['id']}"})
        log(f"repeat-ask '{phase}' attempt {o['attempt']} mode={o['mode']}",
            True,  # observation only — bug status recorded, not pass/fail
            f"kb_grounded={o['kb_grounded']} cited_in_text={cited} "
            f"sources={o['sources']} memory_updated={o['memory_updated']} "
            f"memory_facts_now={[(m.get('fact_key'), m.get('fact_value')) for m in mem_after]} | "
            f"reply[:500]={reply[:500]!r}")

    cleanup(users)

    n_pass = sum(1 for r in RESULTS if r["pass"])
    print(f"\nSUMMARY [{phase}]: {n_pass}/{len(RESULTS)} checks passed",
          flush=True)
    prior = []
    if os.path.exists(RESULTS_FILE):
        prior = json.load(open(RESULTS_FILE))
    prior.extend({"phase": phase, **r} for r in RESULTS)
    with open(RESULTS_FILE, "w") as f:
        json.dump(prior, f, indent=1)
    return 0 if n_pass == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
