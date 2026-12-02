# SheCare AI — Full Codebase Audit

- **Date:** 2026-11-24 (audit run ~20:20 IST)
- **Scope:** `~/workspace/shecares/` — read-only audit. No files were edited, run, built or deployed for this audit, except writing this report. No Supabase Auth users/passwords were touched. No key values are reproduced in this report.
- **Live deployment (from README, not re-verified live in this audit):** https://shecares-ai-santud9844-4834.vercel.app — Vercel project `shecares-ai` (`prj_qjPdqtbZkSwpwSy3eYzr4qjlcCUK`).
- **Supabase project (from `frontend/config.js` / README):** project `shecares-ai`, ref `tdtpiupntjatwvtexqju`, URL `https://tdtpiupntjatwvtexqju.supabase.co`. 6 tables, `reports` bucket public.
- **Method:** plain file viewing + `grep`/`ls`/`md5sum` over the repo (excluding `backend/.venv`). The pickle was **not** executed or loaded in this audit (see §4.1) — its identity is established from `train_model.py`, file hashes, and `app.py`'s loader, not from unpickling it.

## Executive summary — top 5 findings

1. **The spec's "30-feature CalibratedClassifierCV `pcos_model.pkl`" does not exist in this repo.** The only model is `backend/model.pkl`: a plain `GradientBoostingClassifier` (100 trees) trained by `backend/train_model.py` on **800 simulated rows with 8 features**, whose labels are derived from a rule score. It is byte-identical (same md5) to `backend/model_old_simulated.pkl`, the file the README says was discarded. No `pcos_model.pkl`, no pipeline, no scaler/imputer, no calibration anywhere in the repo (grep over all non-venv source). See §4.
2. **The real Kaggle PCOS dataset is already in the repo and completely unused by the model.** `backend/data/PCOS_data.csv` / `PCOS_data_without_infertility.xlsx` (541 real patients, 45 columns, `PCOS (Y/N)` label 177/541, verified in `backend/data/SOURCE.md`) is read only by `backend/baseline_test.py` — a script that needs a running server and has no recorded results file. `train_model.py` never touches it. The redesign's "real model" therefore does not need new data acquisition; it needs training code that actually uses `backend/data/`.
3. **`/predict` is slow by construction, not by model cost.** For a real (non-demo) user, `backend/app.py` `predict()` does a **synchronous Supabase `POST /rest/v1/health_records` (10 s timeout) inside the request, before returning** (`app.py` Step 6), plus a second synchronous path in `/generate-report` (Storage upload + `reports` insert before `send_file`). The model inference itself is a single 8-feature `GradientBoosting.predict` — microseconds. The already-measured numbers supplied with this task — live `/api/predict` warm 0.44–0.80 s, local demo-user (no save) 3–10 ms, local real-user (save) 1.35 s — were **not found anywhere in the repo** (no timing log, no `TRAINING_REPORT.md`; see §2.4), but they are consistent with the code: the ~1.3 s delta is the blocking Supabase write, not the model. On Vercel the model is not even deployed (`model.pkl` excluded; `model_loaded: false`), so live `/predict` is rule-only plus a blocking write.
4. **Auth/isolation is enforced in the frontend and in RLS text, but not in the backend.** Every Flask route that takes an id (`/predict`, `/health/history`, `/health/add`, `/user/upsert`, `/request-doctor`, `/doctor/requests`, `/doctor/respond`, `/messages/send`, `/generate-report`, `/doctor/stats`) trusts the client-supplied id with **no session/JWT verification at all** — there is no auth check anywhere in `backend/app.py`. `/health/history?user_id=<any-uuid>` returns that user's records to anyone who asks; `/user/upsert` lets anyone set any user's `role` (including `doctor`); `/health/add` inserts arbitrary rows. The one exception is `/doctor/patient-reports`, which does check for an accepted consultation. Separately, the backend talks to Supabase with the **anon key** (`HEADERS` in `app.py`, `Authorization: Bearer <anon>`), for which `auth.uid()` is null — so the RLS policies that require `auth.uid() = user_id` cannot pass for backend-originated writes. If backend writes succeed live, something about the live RLS/key setup differs from what the files say; this could not be verified from files alone and must be checked live before the redesign trusts either layer. See §5.5.
5. **Report generation double-saves, and the doctor view misreads booleans.** `/generate-report` already uploads the PDF to Storage and inserts a `reports` row; `patient_dashboard.html` `downloadReport()` then uploads the **same blob again** via `db.js` `uploadPDF()` (different path/timestamp) and inserts a **second** `reports` row via `saveReport()` — every real-user report creates 2 storage objects and 2 rows. And `doctor_dashboard.html` `loadPatientSummary()` renders booleans with `v === 1`, but PostgREST returns JSON booleans (`true`/`false`), so every symptom shows "No" even when the patient answered Yes; its factor-weight table also disagrees with the backend (omits irregular periods — the highest-weighted factor — skin darkening and fast food, and uses weight 1 where the backend uses 2). See §5.3–5.4.

---

## 1. System map

### 1.1 Pages (frontend — static HTML/CSS/JS, no framework)

| Page | File | Purpose |
|---|---|---|
| Entry / redirect | `frontend/index.html` (15 lines) | Meta-refresh + JS redirect to `login.html` only. |
| Login / signup | `frontend/login.html` (413 lines) | Email/password signup + login, Google OAuth, demo logins. Role selector (patient/doctor) on signup only. |
| Patient dashboard | `frontend/patient_dashboard.html` (1,170 lines) | 5 tabs: Symptoms (the 8-input form), History (+ Chart.js risk-trend chart), Reports, Doctors, Messages. Right-hand Risk Analysis panel with gauge. |
| Doctor dashboard | `frontend/doctor_dashboard.html` (843 lines) | Stats bar (Total / Pending / Accepted / High Risk), request list with All/Pending/Accepted/Rejected filters, patient detail (Health Summary + Messages tabs), accept/reject. |
| Shared JS | `frontend/config.js` (34 lines), `frontend/supabaseClient.js` (44 lines), `frontend/db.js` (525 lines), `frontend/styles.css` (660 lines) | Config (Supabase URL + anon key, API base resolution), Supabase-js singleton, all direct Supabase data functions, shared styles. |

CDN loads on every page (render-blocking `<script>` in `<head>`): Tailwind (`cdn.tailwindcss.com`), Supabase JS v2 (`cdn.jsdelivr.net/npm/@supabase/supabase-js@2`); patient page additionally Chart.js; Google Fonts (Playfair Display + DM Sans) with preconnect. No bundler, no local copies, no `defer`/`async`.

`vercel.json` serves the frontend as static rewrites (`/` → `frontend/index.html`, `/login.html`, `/patient_dashboard.html`, `/doctor_dashboard.html`, `/styles.css`, `/config.js`, `/supabaseClient.js`, `/db.js`) and `/api/:path*` → `api/index.py`. `api/index.py` (43 lines) imports `backend/app.py`'s Flask app and strips the leading `/api` prefix so Flask routes match unchanged. `api/requirements.txt` and root `requirements.txt` are the Vercel set: Flask, flask-cors, python-dotenv, joblib, numpy, fpdf2, requests — **no scikit-learn, no google-generativeai** (deliberate: model not deployed, Gemini deferred). `backend/requirements.txt` adds `scikit-learn>=1.3` for local training.

### 1.2 Backend routes — all 15 (from `backend/app.py`, 983 lines; README says "14 routes" — it is 15)

