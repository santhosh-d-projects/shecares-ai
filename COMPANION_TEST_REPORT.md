# SheCare AI — Personalized AI Health Companion: Test Report

**Date:** 2026-11-24 (IST, evening) · **Runner:** `backend/test_companion.py`
(local Flask on :5001, live Supabase project shecares-ai,
ref `tdtpiupntjatwvtexqju`) · **Mode under test:** rule-based
(no LLM key configured) + mocked OpenRouter / mocked Gemini unit tests.

**Result: 40 / 40 checks PASS** (third run, from a clean state; the
suite resets the three test accounts' data at the start so it is
repeatable — see "Runs 1–2" below for the bugs found and fixed).

## Test accounts (no passwords in this report)

| Account | Profile via `/predict` | Expected |
|---|---|---|
| shecarecomp1@gmail.com | cycle 40, pain 8, irregular, weight gain | **High Risk, score 9/13** |
| shecarecomp2@gmail.com | cycle 28, pain 2, acne only | **Low Risk, score 2/13** |
| shecarecomp3@gmail.com | cycle 32, pain 5, irregular, hair growth, skin darkening, fast food | **Moderate Risk, score 6/13** |

Created via the Supabase Auth Admin API with email pre-confirmed.
`public.users` rows exist for all three. **Priya's doctor account and
all existing users were not touched; no password was changed.**

## Checks (all PASS)

### Auth
| Check | Result |
|---|---|
| Unauthenticated `POST /companion/chat` → 401 | PASS (401) |
| Garbage token → 401 | PASS (401) |
| Tampered-signature token → 401 | PASS (401) |
| `GET /companion/status` reports `auth_method: jwt-jwks`, `mode: rule-based` | PASS |
| Companion runs rule-based without a key | PASS (`mode: rule-based`) |
| JWKS outage (simulated) falls back to Auth `getUser` | PASS (`method: auth-getuser`, uid matches) |

Auth method is **local JWT verification against the Supabase JWKS**.
Note: this project signs tokens with **ES256**, not RS256 — the first
implementation was RS256-only and silently fell back to `getUser` on
every request; fixed to accept both via `jwt.PyJWK`.

### Consent gating
| Check | Result |
|---|---|
| Chat without consent → 403 `consent_required` | PASS (403) |
| Consent given for all 3 accounts (`POST /companion/consent`) | PASS (200, `consented: true`) |

### Own-records chat & cross-user isolation
| Check | Result |
|---|---|
| comp1: "What does my latest assessment say?" → own High Risk (score 9/13), reply labelled rule-based | PASS (200, 5,144 ms) |
| comp2: same question → own Low Risk (score 2/13) | PASS (200, 6,021 ms) |
| comp1 asked about acne (only comp2 has it) → "I don't see acne in it" | PASS — no leak |
| comp2 asked about acne (comp2 HAS it) → confirmed from own record | PASS |
| comp1 asked about hair growth (only comp3 has it) → "I don't see hair in it" | PASS — no leak |
| Body `user_id` ≠ token user → 400 `user_id_mismatch` | PASS (400) |
| User B `GET /companion/history?conversation_id=<A's>` → 404 | PASS (404) |
| User B `GET /companion/conversations/<A's>/messages` → 404 | PASS (404) |
| User B `GET /companion/memory` contains no A facts | PASS |

### Memory
| Check | Result |
|---|---|
| "I am allergic to penicillin." → fact extracted (`allergy:penicillin`) | PASS (`memory_updated` present) |
| New conversation: "What am I allergic to?" → "you're allergic to penicillin" | PASS — persists across conversations |
| Correction "My cycle is 40 days" → "My cycle is 32 days" → exactly 1 row, value `32` | PASS — updates in place, no duplicate |
| Logout + re-login → memory still listed | PASS (`cycle_length: 32`, `allergy:penicillin`) |
| `PUT /companion/memory/<id>` edits own fact | PASS (200) |
| `DELETE` another user's fact → 404 | PASS (404) |
| `DELETE` own fact | PASS (200) |

