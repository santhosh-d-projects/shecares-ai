# SheCare AI — Auth Test Report

**Date:** 2026-11-24 (tested ~14:50–15:00 IST)
**Scope:** Supabase Auth flows for SheCare AI, baseline before the redesign. Tested via Supabase Auth REST (`<SUPABASE_URL>/auth/v1/*`) with the anon key from `backend/.env`. No key values are recorded in this report. No project files edited. Priya's doctor login not touched.
**Supabase:** project `shecares-ai`, ref `tdtpiupntjatwvtexqju`. Confirm-email is OFF.

## Verdict in one paragraph

Auth itself works: fresh signup returns a session immediately, login works (including the pre-existing account), wrong passwords are rejected, logout revokes the token, and row-level isolation at the database level is correct. Two corrections to expectations: Supabase returns **403, not 401**, for revoked/malformed tokens. The auth-shaped problem is downstream, not in Auth: **the backend never uses the user's token** — it calls Supabase with the anon key only — so a logged-in user still cannot save or read anything (see `API_TEST_REPORT.md` F1). Also, **no Auth user can ever get a row in the `users` table** (no INSERT policy), so the post-login `/user/upsert` always fails.

## Test accounts

| Account | Email | Supabase user id | Role in this suite |
|---|---|---|---|
| B | shecaretest20261124b@gmail.com | `7625dd11-1d4e-4d2f-a21c-d7def7cd2334` | main test patient (fresh signup) |
| C | shecaretest20261124c@gmail.com | `60ad9102-6e44-4db4-b787-529db7a1f4ff` | isolation patient 2 |
| D | shecaretest20261124d@gmail.com | `4871f7e5-4bca-449b-aa9d-c1a6266cfb5d` | isolation patient 3 |
| Existing | shecaretest2026@gmail.com | `37f77b34-e9cc-4eee-9a04-0f331ff071b4` | login regression check |

All three new accounts were created by this suite with the shared test password from the task brief. All three signups returned a session immediately (confirm-email OFF, as expected). No signup was attempted with the pre-existing `shecaretest2026@gmail.com`.

## Results table — Auth REST

| Test | Call | Status | Time | Result | Notes |
|---|---|---|---|---|---|
| Fresh signup (B) | `POST /auth/v1/signup` | 200 | 1,371 ms | PASS | session returned immediately, `user.id` set — confirm-email OFF confirmed |
| Login, new account (B) | `POST /auth/v1/token?grant_type=password` | 200 | 1,137 ms | PASS | `access_token` + `user.id` returned |
| Login, wrong password (B) | same, wrong password | 400 | 1,301 ms | PASS | invalid credentials rejected |
| Login, existing account (`shecaretest2026@gmail.com`) | same | 200 | 803 ms | PASS | pre-existing account still works |
| Fresh signup (C) | `POST /auth/v1/signup` | 200 | 1,236 ms | PASS | session returned |
| Fresh signup (D) | `POST /auth/v1/signup` | 200 | 1,220 ms | PASS | session returned |
| Session persistence — getUser with B's token | `GET /auth/v1/user` + `Bearer <token>` | 200 | 1,165 ms | PASS | returned `email: shecaretest20261124b@gmail.com` |
| Session persistence — getUser with existing account's token | `GET /auth/v1/user` | 200 | 1,139 ms | PASS | returned `email: shecaretest2026@gmail.com` |
| Logout (signOut, B's token) | `POST /auth/v1/logout` + Bearer | 204 | 1,098 ms | PASS | |
| getUser AFTER logout (same token) | `GET /auth/v1/user` | **403** | 1,222 ms | PASS* | `{"code":403,"error_code":"session_not_found","msg":"Session from session_id claim in JWT does not exist"}` — token IS revoked; *the harness initially expected 401, but Supabase returns 403 for this. Behaviour is correct. |
| getUser with garbage token | `GET /auth/v1/user` + `Bearer invalid-token-xyz` | **403** | 1,109 ms | PASS* | `{"code":403,"error_code":"bad_jwt","msg":"invalid JWT: … token is malformed"}` — *same 401-vs-403 expectation correction; behaviour is correct. |

**Auth latency:** signup 1.22–1.37 s, login 0.80–1.30 s, getUser 1.11–1.22 s, logout 1.10 s (Supabase Auth REST round-trips; all well under 1.5 s).

## What auth does NOT do (findings)

### A1 — The backend never uses the user's session (the auth-shaped hole)
Login works and returns a valid JWT, but `backend/app.py` builds every Supabase call with the anon key (`HEADERS = {"apikey": SUPABASE_KEY, "Authorization": Bearer <anon key>}`) and never reads an `Authorization` header from the caller. A logged-in user therefore gets exactly the same (broken) behaviour as a logged-out one: writes 500, reads `[]`. The frontend must forward the user's access token and the backend must use it (or use the service-role key with its own checks). Full evidence in `API_TEST_REPORT.md` F1.

### A2 — No Auth user can ever get a `users` table row (no INSERT policy)
`supabase_schema.sql` defines only SELECT/UPDATE policies for `users`. Direct upsert as authenticated user B: `403 {"code":"42501","message":"new row violates row-level security policy for table \"users\""}`. Consequence: after login/signup the frontend's `/user/upsert` call (which the backend also attempts) always fails with 500, so doctor-side enrichment (`/doctor/requests` patient name/email/age) can never resolve a name — patients show as "Unknown" (verified: with a real consultation present, `/doctor/requests` enrichment had no `users` row to join to). Fix: add `FOR INSERT WITH CHECK (auth.uid() = id)` or upsert via service-role key.

### A3 — Expected error code is 403, not 401
Any client code (or test) that treats "401 = logged out" will misclassify Supabase's revoked/malformed-token responses. `getUser` after logout → 403 `session_not_found`; malformed JWT → 403 `bad_jwt`. Handle 401 **and** 403 as "session invalid" in the frontend.

## User-data isolation

### Via the backend API (what a real client can do)
| Test | Result |
|---|---|
| C `/predict` with own `user_id`, then C's `/health/history` | `[]` — own records NOT visible (anon read blindness, API_TEST_REPORT.md F1) |
| D, same | `[]` — same |
| Cross-user: `GET /health/history?user_id=<D's id>` with **no token at all** | `[]` — no data returned |
| Cross-user reverse (`user_id=<C's id>`) | `[]` — no data returned |

**No leak is demonstrable today — but only because the backend returns nothing to anyone.** The endpoint itself performs **no authentication or ownership check**: it takes `user_id` straight from the query string. This is a latent hole: if the backend is ever fixed by switching to the service-role key (the obvious quick fix for F1), this endpoint would immediately return any user's health records to any unauthenticated caller. Any fix for F1 must add an ownership check (compare `user_id` to the caller's JWT `sub`) or keep using per-user tokens.