| # | Route | Method | Handler (line) | What it does |
|---|---|---|---|---|
| 1 | `/` | GET | `health_check` (~970) | `{status, app, model_loaded, gemini_ready, supabase_configured}`. |
| 2 | `/user/upsert` | POST | `user_upsert` (~231) | Upserts `{id, email, name, age, role}` into `users` via PostgREST `Prefer: resolution=merge-duplicates`. No auth check. |
| 3 | `/predict` | POST | `predict` (~273) | Rule score (0–14) + optional model `predict`, `risk = max(rule, model)`; fixed percents `[20, 62, 85]`; **synchronously inserts into `health_records`** for non-demo users, then returns JSON. |
| 4 | `/health/history` | GET | `health_history` (~434) | `GET health_records?user_id=eq.<id>&order=created_at.desc`. No auth check. |
| 5 | `/health/add` | POST | `health_add` (~451) | Passes the request body straight to `supabase_post("health_records", data)`. No validation, no auth check. |
| 6 | `/doctors` | GET | `get_doctors` (~468) | `doctors` where `available=true`, order rating desc; optional `?specialization=`. Falls back to `users` with `role=doctor` with fabricated placeholder fields if empty. |
| 7 | `/request-doctor` | POST | `request_doctor` (~507) | Inserts `{patient_id, doctor_id, status: pending}` into `consultations`. No auth check; no duplicate handling (relies on DB unique constraint, whose error surfaces as 500). |
| 8 | `/patient/consultation` | GET | `patient_consultation` (~534) | Latest consultation for `?patient_id=` + doctor profile lookup (doctors table, fallback users). No auth check. |
| 9 | `/doctor/requests` | GET | `doctor_requests` (~568) | All consultations for `?doctor_id=`, enriched per-row with a separate `users` lookup per patient (N+1 queries). No auth check. |
| 10 | `/doctor/respond` | POST | `doctor_respond` (~606) | PATCH `consultations` by `request_id` to `accepted`/`rejected`. No check the caller is that doctor. |
| 11 | `/messages/send` | POST | `send_message` (~632) | Inserts `{sender_id, consultation_id, content}` into `messages`. Requires `consultation_id`; does **not** verify sender is a participant or that the consultation is accepted. |
| 12 | `/messages` | GET | `get_messages` (~663) | Messages for `?consultation_id=`, oldest first. No participant check. |
| 13 | `/generate-report` | POST | `generate_report` (~688) | Builds PDF with fpdf2, uploads to Storage bucket `reports` (non-demo), inserts `reports` row (non-demo), returns the PDF as a download (+ `X-PDF-URL` header when uploaded). Failures of upload/insert do not block the download. |
| 14 | `/doctor/stats` | GET | `doctor_stats` (~910) | Counts consultations for `?doctor_id=`: accepted → `total_patients`, pending → `pending_requests`, total. No auth check. |
| 15 | `/doctor/patient-reports` | GET | `doctor_patient_reports` (~935) | **Only route with an authorisation check:** verifies an `accepted` consultation exists for (`doctor_id`, `patient_id`) before returning that patient's `reports`; otherwise 403. |

Helpers in `app.py`: `supabase_get` / `supabase_post` / `supabase_patch` (plain `requests` calls to `SUPABASE_URL/rest/v1/<table>` with the anon-key `HEADERS`, 10 s timeout; failures return `[]` / a 503 stand-in and are mostly swallowed), `upload_to_supabase_storage` (30 s timeout), `ascii_safe` (strips non-Latin-1 chars for Helvetica PDF), `generate_ai_explanation` (dead unless `GEMINI_API_KEY` is set — it is not on Vercel per README). Model is loaded once at import (`joblib.load("backend/model.pkl")`, falls back to rule-only). `CORS(app, origins="*")` with `supports_credentials=True`. `debug=False`; secret key from env, ephemeral random key with a warning if unset.

### 1.3 Supabase schema (`backend/supabase_schema.sql`, 338 lines) — 6 tables

| Table | Key columns | Notes |
|---|---|---|
| `users` | `id UUID PK → auth.users(id)`, `name`, `email UNIQUE`, `role CHECK(patient, doctor) DEFAULT patient`, `age INTEGER`, `created_at` | `handle_new_user()` trigger on `auth.users` insert auto-creates a profile from `raw_user_meta_data` (`full_name`, `role`); **age is not copied** (see §5.5). |
| `doctors` | `id UUID PK → users(id)`, `name NOT NULL`, `specialization DEFAULT 'Gynecologist'`, `location`, `rating NUMERIC(3,1) 0–5 DEFAULT 4.5`, `bio`, `available DEFAULT TRUE` | Extended profile; a doctor must exist in both `users` and `doctors` to appear with real data. |
| `health_records` | `id UUID PK`, `user_id → users(id)`, `cycle_length INT`, `pain_level INT CHECK 1–10`, 6 booleans (`irregular_periods`, `weight_gain`, `acne`, `hair_growth`, `skin_darkening`, `fast_food`), `symptoms JSONB`, `risk INT CHECK 0–2`, `score INT`, `risk_label TEXT`, `risk_percent INT`, `reasons TEXT[]`, `suggestion TEXT`, `created_at` | One row per analysis (for real users). Only the 8 questionnaire inputs are stored — nothing else. |
| `reports` | `id UUID PK`, `user_id → users(id)`, `risk_level TEXT`, `risk_score INT`, `summary TEXT`, `pdf_url TEXT`, `created_at` | One row per generated PDF (in practice two — see §5.4). |
| `consultations` | `id UUID PK`, `patient_id → users(id)`, `doctor_id → users(id)`, `status CHECK(pending, accepted, rejected, completed) DEFAULT pending`, `notes TEXT`, `created_at`, `updated_at` (trigger), `UNIQUE(patient_id, doctor_id)` | One consultation per patient–doctor pair, ever (unique pair, no status scope — a rejected pair cannot re-request without a DB delete). |
| `messages` | `id UUID PK`, `consultation_id → consultations(id)`, `sender_id → users(id)`, `content TEXT NOT NULL`, `read BOOLEAN DEFAULT FALSE`, `created_at` | Consultation-only chat. `read` is never set/updated anywhere in the codebase. |

**RLS (all 6 tables `ENABLE ROW LEVEL SECURITY`):** users — self SELECT/UPDATE, doctors visible to all; doctors — SELECT to `anon, authenticated` (public directory), UPDATE self; health_records — SELECT/INSERT own (`auth.uid() = user_id`), doctors SELECT via accepted consultation; reports — same pattern as health_records; consultations — patient/doctor self SELECT, patient INSERT (`auth.uid() = patient_id`), doctor UPDATE (`auth.uid() = doctor_id`); messages — SELECT/INSERT only for consultation participants, INSERT additionally requires `status = 'accepted'` and `auth.uid() = sender_id`. Realtime publication includes `messages` + `consultations`. Storage: bucket `reports`, **public** (`public=true`); upload policy requires authenticated + first folder segment = `auth.uid()`; read policy allows anyone (`bucket_id = 'reports'`) — any PDF URL is public to anyone who has/guesses it (paths are `<user_id>/shecare_report_<id>.pdf` or `<user_id>/report_<timestamp>.pdf`, i.e. guessable from a user id).

**Critical RLS caveat (see §5.5):** these policies only bind when the caller presents a real user JWT. The Flask backend presents the **anon key** for every DB call, so `auth.uid()` is null for backend calls; the frontend's direct Supabase calls do carry the session JWT. The two paths therefore have different effective permissions, and the files alone cannot prove which one the live database enforces for backend writes.

### 1.4 Auth flows

- **Email/password signup** (`login.html` `handleSignup`): `sb.auth.signUp({email, password, options.data: {full_name, age, role}})` → trigger creates `users` row (without age) → if a session is returned immediately, `db.js` `upsertUser()` upserts `{id, email, name, role}` (also without age) and redirects by role; if email confirmation is required, only a toast is shown and no upsert happens (profile relies on the trigger). Password min 6 chars (client-side only; Supabase default also 6). Age 10–65 client-side only.
- **Email/password login** (`handleLogin`): `signInWithPassword` → `redirectByRole()` reads `users.role` via Supabase and redirects to the matching dashboard; any role-fetch error silently defaults to the patient dashboard.
- **Google OAuth** (`loginWithGoogle`): `signInWithOAuth({provider: 'google', redirectTo: <origin>/patient_dashboard.html})` — always the patient dashboard, even for doctors; no `role`/`full_name` metadata is passed, so the trigger defaults role to `patient`. No `upsertUser` call on the OAuth return path. **Open item from memory:** Supabase Auth Site URL / redirect allowlist still needs setting to the Vercel URL in the dashboard, or OAuth/email-confirmation links redirect wrong.
- **Demo logins** (`demoPatientLogin` / `demoDoctorLogin` / `demoFallback`): no Supabase call at all — writes a fabricated user (`id: 'demo-patient-<Date.now()>'` / `'demo-doctor-<Date.now()>'`, `isDemo: true`) to `localStorage 'shecare_user'` and redirects. Every demo login gets a **fresh timestamped id**, so demo users never match seeded doctors, never have history, and share one localStorage last-result key (`shecare_last_result_demo`, see §5.5). Demo mode also applies when Supabase is unconfigured (`getSupabase()` returns null → `demoFallback`).
- **Session guard:** both dashboards first try `sb.auth.getSession()` → `getUserData()` → role guard (doctor → doctor dashboard, patient → patient dashboard, mismatch redirects); on any failure they fall back to trusting `localStorage 'shecare_user'` JSON with no verification. `logout()` signs out of Supabase (best-effort) and clears localStorage.
- **Backend auth: none.** No route reads an `Authorization` header, validates a JWT, or checks `auth.uid()`. The backend trusts `user_id` / `patient_id` / `doctor_id` / `sender_id` from the JSON body or query string.

