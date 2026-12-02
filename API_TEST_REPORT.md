# SheCare AI — Baseline API Test Report

**Date:** 2026-11-24 (tested ~14:50–15:00 IST)
**Scope:** spec sections 7–9 baseline, CURRENT code before the redesign. Local backend first, live spot-checks second.
**Local:** `http://127.0.0.1:5000` (Flask, `backend/.venv`, `PORT=5000`), frontend `http://127.0.0.1:5500`
**Live:** `https://shecares-ai-santud9844-4834.vercel.app/api/`
**Supabase:** project `shecares-ai`, ref `tdtpiupntjatwvtexqju`
**No project files edited. No deploys. No passwords changed. Priya's doctor login not touched.**

## Verdict in one paragraph

The API's **read path for the public doctors directory and the /predict calculation work, but every database-backed feature for real users is broken**: the Flask backend talks to Supabase with the **anon key only**, while every RLS policy in `backend/supabase_schema.sql` is written for per-user JWTs (`auth.uid() = user_id`). Result: **all backend writes fail with PostgREST 42501** ("new row violates row-level security policy") and **all backend reads of user-owned tables return `[]`**. `/predict` returns 200 but silently discards the record. The one write-shaped success, `/doctor/respond`, is a **false success** — it reports `{"success": true}` even when nothing was updated. Full evidence below.

## Test accounts used (created by this suite)

| Account | Email | Supabase user id |
|---|---|---|
| B (main test patient) | shecaretest20261124b@gmail.com | `7625dd11-1d4e-4d2f-a21c-d7def7cd2334` |
| C (isolation patient 2) | shecaretest20261124c@gmail.com | (see `AUTH_TEST_REPORT.md`) |
| D (isolation patient 3) | shecaretest20261124d@gmail.com | (see `AUTH_TEST_REPORT.md`) |
| Existing account | shecaretest2026@gmail.com | pre-existing, login verified working |

