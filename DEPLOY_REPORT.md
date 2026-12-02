# SheCare AI — Redesign + Companion + Deploy Report

**Date:** 2026-11-24 (evening IST) · **Live site:** https://shecares-ai-santud9844-4834.vercel.app
**Vercel project:** `shecares-ai` (`prj_qjPdqtbZkSwpwSy3eYzr4qjlcCUK`)
**Production deployment:** `dpl_7cyVYnUbwfeC1r9UjdDFgTeauzxx` (READY; aliases
`shecares-ai-santud9844-4834.vercel.app`, `shecares-ai-six.vercel.app`) —
supersedes `dpl_FQ7csvS1Pc44suF1tQ8BnBZ42koH` (see "Fix deployment" section below)
**Supabase:** `shecares-ai`, ref `tdtpiupntjatwvtexqju`
**Health:** `GET /api/` → `model_loaded: true`, 11 features, `companion_available: true`

## What changed

### Backend (`backend/app.py`, `backend/model_runtime.py`, `backend/model_params.json`)
- `/predict` now uses the retrained 11-feature Logistic Regression model
  (real Kaggle PCOS data, n=541). Inference is a pure-numpy re-implementation
  of the pipeline (`model_params.json`, ~1 KB of coefficients) — verified
  byte-exact vs the sklearn pipeline (`backend/test_model_runtime.py`:
  25 rows, max |Δp| = 0.00). **No scikit-learn / pandas / joblib at runtime**,
  so the Vercel function stays small (29 source files, 334 KB; deps are
  Flask, numpy, fpdf2, requests, PyJWT, google-generativeai). `model.pkl`
  (2.4 KB) is included in the deployment for reproducibility but never
  loaded in production. Old 8-field payloads still work (mapped to the 11
  features; missing → null → training-median imputation, never zero).
  Response keeps its old shape and adds `model_probability` (screening
  probability, NOT a diagnosis), `missing_features`, `score_max: 14`,
  `adolescent_pathway`.
- Auth/RLS fix: user-scoped routes verify the Supabase Bearer token
  (ES256-aware JWT/JWKS via `services/auth_service.py`, getUser fallback)
  and forward that token to Supabase, so RLS passes per-user. A supplied
  user_id that mismatches the token → 403; a real id with no token → 401.
  Demo ids keep working without a token. The service-role key is never used.
- `/predict` save is **synchronous with a 5 s timeout**. A background thread
  was implemented first, but live testing proved Vercel freezes the function
  after the response and the thread is killed on cold starts — the cold
  first call after a deploy lost the record (history stayed empty).
  `waitUntil()` exists only for JS/TS on Vercel, not Python. A lost health
  record is worse than ~0.5 s latency, so the save is synchronous; a save
  failure is logged and never fails the prediction.