### 1.5 How frontend ↔ backend ↔ Supabase connect

Two parallel data paths exist for almost everything, and they disagree:

```
Browser ──(a) Supabase JS (anon key + session JWT, RLS applies)──▶ Supabase PostgREST / Storage / Realtime
        └─(b) fetch(API_BASE) ──▶ Flask (Vercel /api/*, or localhost:5000)
                                     └─▶ Supabase PostgREST with ANON key only (no user JWT)
                                          (model.pkl loaded at import — except on Vercel, where it is absent)
```

`API_BASE` resolution (`config.js`): `window.SHECARE_API_BASE` → `?api=` query param → `localStorage 'shecare_api_base'` → localhost `http://localhost:5000`, or `/api` on any non-localhost host. Real users: `/predict` and `/generate-report` go via (b); history/reports/doctors/consultation/messages go via (a) first with (b) as fallback; demo users: everything goes via (b) (because (a) would fail RLS/identity for a fabricated id). The doctor dashboard's patient summary and high-risk count go via (b) (`/health/history`) even for real doctors. See §5.1 for the full call matrix.

---

## 2. Why analysis feels slow

All causes below are read from code, not guessed. No new timing measurement was run for this audit (read-only task; no server started, no live calls made).

### 2.1 The dominant cause: a synchronous Supabase write inside `/predict` (P0)

`backend/app.py` `predict()`, Step 6: for every non-demo user, the handler builds the `health_records` row and calls `supabase_post("health_records", record)` — a blocking `requests.post` with `timeout=10` — **and awaits it before `return jsonify(...)`**. The response cannot go out until Supabase answers (or times out). The comment says "Save failure must not fail the prediction itself", but the failure only doesn't fail it — the latency is still paid on every call. Inference is one `model.predict` on 8 numbers (or skipped entirely on Vercel); the write is the request.

Same pattern in `/generate-report` (`app.py` ~688–909): Storage upload (`timeout=30`) **then** `reports` insert, both awaited before `send_file`. And in the frontend, `downloadReport()` adds two more sequential awaits after the PDF returns (`uploadPDF` then `saveReport`, §5.4), so report download is four sequential writes end-to-end.

### 2.2 Vercel cold start + import-time work

`api/index.py` imports `backend/app.py` at function cold start, which at import time: loads dotenv, builds the Flask app, `joblib.load`s `model.pkl` (393 KB — locally; absent on Vercel, where the `os.path.exists` branch just logs), optionally imports `google.generativeai` only if a key is set, and imports `numpy`, `requests`, `fpdf`. `vercel.json` sets `maxDuration: 60` for `api/index.py`. A cold function therefore pays Python + Flask + dependency import before the first line of route code runs; a warm function pays only the route. The frontend cannot distinguish cold from slow — both look like a hung "Analyzing…" spinner (the button is disabled with a spinner, no progress, no timeout on `fetch`).

### 2.3 Duplicate / redundant calls on the patient dashboard

- **Page load (`restoreLastResult`, `patient_dashboard.html` ~401–460):** real users fetch `getHealthHistory()` (Supabase) and, if empty, immediately `fetch(/health/history)` (Flask → Supabase again) — two round-trips for the same row before the user does anything.
- **History tab (`loadHistory`, ~735–790):** `getHealthHistory()` then, if empty, `fetch(/health/history)` again; plus a full Chart.js render.
- **Doctors tab:** `getDoctors()` (Supabase) then, if empty, `fetch(/doctors)` (Flask → Supabase again).
- **Messages:** Realtime subscription **plus** a 3-second `setInterval` poll (`startRealtimeChat`) that re-fetches all messages and re-renders when the count grows; doctor side polls every 2.5 s (`switchDTab`). Polling keeps firing even when the tab is idle.
- **Doctor dashboard (`updateHighRiskCount`, ~760–790):** one `fetch(/health/history?user_id=…)` **per accepted patient, in parallel** (`Promise.all`) — N round-trips on every request-list load; `loadPatientSummary` fetches history again per selected patient, and `getReports(patientId)` again for the report link.
- **Doctor requests (`doctor_requests`, `app.py` ~568):** N+1 — one `users` lookup per consultation row, sequential `await`s in a loop.

### 2.4 The numbers in the task brief — not found in the repo

The brief cites: live `/api/predict` warm 0.44–0.80 s; local demo-user (no save) 3–10 ms; local real-user (save) 1.35 s. **None of these figures appears in the repo.** Grep over all non-venv source found no timing log, no benchmark file, and no `TRAINING_REPORT.md` (which `backend/data/SOURCE.md:50` cites — the file does not exist in the repo). The only timing instrumentation is `patient_dashboard.html` `renderResult()` logging `[Predict] ⚡ <ms>` to the browser console (`window.predictionStart` set in `submitPrediction`), which measures end-to-end fetch time including network, not server time. The figures are nevertheless consistent with the code: demo ≈ inference-only (3–10 ms local), real ≈ inference + one blocking Supabase round-trip (~1.3 s local), live warm ≈ the same plus Vercel/Internet overhead (0.44–0.80 s). Fixing §2.1 (respond first, persist after / asynchronously) is the single highest-leverage change; no model optimisation is needed to get there.

### 2.5 Frontend weight

Three render-blocking CDN scripts + two Google Fonts on every page, Tailwind via the runtime CDN compiler (`cdn.tailwindcss.com` compiles in-browser). No caching headers are set by the app itself (Vercel defaults apply). This affects first paint, not `/predict` latency, but it is part of why the app "feels slow" on first load, especially on mobile data.

---

## 3. Why the assessment asks too few questions

### 3.1 The current 8 inputs

`patient_dashboard.html` Symptoms tab + `app.py` `predict()` accept exactly:

| # | Input | UI control | Backend field | Notes |
|---|---|---|---|---|
| 1 | Cycle length (days) | `<select>` 21/24/28/30/35/40/45/50+ (empty default) | `cycle_length` (int, default 28) | Only input with any validation (empty → toast, no submit). Values are coarse buckets; anything between (e.g. 32, 38) cannot be entered. |
| 2 | Pain level | Range slider 1–10, default **5** | `pain_level` (int, default 1) | Default 5 is not neutral: it pre-fills "moderate pain" before the user touches anything, and there is no "no pain / not applicable" option. |
| 3 | Irregular periods | Toggle chip | `irregular_periods` (0/1) | Unselected = 0 = "No". |
| 4 | Weight gain | Toggle chip | `weight_gain` (0/1) | Same. |
| 5 | Acne | Toggle chip | `acne` (0/1) | Same. |
| 6 | Excessive hair growth | Toggle chip | `hair_growth` (0/1) | Same. |
| 7 | Skin darkening | Toggle chip | `skin_darkening` (0/1) | Same. |
| 8 | Regular fast food | Toggle chip | `fast_food` (0/1) | Same. |