### At the Supabase level (direct REST, per-user tokens)
| Test | Result |
|---|---|
| `GET /rest/v1/health_records` as user B (after B inserted one row with her own token) | 200, 1 row — owner CAN read own data |
| `GET /rest/v1/health_records?user_id=eq.<B>` as user C | 200, `[]` — another user CANNOT read B's rows |
| `GET /rest/v1/consultations` as user B | 200, 1 row (her own consultation, status `pending`) |
| `GET /rest/v1/consultations` as user C | 200, `[]` |
| `POST /rest/v1/health_records` as user B (own `user_id`) | **201** — authenticated insert of own row WORKS (proves the policies are correct for user tokens; only the backend's anon key is wrong) |
| `POST /rest/v1/consultations` as user B (own `patient_id`) | **201** — same |
| `POST /rest/v1/users` (upsert own profile) as user B | 403 RLS — no INSERT policy (A2) |
| `PATCH /rest/v1/consultations` (accept) as anon | 200, `[]` — 0 rows updated (RLS blocks anon UPDATE) |
| `PATCH /rest/v1/consultations` (accept) as user B (patient) | 200, `[]` — 0 rows updated (only the doctor's token may update status, per policy `"Doctors can update consultation status" USING (auth.uid() = doctor_id)`) |

Isolation at the DB layer is **correct**: RLS `auth.uid() = user_id / patient_id` holds, and cross-user reads return empty. The isolation problem is the opposite one — the API exposes nothing to anyone, including owners.

### `/doctor/patient-reports` access rules
- No accepted consultation (doctor Meera + patient D): **403** `{"error":"Not authorized to view this patient's reports"}` — gate works.
- Missing `patient_id`: **400** — works.
- Accepted consultation path: **could not be tested** — no consultation can reach `accepted` (accept endpoint falsely reports success while the row stays `pending`; even a direct PATCH as the patient updates 0 rows). The underlying SELECT policy (`reports` visible to a doctor with an accepted consultation) is correctly written in the schema, but it is unreachable until the accept flow is fixed.

## Protected-route behaviour (frontend)
- **Static check only (no real browser available in this environment):** `patient_dashboard.html` served from `http://127.0.0.1:5500` (200) **does** contain a reference to `login.html` and session-check code (`getSession` / `supabase.auth` usage). `login.html` serves (200, 17,590 bytes).
- **Not verified:** the actual redirect (logged-out user opening `patient_dashboard.html` lands on `login.html`) needs a real browser harness (e.g. Playwright) — recorded here as **browser-harness work**, not as a pass. The auth-token flow behind it (getSession → Supabase) is verified working via REST above, so the redirect logic has a working session source to check against.

## Could not test
- Real-browser protected-route redirect (needs Playwright/live browser).
- Doctor-role auth flows (no doctor Auth account exists; doctors are table rows, not Auth users; Priya's login explicitly out of scope and untouched).
- `/doctor/patient-reports` 200 path (blocked — see above).
- Password-reset / email-change flows (out of scope for this baseline).
- Whether the frontend actually forwards the access token to the backend on any call (code inspection suggests it does not — `config.js`/`db.js` would need a browser-level check; the backend's anon-only headers already prove the token is not used server-side).