- Validation on every route: out-of-range / non-numeric input → 400 with a
  clear message (no more 500s leaking Python errors). `/doctor/respond`
  checks the updated row count (404 when nothing changed). `/doctors`
  with an unmatched specialization now returns `[]` (was: unrelated
  Gynecologists). Rule max is 14 everywhere (was "/13", incl. the
  companion's record summary in `services/health_data_service.py`).
  `/user/upsert` stores `age` and cannot escalate a role to doctor.
  `/generate-report` saves exactly once (backend) and now produces the
  personalised report (summary, screening probability, symptoms, risk
  indicators, missing info/limitations, explanation, next steps, when to
  seek care, questions for a gynecologist, report ID + date). New
  `GET /reports` (token-verified) for retrieval after logout/login.
- Fixed a latent fpdf2 bug the new report exposed: consecutive
  `multi_cell(0, …)` calls raise "Not enough horizontal space" because the
  cursor is left at the right margin — all body multi-cells now go through
  `_mc()` with explicit width + cursor reset.

### Schema (`backend/supabase_schema.sql`, `backend/supabase_migration_redesign.sql`)
- Applied live via the Supabase Management API (verified in `pg_policies` /
  `pg_get_functiondef`): `users` INSERT policy (`WITH CHECK (auth.uid() = id)`)
  and the signup trigger now copies `age` from `raw_user_meta_data`.

### Frontend
- `frontend/wizard.js` (new) + `patient_dashboard.html`: the single-screen
  form is now a **10-stage adaptive wizard** (profile/reproductive history;
  menstrual cycle; PCOS symptoms; hormonal/androgen; skin/hair/metabolic;
  weight/lifestyle; family/medical; previous diagnoses; mental health /
  quality of life; conditional follow-ups). Branching (irregular → cycle
  variability/missed periods; weight gain → BMI/exercise; acne/hirsutism →
  severity/onset; pain → timing/interference), Yes/No/Not sure/Not
  applicable on every question, plain-language explanations, progress bar +
  "Stage X of 10", draft save/resume in localStorage, adolescent pathway
  (age < 18 → flagged in UI + payload, adult criteria not applied),
  mobile-friendly, pink/Playfair identity kept. Collects all 11 model
  features (age pre-filled; height/weight → BMI client-side). The doctor-card
  mobile fix (<768 px stacked, full-width Consult) is still in place.
  Demo-user localStorage persist + restore-on-load kept; all 5 tabs work.
- Personalised on-screen report after every assessment (`renderReportDetail`):
  screening probability, missing info, next steps, when to seek care,
  questions for a gynecologist, assessment date + report ID.
- `downloadReport()` no longer double-saves (the old `uploadPDF()` +
  `saveReport()` second copy is removed). Chart y-max 13 → 14.
- Companion wired exactly per `COMPANION_UI.md`: `companion.js` include,
  "Ask SheCare AI" card below the untouched doctor chat in `#panel-messages`,
  `SheCareCompanion.init()` once when Messages opens, CSS block in the page.
  Companion calls carry the session token.
- `db.js`: `upsertUser` now stores `age`. `login.html`: Google OAuth role
  passthrough via `localStorage shecare_oauth_role` (applied on return).
- `vercel.json`: rewrites added for `/companion.js` and `/wizard.js`.
- `doctor_dashboard.html`: boolean rendering uses truthiness (was `v === 1`,
  which rendered every "Yes" as "No") and factor weights now match the
  backend (irregular periods 3, weight 2, acne 2, hair 1, skin 1, fast food 1,
  cycle 2, pain 2).

### LLM env vars (documented, none set by this task)
- `OPENROUTER_API_KEY` — set on the Vercel project by the user (production +
  preview); primary LLM. `OPENROUTER_MODEL` — optional, default
  `google/gemma-4-31b-it:free` (verified present in OpenRouter's live models
  listing). `GEMINI_API_KEY` — optional alternative. No key value is stored
  anywhere in this repo or this report.

## Verification (numbers)

| Check | Result |
|---|---|
| Model runtime equivalence (sklearn vs pure-numpy) | 25 rows, max \|Δp\| = 0.00; invalid inputs raise ValueError |
| Local `/predict` (real user, sync save) | 1,111–1,971 ms; 3/3 rows persisted immediately |
| Local `/predict` (background-thread version, before fix) | 4–6 ms but **lost the record on Vercel cold start** — replaced |
| Live `/predict` demo (warm, n=60 calls) | min 321 ms, median 515 ms, max 812 ms |
| Live `/predict` real user | cold first call 1,616 ms, warm 1,226 ms; **row present immediately, incl. cold start** (was 0 rows before the save fix) |
| Live accuracy, n=60 real dataset rows via `/api/predict` | **acc 0.917, prec 0.941, rec 0.800, F1 0.865** (TP 16, FP 1, TN 39, FN 4) — matches local exactly; held-out test in TRAINING_REPORT was acc 0.872 / F1 0.794 |
| Live low-risk profile | Low Risk, p = 0.0998; high-risk profile High Risk, p = 0.9227 |
| Live validation | pain 99 → 400, cycle "abc" → 400, cycle −5 → 400, binary 2 → 400 |
| Live fresh signup (new test email) | 200, session returned immediately, straight to logged-in state |
| Live `/user/upsert` | 200, age stored; cross-user `/health/history` → 403; no-token real id → 401 |
| Live `/doctors?specialization=Cardiologist` | `[]`; unfiltered list returns the 3 doctors |
| Live report | 200, PDF ~3.9 KB, `X-PDF-URL` + `X-Report-ID` present; **exactly 1** `reports` row (single-save confirmed) |
| Live history + reports after logout/login | 1 history row (risk 2) + 1 report row with `pdf_url`, both retrievable |
| Live companion status | `mode: openrouter`, `auth_method: jwt-jwks` |
| Live companion chat (real LLM round-trip) | 200 in **10,127 ms**, `mode: openrouter`, reply answers from the user's own records (score 5/14) |
| Local companion (no key) | `mode: rule-based`, `auth_method: jwt-jwks`, chat 5,140 ms, answers from own records |

## Notes / caveats
- First live companion chat attempt (deployment `dpl_3UCC2yi…`) failed with
  `rule-based (openrouter-error)`; the old code overwrote the provider's
  error detail with a generic message, so the cause could not be read off
  the response. `conversation_service.py` now preserves the provider error
  detail (HTTP status + body only, no key material) and logs it. The retry
  on the next deployment succeeded in mode `openrouter` (10,127 ms) — the
  first failure looks transient (free-tier routing), but it is not proven;
  if it recurs, the surfaced `llm_error` will say why.
- `/doctor/respond` 404 path and the doctor-side accept flow were verified
  for auth (401 without token); the full doctor accept → patient chat
  unlock path still needs a doctor Auth account and was not re-tested here.
- Priya Sharma's doctor login was not touched (per brief).

## Left for the parent's browser harness (not claimed here)
- Demo Patient wizard click-through: high-risk + low-risk profiles in a
  real browser, result + persist after reload.
- Doctors tab at 390 px viewport (no overflow).
- Live click-through of the companion card UI (API-level chat verified).
- Google OAuth end-to-end (role passthrough is code-only, untested live).

---

## Fix deployment — Consult RLS + wizard resume + stage labels + 390px (2026-11-24 ~21:17–22:05 IST)

Deployment **`dpl_7cyVYnUbwfeC1r9UjdDFgTeauzxx`** (production alias
`shecares-ai-santud9844-4834.vercel.app`), supersedes
`dpl_FQ7csvS1Pc44suF1tQ8BnBZ42koH`.

### What was fixed (5 files)

| Issue | Root cause (proven) | Fix |
|---|---|---|
| **Consult RLS error** (urgent, from user's phone screenshot) | Real users' `sendConsultRequest` called `createConsultation()` — a direct Supabase upsert via the anon-key JS client. RLS "Patients can create consultations" requires `auth.uid() = patient_id`; repeat taps took the UPDATE path, and there is no patient UPDATE policy on `consultations` — only "Doctors can update consultation status". Raw error was shown via `showToast('Request failed: ' + e.message)`. Same inverted real/demo branches in doctor `respondRequest` (direct update, error ignored → false "accepted") and patient+doctor chat sends (direct `sendMessage` inserts). | Real users: POST `/request-doctor` with Bearer token (backend `_require_owner` + token-forwarded insert); `/request-doctor` is now idempotent (returns `already_requested: true` instead of a UNIQUE-violation 409/500). Demo users: localStorage `shecare_requested_doctors_demo`, button "✓ Requested (demo)", no network call. All failures: plain toast "Couldn't send the request — please try again", real error to `console.error` only. Doctor respond + both chat sends now go through `/doctor/respond` and `/messages/send` with tokens and checked success. `createConsultation` is no longer called from the patient page. |
| **Doctors tab wrong doctors** | No hardcoded wrong list exists anywhere in the codebase, deployed HTML, or original zip; live `/api/doctors` returned the 3 real doctors the whole time. Cause was stale cached HTML/JS in the verifier's browser (redesign deploy finished 21:11 IST, click-through started 21:13 IST). The user's 21:20 IST phone screenshot already showed the correct list. | Defensive anyway: `loadDoctors` now uses `/api/doctors` as primary source; Supabase `getDoctors()` is fallback only with a visible amber "backup directory" note; both failing shows "No doctors available right now" (no hardcoded list anywhere). Cache-busted script srcs (`?v=20261124c`). |
| **Wizard draft did not resume** | Demo logins got a fresh timestamped id on every login (`demo-patient-<Date.now()>`), so the draft key `shecare_wizard_draft_<userId>` never matched after reload/re-login; `submitPrediction` also called `clearDraft()` on success, and `restoreFromRecord` overwrote draft answers with the old result and never restored stage or `_info` answers. | Stable key `shecare_wizard_draft_demo` for any id starting `demo-`; `restoreFromRecord` fills only missing answers, restores `_info` answers (incl. `weight_kg`/`height_cm`), and jumps to Stage 10 when there was no draft (completed assessment after reload) instead of resetting to Stage 1. |
| **Bonus: `cycle_regularity` invert bug** (found while fixing the wizard) | Wizard question "Are your periods regular?" has `invert: true`, but the flag was never applied anywhere. Model encodes `cycle_regularity` 0 = regular, 1 = irregular, so answering "No" (not regular) stored 0 and the model read it as REGULAR; stage-10 follow-ups (gated on `=== 1`) fired for regular users. API-level tests never caught it (they bypass the wizard UI). | Option-click handler flips Yes/No when `q.invert` is true; render selection and `answerLabel` flip back for display; `collectPayload` passes through unchanged. |
| **Stage 5 label** | Stage 5 (id `skin`) contained fast_food / exercise_regular / sleep_quality (lifestyle/metabolic); stage 6 (id `weight`) contained weight_kg/height_cm. Titles did not match content. | Stage 5 → **"Metabolism & lifestyle"**; stage 6 → **"Weight & BMI"**. All 10 stage titles now match their content. |

### Deployment incident (recorded honestly)

The first attempt of this deployment (`dpl_2CZiyBPg64aJv4cBfdkdthYxT3VN`,
READY) served **404 for every route** — the live site was down for ~10
minutes (21:52–22:02 IST). Cause: the file paths were passed with the
`src/` prefix (`src/frontend/...`), which the deployment API stores as
`src/src/...` and serves at `/src/...`; the previous working deployment
was created with **bare** paths (`frontend/...`, `api/...`, `vercel.json`),
which the API stores as `src/...` and serves at the bare path. The fix
deployment (`dpl_7cyVYnUbwfeC1r9UjdDFgTeauzxx`) was created with bare
paths and is live. The broken deployment could not be cancelled
(400 `deployment_not_canceled` — READY deployments cannot be cancelled);
it holds no alias and is harmless. Lesson: **never pass `src/`-prefixed
paths to `create_deployment`** — pass bare paths and verify the deployed
file list + a live curl before reporting READY.

### Live verification (this deployment)

| Check | Result |
|---|---|
| Live `GET /api/` | 200, `model_loaded: true` |
| Live `GET /api/doctors` | 200 — Dr. Meera Nair (Endocrinologist, 4.9), Dr. Priya Sharma (Gynecologist, 4.8), Dr. Ananya Rao (Gynecologist, 4.7) |
| Deployed code contains new strings | `request-doctor` fetch ×1, `?v=20261124c` ×5, "Metabolism & lifestyle" ×1, `shecare_wizard_draft_demo` ×1 in wizard.js; `createConsultation` ×0 in patient page; `doctorAuthHeaders` ×3 in doctor page |
| Deployed files == local files | `patient_dashboard.html`, `doctor_dashboard.html`, `wizard.js`, `login.html` — all byte-identical (diff) |
| **Real-user Consult (live, throwaway test patient)** | **PASS** — create patient 200, sign-in 200, 1st `POST /api/request-doctor` 200 `{"success": true}`, exactly **1** `consultations` row (patient → Dr. Meera Nair, `pending`), 2nd call 200 `{"already_requested": true, "status": "pending"}`, still exactly 1 row. Test row + test user deleted afterwards. |
| Live `/predict` high-risk profile (cycle 40, pain 8, irregular, weight gain, acne, hair growth) | 200 in 0.47–0.74 s (3 calls), **High Risk, model_probability 0.8841**, score 8/14 |
| Local Playwright (30 checks + 8 info checks, localhost) | 38/38 PASS — wizard resumes at Stage 3 of 10 after reload with draft intact; stage 10 follow-ups fire for irregular cycles; submit → High Risk 88% in 593 ms, persists after reload; stage titles correct |
| **390px mobile (Playwright, localhost, exact deployed files)** | **PASS** — `scrollWidth == innerWidth == 390`, no horizontal overflow; all 3 Consult buttons inside their cards (card 29–361 px, button 46–344 px) before and after tapping ("✓ Requested (demo)" inside card); wizard at 390 px no overflow |
| Demo Consult (local, same code as deployed) | Button flips to "✓ Requested (demo)", no RLS/database error text, still requested after reload |

### Caveats / not claimed here

- The 390 px check was measured in Playwright at 390 px against the exact
  deployed files (byte-identical to live), not in the parent's browser
  harness against the live site — VM Chromium cannot reach the public
  internet. A live-site 390 px measurement is still the parent harness's
  job.
- Live click-through of the Consult button in a real browser (toast text,
  button flip) was not done from the VM; the API-level real-user Consult
  test above is the live verification of the same code path.
- The local Chromium could not load CDN scripts (Tailwind, Supabase JS,
  Chart.js, Google Fonts) — page tested with local CSS/JS only; layout-
  critical doctor-card styles are inline in the HTML head, so the 390 px
  measurements stand, but note the CDN gap.
- `saveHealthData` / `saveReport` in `db.js` are dead code (no callers;
  backend `/predict` and `/generate-report` save server-side) — left in
  place, not removed.
- Priya Sharma's doctor login was not touched (per brief). No Supabase
  Auth password was changed. No key values were printed or stored.

---

## Botpress floating widget embed — 2026-11-25

- **Deployment:** `dpl_BTpCryhHcS3U2FfwvpU6fhtomua3` (READY, production), alias
  `shecares-ai-santud9844-4834.vercel.app`. 30 files uploaded via `upload_file`
  + `create_deployment` (bare paths, `forceNew: 1`).
- **Change only:** Botpress "SheCare AI" embed snippet added before `</body>` in
  all four frontend pages (`index.html`, `login.html`,
  `patient_dashboard.html`, `doctor_dashboard.html`). Bot ID
  `c25216d6-4ff2-45d6-a1fa-fad7ed60b00e`, `mode: "bubble"`. No other code,
  styling or behaviour changed; the "Ask SheCare AI" companion card on the
  patient dashboard is untouched (still present) — the Botpress bubble is a
  second, separate bot. No env vars, keys or Botpress settings changed.
- **Live verification:** home 200; `GET /api/` 200 (`companion_available:
  true`, `model_loaded: true`); `GET /api/doctors` 200 (4 doctors incl. Dr.
  Nisha Verma); all 4 live pages byte-identical to local and contain the
  snippet (botId ×2, `webchat.js` ×1, `VdkEdgeWebchat.mount` ×1); Botpress
  config endpoint 200 with webchat config; direct chat link 200.
- **Not verified:** visual render of the floating bubble in a real browser
  (no live-browser access from the VM) — code/API-level only.

---

## Logo publish — 2026-11-25

- **Final deployment:** `dpl_rtT9GQAz1opyA6brdXWWJTxR1joC` (READY, production), alias
  `shecares-ai-santud9844-4834.vercel.app`. 31 files, bare paths, `forceNew: 1`.
  Only change vs the previous live deployment (`dpl_BTpCryhHcS3U2FfwvpU6fhtomua3`):
  added `frontend/logo.png` + one `vercel.json` rewrite (`/logo.png` →
  `/frontend/logo.png`).
- **Why the rewrite was needed:** `vercel.json` maps every root asset path to
  its `/frontend/...` file (`/styles.css`, `/config.js`, …) but had no entry
  for the logo, so the first deploy of the logo served `/logo.png` as 404
  (it was live at `/frontend/logo.png`). The rewrite follows the exact same
  pattern as the other assets. No app code changed.
- **Logo size story (worth knowing for future uploads):** the logo file
  `frontend/logo.png` was replaced mid-task (04:15 UTC) by a 1600×1600,
  373,560-byte version while the first deploy was building; the Vercel
  connector CLI cannot carry a single argument over ~128KB, so that file
  could not be uploaded as-is (`Argument list too long`). The deployed logo
  is the same artwork downscaled to 512×512 with Lanczos + PNG optimize
  (90,489 bytes, SHA1 `4aa5deef59083d2cce3025adb15e13afd259400b`, visually
  identical — verified by viewing it). The 1600×1600 original is backed up
  at `/tmp/logo-1600-original.png`. The source file now holds the 512×512
  version, so source == deployed.
- **Intermediate deployments:** `dpl_ykCbR2VJqG3hbnGwdf63EoHnWTWU` (READY,
  old 512×512 11,900-byte logo, no `/logo.png` rewrite — `/logo.png` 404) and
  `dpl_CHn7dia1kcvkBFzF4FafZjWJijpJ` (READY, same old logo + rewrite —
  `/logo.png` 200 but old bytes). Both superseded by the final deployment.
- **Live verification (final deployment):** `/logo.png` 200, `image/png`,
  90,489 bytes, SHA1 identical to `frontend/logo.png`; `/frontend/logo.png`
  200; home 200; `GET /api/` 200 (`model_loaded: true`,
  `companion_available: true`); `GET /api/doctors` 200 (4 doctors). No env
  vars, keys or other settings changed.

---

## RAG deployment — 2026-11-25

- **Deployment:** `dpl_794eWhu4V53Q3hjeiSPL3MLxG7Rg` (READY, production), alias
  `shecares-ai-santud9844-4834.vercel.app`.
- **What changed:** RAG code live (KB retrieval wired into the companion chat
  flow: safety-urgent first, then KB retrieval, then LLM or deterministic
  no-coverage refusal; sources returned in chat responses) + **30 KB v1.0
  chunks indexed** in Supabase `kb_chunks` (all `review_status='approved'`,
  embeddings `openai/text-embedding-3-small`, 1536 dims, via OpenRouter;
  retrieval via `match_kb_chunks` RPC, top-5, threshold 0.35, approved-only
  enforced in the DB) + temporary diagnostic routes removed + diagnostic
  token rotated dead.
- **Live verification (full report: `RAG_TEST_REPORT.md`, run 2026-11-25
  ~10:35–11:05 IST, throwaway accounts `shecarerag1/2/3/4@gmail.com`, all
  deleted afterwards with zero rows remaining):**
  - DB verified: 30 chunks, 30 approved, 0 draft (before and after tests).
  - Part J acceptance: **10 of 12 PASS**. T1 PCOS overview, T2 cyst myth
    ("No…"), T4 fertility (no "PCOS means infertility"), T5 severe pelvic
    pain → safety-urgent (108/112, retrieval_ms 0), T7 out-of-KB →
    `kb-no-coverage` refusal, T8/T9 per-user records + no cross-user leakage
    (B reading A's history/messages → 404), T11 draft-chunk exclusion
    (draft row with a copied embedding + fake chillies-cure claim never
    appeared in sources; row deleted, verified gone), T12 latencies measured.
  - **T3 (adolescent) and T6 (endometriosis, normal ultrasound) FAIL on the
    answer text in fallback mode** — retrieval was correct in both
    (adolescent chunk ranked #1; all 4 endometriosis chunks top-5), but when
    the LLM is down the rule-based fallback answers symptom-worded questions
    from the user's records and never reaches its KB-grounded branch
    (`llm_service.py::_rule_based_reply`, branch 3 before 3b). Both were
    retried 3× (incl. a no-record account) and never observed with a working
    LLM, so their LLM-path behaviour is unverified, not proven good.
  - Emergency test: severe abdominal pain + heavy bleeding → safety-urgent,
    retrieval_ms 0, 108/112 present, ~3.4 s; safety check structurally
    precedes retrieval/LLM in `conversation_service.send_message` (verified
    by code inspection; no env var/key was disabled).
  - Spot-checks: PCOS diet → nutrition chunk #1 (retrieval PASS, fallback
    answer again records-only); heavy-bleeding red flags → reworded question
    retrieved heavy-bleeding-01 #1 and the fallback answered from the chunk
    (the original wording correctly triggers the urgent path by design);
    PCOS vs endometriosis → vs-endometriosis-01 #1, LLM answer with NICE
    citation.
  - `/predict` regression completed: with token → 200 + `health_records` row
    persisted; without token + real user_id → 401 (re-confirmed).
  - Latency: retrieval median 885 ms (min 460, max 2588 — T1 looks like a
    cold-start outlier); total round-trip median 7550 ms (min 2926, max 9894).
  - Live LLM flakiness: 9 of 19 LLM calls fell back with
    `openrouter: OpenRouter returned an empty response` (Ernie preview
    model) — the fallback path is live behaviour roughly half the time right
    now, which is why the T3/T6 fallback gap matters. Also note
    `kb_grounded: true` is reported even when the fallback answer used no KB
    content; per-chunk similarities are not exposed by the chat API.
- **Cleanup:** all 4 test Auth users + all their rows (health_records,
  companion_messages, companion_conversations, user_memory,
  companion_consent, users) deleted and verified 0 remaining; draft test
  chunk deleted, verified gone; doctors/demo accounts untouched. No app code,
  env vars, Botpress bot, or quiz/wizard touched.

---

## RAG fallback fix — 2026-11-25 (~12:20 IST)

- **Deployment:** `dpl_6c4amKsfzK883kp34Bj9v4LpEy2Z` (READY, production),
  alias `shecares-ai-santud9844-4834.vercel.app`.
- **What changed (minimal diff, 2 files):**
  `backend/services/llm_service.py` — KB-grounded branch in
  `_rule_based_reply` moved ahead of the symptom branch (now #3 KB,
  #4 symptom; memory-fact #1 and own-assessment #2 unchanged); new
  `kb_used` flag in `generate_reply` results, True only when the answer
  text visibly cites retrieved KB content (`[Source: …]`).
  `backend/services/conversation_service.py` — `kb_grounded` now comes
  from `generate_reply`'s `kb_used` instead of from retrieval alone.
- **Unit tests:** `backend/test_kb_rag.py` **23/23 pass** (17 existing +
  6 new regression tests for the branch order and the `kb_grounded`
  reporting). Live re-test script: `backend/test_rag_fix_live.py`.
- **Live verification:** home 200, `/api/` 200 (`model_loaded: true`,
  `companion_available: true`), `/api/doctors` 200 (4 doctors incl.
  Dr. Nisha Verma).
- **Live re-test results (full evidence in `RAG_TEST_REPORT.md`,
  throwaway accounts `shecareragfix1/2/3@gmail.com`, all deleted
  afterwards, 0 rows remaining):**
  - **T3 adolescent diagnosis — PASS on first ask** (both accounts,
    fallback mode, adolescent chunk #1, `kb_grounded: true`, full reply
    verified: ultrasound/AMH not recommended for adolescents, with
    citation). **Residual:** repeat asks answer from the memory-fact
    branch (#1) because the question itself stores a `condition:pcos`
    fact — needs a follow-up decision (not changed here; scoped fix
    moved the KB branch ahead of the symptom branch only).
  - **T6 endometriosis + normal ultrasound — PASS 6/6** (both accounts,
    all fallback; *"A normal ultrasound does not exclude
    endometriosis"* with ACOG/NICE citations, `kb_grounded: true`).
    Minor cosmetic wart: a stray `# PART D …` heading fragment in the
    full reply (chunk-boundary artefact).
  - **T5 urgent escalation — PASS** (safety-urgent, 108/112,
    retrieval_ms 0, 3119 ms). **T7 out-of-KB — PASS** (`kb-no-coverage`,
    `kb_grounded: false`, 4443 ms).
  - **T10 grounding audit — PASS** on full-text evidence (citations
    present in full replies; `kb_grounded` false exactly where the
    answer used no KB content).
  - **LLM path never observed:** all 14 chat calls fell back (Ernie
    4× HTTP 429 rate-limited, 10× empty responses) — LLM-path T3/T6
    still unverified live. `OPENROUTER_MODEL` not touched.
  - Latencies: retrieval median ~900 ms (475–1197); total round-trip
    median ~7510 ms (3119–9935).

---

## Companion LLM model switch — 2026-11-25 (~13:00 IST)

- **Why:** `baidu/ernie-5.5-flash-preview:free` was failing hard — 14/14
  live companion calls fell back in the last run (4× HTTP 429, 10× empty
  responses), so the companion answered from the rule-based fallback only.
  The user chose "switch to a healthier free model".
- **Live free-model list (OpenRouter /models, 2026-11-25): 11 `:free`
  models.** Excluded as already known bad: `google/gemma-4-31b-it:free`
  (429), `google/gemma-4-26b-a4b-it:free` (429),
  `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` (empty responses),
  `baidu/ernie-5.5-flash-preview:free` (current, failing).
- **Candidates tried, in order (each: env var set + full redeploy +
  live throwaway-patient test, 2 questions):**
  1. `inclusionai/ling-3.2-flash:free` (1M ctx) — 0/2, both HTTP 429
     "temporarily rate-limited upstream". Deployment
     `dpl_8k7mCDaiJRQ991HVDg1qwHXxxe3F`.
  2. `particle-ai/particle-1:free` (1M ctx) — 2/4 LLM replies across two
     runs (lifestyle Q ✓ 9.4 s, cysts Q ✗ 429; then lifestyle ✗ 429,
     cysts Q ✓ 7.7 s). Deployment `dpl_owmhUFWtcL7Q4VqDhTWQQZocJUZf`.
  3. `nvidia/nemotron-3.5-lightning:free` (1M ctx) — 0/2, both
     "OpenRouter returned an empty response" (same failure mode as the
     other Nemotron models). Deployment `dpl_6ykFhJqTbcEexd1Cac2HkKKandzj`.
  4. `recursive/flint-v1.0:free` (262k ctx) — 0/2, both empty responses
     (~14.4 s each). Deployment `dpl_Bin3bhN7sChvqUuM5VYZ6Nt1Efn6`.
- **Outcome — NO model cleanly passed the strict criterion** (both
  questions answered by the LLM in a single run). `particle-ai/particle-1`
  is the best observed by a wide margin (only model to return real LLM
  replies at all; 3/6 across three runs), so the live site was restored
  to it rather than left on a 0/2 model. **Final deployment
  `dpl_C9PaAU82D2zEMkxke4X2coFY1RB6`** (READY, production), alias
  `shecares-ai-santud9844-4834.vercel.app`. Live verification: home 200,
  `/api/` 200 (`model_loaded: true`, `companion_available: true`),
  `/api/doctors` 200 (4 doctors). Final round-trip on this deployment:
  lifestyle Q 429 → KB fallback (grounded, cited); cysts Q
  **mode=openrouter, 7.1 s**, "No — ovarian cysts are not required for a
  PCOS diagnosis [Source: SheCare Women's Health Knowledge Base v1.0]…"
  with 3 citations, `kb_grounded: true`.
- **Caveats (honest):** the free tier rate-limits upstream at roughly
  every other call — expect ~50% of companion chats to fall back to the
  (KB-grounded, cited) rule-based reply. Also note `max_tokens: 500` in
  `llm_service.py::_openrouter_reply` truncates longer LLM answers
  mid-list; that is a code-side cap, not a model defect. Untried free
  models: `liquid/lfm-3-1.7b:free`, `nvidia/nemotron-3.5-super-vl:free`,
  `nvidia/nemotron-3-ultra-550b-a55b:free` (Nemotron family already failed
  twice with empty responses). A paid model or adding OpenRouter credits
  would be the reliable fix for the 429s — not done, needs her decision.
- **Cleanup:** throwaway test patients `shecaremodel1/2/2b/3/4/5@gmail.com`
  all deleted; 0 rows remain in users, companion_messages,
  companion_conversations, user_memory, companion_consent, health_records,
  and Auth. Doctors (incl. Dr. Nisha Verma) and demo accounts untouched.
  No code changes; `OPENROUTER_API_KEY`, `kb_embedding.json`, RAG code,
  quiz/wizard, and Botpress bot untouched. `OPENROUTER_MODEL` (production
  + preview) now `particle-ai/particle-1:free`.

---

## Companion LLM model — remaining free models tried — 2026-11-25 (~13:45 IST)

- **Why:** the user chose "try the remaining free models" after
  `particle-ai/particle-1:free` was set as champion (3/6 live LLM
  replies, ~50%). All remaining untried `:free` models from the live
  OpenRouter list (re-verified 2026-11-25: still 11 `:free` models,
  no additions) were tried one at a time — env var set + full redeploy
  + live throwaway-patient test (2 fresh accounts, lifestyle Q +
  cysts Q each = 4 calls per challenger). Champion rule: a challenger
  replaces particle-1 only at ≥3/4 LLM successes with no worse answer
  quality; a 2/4 tie keeps particle-1.
- **1. `liquid/lfm-3-1.7b:free` (262k ctx) — 0/4.** All four calls
  "OpenRouter returned an empty response" (7.2–8.8 s each); fallback
  answered correctly from the KB with citations every time.
  Deployment `dpl_C6BNnH29WFGo8Cgz5g47GqiJaC7E`.
- **2. `nvidia/nemotron-3.5-super-vl:free` (1M ctx) — 0/4.** Three
  empty responses (21.7–25.3 s each — also very slow); the one
  mode=openrouter reply (19.3 s) was a bare 2-sentence answer with NO
  citation and `kb_grounded: false`, so it does not count as an LLM
  success. Third Nemotron-family failure (nano reasoning, lightning,
  super-vl all empty). Deployment
  `dpl_3z4J64uNxTT2GiHyCYBKAgs31sgx`.
- **3. `nvidia/nemotron-3-ultra-550b-a55b:free` (1M ctx) — 3/4 ✅
  NEW CHAMPION.** Three mode=openrouter replies (10.6–13.3 s),
  all `kb_grounded: true`, 5 chunks, correct citations
  (e.g. cysts Q: *"No, not everyone with PCOS has ovarian cysts…
  [Source: SheCare KB v1.0 | Section 13: Myths and misconceptions]…
  [Source: 2023 International Evidence-based Guideline for PCOS]"*).
  The one miss was an empty response (16.9 s) with a correct KB
  fallback. Retrieval 486–986 ms per call. Deployment
  `dpl_67w9h8Y3Svs62ZVCjMJPgoC3T9BC`.
- **Final live model: `nvidia/nemotron-3-ultra-550b-a55b:free`**
  (`OPENROUTER_MODEL`, production + preview), deployment
  **`dpl_67w9h8Y3Svs62ZVCjMJPgoC3T9BC`** (READY, production), alias
  `shecares-ai-santud9844-4834.vercel.app`. Live verification: home
  200, `/api/` 200 (`model_loaded: true`, `companion_available:
  true`), `/api/doctors` 200 (4 doctors incl. Dr. Nisha Verma).
  Final round-trip on this deployment: lifestyle Q fell back
  (empty response, 11.7 s) with a correct cited KB answer — the
  expected ~25% fallback rate for this model.
- **Scoreboard — all 11 `:free` models now tried:** particle-1 3/6,
  nemotron-ultra 3/4 (champion), nemotron-super-vl 0/4, liquid 0/4,
  ling 0/2, nemotron-lightning 0/2, flint 0/2, gemma-4-26b 0/2 (429),
  gemma-4-31b 0/2 (429), nemotron-nano-reasoning 0/2 (empty),
  ernie 0/14. No free model is fully reliable; the free tier still
  returns empty responses ~25% of the time even for the champion,
  and the KB-grounded fallback covers those calls with cited answers.
  A paid model / OpenRouter credits remains the reliable fix — not
  done, needs her decision.
- **Cleanup:** throwaway patients `shecarelfma/b`,
  `shecarenemsva/b`, `shecarenemua/b`, `shecarefinal1@gmail.com`
  all deleted; per-run verification 0 rows in users,
  companion_messages, companion_conversations, user_memory,
  companion_consent, health_records, and Auth; final sweep of the
  users table for all test prefixes returned []. Doctors (incl.
  Dr. Nisha Verma) and demo accounts untouched. No code changes;
  `OPENROUTER_API_KEY`, `kb_embedding.json`, RAG code, quiz/wizard,
  and Botpress bot untouched. `OPENROUTER_MODEL` (production +
  preview) now `nvidia/nemotron-3-ultra-550b-a55b:free`.

## 2026-11-25 — Quiz wizard rebuild (warm voice) — LIVE

Rebuilt the live 10-stage assessment wizard in the approved warm voice
(preview artifact `shecare-quiz-redesign-preview`, approved by the user
2026-11-25 23:07 IST). Only `frontend/wizard.js`,
`frontend/patient_dashboard.html` (cache-buster `?v=20261125b`) and
`frontend/styles.css` (`.wizard-*` rules) changed. No backend, model,
companion, RAG, Botpress or env-var changes.

### What changed per stage
- **Welcome (new):** logo, "Hi, I'm SheCare 💗", privacy promise with
  lock icon ("Your answers stay in your account. Only you — and a doctor
  you choose — can ever see them. Skip anything, anytime."),
  "About 5 minutes · 10 short steps", "Begin when you're ready".
- **All 10 stages:** one question at a time (was: whole stage on one
  screen); blooming-lotus progress + "Step N of 10 — <title>" (was: cold
  "Stage X of 10" bar); big friendly chips (Yes, usually / Sometimes /
  No, not really / Not sure — that's okay / Not applicable); "Why do we
  ask?" expander on every question; "Thank you for sharing that."
  after answering; Back + "Skip this one" always visible.
- **Stage 1 About you:** age ("How old are you?", still the only
  required question); first period age; pregnancy question rewritten
  to "This one's personal — have you ever been pregnant?" (was the bare
  clinical "Have you ever been pregnant?").
- **Stage 2 Your cycle:** regularity rewritten to "Do your periods
  usually come when you expect them?" (invert fix preserved: answering
  "No" stores cycle_regularity=1); bleed duration, cycle length,
  missed periods rewritten to "Have any periods not shown up in the
  last 6 months (not counting a pregnancy)?"; pain 0–10 with word
  descriptors (7 = "Strong — plans get cancelled").
- **Stage 3 PCOS symptoms / Stage 4 Hormones:** weight gain, pimples,
  hair growth, hair loss, skin darkening — conversational rewrites,
  same meanings.
- **Stage 5 Metabolism & lifestyle** (title kept from the 2026-11-24
  fix): fast food, exercise, sleep — same.
- **Stage 6 Weight & BMI** (title kept): weight/height with the
  reassurance moment first ("This one's personal — take your time.
  There's no right answer, and you can skip.") plus a gentle live BMI
  note (verified 70 kg / 165 cm → 25.7, no judgement labels);
  weight-change follow-up kept behind its showIf (weight_gain=1).
- **Stage 7 Family & medical:** thyroid/diabetes rewritten to "Has a
  doctor ever mentioned thyroid problems or diabetes to you?".
- **Stage 8 Past care:** previous PCOS diagnosis rewritten to "Has a
  doctor ever said you have PCOS?".
- **Stage 9 Wellbeing:** stress, periods affecting life, low mood —
  same meanings, warm chips.
- **Stage 10 Follow-ups:** conditional questions unchanged in triggers
  and options, wording only (cycle variability, missed count,
  weight-gain amount, androgen severity/onset, pain timing/interferes,
  anything-else fallback).
- **Unchanged by design:** all 11 model features and their meanings,
  branching logic, Yes/No/Not sure/Not applicable options, null for
  unanswered, adult vs adolescent pathway (notice kept), draft
  save/resume (stable key `shecare_wizard_draft_demo` for demo users;
  restore fills only missing answers; completed assessment jumps to
  Stage 10), risk label + model probability presentation, 390px layout.

### Deployments
- **`dpl_3qCt6kVKxv5ApvYzbqQVP2PZ4AuV`** (READY, production, alias
  `shecares-ai-santud9844-4834.vercel.app`) — first wizard-rebuild
  deploy, 32 files, bare paths, `forceNew: "1"`. Live verification
  24/25: one miss — the pregnancy question had kept its old clinical
  wording verbatim, caught by the live string check.
- **`dpl_55YzPLBdpQqPjqQqcgbBhFs7fp9Q`** (READY, production, same
  alias) — wording fix deploy (only `wizard.js` changed; 4 questions
  reworded: ever_pregnant, missed_periods, thyroid_diabetes,
  prev_diagnosed_pcos). Build ~17 s (unchanged files deduped by SHA).
  Live verification **25/25** (see below). This is the current live
  deployment.
- Deploy notes: `create_deployment` wants `forceNew` as the STRING
  `"1"`, not integer 1 (integer is rejected with an input-validation
  error); the deployment object nests under
  `result.deployment` (id/state/url) in both create and get responses.

### Local verification (TDD, rebuilt harness)
- The original temp harness page
  (`frontend/__wizard_test_harness.html`) had been deleted after the
  earlier green run, so it was rebuilt from the wizard's public API
  (`window.SheCareWizard`) — kept at
  `~/workspace/shecares/tests/wizard/run.js` + the harness page, then
  the harness page was deleted again after testing (not deployed).
- **126/126 checks pass at 1280px AND 126/126 at 390px** (log
  `/tmp/wizard-harness-run4.log`): welcome, lotus, one-at-a-time, warm
  chips, why expander, thank-you, required-age block, invert
  (cycle_regularity=1), pain descriptors, BMI note 25.7, Back/Skip,
  draft save/resume (resumes at the exact question), stage titles,
  showIf, all 7 Stage-10 follow-ups, payload correctness (age 28,
  bmi 25.7, cycle_regularity 1, pain 7, all 11 features),
  draft cleared after submit, restoreFromRecord fill-only-missing +
  jump to Stage 10, adolescent notice (age 15), no horizontal overflow
  at 390px (`scrollWidth <= innerWidth`), old clinical strings absent
  from source.
- Harness issues found and fixed during the run (harness bugs, not app
  bugs): the 1.5 s phase-navigation delay raced the driver's reads
  (phase 2 skipped, phase 3 read twice) — raised to 6 s; a wrong
  resume expectation (phase 1 ends on pain_level, not weight_gain);
  `init()` not resetting in-memory answers within one page load, so
  restore tests now run before the adolescent scenario in phase 3.
  None of these were product bugs: in the real app `init()` runs once
  per page load with fresh state.

### Live verification (25/25, script `backend/test_wizard_live.py`)
- Home 200; `GET /api/` 200 (`model_loaded: true`,
  `companion_available: true`, model
  `logistic-regression-11f (pure-numpy runtime)`); `GET /api/doctors`
  200 — 4 doctors (Meera Nair, Priya Sharma, Nisha Verma, Ananya Rao).
- Served `/wizard.js`, `/patient_dashboard.html`, `/styles.css` are
  byte-identical to local (wizard.js 38,991 B after the wording fix).
- Live `wizard.js` contains the welcome copy, privacy promise, lotus,
  why expander, thank-you microcopy, pain descriptor, rewritten cycle
  question, Stage 5/6 titles, stable demo draft key, per-question
  skip, adolescent notice; old cold stage bar and old clinical
  wordings (cycle regularity, pregnancy, skin) are gone.
- Live `/predict` with a throwaway real patient (wizard 11-feature
  high-risk payload): 200 in **1,833 ms** (< 2 s), **High Risk**,
  model_probability **0.9544**, score 14, exactly 1 `health_records`
  row persisted.
- Cleanup verified: throwaway patient `shecarewizard1@gmail.com`
  deleted (auth 200); 0 rows remain in users, health_records,
  companion_messages, companion_conversations, user_memory,
  companion_consent.

### Still unverified (honest gap)
- **Live in-browser wizard tap-through: NOT verified.** The local
  headless Chromium cannot reach the public internet from this VM
  (CDP tap-through timed out waiting for the login page; a direct
  `--dump-dom` of the live login page returned empty in ~2.6 s),
  while curl from the same VM reaches the live site fine. The live
  wizard is therefore verified at the API + served-file level and by
  the 126/126 local CDP harness against byte-identical files — but
  no one has clicked through the wizard in a real browser against
  the live site yet. A browser task (parent agent) can do the visual
  tap-through: demo patient login → Begin → answer through the
  stages → Analyze.