There is no "not sure / skip" state: **an unanswered question is silently recorded as 0 ("No")**, and the form has no per-question required/optional distinction except cycle length. There is no free-text, no dates, no numbers beyond the two above. The entire assessment is one screen, no branching, no follow-ups — a user with irregular cycles gets no further questions about frequency, duration, or missed periods, and a user with none of the six chips gets a "Low Risk" result from a near-empty form.

### 3.2 What is missing — grounded in the repo's own dataset

`backend/data/SOURCE.md` lists the 45 columns of the real PCOS dataset; the current 8 inputs cover only ~7 of them (and one, pain, does not exist in the dataset at all). Columns present in the data but **never asked** and **never used by the model**:

- **Age** (asked at signup, then lost — see §5.5 — and never sent to `/predict`), **Weight / Height / BMI**, **Hair loss (Y/N)** (distinct from hair growth), **Regular exercise (Y/N)**, **BP systolic/diastolic**, **Hb**, **Pulse rate**.
- **Cycle (R/I)** regularity as its own question (currently proxied by the chip + the >35-day cycle-length rule), **bleed duration** ("Cycle length (days)" 0–12 in the dataset — the SOURCE.md warning is explicit: this is bleed duration, not inter-period length, and must not be fed raw as `cycle_length`), **Marriage status (yrs)**, **Pregnant (Y/N)**, **No. of abortions**.
- Lab/ultrasound columns the SOURCE.md says are deliberately not used by a questionnaire model (FSH, LH, FSH/LH, TSH, AMH, PRL, Vit D3, PRG, RBS, beta-HCG, follicle counts/sizes, endometrium, waist/hip) — correctly excluded from a self-report form, but they define the ceiling of what a questionnaire-only screen can claim.

Beyond the dataset, a PCOS screen that wants to be more than the current 8 needs (as questionnaire items, not diagnoses): period frequency / missed periods in the last 6–12 months, date of last period, cycle variability, amount/duration of bleeding, acne severity/location and onset, hirsutism location, hair thinning, weight change (how much, over how long), diet/exercise/sleep/stress, family history of PCOS/diabetes, prior diagnosis or medication, fertility/pregnancy history, and — for the app's stated endometriosis scope (README claims "PCOS & Endometriosis" detection) — **nothing at all**: no dysmenorrhea character, no pain timing (during/before/between periods), no bowel/bladder symptoms, no pain during intercourse, no fatigue. Endometriosis is promised in the README and pitch deck and implemented nowhere: no input, no route, no model branch, no report section.

### 3.3 Consequence for the redesign

