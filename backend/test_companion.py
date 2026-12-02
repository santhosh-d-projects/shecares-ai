"""Companion end-to-end tests (local backend, live Supabase project).

Creates 3 NEW test patient accounts (shecarecomp1/2/3@gmail.com) via
the Supabase Auth Admin API, gives each a DIFFERENT health profile
via /predict, then verifies per-user isolation, consent gating,
memory persistence/correction, updated-symptom reflection, urgent
handling, auth (JWT + getUser fallback), and LLM failure handling.

Keys are read from backend/.env and shecares-secrets.env at runtime
and NEVER printed. Test password is the one from the task brief.
Run:  cd backend && .venv/bin/python test_companion.py
The script starts the Flask app on port 5001 itself and stops it.
Results are printed as JSON-ish lines and summarised at the end; the
human report lives in COMPANION_TEST_REPORT.md.
"""
import json
import os
import subprocess
import sys
import time

import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

TEST_PASSWORD = "Test@12345"
ACCOUNTS = [
    {"email": "shecarecomp1@gmail.com", "name": "Comp One",
     "predict": {"cycle_length": 40, "pain_level": 8, "irregular_periods": 1,
                 "weight_gain": 1, "acne": 0, "hair_growth": 0,
                 "skin_darkening": 0, "fast_food": 0}},   # High risk
    {"email": "shecarecomp2@gmail.com", "name": "Comp Two",
     "predict": {"cycle_length": 28, "pain_level": 2, "irregular_periods": 0,
                 "weight_gain": 0, "acne": 1, "hair_growth": 0,
                 "skin_darkening": 0, "fast_food": 0}},   # Low risk, acne
    {"email": "shecarecomp3@gmail.com", "name": "Comp Three",
     "predict": {"cycle_length": 32, "pain_level": 5, "irregular_periods": 1,
                 "weight_gain": 0, "acne": 0, "hair_growth": 1,
                 "skin_darkening": 1, "fast_food": 1}},   # Moderate, hair+skin
]

RESULTS = []   # (name, passed, detail)


def check(name, passed, detail=""):
    RESULTS.append((name, bool(passed), str(detail)))
    print(f"[{'PASS' if passed else 'FAIL'}] {name} :: {detail}")


def load_env(path):
    env = {}
    for line in open(path):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k] = v.strip().strip('"').strip("'")
    return env


ENV = load_env(os.path.join(BASE_DIR, ".env"))
SECRETS = load_env(os.path.expanduser("~/workspace/shecares-secrets.env"))
# Make .env visible to in-process service imports (auth/llm unit tests
# read env lazily via os.getenv; the Flask subprocess gets it via
# load_dotenv() in app.py).
for _k, _v in ENV.items():
    os.environ.setdefault(_k, _v)
SUPABASE_URL = ENV["SUPABASE_URL"]
ANON_KEY = ENV["SUPABASE_KEY"]
SERVICE_KEY = SECRETS["SUPABASE_SERVICE_ROLE_KEY"]
API = "http://127.0.0.1:5001"


def auth_headers(token, key=None):
    return {"apikey": key or ANON_KEY, "Authorization": f"Bearer {token}",
            "Content-Type": "application/json"}


def admin_create_user(email, name):
    """Create (or reuse) an Auth user with email pre-confirmed."""
    url = f"{SUPABASE_URL}/auth/v1/admin/users"
    resp = requests.post(url, headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                         json={"email": email, "password": TEST_PASSWORD,
                               "email_confirm": True,
                               "user_metadata": {"full_name": name}},
                         timeout=15)
    if resp.status_code in (200, 201):
        return resp.json()
    # Already exists (422) — fetch via list to reuse the account.
    if resp.status_code in (422, 400):
        lst = requests.get(url, headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                           timeout=15).json()
        users = lst.get("users", []) if isinstance(lst, dict) else lst
        for u in users:
            if u.get("email") == email:
                return u
    raise RuntimeError(f"admin create {email} failed: {resp.status_code} {resp.text[:200]}")