Test data left in Supabase (test accounts only, synthetic values): 1 `health_records` row for B (cycle 40, pain 8, risk 2 — inserted **directly with B's own user token**, because the backend cannot insert), 1 `consultations` row (B → Dr. Meera Nair, `c95391c7-698e-42a9-b7e9-4b59d2d342fd`, still `pending`). No rows could be deleted via the API (no DELETE policy exists).

## Pass/fail counts

80 checks run in the main harness: **71 PASS, 8 FAIL, 1 BLOCKED** (after correcting 3 harness-expectation errors — see notes under the tables; raw harness output was 68/12).
All 8 failures share **one root cause** (anon-key vs `auth.uid()` RLS), except `/doctor/respond`, which is a separate false-success bug.

## Results table — local backend

Status `0` in the raw log means "error response" (a harness display quirk: `bool(response)` is False for 4xx/5xx, so the status printed as 0 — the PASS/FAIL verdicts were computed from the real status code and were re-verified with direct curl in the follow-up diagnostics).

| Endpoint | Method | Test | Status | Time | Result | Notes |
|---|---|---|---|---|---|---|
| `/` | GET | health check | 200 | 4 ms | PASS | `model_loaded=true`, `supabase_configured=true`, `gemini_ready=false` |
| `/predict` | POST | valid high-risk, real user B (cycle 40, pain 8, irregular 1, weight 1, acne 1, fast food 1) | 200 | 802 ms | PASS | risk 2, "High Risk", score 12/13 — **but see persistence FAIL below** |
| `/health/history` | GET | persistence after /predict (user B) | 200 | 997 ms | **FAIL** | `[]` — record NOT saved |
| `/predict` | POST | valid, demo user `demo-test-1` | 200 | 5 ms | PASS | save skipped by design |
| `/health/history` | GET | demo user history empty | 200 | 986 ms | PASS | `[]` |
| `/predict` | POST | missing `cycle_length` | 200 | 4 ms | PASS | silently defaults to 28, risk 0 — **no validation error** |
| `/predict` | POST | `pain_level` 0 | 200 | 3 ms | PASS | accepted, risk 0 — **no range check** |
| `/predict` | POST | `pain_level` 99 | 200 | 3 ms | PASS | accepted, risk 1, score 2 — **no range check** |
| `/predict` | POST | empty JSON `{}` | 200 | 1163 ms | PASS | defaults everywhere, user `anonymous`, risk 0 |
| `/predict` | POST | `cycle_length` `"abc"` | 500 | 3 ms | PASS | `{"error":"invalid literal for int() with base 10: 'abc'"}` — raw Python error leaked |
| `/predict` | POST | `pain_level` `"high"` | 500 | 3 ms | PASS | same raw-error leak |
| `/predict` | POST | `cycle_length` -5 | 200 | 4 ms | PASS | negative accepted, risk 0 |
| `/predict` | POST | `irregular_periods` 2 | 200 | 4 ms | PASS | non-0/1 silently ignored (only `==1` counts) |
| `/predict` | GET | wrong method | 405 | 2 ms | PASS | |
| `/predict` | POST | no `user_id` (defaults `anonymous`) | 200 | 1159 ms | PASS | attempts insert as `anonymous` (blocked by RLS) |
| `/health/history` | GET | `user_id=anonymous` | 200 | 1236 ms | PASS | `[]` |
| `/health/history` | GET | missing `user_id` | 400 | 3 ms | PASS | `{"error":"user_id required"}` |
| `/health/history` | GET | unknown user | 200 | 1042 ms | PASS | `[]` |
| `/health/add` | POST | valid manual record (real user B) | 500 | 1134 ms | **FAIL** | `{"error":"Failed to insert record"}` — RLS 42501 |
| `/health/add` | POST | empty JSON `{}` | 500 | 1150 ms | PASS* | 500, not a 400 validation error (*verdict = "endpoint answers", see finding F5) |
| `/health/add` | POST | record without `user_id` | 500 | 1057 ms | PASS* | 500, not a 400 (*same caveat) |
| `/user/upsert` | POST | valid upsert (real auth user B) | 500 | 1097 ms | **FAIL** | RLS 42501 — and schema has **no INSERT policy at all** for `users` (see F2) |
| `/user/upsert` | POST | missing `user_id` | 400 | 4 ms | PASS | |
| `/user/upsert` | POST | missing `email` | 400 | 4 ms | PASS | |
| `/user/upsert` | POST | empty JSON | 400 | 3 ms | PASS | |
| `/doctors` | GET | list all | 200 | 642 ms | PASS | 3 doctors: Dr. Meera Nair, Dr. Priya Sharma, Dr. Ananya Rao |
| `/doctors` | GET | `?specialization=Gynecologist` | 200 | 1207 ms | PASS | 2 rows |
| `/doctors` | GET | `?specialization=Cardiologist` | 200 | 2187 ms | PASS* | returns **3 rows, all labelled Gynecologist** — misleading fallback (see F6) |
| `/request-doctor` | POST | valid (B → Dr. Meera Nair) | 500 | 1196 ms | **FAIL** | RLS 42501 on `consultations` |
| `/request-doctor` | POST | missing `doctor_id` | 400 | 3 ms | PASS | |
| `/request-doctor` | POST | empty JSON | 400 | 2 ms | PASS | |
| `/request-doctor` | POST | bogus doctor UUID | 500 | 596 ms | PASS* | 500 RLS — RLS blocks before any FK check (*no FK error surfaced) |
| `/patient/consultation` | GET | patient B latest | 200 | 1201 ms | PASS* | `null` — because anon reads see nothing, not because no consultation exists (*misleading empty, see F1) |
| `/patient/consultation` | GET | missing `patient_id` | 400 | 3 ms | PASS | |
| `/patient/consultation` | GET | unknown patient | 200 | 1276 ms | PASS | `null` |
| `/doctor/requests` | GET | Dr. Meera Nair | 200 | 1136 ms | PASS* | `[]` — anon read blindness again (*see F1) |
| `/doctor/requests` | GET | missing `doctor_id` | 400 | 3 ms | PASS | |
| `/doctor/respond` | POST | accept, real consultation id `c95391c7…` | 200 | — | **FAIL** | `{"success":true}` but direct read as user B shows status **still `pending`** — false success (see F3) |
| `/doctor/respond` | POST | invalid status `maybe` | 400 | 2 ms | PASS | |
| `/doctor/respond` | POST | missing `request_id` | 400 | 3 ms | PASS | |
| `/doctor/respond` | POST | bogus request id | 200 | 562 ms | PASS* | `{"success":true}` for a row that does not exist — same false-success bug (*see F3) |
| `/messages/send` | POST | valid (real consultation) | 500 | — | **FAIL** (via direct test) | RLS 42501 on `messages` |
| `/messages/send` | POST | missing `consultation_id` | 400 | 3 ms | PASS | |
| `/messages/send` | POST | blank content | 400 | 3 ms | PASS | |
| `/messages/send` | POST | missing `sender_id` | 400 | 3 ms | PASS | |
| `/messages/send` | POST | bogus consultation id | 500 | 1132 ms | PASS* | 500 RLS, not an FK/404 error |
| `/messages` | GET | missing `consultation_id` | 400 | 3 ms | PASS | |
| `/messages` | GET | unknown consultation | 200 | 1148 ms | PASS | `[]` |
| `/messages` | GET | real consultation | 200 | — | PASS* | `[]` (nothing could ever be inserted) |
| `/generate-report` | POST | valid (real user B) | 200 | 2049 ms | PASS* | PDF downloads (2,564 bytes) **but `X-PDF-URL` header is MISSING and no `reports` row is created** (see F4) |
| `/generate-report` | POST | `risk` 5 (out of range) | 200 | 2210 ms | PASS* | silently maps to "Unknown"/20% — no validation (*see F5) |
| `/generate-report` | POST | `risk` `"abc"` | 500 | 3 ms | PASS | raw `int()` error, same leak as /predict |
| `/generate-report` | POST | empty JSON | 200 | 2131 ms | PASS | defaults, PDF for user `user` |
| `/doctor/stats` | GET | Dr. Meera Nair | 200 | 530 ms | PASS* | all zeros — anon reads see no consultations, even though 1 pending exists (*see F1) |
| `/doctor/stats` | GET | missing `doctor_id` | 400 | 3 ms | PASS | |
| `/doctor/patient-reports` | GET | accepted doctor+patient | — | 1078 ms | **BLOCKED** | cannot be tested: no consultation can ever reach `accepted` (accept path broken, F3) |
| `/doctor/patient-reports` | GET | NO accepted consultation (doctor + patient D) | 403 | 1092 ms | PASS | `{"error":"Not authorized to view this patient's reports"}` — the 403 gate itself works |
| `/doctor/patient-reports` | GET | missing `patient_id` | 400 | 3 ms | PASS | |

## Isolation checks (see AUTH_TEST_REPORT.md for full detail)

| Test | Result |
|---|---|
| C and D each `/predict` with own `user_id`, then own `/health/history` | **FAIL** — both return `[]` (anon read blindness; nothing is readable, own or otherwise) |
| Cross-user: `/health/history?user_id=<D's id>` with no auth | returns `[]` — **no leak today, but only because anon sees nothing at all** |
| Direct Supabase read as user C of B's rows | `[]` — RLS `auth.uid() = user_id` correctly isolates users at the DB level |
| Latent hole | the endpoint takes `user_id` from the query string with **zero auth checks** — if the backend ever switches to the service-role key, this endpoint would return any user's health records to any unauthenticated caller |

## Live spot-checks (Vercel, same origin /api/)

| Endpoint | Status | Time | Notes |
|---|---|---|---|
| `GET /` | 200 | 481 ms | **`model_loaded: false` on live** (local: true) — `api/index.py` does not load `model.pkl`; live /predict is rule-based only |
| `GET /doctors` | 200 | 1177 ms | 3 doctors |
| `POST /predict` (demo user) | 200 | 498 ms | risk 2, High Risk |
| `GET /health/history?user_id=<B>` | 200 | 1099 ms | `[]` — same anon-RLS blindness live |
| `GET /health/history` (no param) | 400 | 295 ms | `{"error":"user_id required"}` (harness initially expected 200 — expectation error, behaviour is correct) |
| `GET /doctor/stats?doctor_id=<Meera>` | 200 | 1024 ms | all zeros (same cause) |

## Latency (local backend)

Every Supabase-backed call costs **~0.5–2.2 s** (network round-trip to Supabase dominates); pure-Python paths are **~2–5 ms**.

| Endpoint | Typical time |
|---|---|
| `GET /` | 4 ms |
| `POST /predict` (demo / invalid input, no DB write attempted) | 2–5 ms |
| `POST /predict` (real user — attempts Supabase insert, fails) | ~800–1,160 ms |
| `GET /health/history` | ~990–1,240 ms |
| `POST /health/add`, `/user/upsert`, `/request-doctor` (fail at Supabase) | ~1,100–1,200 ms |
| `GET /doctors` | 642 ms (unfiltered), 1,207 ms (Gynecologist), 2,187 ms (Cardiologist — fallback query) |
| `GET /patient/consultation`, `/doctor/requests` | ~1,140–1,280 ms |
| `POST /doctor/respond` (bogus id) | 562 ms |
| `POST /generate-report` | 2,049–2,210 ms |
| `GET /doctor/stats` | 530 ms |
| Live (Vercel): health 481 ms, /predict 498 ms, /doctors 1,177 ms, /health/history 1,099 ms, /doctor/stats 1,024 ms | |

## Findings (ranked)

### F1 — CRITICAL: backend cannot read or write any user-owned table (RLS vs anon key)
**Evidence:** direct Supabase REST with the anon key returns `401 {"code":"42501","message":"new row violates row-level security policy for table \"health_records\""}` for inserts into `health_records`, `users`, `consultations`, `messages`, `reports`; reads of those tables return `[]` (e.g. `health_records` count `*/0` via anon, while the same row is visible with the owner's user token). Every policy in `supabase_schema.sql` is `auth.uid()`-based (e.g. `"Patients can insert their own records" … WITH CHECK (auth.uid() = user_id)`), but `app.py` only ever sends the anon key (`HEADERS` uses `SUPABASE_KEY`). Consequences: `/predict` silently drops records; `/health/add`, `/user/upsert`, `/request-doctor`, `/messages/send` all 500; `/health/history`, `/patient/consultation`, `/doctor/requests`, `/doctor/stats` all return empty/zero. Only `/doctors` works (its policy is `USING (true)` for anon+authenticated). **Fix direction (for the redesign):** backend must call Supabase with the user's JWT (forward `Authorization: Bearer <user token>` from the frontend) or use the service-role key server-side with its own authorisation checks — the current anon-key design cannot work with these policies. Note this also contradicts the earlier 2026-11-24 note that "Analyze persist … verified live": before this suite ran, `health_records` contained **0 rows** — no real user's prediction had ever persisted.

### F2 — `users` table has NO INSERT policy at all
**Evidence:** schema defines only `SELECT` (own profile / doctors visible) and `UPDATE` (own profile) policies for `users`; there is no `FOR INSERT` policy. Direct insert as authenticated user B also fails: `403 {"code":"42501","message":"new row violates row-level security policy for table \"users\""}`. So `/user/upsert` can **never** succeed for anyone, even after F1 is fixed — the frontend's post-login upsert always fails. Fix: add an insert policy (e.g. `WITH CHECK (auth.uid() = id)`) or do the upsert with the service-role key.

### F3 — `/doctor/respond` reports success when nothing was updated (false success)
**Evidence:** `POST /doctor/respond {"request_id":"c95391c7-698e-42a9-b7e9-4b59d2d342fd","status":"accepted"}` → `200 {"success":true}`; direct read of that consultation as user B afterwards still shows `"status":"pending"`. Same for a bogus id (`00000000-…`) → `200 {"success":true}`. Cause: `supabase_patch` returns 200 with an empty array when RLS matches zero rows, and the route treats any 200/204 as success without checking whether a row was actually updated. The doctor dashboard would show "accepted" while the DB still says pending. Fix: check the returned row count / representation and return 404/500 when zero rows change.

### F4 — `/generate-report`: PDF downloads, but nothing is stored (no `X-PDF-URL`, no `reports` row)
**Evidence:** valid call → `200 application/pdf`, 2,564 bytes, `Content-Disposition: attachment`, but **no `X-PDF-URL` header**. Direct anon upload to the `reports` bucket → `400 {"statusCode":"403","error":"Unauthorized","message":"new row violates row-level security policy","code":"AccessDenied"}` (storage policy requires `TO authenticated` + own folder). The `reports` insert fails with the same 42501 as F1 (verified: `GET /reports` as user B → `[]` after generating a report). So History/Reports and `/doctor/patient-reports` can never show anything, even though the PDF itself renders. (This is the same root cause as F1, listed separately because the symptom — a successful-looking download with silently missing storage — is easy to miss.)

### F5 — No input validation on `/predict`, `/health/add`, `/generate-report`
**Evidence:** `/predict` accepts `pain_level` 0 and 99, negative `cycle_length`, `irregular_periods` 2, missing fields (silent defaults), and empty `{}` (200, user `anonymous`); non-numeric input returns **500 with the raw Python exception** (`invalid literal for int() with base 10: 'abc'`). `/health/add` accepts `{}` and records without `user_id` (500s only because the insert fails, not because of validation). `/generate-report` accepts `risk` 5 → silently renders "Unknown"/20%. Fix: validate ranges/types (cycle 15–60, pain 1–10, flags 0/1, risk 0–2) and return 400 with a clean error body.

### F6 — `/doctors?specialization=<unknown>` returns unrelated doctors
**Evidence:** `?specialization=Cardiologist` → 200 with 3 rows, all `"specialization": "Gynecologist"` (Dr. Priya Sharma, Dr. Ananya Rao, Dr. Meera Nair). Cause: when the filtered query is empty, the route falls back to the `users`-table doctor list and hard-codes `"specialization": "Gynecologist"`. A filtered search that matches nothing should return `[]`.

### Smaller notes
- `GET /` live reports `model_loaded: false` while local reports `true` — live predictions are rule-based only; check `api/index.py` packaging of `model.pkl` if the ML model is meant to run live.
- Supabase write attempts add ~1 s to `/predict` even though they always fail (the failure is swallowed by design — "save failure must not fail the prediction" — which is exactly why F1 went unnoticed: the endpoint looks healthy).
- `/patient/consultation`, `/doctor/requests`, `/doctor/stats` return plausible-looking empty/zero responses instead of errors when the backend cannot see data — silent emptiness, not loud failure.

## What works
- `/predict` scoring itself (rule-based + model locally): high-risk input → risk 2 / High Risk / score 12; low-risk → 0. Demo-user skip-save logic works.
- `/doctors` listing + `specialization` filter (when matches exist).
- All 400-validation paths that exist (`/health/history`, `/user/upsert`, `/request-doctor`, `/patient/consultation`, `/doctor/requests`, `/doctor/stats`, `/messages`, `/messages/send`, `/doctor/respond` invalid status, `/doctor/patient-reports` missing params) return the correct 400s; wrong-method `/predict` → 405.
- `/doctor/patient-reports` 403 gate works when no accepted consultation exists.
- `/generate-report` PDF generation/rendering works (correct content-type, filename, disclaimer, risk section).
- Auth flows: see `AUTH_TEST_REPORT.md` — signup/login/logout all work; only the expected error code differs (403, not 401).

## Could not test
- `/doctor/patient-reports` 200 path (needs an `accepted` consultation; none can exist — accept is broken per F3 and even a direct PATCH as the patient returns 0 updated rows; only a doctor's own token or service-role key could flip it, and neither was in scope).
- `/messages/send` + `/messages` happy path end-to-end (needs a real consultation *and* a working insert; insert is blocked by F1; also the messages INSERT policy additionally requires `status = 'accepted'`).
- Doctor-side flows as a doctor user (no doctor Auth account exists — doctors are rows in the `doctors` table, not Auth users; Priya's login was explicitly out of scope and untouched).
- Frontend redirect behaviour in a real browser (static check only — see `AUTH_TEST_REPORT.md`).

## Reproduce (for the redesign)
1. Start local backend: `cd ~/workspace/shecares/backend && PORT=5000 .venv/bin/python app.py`
2. `curl -s -X POST localhost:5000/predict -H 'Content-Type: application/json' -d '{"user_id":"<real-uuid>","cycle_length":40,"pain_level":8,"irregular_periods":1}'` → 200, then `curl -s 'localhost:5000/health/history?user_id=<same-uuid>'` → `[]`
3. Direct proof: `POST <SUPABASE_URL>/rest/v1/health_records` with the anon key → `401 {"code":"42501", … "new row violates row-level security policy for table \"health_records\""}`; same call with the user's own access token → `201`.