The adaptive questionnaire (spec §1) should branch on the answers that matter most — irregularity first (the dataset's strongest questionnaire predictor, r = 0.40 per SOURCE.md), then weight/BMI, androgen signs (acne, hirsutism, hair loss), and metabolic/diet/exercise — and must distinguish "No" from "Not answered / don't know" (currently impossible: both are 0). Every new question needs a defined mapping to a model feature and a `health_records` column, or it is decoration; §5.2 lists the mappings that already disagree.

---

## 4. Model audit

### 4.1 CORRECTION — the spec's model does not exist

The spec mentions an existing "`pcos_model.pkl`, its 30 features, preprocessing pipeline and CalibratedClassifierCV". **None of that exists in this repo.** Verified by:

- `ls backend/`: the only model files are `backend/model.pkl` and `backend/model_old_simulated.pkl` (both 393 KB; see below). No `pcos_model.pkl` anywhere (including `api/`, repo root, `backend/data/`).
- Grep over all non-venv source for `pcos_model`, `CalibratedClassifier`, `calibrat`, `Pipeline`, `StandardScaler`, `30 features` / `n_features`: **zero hits** outside `sklearn`'s own vendored test files in `backend/.venv`.
- `backend/train_model.py` (the stated source of `model.pkl`) builds a bare `GradientBoostingClassifier`, no pipeline, no preprocessing, no calibration.
- `app.py` loads the model with plain `joblib.load` and calls only `.predict()` — never `.predict_proba()`, never any transformer.

**What was not verified by loading:** this audit did not execute or unpickle `model.pkl` (a pickle can run code on load, and the task's read-only constraint plus the runtime's execution-risk handling for repo content rule it out here). `n_features_in_`, `classes_` and the estimator type were therefore **not** read off the live object. They are established from `train_model.py` + the loader code, and should be confirmed once, in an isolated environment, during the redesign (P0, §7) before any retraining decision is finalised.

### 4.2 What is actually there

| Item | Fact (source) |
|---|---|
| File | `backend/model.pkl`, 401,657 bytes, dated 2026-11-24 13:47. `backend/model_old_simulated.pkl`, same size, same date 14:49, **identical md5 `79de0bffa4c1fdad253300c6bb89e0cc`** — the "old pickle" the README (§"What was fixed", item 12) says was NOT copied is present and byte-identical to the live model. |
| Type | `sklearn.ensemble.GradientBoostingClassifier(n_estimators=100, learning_rate=0.1, random_state=42)` (`train_model.py:58–61`). No pipeline, no scaler, no imputer, no calibration. |
| Features (8, in order) | `cycle_length, pain_level, irregular_periods, weight_gain, acne, hair_growth, skin_darkening, fast_food` (`train_model.py:13–15, 44–47`; `app.py` features array). Raw integers, no scaling, no encoding, no missing-value handling. |
| Training data | **800 simulated rows** (`train_model.py:7–24`): `cycle_length ~ randint(21, 55)`, `pain_level ~ randint(1, 11)`, six Bernoulli(0.5) binaries, `np.random.seed(42)`. No real patients. |
| Labels | Derived from a rule score (`train_model.py:27–42`), **not** from any clinical outcome: `score = 2·(cycle>35) + 2·(pain>6) + 1·weight_gain + 1·acne + 1·hair_growth + 0.5·skin_darkening + 0.5·fast_food + 1·irregular_periods`; `risk = 2 if score ≥ 5, 1 if ≥ 3, else 0`. |
| Evaluation | `train_test_split(0.2, random_state=42)` + `classification_report` printed to stdout at train time; **no metrics file, no saved report, no held-out evaluation against real data**. The split is a test of how well the model imitates the rule on simulated data, not of clinical accuracy. |
| Deployment | **Not deployed.** `api/index.py` header + README: "`model.pkl` is intentionally NOT deployed"; `api/requirements.txt` has no scikit-learn. Live `/predict` runs rule-based only (`model_loaded: false` in the health check). Locally it loads if present. |
| Real data available, unused | `backend/data/PCOS_data.csv` (541 rows, 45 cols, label `PCOS (Y/N)` 177 positive) + `.xlsx` mirror + `SOURCE.md`. `train_model.py` never reads it. `backend/baseline_test.py` is the only consumer: it calls a running `/predict` with the 8 mapped inputs for a stratified n=120 sample + the full n=541, reporting accuracy/precision/recall/F1 at both cut-offs and the score–label correlation — but **no results file exists** and the script requires a manually started server (`PORT=5001`), so there is no recorded baseline number to compare a new model against. `SOURCE.md:50` cites a `TRAINING_REPORT.md` that **does not exist** in the repo. |

### 4.3 The labelling rule in `train_model.py` disagrees with the rule in `app.py`

| | `train_model.py` (labels) | `app.py` `predict()` (live rule) |
|---|---|---|
| weight_gain | 1 | 2 |
| acne | 1 | 2 |
| skin_darkening | 0.5 | 1 |
| fast_food | 0.5 | 1 |
| irregular_periods | 1 | 3 |
| cycle > 35 / pain > 6 | 2 / 2 | 2 / 2 |
| hair_growth | 1 | 1 |
| High band | score ≥ 5 | score ≥ 7 |
| Moderate band | score ≥ 3 | score ≥ 4 |
| Max score | 9 | **14** (but PDF + Gemini prompt + chart say "/13" / max 13 — see §5.3) |

The model was therefore trained to imitate a **different, weaker rule** than the one that ships. A model trained on labels from rule A cannot be validated against rule B, and neither rule has a clinical label behind it.

### 4.4 Does the model add anything over the rule score? No — it can only raise risk

`app.py` Step 3: `risk = max(rule_risk, model_risk)`. The model can never lower a risk the rule assigns; it can only push it up. Since the model was trained on (a variant of) the rule itself, its predictions are a noisy re-expression of the same 8 inputs — it has no information the rule does not have (same features, labels derived from them). Its only practical effect is to occasionally bump a borderline case up a band for reasons no one can explain (no feature importances are surfaced, no probabilities are used). The fixed percents `[20, 62, 85]` are constants indexed by band, not model outputs — a "High Risk 85%" is the same number for every high-risk user regardless of inputs. Removing the model entirely (as Vercel already does) loses nothing measurable; the README says exactly this. Any replacement model must (a) train on the real 541-row dataset, (b) output a calibrated probability that is actually displayed, and (c) be evaluated against the real label with a recorded baseline (rerun `baseline_test.py` and keep its output) before it ships.

### 4.5 Preprocessing / calibration: none

No imputation (missing input → silent default in `app.py`, §5.3), no scaling, no categorical encoding, no outlier handling, no class-imbalance handling (real data is 32.7% positive; simulated data's class balance is whatever the rule produces and is never reported), no calibration (`CalibratedClassifierCV` absent, `predict_proba` never called, no reliability curve, no threshold selection). The dataset quirks documented in `SOURCE.md` — cycle-length semantics (bleed days vs inter-period days), `Cycle(R/I)` coding 2/4/5, `Pimples` ≈ acne, no pain column, 2 missing values — are handled only inside `baseline_test.py`'s mapping, not in any training code.

---

## 5. Integration problems

### 5.1 Disconnected APIs — routes the frontend never calls / calls that bypass the backend

| Backend route | Called by frontend? | Notes |
|---|---|---|
| `POST /user/upsert` | **Never.** | Frontend uses `db.js` `upsertUser()` (direct Supabase upsert) instead. The backend route is dead code, still exposed. |
| `GET /patient/consultation` | **Never.** | Frontend uses `db.js` `getPatientConsultation()` (direct Supabase). |
| `GET /doctor/stats` | **Never.** | Doctor dashboard computes stats locally from `getDoctorConsultations()`; "High Risk" is computed separately by `updateHighRiskCount()` via `/health/history`. |
| `GET /doctor/patient-reports` | **Never.** | Doctor dashboard uses `db.js` `getReports(patientId)` (direct Supabase) instead — bypassing the backend's accepted-consultation check (RLS is the only remaining guard, and only if the session JWT path is used). |
| `GET /messages`, `POST /messages/send` | **Never.** | Frontend uses `db.js` `getMessages()` / `sendMessage()` (direct Supabase + Realtime). |
| `POST /health/add` | **Never.** | No caller anywhere. `db.js` `saveHealthData()` — the function that would use the equivalent Supabase insert — is also **never called** (deliberately, after the double-save fix; it is dead code kept in `db.js`). |
| `GET /doctors` | Fallback only | Real users: `db.js` `getDoctors()` first; Flask only if that returns empty. Demo users: Flask only. |
| `POST /request-doctor` | Demo users only | Real users: `db.js` `createConsultation()` (direct Supabase upsert). |
| `GET /doctor/requests` | Demo doctors only | Real doctors: `db.js` `getDoctorConsultations()` (direct Supabase with a `users!consultations_patient_id_fkey` embed). |
| `POST /doctor/respond` | Demo doctors only | Real doctors: `db.js` `updateConsultationStatus()`. |
| `GET /health/history` | Fallback / doctor-side | Patient: Supabase first, Flask fallback. Doctor: Flask always (`loadPatientSummary`, `updateHighRiskCount`). |
| `POST /predict`, `POST /generate-report` | Yes — the only two routes on the critical path for all users. | |

Net: of 15 routes, 6 are never called by any frontend, 4 more are demo/fallback-only, and the doctor's most sensitive read (patient reports) deliberately bypasses the only backend authorisation check in the app. The backend and the direct-Supabase path are two overlapping systems; a fix in one (e.g. the RLS-aware check in `/doctor/patient-reports`) does not apply to the other.

**Frontend calls to endpoints that do not exist:** none found — every `fetch()` in the two dashboards maps to a real Flask route. But two calls are semantically wrong: demo users call `/health/history?user_id=demo-patient-<ts>` and `/doctor/requests?doctor_id=demo-doctor-<ts>` with ids that can never exist in the DB (harmless — returns `[]` — but it is a live query per page load for no reason), and `patient_dashboard.html` `loadHistory()` calls `/health/history` even for demo users after the Supabase branch is skipped.

### 5.2 Incorrect feature mappings

| Mapping | Problem |
|---|---|
| Frontend chip state → `/predict` | Chips are 0/1 ints; `app.py` does `int(data.get(...))` — consistent. But `pain_level` slider default 5 (frontend) vs backend default 1: a user who never touches the slider sends 5, not 1. |
| `/predict` → `health_records` | Consistent field names; booleans converted with `bool(...)`. The `symptoms` JSONB snapshot stores the raw ints. |
| `health_records` → doctor summary | **Broken booleans:** `doctor_dashboard.html` `boolMap(v) => v === 1 ? Yes : No` — PostgREST returns JSON `true/false`, so `true === 1` is `false` and **every boolean symptom renders "No"** (green) even when Yes. Same class of bug in the weights block (see §5.3). |
| `health_records` → patient restore | `normalizeHistoryRecord()` handles bool/int/string forms correctly (`bool()` helper) — the patient side is fine; the doctor side is not. |
| Dataset → `/predict` (baseline only) | `baseline_test.py` maps `Cycle(R/I)` → `irregular_periods` and derives `cycle_length` as 45 if irregular else 28 (because the dataset's "Cycle length" is bleed duration); `pain_level` is hardcoded 1 for every row (no pain column); `Pimples` → `acne`. Documented in the file, but it means the baseline measures a different input distribution from real users. |
| `users.age` | Asked at signup, passed in `signUp` metadata, **never stored**: the `handle_new_user` trigger copies only name/email/role, and `db.js` `upsertUser()` omits age. `users.age` is therefore NULL for real users; dashboards display `age: undefined` → "—" / "N/A" in reports. The doctor's patient header shows no age for the same reason. |
| Report `risk_score` | `reports.risk_score` is the rule `score`; the PDF prints it as "Rule-Based Score: X / 13" although the max is 14 (§5.3). |
| Consultation `doctor_id` | `consultations.doctor_id → users(id)`, but the doctor profile lives in `doctors(id → users(id))`. `db.js` `getPatientConsultation()` works around this with two lookups and aliases the result as `consultation.doctors` — a naming lie that the patient dashboard then reads as `consultation.doctors?.name`. It works, but only by convention. |

### 5.3 Missing validations and silent defaults

- **`/predict` (`app.py` ~273):** `int(data.get("cycle_length", 28))` etc. — a missing field silently becomes 28/1/0; a non-numeric value (`""`, `"abc"`, `null` → `int(None)` raises) returns a bare 500 with the raw exception text (`{"error": str(e)}`); an out-of-range value (`cycle_length: -5`, `pain_level: 999`) is accepted and scored; a float string is truncated by `int()`. No range checks, no type checks, no required-field check (except that the frontend blocks empty cycle length — the backend does not). **Unanswered = 0** for all six chips: the backend cannot distinguish "No" from "not asked / skipped".
- **`/health/add`:** no validation at all — arbitrary JSON (any `user_id`, any `risk`, any types) is passed to Supabase; a `user_id` that is not a UUID / not in `users` fails only at the FK, surfacing as 500.
- **`/generate-report`:** `int(data.get("risk", 0))` with no range check; `risk` outside 0–2 yields `risk_label "Unknown"` and percent 20; `name`/`age` are free text rendered into the PDF (only `ascii_safe` applied); `reasons`/`explanation` are trusted as lists of dicts — a malformed item raises inside PDF generation → 500 after the user waited.
- **`/user/upsert`, `/request-doctor`, `/doctor/respond`, `/messages/send`:** presence checks only (`user_id`+`email`, `patient_id`+`doctor_id`, `request_id`+valid status, `sender_id`+`content`+`consultation_id`). No format, length, or ownership checks. `content` has no length cap.
- **Frontend:** signup validates name/email/password-length/age client-side only; login validates presence only. `handleSendMessage` blocks empty messages client-side only. The local fallback `computeLocalPrediction()` duplicates the backend rule exactly — including its bands — so a backend outage silently produces a "local estimate" that is labelled only by a small note ("Local estimate — not saved") and is still persisted to localStorage and rendered identically to a server result.
- **Score-max inconsistency:** rule max is 14 (2+2+3+2+2+1+1+1), but the PDF says "Score: X / 13", the Gemini prompt says "(rule score X/13)", and the History chart's y-axis is `max: 13`. A user scoring 14 would exceed the chart and the stated denominator.
- **Doctor summary weights disagree with the backend:** `loadPatientSummary()` recomputes contributions with weights cycle 2, pain 2, weight_gain 1, acne 1, hair_growth 1 — **omitting irregular_periods (backend weight 3, the single largest factor), skin_darkening and fast_food entirely** — so the doctor sees different percentages from the patient's own result panel for the same record. It also uses `rec.risk`/`rec.score` from the record but a hardcoded `riskPercent {0:20, 1:62, 2:85}` and a different suggestion text from `app.py`'s (doctor: "within 2–4 weeks" for moderate; backend: "consider consulting a gynecologist soon").

### 5.4 Report / download / chat flows — broken or half-wired

- **Double-save on every report (real users):** `/generate-report` inserts a `reports` row + uploads to Storage; `patient_dashboard.html` `downloadReport()` (~670–730) then calls `uploadPDF(blob, …)` (second Storage object, path `<user_id>/report_<Date.now()>.pdf` vs backend's `<user_id>/shecare_report_<id>.pdf`) and `saveReport(…)` (second `reports` row, `pdf_url` = the second upload's URL). The Reports tab therefore shows each report twice (same date/score, two rows), and the doctor's "View Official AI Report" link points at the second upload while the backend's `X-PDF-URL` header is ignored by the frontend. The backend row's `pdf_url` and the frontend row's `pdf_url` are different objects.
- **Reports tab staleness:** after download, the Reports tab is only reloaded if it is currently active; otherwise the new (duplicated) rows appear only on next visit/refresh.
- **Report content:** static template — risk label, fixed percent, the 8 symptoms, factor contributions, reasons, one suggestion sentence. No personalisation beyond name/age, no trend (previous scores), no per-factor advice, no cycle history, no doctor notes. The "AI Clinical Narrative (Powered by Gemini)" section never renders (Gemini deferred; `generate_ai_explanation` returns `None`). The PDF is generated with fpdf2/Helvetica, so any non-Latin-1 name/symptom is replaced with `-` by `ascii_safe`.
- **Chat — status gaps:** patient `initMessages()` handles only no-consultation / pending / accepted. A `rejected` or `completed` consultation falls through with no banner and an empty chat box. Doctor side `switchDTab('messages')` does not check status at all: for a pending request the doctor can open the Messages tab and `doctorSendMessage()` will attempt a send (frontend direct insert is then blocked only by the messages RLS INSERT policy requiring `status='accepted'` — an error the UI surfaces as a generic "Error"). Realtime + polling both run; the patient poll re-renders the whole chat whenever the message count grows, and appends optimistically on send, so a message can appear twice if the poll fires before the realtime event (no dedup by id).
- **`read` flag:** `messages.read` is selected but never set to true anywhere; there is no unread indicator, no mark-as-read call, no endpoint for it.
- **Consultation uniqueness:** `UNIQUE(patient_id, doctor_id)` means a rejected consultation permanently blocks re-requesting that doctor (the patient gets a 500 / "Request failed" from the unique violation — `createConsultation` upsert in `db.js` uses `onConflict: 'patient_id,doctor_id'` so it flips the existing row back to `pending`, while the Flask `/request-doctor` plain insert fails; the two paths behave differently on re-request).
- **Doctor "High Risk Patients" stat:** starts at 0, is computed asynchronously by `updateHighRiskCount()` with one `/health/history` call per accepted patient; on any error it silently stays 0. It counts only the latest record's `risk === 2`.
- **Tests reference a missing feature:** `tests/e2e/shecare_flow.spec.js` Test 10 ("What-If Simulation Button", ~334–358) clicks `#btn-simulate` and waits for `#sim-result` — **neither element exists in `patient_dashboard.html`** (grep: zero hits in `frontend/`). That test cannot pass as written. The demo spec (`shecare_demo.spec.js`, 153 lines) drives a two-context patient+doctor journey against `localhost:5500`/`localhost:5000` and asserts chat sync — it is UI-level in demo mode and cannot exercise accepted-consultation chat, since demo users have no consultation.

### 5.5 User-data isolation issues

| Endpoint / path | Issue |
|---|---|
| `GET /health/history?user_id=X` | No auth. Anyone can enumerate user ids and read any patient's full history (cycle, pain, all symptoms, risk, reasons). This is also the exact endpoint the doctor dashboard uses for every patient summary and for the high-risk count. |
| `GET /doctor/requests?doctor_id=X` | No auth. Anyone can list a doctor's patients (names, emails, ages) by passing that doctor's id. |
| `GET /doctor/stats?doctor_id=X`, `GET /doctor/patient-reports?doctor_id=X&patient_id=Y` | Stats: no auth. Patient-reports: the only checked route (accepted consultation required) — but the frontend never calls it, using direct Supabase instead. |
| `POST /user/upsert` | No auth. Anyone can create/overwrite any `users` row, including setting `role: 'doctor'` for themselves (privilege escalation) or changing another user's name/email. |
| `POST /health/add` | No auth, no ownership. Anyone can insert health records for any `user_id`. |
| `POST /predict` (real user) | `user_id` is client-supplied; the record is saved under whatever id was sent. A caller can write records into another user's history (and, via `risk`/`score`, pollute their trend chart and the doctor's view). Demo ids are excluded only by a `startswith("demo-")` string check — any id starting with `demo-` skips the save, and any other string is trusted. |
| `POST /generate-report` | Same: `user_id` client-supplied; PDF + `reports` row are created under that id. |
| `POST /messages/send`, `GET /messages?consultation_id=X` | No participant check in Flask. Anyone who knows/guesses a consultation UUID can read the thread and post as any `sender_id`. |
| `POST /request-doctor`, `POST /doctor/respond` | No auth. Anyone can create consultations for arbitrary patient/doctor pairs, or accept/reject any request by id. |
| Frontend direct Supabase | Correctly relies on RLS + session JWT — **but** the auth guard falls back to trusting `localStorage 'shecare_user'` if the session check throws, and demo users (fabricated ids, `isDemo`) bypass Supabase for reads while still calling Flask endpoints that do not check identity. |
| Demo id collision | `demo-patient-<Date.now()>` is unique per login, but the last-result cache key `shecare_last_result_demo` is shared across all demo patients on the same browser; one demo user's result is shown to the next demo user on reload. |
| Storage URLs | `reports` bucket is public; PDF URLs are guessable (`<user_id>/shecare_report_<safe_id>.pdf`). Anyone with a user id can attempt to fetch that user's report. |
| `config.js` | Contains the Supabase anon key in plaintext in a shipped static file (normal for Supabase anon keys, but it means RLS — not secrecy — is the only data protection, which makes the backend's anon-key usage in §1.3 load-bearing). |
| Secrets in repo | `backend/.env` exists in the working tree (contents not opened or reproduced here, per the task). It must not be committed; no `.gitignore` check was part of this audit — verify separately. |

---

## 6. What works and must be preserved (do not break)

Verified by code reading (and, where stated, by the live E2E notes already in the repo/README — this audit ran nothing live, so "verified" here means the code path is complete and self-consistent, not that it was re-executed):

1. **Demo logins → dashboards.** Demo Patient / Demo Doctor buttons write `localStorage 'shecare_user'` and redirect correctly; role guards redirect doctors/patients to the right dashboard. (Playwright specs cover this.)
2. **Real email/password signup + login + role redirect.** `signUp`/`signInWithPassword` → `redirectByRole()` via `users.role`; session persistence via `supabaseClient.js` (`persistSession`, `autoRefreshToken`, `detectSessionInUrl`).
3. **Analysis → result render (rule path).** `submitPrediction()` → `POST /predict` → gauge, risk label, factor contributions, suggestion; the local rule fallback (`computeLocalPrediction`) renders identically when the backend is down. Last-result restore on reload for both real users (latest `health_records` row) and demo users (localStorage) — the 2026-11-24 persist fix.
4. **History + risk-trend chart.** `loadHistory()` + Chart.js line chart over `score` (y-max 13 — see the denominator bug in §5.3, but the chart itself works).
5. **PDF report download.** `/generate-report` produces a formatted PDF (patient details, risk, symptoms, findings, recommendation, disclaimer) and the browser downloads it; the `reports` row + Storage upload path is complete (even if duplicated, §5.4).
6. **Doctors list + consultation request (real users).** `getDoctors()` → cards → `createConsultation()` upsert; doctor sees requests via `getDoctorConsultations()` with the joined patient embed.
7. **Doctor accept/reject → patient chat unlock.** Status flows pending → accepted; patient Messages tab shows the accepted banner and loads the thread; doctor Messages tab loads on accept. Realtime (`subscribeToMessages` / `subscribeToConsultations`) + polling fallback both exist.
8. **Consultation-only chat model.** No `receiver_id` / `user1`+`user2` paths remain in backend or dashboards; messages are keyed to `consultation_id` only.
9. **No double-save of health records on Analyze.** `/predict` saves once; the frontend deliberately does not call `saveHealthData()` after a prediction (comment in `patient_dashboard.html` ~561).
10. **Health-check + graceful degradation.** `GET /` reports `model_loaded` / `gemini_ready` / `supabase_configured`; with Supabase unconfigured the backend returns empty results instead of crashing; with the model absent it falls back to rule-only. Vercel deployment shape (same-origin `/api`, `maxDuration: 60`, static rewrites) is coherent.
11. **Schema + RLS text.** The 6-table schema, the `handle_new_user` trigger, the `updated_at` trigger, the unique consultation pair, and the RLS policy set are coherent as written (the gap is enforcement at the backend layer, §5.5, not the SQL text). The public `doctors` SELECT policy is what makes the Doctors tab work for logged-out/anon callers.
12. **Real dataset + baseline harness already in the repo.** `backend/data/` (541-row Kaggle PCOS data + SOURCE.md) and `backend/baseline_test.py` are the starting point for the real model — preserve both, and preserve the SOURCE.md warnings (cycle-length semantics, `Pimples`≈acne, no pain column).

---

## 7. Implementation plan (prioritised, mapped to the redesign)

Scope note: this plan is for the redesign's spec §1 (audit + implementation). It assumes the redesign's goals: adaptive questionnaire, real model, fast `/predict`, personalised report, auth/isolation, API tests, E2E tests. Order is by risk/dependency, not by size.

### P0 — must fix before anything else ships

| # | Fix | Maps to | Evidence / location |
|---|---|---|---|
| P0-1 | **Authenticate the backend.** Require a Supabase JWT on every Flask route; verify it (or accept it via PostgREST's `auth.uid()` by forwarding the user's token instead of the anon key) and derive `user_id`/`patient_id`/`doctor_id`/`sender_id` from the token, never from the body. Reject mismatched ids. Start with `/health/history`, `/predict`, `/user/upsert`, `/health/add`, `/messages/*`. | Auth/isolation | §5.5; `app.py` has zero auth checks |
| P0-2 | **Resolve the anon-key vs RLS contradiction live.** Determine whether the live DB actually enforces RLS for backend writes (anon key, `auth.uid()` null) and whether `SUPABASE_KEY` on Vercel is anon or service-role. Do not ship the redesign until the effective permission of each path is measured, not assumed. If the backend must write, give it the service-role key server-side only (never in `config.js`) or forward the user JWT. | Auth/isolation | §1.3, §5.5 |
| P0-3 | **Make `/predict` fast: respond first, persist after.** Return the prediction immediately; persist the `health_records` row asynchronously (background task / queue / fire-and-forget with logging) or from the frontend after the response. Add a server-side timeout budget and a `fetch` timeout + non-blocking UI state on the frontend. Target: warm `/api/predict` well under the current 0.44–0.80 s, dominated by inference, not the write. | Fast `/predict` | §2.1, §2.4 |
| P0-4 | **Replace the model with a real one trained on `backend/data/PCOS_data.csv`.** Train on the 541 real rows (document the feature mapping, especially cycle-length semantics per SOURCE.md), evaluate against the real `PCOS (Y/N)` label, and record the baseline first: run `backend/baseline_test.py` against the current API and save its output, then beat it. Do **not** ship a model whose labels come from the rule. Confirm the live pickle's `n_features_in_`/`classes_` once, in isolation, before discarding it. | Real model | §4 |
| P0-5 | **Remove the spec's phantom model from the plan.** Record explicitly that `pcos_model.pkl` / 30 features / `CalibratedClassifierCV` do not exist; the redesign creates the calibrated model from scratch (or from the real dataset), it does not "keep" one. | Real model | §4.1 |
| P0-6 | **Fix the report double-save.** Make exactly one writer: either `/generate-report` owns Storage upload + `reports` insert (frontend only downloads), or the frontend owns them (backend returns bytes only). Delete the other path; dedupe any existing duplicate rows. | Personalised report | §5.4 |
| P0-7 | **Close the `role` escalation.** Remove/protect `POST /user/upsert` (or require admin/service-role + token ownership); never accept `role` from the client on a self-service endpoint. | Auth/isolation | §5.5 |
| P0-8 | **Validate `/predict` + `/generate-report` inputs server-side.** Types, ranges (`cycle_length` 15–60, `pain_level` 1–10 or explicit "no pain"), required vs optional, and a distinct "not answered" sentinel (not 0) for every question. Return 400 with a field list, never a bare 500 with `str(e)`. | Fast `/predict`, adaptive questionnaire | §5.3 |

### P1 — needed for the redesign to be correct

| # | Fix | Maps to |
|---|---|---|
| P1-1 | **Adaptive questionnaire.** Branch on answers (irregularity → frequency/missed periods/bleed duration; androgen signs → severity; weight → BMI from height/weight + change over time; metabolic → exercise/diet/sleep). Add a "Don't know / skip" state per question and store it distinctly from "No". Every new question gets a model feature + a `health_records` column + a mapping row in the report. | Adaptive questionnaire |
| P1-2 | **Add the missing inputs the dataset already supports:** age (fix the signup loss — store it in the trigger and in `upsertUser`), BMI/weight/height, hair loss, regular exercise, BP, plus period frequency / last-period date / missed periods. Decide explicitly which dataset columns stay out (labs/ultrasound) and say so in the UI. | Adaptive questionnaire |
| P1-3 | **Calibrated probabilities.** Train with a pipeline (imputer + scaler/encoder as needed) and calibration; display the calibrated probability with its uncertainty, not the constant `[20, 62, 85]`. Keep the rule score as an explainability aid, not as the label source. Record metrics (accuracy/precision/recall/F1/AUC + calibration) in a `TRAINING_REPORT.md` — the file SOURCE.md already cites but which does not exist. | Real model |
| P1-4 | **Fix the score denominator.** Rule max is 14; make the PDF, the Gemini prompt, the History chart (`max: 13`) and any new UI agree on one number. | Personalised report |
| P1-5 | **Fix the doctor summary.** Render booleans from JSON `true/false` (not `=== 1`); use the same weights/bands/suggestion text as the backend (single shared source of truth); include irregular periods, skin darkening and fast food in the contributions. | Personalised report |
| P1-6 | **Unify the data path.** Decide per feature whether the frontend calls Flask or Supabase directly, and delete the dead route or the dead `db.js` function for the other path. In particular: route doctor report reads through `/doctor/patient-reports` (the checked route) or enforce the same check in the direct path; remove dead `POST /user/upsert`, `GET /patient/consultation`, `GET /doctor/stats`, `GET /messages*` (Flask) or their `db.js` twins; remove dead `saveHealthData` / `POST /health/add`. | Auth/isolation, API tests |
| P1-7 | **Fix auth edge cases.** Google OAuth: pass/derive role correctly and redirect by role (not always to the patient dashboard); store `age` from signup metadata; make demo ids stable per demo persona (or stop calling DB endpoints with fabricated ids); give the demo last-result key a per-persona scope. | Auth/isolation |
| P1-8 | **Chat completeness.** Handle `rejected`/`completed` on the patient side; gate the doctor Messages tab on `accepted`; enforce participant + accepted-status checks in `/messages/send` (and in the direct path, rely on RLS explicitly); add mark-as-read / unread state or remove the `read` column; dedupe optimistic + realtime + poll rendering by message id. | E2E tests |
| P1-9 | **Reduce redundant calls.** Cache the latest health record per session; drop the Supabase→Flask fallback double-fetch (one source of truth per read); replace the doctor's N+1 `/health/history` fan-out with one aggregated call; make polling back off when the tab is hidden. | Fast `/predict` |
| P1-10 | **Endometriosis scope decision.** Either add a real endometriosis branch (pain timing/character, bowel/bladder, dyspareunia — with its own inputs and a clear "screening only" framing) or remove the claim from the README/UI. Do not leave a promised condition with zero inputs. | Adaptive questionnaire |

### P2 — hardening / quality

| # | Fix | Maps to |
|---|---|---|
| P2-1 | **API tests.** Add a test suite for every Flask route (auth required/forbidden cases, validation 400s, `/predict` contract, `/generate-report` single-save, `/doctor/patient-reports` 403 case) runnable without a live server (test client + mocked Supabase). There are currently no API tests at all — only Playwright E2E. | API tests |
| P2-2 | **E2E tests.** Fix Test 10 (`#btn-simulate` / `#sim-result` do not exist — either build the what-if feature or delete the test); add real-user (non-demo) flows with an accepted consultation so chat is actually exercised; assert no duplicate reports rows after a download; assert the doctor summary matches the patient result for the same record. | E2E tests |
| P2-3 | **Cold start.** Keep the function warm or slim the import (lazy-load `fpdf`/`joblib` only on the routes that need them; confirm whether scikit-learn is needed at runtime for the new model and size `maxDuration`/memory accordingly). | Fast `/predict` |
| P2-4 | **Frontend performance.** Self-host or `defer` the CDN scripts; stop using the Tailwind runtime compiler in production; add `fetch` timeouts and loading states that distinguish "cold start" from "error". | Fast `/predict` |
| P2-5 | **Storage privacy.** Make the `reports` bucket private (or use signed URLs) instead of public with guessable paths; set the Supabase Auth Site URL / redirect allowlist to the Vercel URL (open item from 2026-11-24). | Auth/isolation |
| P2-6 | **Housekeeping.** Delete `backend/model_old_simulated.pkl` (byte-identical to the live model; the README claims it was discarded); remove the `backend/.env` from the working tree / verify `.gitignore`; fix the `UNIQUE(patient_id, doctor_id)` re-request behaviour (scope uniqueness to non-rejected, or allow re-request after rejection — pick one and make Flask and `db.js` agree); add a `read`-flag policy or drop the column; align the route count in the README (15, not 14). | — |
| P2-7 | **Report personalisation.** Trend vs previous assessments, per-factor advice tied to the user's actual answers, cycle-history context, and (when enabled) a real Gemini narrative — replacing the current static template. Keep the disclaimer and the "not a diagnosis" framing. | Personalised report |

### Suggested order of work

1. P0-2 (measure live RLS/key) → P0-1/P0-7 (backend auth) — everything else depends on knowing which layer enforces isolation.
2. P0-4 + P0-5 (real model + recorded baseline) in parallel with P0-3 (fast `/predict`) — the model and the latency fix are independent once the API contract (P0-8 validation + "not answered" sentinel) is agreed.
3. P0-6 (single report writer) + P1-4/P1-5 (denominator + doctor summary) — small, high-visibility correctness fixes.
4. P1-1/P1-2 (adaptive questionnaire) on top of the new model contract, then P1-6 (unify data path) and P1-8 (chat).
5. P2-1/P2-2 (API + E2E tests) guarding each of the above as it lands; P2-3–P2-7 last.

---

## Appendix A — What could not be verified from the files

- **Live behaviour.** No server was started, no live HTTP calls were made, no Supabase queries were run. The live timings in §2.4, the live `model_loaded: false` health-check value, the seeded doctors (Dr. Priya Sharma / Dr. Ananya Rao / Dr. Meera Nair in `demo-doctors.txt` — no passwords in the repo), the "Priya Sharma real login returns Invalid login credentials" item, and the Supabase Auth Site URL/redirect setting are all taken from the task brief / README / memory, not re-verified here.
- **Pickle contents.** `model.pkl` was not loaded/unpickled (see §4.1). `n_features_in_`, `classes_`, estimator type and any embedded metadata are inferred from `train_model.py`; confirm once in isolation during the redesign.
- **Whether RLS is actually enforced for backend writes live** (§1.3/§5.5), and whether Vercel's `SUPABASE_KEY` is the anon key or a service-role key. The files say anon-only; the code's write path only makes sense if something else is true live.
- **Baseline model performance.** `baseline_test.py` exists but no output/results file exists; the current rule+model accuracy/precision/recall/F1 against the real 541-row data is unknown until it is run.
- **Whether `backend/.env` is committed or gitignored.** The file exists in the working tree; its contents were not opened (per the task) and no git check was run.
- **Training provenance of the real dataset.** `SOURCE.md` documents the Kaggle → GitHub-mirror provenance and the 541-row / 177-positive verification; the `.xlsx` mirror itself was not re-validated in this audit.
- **E2E suite health.** The Playwright specs were read, not run. Test 10's missing `#btn-simulate` is a code fact; whether the rest of the suite passes currently is not established here.

## Appendix B — File inventory (for the redesign)

```
shecares/
├── README.md                    # 222 lines; claims 14 routes (actually 15), claims old pickle discarded (it is not)
├── vercel.json                  # rewrites: /api/* -> api/index.py; static pages; maxDuration 60
├── requirements.txt             # Vercel set (no sklearn, no google-generativeai)
├── playwright.config.js         # baseURL localhost:5500, Chrome channel, 60 s timeout
├── demo-doctors.txt             # 3 seeded doctor emails (no passwords)
├── api/index.py                 # 43 lines; strips /api, imports backend/app.py
├── api/requirements.txt         # = root requirements.txt
├── backend/app.py               # 983 lines; 15 routes; model load at import; anon-key Supabase helpers
├── backend/train_model.py       # 68 lines; simulated 800 rows -> GradientBoosting, 8 features
├── backend/model.pkl            # 401,657 B; md5 79de0bffa4c1fdad253300c6bb89e0cc
├── backend/model_old_simulated.pkl  # identical md5/size to model.pkl
├── backend/baseline_test.py     # 136 lines; needs a running server on :5001; no saved results
├── backend/supabase_schema.sql  # 338 lines; 6 tables + RLS + realtime + public reports bucket
├── backend/requirements.txt     # + scikit-learn (local training only)
├── backend/.env                 # present; contents not opened
├── backend/.venv/               # local venv (excluded from this audit's greps)
├── backend/data/PCOS_data.csv / PCOS_data_without_infertility.xlsx / SOURCE.md
├── frontend/index.html          # redirect only
├── frontend/login.html          # 413 lines; signup/login/Google/demo
├── frontend/patient_dashboard.html  # 1,170 lines; 5 tabs; 8-input form; Chart.js
├── frontend/doctor_dashboard.html   # 843 lines; requests + summary + chat
├── frontend/config.js           # Supabase URL + anon key; API-base resolution
├── frontend/supabaseClient.js   # singleton; session persistence
├── frontend/db.js               # 525 lines; all direct-Supabase functions (incl. dead saveHealthData)
├── frontend/styles.css          # 660 lines
└── tests/e2e/shecare_demo.spec.js (153 lines) / shecare_flow.spec.js (420 lines)
    # shecare_flow Test 10 references #btn-simulate / #sim-result, which do not exist
```