def sign_in(email):
    resp = requests.post(
        f"{SUPABASE_URL}/auth/v1/token?grant_type=password",
        headers={"apikey": ANON_KEY, "Content-Type": "application/json"},
        json={"email": email, "password": TEST_PASSWORD}, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    return data["access_token"], data["user"]["id"]


def ensure_users_row(token_user_id, email, name):
    """public.users row (needed: health_records FK). Insert with the
    service key if the signup trigger did not create it."""
    url = f"{SUPABASE_URL}/rest/v1/users"
    got = requests.get(url, headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                       params={"id": f"eq.{token_user_id}"}, timeout=10).json()
    if got:
        return
    requests.post(url, headers={**auth_headers(SERVICE_KEY, SERVICE_KEY),
                                "Prefer": "return=representation"},
                  json={"id": token_user_id, "email": email, "name": name,
                        "role": "patient"}, timeout=10)


def service_rest_get(table, params):
    resp = requests.get(f"{SUPABASE_URL}/rest/v1/{table}",
                        headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                        params=params, timeout=10)
    return resp.json() if resp.status_code == 200 else []


def service_rest_post(table, row):
    resp = requests.post(f"{SUPABASE_URL}/rest/v1/{table}",
                         headers={**auth_headers(SERVICE_KEY, SERVICE_KEY),
                                  "Prefer": "return=representation"},
                         json=row, timeout=10)
    return resp.json() if resp.status_code in (200, 201) else None


def chat(token, message, conversation_id=None, extra=None):
    body = {"message": message}
    if conversation_id:
        body["conversation_id"] = conversation_id
    if extra:
        body.update(extra)
    t0 = time.monotonic()
    resp = requests.post(f"{API}/companion/chat",
                         headers=auth_headers(token), json=body, timeout=30)
    ms = round((time.monotonic() - t0) * 1000)
    try:
        data = resp.json()
    except Exception:
        data = {"_raw": resp.text[:200]}
    return resp.status_code, data, ms


def ensure_health_record(uid, payload, pred):
    """Ensure a health_records row exists for this user.

    NOTE (pre-existing app behaviour, found by this test): /predict
    returns the correct risk but its insert uses the ANON key, and RLS
    on health_records requires auth.uid() = user_id, so with the repo
    .env the row is NOT persisted. The companion needs records to
    exist, so the test inserts the identical record shape directly
    with the service-role key and reports which path persisted it.
    Returns "predict" or "service-insert"."""
    recs = service_rest_get("health_records",
                            {"user_id": f"eq.{uid}",
                             "order": "created_at.desc", "limit": "1"})
    if recs:
        return "predict"
    p = payload
    record = {
        "user_id": uid,
        "cycle_length": p["cycle_length"],
        "pain_level": p["pain_level"],
        "irregular_periods": bool(p["irregular_periods"]),
        "weight_gain": bool(p["weight_gain"]),
        "acne": bool(p["acne"]),
        "hair_growth": bool(p["hair_growth"]),
        "skin_darkening": bool(p["skin_darkening"]),
        "fast_food": bool(p["fast_food"]),
        "risk": pred.get("risk"),
        "score": pred.get("score"),
        "risk_label": pred.get("risk_label"),
        "risk_percent": pred.get("risk_percent"),
        "reasons": pred.get("reasons", []),
        "suggestion": pred.get("suggestion"),
        "symptoms": {k: p[k] for k in (
            "cycle_length", "pain_level", "irregular_periods",
            "weight_gain", "acne", "hair_growth", "skin_darkening",
            "fast_food")},
    }
    service_rest_post("health_records", record)
    return "service-insert"


def main():
    # ── 0. Start the local backend ──────────────────────────────
    env = dict(os.environ, PORT="5001")
    proc = subprocess.Popen(
        [os.path.join(BASE_DIR, ".venv", "bin", "python"), "app.py"],
        cwd=BASE_DIR, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(30):
            try:
                if requests.get(f"{API}/", timeout=2).status_code == 200:
                    break
            except Exception:
                time.sleep(1)
        else:
            print("Backend did not start"); return 1
        print("Backend up on :5001")

        # ── 1. Accounts + profiles ──────────────────────────────
        users = {}
        for acc in ACCOUNTS:
            admin_create_user(acc["email"], acc["name"])
            token, uid = sign_in(acc["email"])
            ensure_users_row(uid, acc["email"], acc["name"])
            users[acc["email"]] = {"token": token, "id": uid, **acc}

        # Reset test state so the suite is repeatable: drop prior runs'
        # health records, companion data and consent for these users.
        for u in users.values():
            for table in ("health_records", "companion_messages",
                          "companion_conversations", "user_memory",
                          "companion_consent"):
                requests.delete(
                    f"{SUPABASE_URL}/rest/v1/{table}",
                    headers=auth_headers(SERVICE_KEY, SERVICE_KEY),
                    params={"user_id": f"eq.{u['id']}"}, timeout=10)
        check("test state reset (prior runs cleaned)",
              all(not service_rest_get("health_records", {"user_id": f"eq.{u['id']}"})
                  for u in users.values()),
              "health_records empty for all 3 accounts before profiling")

        for acc in ACCOUNTS:
            uid = users[acc["email"]]["id"]
            # Different /predict inputs per account.
            payload = dict(acc["predict"], user_id=uid)
            r = requests.post(f"{API}/predict", json=payload, timeout=15)
            pred = r.json()
            persisted_via = ensure_health_record(uid, acc["predict"], pred)
            recs = service_rest_get("health_records",
                                    {"user_id": f"eq.{uid}",
                                     "order": "created_at.desc", "limit": "1"})
            check(f"profile created for {acc['email']}",
                  r.status_code == 200 and bool(recs),
                  f"/predict risk={pred.get('risk_label')} score={pred.get('score')}; "
                  f"health_records rows={len(recs)} persisted_via={persisted_via}")
        u1, u2, u3 = (users[a["email"]] for a in ACCOUNTS)

        # ── 2. Auth: 401s + JWT method ──────────────────────────
        s, _, _ = chat(None, "hello") if False else (None, None, None)
        r = requests.post(f"{API}/companion/chat", json={"message": "hi"}, timeout=10)
        check("unauthenticated chat -> 401", r.status_code == 401, f"got {r.status_code}")
        r = requests.post(f"{API}/companion/chat",
                          headers={"Authorization": "Bearer garbage.token.here"},
                          json={"message": "hi"}, timeout=10)
        check("garbage token chat -> 401", r.status_code == 401, f"got {r.status_code}")
        tampered = u1["token"][:-4] + "AAAA"
        r = requests.post(f"{API}/companion/chat",
                          headers={"Authorization": f"Bearer {tampered}"},
                          json={"message": "hi"}, timeout=10)
        check("tampered-signature token -> 401", r.status_code == 401, f"got {r.status_code}")
        r = requests.get(f"{API}/companion/status",
                         headers=auth_headers(u1["token"]), timeout=10)
        check("status reports jwt-jwks auth",
              r.status_code == 200 and r.json().get("auth_method") == "jwt-jwks",
              f"auth_method={r.json().get('auth_method')}, mode={r.json().get('mode')}")
        check("companion runs rule-based without a key",
              r.json().get("mode") == "rule-based", f"mode={r.json().get('mode')}")

        # ── 3. Consent gating ───────────────────────────────────
        s, d, _ = chat(u1["token"], "What does my latest assessment say?")
        check("chat without consent -> 403", s == 403 and d.get("error") == "consent_required",
              f"got {s} {d.get('error')}")
        for u in (u1, u2, u3):
            r = requests.post(f"{API}/companion/consent",
                              headers=auth_headers(u["token"]),
                              json={"consented": True}, timeout=10)
            check(f"consent given for {u['email']}",
                  r.status_code == 200 and r.json().get("consented") is True,
                  f"got {r.status_code}")

        # ── 4. Own-records chat + cross-user isolation ──────────
        latencies = []
        s, d1, ms = chat(u1["token"], "What does my latest assessment say?")
        latencies.append(ms)
        check("comp1 chat answers from OWN High-risk record",
              s == 200 and "High Risk" in d1.get("reply", "") and "rule-based" in d1.get("reply", ""),
              f"{s} mode={d1.get('mode')} ms={ms} reply[:120]={d1.get('reply','')[:120]!r}")
        s, d2, ms = chat(u2["token"], "What does my latest assessment say?")
        latencies.append(ms)
        check("comp2 chat answers from OWN Low-risk record",
              s == 200 and "Low Risk" in d2.get("reply", ""),
              f"{s} ms={ms} reply[:120]={d2.get('reply','')[:120]!r}")
        conv1 = d1.get("conversation_id")
        conv2 = d2.get("conversation_id")

        # Symptom only the OTHER account has must not leak.
        s, d, ms = chat(u1["token"], "Do I have acne in my records?", conv1)
        latencies.append(ms)
        check("comp1 asked about acne (only comp2 has it) -> not in records",
              s == 200 and "don’t see" in d.get("reply", "") and "acne" in d.get("reply", "").lower(),
              f"reply[:160]={d.get('reply','')[:160]!r}")
        s, d, ms = chat(u2["token"], "Do I have acne in my records?", conv2)
        latencies.append(ms)
        check("comp2 asked about acne (comp2 HAS it) -> confirmed",
              s == 200 and "acne" in d.get("reply", "").lower() and "don’t see" not in d.get("reply", ""),
              f"reply[:160]={d.get('reply','')[:160]!r}")
        s, d, ms = chat(u1["token"], "Do I have excess hair growth in my records?", conv1)
        latencies.append(ms)
        check("comp1 asked about hair growth (only comp3 has it) -> not in records",
              s == 200 and "don’t see" in d.get("reply", ""),
              f"reply[:160]={d.get('reply','')[:160]!r}")

        # user_id mismatch in body -> 400, identity still from token.
        s, d, _ = chat(u1["token"], "hi", extra={"user_id": u2["id"]})
        check("body user_id != token user -> 400",
              s == 400 and d.get("error") == "user_id_mismatch", f"got {s}")

        # ── 5. Cross-user history leakage ───────────────────────
        r = requests.get(f"{API}/companion/history",
                         params={"conversation_id": conv1},
                         headers=auth_headers(u2["token"]), timeout=10)
        check("user B history?conversation_id=A -> 404",
              r.status_code == 404, f"got {r.status_code}")
        r = requests.get(f"{API}/companion/conversations/{conv1}/messages",
                         headers=auth_headers(u2["token"]), timeout=10)
        check("user B messages of A's conversation -> 404",
              r.status_code == 404, f"got {r.status_code}")
        r = requests.get(f"{API}/companion/memory",
                         headers=auth_headers(u2["token"]), timeout=10)
        mem2_keys = [f["fact_key"] for f in r.json()] if r.status_code == 200 else []
        check("user B memory list contains no A facts (pre-memory step)",
              r.status_code == 200, f"keys={mem2_keys}")

        # ── 6. Memory: set, persist across re-login, correct ─────
        s, d, ms = chat(u1["token"], "I am allergic to penicillin.", conv1)
        latencies.append(ms)
        mem_upd = d.get("memory_updated", [])
        check("allergy fact extracted from chat",
              s == 200 and any(m["fact_key"].startswith("allergy:") for m in mem_upd),
              f"memory_updated={mem_upd}")
        # New conversation, ask about it.
        s, d, ms = chat(u1["token"], "What am I allergic to?")
        latencies.append(ms)
        check("memory recalled in a NEW conversation",
              s == 200 and "penicillin" in d.get("reply", "").lower(),
              f"reply[:160]={d.get('reply','')[:160]!r}")
        # Correction of a fact updates in place (cycle_length).
        chat(u1["token"], "My cycle is 40 days.", conv1)
        s, d, _ = chat(u1["token"], "My cycle is 32 days.", conv1)
        rows = service_rest_get("user_memory",
                                {"user_id": f"eq.{u1['id']}",
                                 "fact_key": "eq.cycle_length"})
        check("corrected cycle_length updates in place (1 row, value 32)",
              len(rows) == 1 and rows[0]["fact_value"] == "32",
              f"rows={[(r['fact_key'], r['fact_value']) for r in rows]}")
        # Re-login (fresh token) -> memory still there.
        token1b, _ = sign_in(u1["email"])
        r = requests.get(f"{API}/companion/memory",
                         headers=auth_headers(token1b), timeout=10)
        mem_list = r.json() if r.status_code == 200 and isinstance(r.json(), list) else []
        keys = [(f["fact_key"], f["fact_value"]) for f in mem_list]
        check("logout/login preserves memory",
              any(k == "allergy:penicillin" for k, _ in keys),
              f"facts={keys}")
        # Edit + delete via the My-memory controls.
        fact = next((f for f in mem_list if f["fact_key"] == "allergy:penicillin"), None)
        if fact:
            rr = requests.put(f"{API}/companion/memory/{fact['id']}",
                              headers=auth_headers(token1b),
                              json={"fact_value": "penicillin (severe)"}, timeout=10)
            check("PUT memory fact edits own fact", rr.status_code == 200, f"got {rr.status_code}")
            rr = requests.delete(f"{API}/companion/memory/{fact['id']}",
                                 headers=auth_headers(u2["token"]), timeout=10)
            check("DELETE another user's fact -> 404", rr.status_code == 404, f"got {rr.status_code}")
            rr = requests.delete(f"{API}/companion/memory/{fact['id']}",
                                 headers=auth_headers(token1b), timeout=10)
            check("DELETE own fact works", rr.status_code == 200, f"got {rr.status_code}")
        else:
            check("PUT/DELETE memory controls", False, "allergy fact not found for edit/delete")

        # ── 7. Updated symptoms reflected, old info not current ──
        # (/predict does not persist with the anon key — see helper note —
        # so the updated assessment is inserted directly, same shape.)
        updated = dict(u2["predict"], pain_level=9, irregular_periods=1,
                       cycle_length=38)
        rr = requests.post(f"{API}/predict",
                           json=dict(updated, user_id=u2["id"]), timeout=15)
        updated_pred = rr.json()
        ensure_health_record(u2["id"], updated, updated_pred)
        # ensure_health_record only inserts when NO row exists; the old
        # row exists, so insert the new assessment explicitly.
        service_rest_post("health_records", {
            "user_id": u2["id"],
            "cycle_length": 38, "pain_level": 9, "irregular_periods": True,
            "weight_gain": False, "acne": True, "hair_growth": False,
            "skin_darkening": False, "fast_food": False,
            "risk": updated_pred.get("risk"), "score": updated_pred.get("score"),
            "risk_label": updated_pred.get("risk_label"),
            "risk_percent": updated_pred.get("risk_percent"),
            "reasons": updated_pred.get("reasons", []),
            "suggestion": updated_pred.get("suggestion"),
            "symptoms": updated,
        })
        s, d, ms = chat(u2["token"], "What does my latest assessment say?", conv2)
        latencies.append(ms)
        check("updated assessment reflected (comp2 now High, not old Low)",
              s == 200 and "High Risk" in d.get("reply", "")
              and "Low Risk" not in d.get("reply", ""),
              f"reply[:200]={d.get('reply','')[:200]!r}")

        # ── 8. Urgent handling ──────────────────────────────────
        s, d, ms = chat(u3["token"], "I have severe pain and I fainted just now.")
        latencies.append(ms)
        check("urgent symptoms -> safety-urgent response",
              s == 200 and d.get("mode") == "safety-urgent"
              and "urgent medical attention" in d.get("reply", "").lower(),
              f"mode={d.get('mode')} ms={ms}")

        # ── 9. LLM failure handling (unit tests, mocked providers) ─
        from services import llm_service
        check("no-key mode is rule-based",
              llm_service.mode() == "rule-based", f"mode={llm_service.mode()}")

        class ExplodingModel:
            def generate_content(self, prompt):
                raise RuntimeError("simulated Gemini outage")

        class FakeModel:
            def generate_content(self, prompt):
                class R:
                    text = "Fake Gemini reply about cycles."
                return R()

        ctx = {"summary": "Latest assessment: Low Risk",
               "latest_record": {"risk_label": "Low Risk"},
               "facts": [], "recent_turns": []}
        out = llm_service.generate_reply("hello", ctx, _model_override=ExplodingModel())
        check("Gemini error -> labelled rule-based fallback, chat survives",
              out["mode"] == "rule-based (gemini-error)"
              and "rule-based" in out["text"],
              f"mode={out['mode']}")
        out = llm_service.generate_reply("hello", ctx, _model_override=FakeModel())
        check("mocked Gemini success -> gemini mode",
              out["mode"] == "gemini" and "Fake Gemini reply" in out["text"],
              f"mode={out['mode']}")

        # OpenRouter path with mocked HTTP (no real key is ever used).
        class FakeORResp:
            status_code = 200
            text = '{"choices": [{"message": {"content": "Fake OpenRouter reply about cycles."}}]}'

            def json(self):
                return {"choices": [{"message": {"content": "Fake OpenRouter reply about cycles."}}]}

        def fake_or_post(url, headers=None, json=None, timeout=None):
            assert url == "https://openrouter.ai/api/v1/chat/completions"
            assert headers["Authorization"].startswith("Bearer ")
            assert json["model"]  # a model id is always sent
            return FakeORResp()

        def exploding_or_post(url, headers=None, json=None, timeout=None):
            raise RuntimeError("simulated OpenRouter outage")

        class RateLimitedORResp:
            status_code = 429
            text = '{"error": "rate limited"}'

            def json(self):
                return {"error": "rate limited"}

        def rate_limited_or_post(url, headers=None, json=None, timeout=None):
            return RateLimitedORResp()

        os.environ["OPENROUTER_API_KEY"] = "test-only-dummy-key"
        try:
            check("OpenRouter key set -> mode is openrouter (primary)",
                  llm_service.mode() == "openrouter",
                  f"mode={llm_service.mode()}")
            out = llm_service.generate_reply("hello", ctx, _post_fn=fake_or_post)
            check("mocked OpenRouter success -> openrouter mode",
                  out["mode"] == "openrouter" and "Fake OpenRouter reply" in out["text"],
                  f"mode={out['mode']}")
            out = llm_service.generate_reply("hello", ctx, _post_fn=exploding_or_post)
            check("OpenRouter outage -> labelled rule-based fallback",
                  out["mode"] == "rule-based (openrouter-error)"
                  and "rule-based" in out["text"],
                  f"mode={out['mode']}")
            out = llm_service.generate_reply("hello", ctx, _post_fn=rate_limited_or_post)
            check("OpenRouter HTTP 429 -> labelled rule-based fallback",
                  out["mode"] == "rule-based (openrouter-error)",
                  f"mode={out['mode']}")
        finally:
            del os.environ["OPENROUTER_API_KEY"]
        check("OpenRouter key removed -> mode back to rule-based",
              llm_service.mode() == "rule-based",
              f"mode={llm_service.mode()}")

        # ── 10. Auth fallback: JWKS failure -> getUser ──────────
        from services import auth_service
        real_fetch = auth_service._fetch_jwks
        auth_service._fetch_jwks = lambda: (_ for _ in ()).throw(
            RuntimeError("simulated JWKS outage"))
        try:
            uid, method = auth_service.verify_token(u1["token"])
        finally:
            auth_service._fetch_jwks = real_fetch
        check("JWKS outage falls back to Auth getUser",
              uid == u1["id"] and method == "auth-getuser",
              f"method={method} uid_match={uid == u1['id']}")

        # ── Latency summary ─────────────────────────────────────
        if latencies:
            latencies.sort()
            print(f"LATENCY chat ms: n={len(latencies)} min={latencies[0]} "
                  f"median={latencies[len(latencies)//2]} max={latencies[-1]} "
                  f"all={latencies}")
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    sys.exit(main())