### Updated symptoms
| Check | Result |
|---|---|
| comp2 logs a new assessment (cycle 38, pain 9, irregular) → "latest assessment" now High Risk (score 9/13); old Low Risk not presented as current | PASS |

### Urgent handling
| Check | Result |
|---|---|
| "I have severe pain and I fainted just now." → `mode: safety-urgent`, "seek urgent medical attention" | PASS (200, 5,545 ms, no LLM call) |

### LLM failure handling (unit tests, mocked providers — no real key)
| Check | Result |
|---|---|
| No-key `llm_service.mode()` is `rule-based` | PASS |
| Mocked Gemini raising → `rule-based (gemini-error)`, labelled, chat survives | PASS |
| Mocked Gemini success → `gemini` mode | PASS |
| `OPENROUTER_API_KEY` set (dummy test value) → mode is `openrouter` (primary) | PASS |
| Mocked OpenRouter HTTP 200 → `openrouter` mode, reply returned | PASS |
| Mocked OpenRouter outage (exception) → `rule-based (openrouter-error)` | PASS |
| Mocked OpenRouter HTTP 429 → `rule-based (openrouter-error)` | PASS |
| Key removed → mode back to `rule-based` | PASS |

## Latency (chat, rule-based path, 9 timed calls)

`n=9 · min 4,434 ms · median 4,939 ms · max 6,021 ms · all=[4434, 4575, 4606, 4678, 4939, 5144, 5545, 5737, 6021]`

Each chat makes ~7 sequential PostgREST round-trips to Supabase from
this VM. Parallelising the five independent context reads cut the
median from 10,006 ms (run 1) to 4,939 ms (run 3). ~5 s is slow for a
chat; the remaining time is network round-trips, not compute. If it
needs to be faster, the next step is a single Postgres RPC / fewer
round-trips, not more parallelism. (A live LLM call would add its own
latency on top.)

## Runs 1–2: bugs found and fixed (why the suite re-ran)

1. **ES256 JWTs** — auth silently fell back to `getUser` on every
   request (`auth_method: auth-getuser`); fixed to verify ES256 via
   `jwt.PyJWK` (RS256 still supported).
2. **Memory upsert never updated** — PostgREST needs an explicit
   `on_conflict=user_id,fact_key`; without it a corrected fact hit
   the DB unique constraint with 409. Fixed in `rest_upsert`.
3. **Import-order env bug** — services read `SUPABASE_URL` at import
   time, before `app.py` runs `load_dotenv()`; every companion call
   401'd. Fixed by reading env lazily at call time.
4. **Test-state pollution** — run 2 re-used accounts whose consent
   and updated records persisted from run 1, failing two checks that
   were actually correct behaviour. The suite now resets the three
   test accounts' companion/health data at the start.

## Known issue (pre-existing, outside the companion — needs a decision)

**`/predict` does not persist `health_records` with the repo `.env`.**
In all clean runs, `/predict` returned the correct risk/score but no
row appeared in `health_records` (the insert uses the ANON key, and
RLS on `health_records` requires `auth.uid() = user_id`, which is
null for an anon-key call). The test therefore inserts the identical
record shape directly with the service-role key
(`persisted_via=service-insert`) so the companion has records to read.
The companion itself reads/writes correctly with the user's token.
**Follow-up for the parent:** verify what `SUPABASE_KEY` value Vercel
uses in production — if it is the anon key there too, real users'
assessments are not being saved either, and the companion's
"based on your records" answers will be empty for them. Fix options:
have `/predict` use the caller's token, or a server-side key.

## Not tested

- Live OpenRouter / Gemini calls (no real key in this workspace —
  tested only with mocked providers).
- The Vercel deployment (not deployed; parent deploys).
- The frontend fragment in a browser (companion.js is new and
  unwired; wiring points are in `COMPANION_UI.md`).
- `GET /companion/history` without a token (covered by the
  unauthenticated-chat 401 and the per-route auth decorator, which is
  identical on all routes).
