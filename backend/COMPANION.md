# SheCare AI — Personalized AI Health Companion

Backend services + data model + frontend fragment for a personal health
companion that answers from the user's **own** records. It lives next to
the consultation-only doctor chat; it never replaces it.

**Current mode: rule-based (fallback).** No LLM key exists in this
workspace, so the companion answers with a transparent,
clearly-labelled rule-based responder built on the user's own records
+ safety rules. It never pretends to be an LLM. See "Switching on
live LLM" below — the primary LLM option is now **OpenRouter**
(`OPENROUTER_API_KEY`), with Gemini as an alternative.

> Note: a value pasted in chat on 2026-11-24 labelled GEMINI_API_KEY
> starts with `vck_` — that is a Vercel API token format, not a Google
> Gemini key (Gemini keys start with `AIza`). It was **not** used,
> stored, or written anywhere in this project. Only a real key
> supplied through the secure flow may be used — an OpenRouter key
> from the user's own OpenRouter account, or a real Gemini key.

## Architecture

```
patient_dashboard.html  ──(wiring by parent)──▶  frontend/companion.js
        │  Authorization: Bearer <Supabase session access token>
        ▼
backend/app.py  ──registers──▶  services/companion_routes.py  (/companion/*)
        │                              │
        │                              ▼
        │                   services/conversation_service.py  (orchestration)
        │                      ├─ auth_service.py        (who is this?)
        │                      ├─ health_data_service.py (profile/records/reports/consent)
        │                      ├─ memory_service.py      (user_memory CRUD)
        │                      ├─ context_service.py     (retrieve own context only)
        │                      ├─ llm_service.py         (Gemini env-gated / rule-based)
        │                      └─ safety_service.py      (urgent symptoms, no-diagnosis)
        ▼
Supabase (project shecares-ai, ref tdtpiupntjatwvtexqju)
  PostgREST with the USER's Bearer token → RLS (auth.uid() = user_id)
  Tables: companion_conversations, companion_messages, user_memory,
          companion_consent (+ existing users, health_records, reports)
```

### Request flow (POST /companion/chat)

1. **Auth** — `auth_service.require_auth` verifies the Bearer token
   (below) and derives `user_id` from it. A `user_id` in the body is
   ignored unless it exactly matches the token user (mismatch → 400).
2. **Consent** — `health_data_service.get_consent` checks the
   `companion_consent` row; no consent → **403 `consent_required`**.
3. **Conversation** — resolve the supplied `conversation_id` (must
   belong to the caller, else 404) or create one.
4. **Save user message**, then **retrieve context** — profile, latest
   health_records, reports, keyword-matched memory facts, recent turns
   of this conversation. Only the caller's rows; amounts capped
   (3 records, 3 reports, 10 facts, 6 recent turns).
5. **Safety check** — urgent symptoms (severe pain, heavy bleeding,
   fainting, chest pain, breathing difficulty, suicidal thoughts, …)
   short-circuit to an urgent-care response; no LLM call is made.
6. **Reply** — Gemini when configured, else the labelled rule-based
   responder; reply is sanitised (diagnostic/prescriptive language
   stripped, disclaimer appended).
7. **Save assistant message** with `context_used` (record ids, report
   ids, memory keys), **extract/update memory facts** from the user's
   message, title the conversation from its first message.

## Auth — JWT verification (with getUser fallback)

Implemented in `backend/services/auth_service.py`:

- **Primary: local JWT verification against the Supabase JWKS**
  (`PyJWT` + `cryptography`, installed in `backend/.venv` and listed
  in `requirements.txt`). JWKS is fetched from
  `<SUPABASE_URL>/auth/v1/.well-known/jwks.json` and cached 1 hour;
  the token's `kid` selects the key (built with `jwt.PyJWK`, so both
  RSA/RS256 and EC/ES256 signing keys work — **this project signs
  with ES256**, found by inspecting a live token; an RS256-only
  verifier silently falls back on every request), then signature,
  `exp`, `aud == "authenticated"` and `iss == <SUPABASE_URL>/auth/v1`
  are verified. Success is reported as method `jwt-jwks`.
- **Fallback: Supabase Auth `getUser`** — if PyJWT is unavailable, the
  JWKS fetch fails, or no key matches, the service calls
  `GET <SUPABASE_URL>/auth/v1/user` with the Bearer token and uses the
  returned user id. Reported as method `auth-getuser`.
- Anything else → 401. Verified in the test run: valid tokens
  authenticate (JWT path), forged/expired/missing tokens get 401, and
  a token for user A can never read user B's conversations/messages/
  memory (see `COMPANION_TEST_REPORT.md`).

All PostgREST calls carry the **user's own token** (anon key as
`apikey`), so RLS applies end-to-end. The service-role key is never
used by the backend and never appears in code or the frontend.

## Data model (`backend/companion_schema.sql`)

Applied to the live Supabase project via the Management API on
2026-11-24 (verified: all 4 tables exist, RLS enabled).

| Table | Purpose |
|---|---|
| `companion_conversations` | `id, user_id, title, created_at, updated_at` |
| `companion_messages` | `id, conversation_id, user_id, role (user/assistant), content, context_used jsonb, created_at` |
| `user_memory` | `id, user_id, fact_key, fact_value, source (chat/assessment/profile/user), confidence, created_at, updated_at` — `UNIQUE (user_id, fact_key)` |
| `companion_consent` | `user_id PK, consented, updated_at` |

RLS is enabled on all four tables with policies allowing a user to
SELECT/INSERT/UPDATE/DELETE **only their own rows**
(`auth.uid() = user_id`).

**Memory reconciliation:** `user_memory` has one row per
`(user_id, fact_key)`. When the user corrects a fact (in chat or via
`PUT /companion/memory/<id>`), the row is **updated in place** — a
duplicate or contradictory row is never stored. Facts are extracted
from chat with conservative patterns (allergy, condition, cycle
length, pain level, medication, preference).

## Routes (all require a Bearer token)

| Method & path | Purpose |
|---|---|
| `GET /companion/status` | mode (`openrouter`/`gemini`/`rule-based`), consent state |
| `POST /companion/chat` | send a message; body `{message, conversation_id?}` |
| `GET /companion/conversations` | list own conversations |
| `POST /companion/conversations/new` | create a conversation |
| `GET /companion/conversations/<id>/messages` | history of one own conversation (404 otherwise) |
| `GET /companion/history` | alias: own conversations, or `?conversation_id=` → its messages |
| `GET /companion/memory` | "My memory" — list own facts |
| `PUT /companion/memory/<id>` | edit one own fact |
| `DELETE /companion/memory/<id>` | delete one own fact |
| `POST /companion/consent` | body `{consented: true/false}` |

No route accepts a `user_id` from the client for identity. Error
codes: `401 unauthorized`, `403 consent_required`, `404 conversation
not found / memory fact not found`, `400 user_id_mismatch` (a supplied
`user_id` that differs from the token user).

## LLM — OpenRouter (primary) → Gemini (alternative) → rule-based fallback

`backend/services/llm_service.py`. Provider priority, first
configured wins; a failed call cascades to the next option, so chat
never hard-fails on an LLM error:

1. **OpenRouter (primary)** — only when `OPENROUTER_API_KEY` is set
   in the environment (server-side only). Calls
   `POST https://openrouter.ai/api/v1/chat/completions` with the key
   in the `Authorization: Bearer …` header, plus `HTTP-Referer` (the
   live site URL) and `X-Title: SheCare AI`. Model from
   `OPENROUTER_MODEL`, default **`google/gemma-4-31b-it:free`** — a
   free model verified present in OpenRouter's live models listing on
   2026-11-24. The free pool rotates: if the default stops being free
   or available, set `OPENROUTER_MODEL` to any `:free` model id from
   https://openrouter.ai/models. Free-tier requests are routed to
   whichever provider serves that model for free, and that provider's
   data policy applies to the prompts — worth checking on the model
   page before sending health data.
2. **Gemini (alternative)** — only when `GEMINI_API_KEY` is set in
   the environment (server-side only) **and** `google-generativeai`
   imports/initialises. Model: `gemini-1.5-flash`, prompted with the
   retrieved personal context + safety rules (never diagnose, never
   prescribe, ask follow-ups when info is insufficient, <180 words).
3. **Rule-based (current)** — composes answers from (1) the current
   question, (2) personal records, (3) previous conversation turns,
   (4) general health knowledge, (5) safety rules. It answers "what
   does my latest assessment say?" from the latest `health_records`
   row, answers remembered-fact questions from `user_memory`, says
   plainly when a symptom is **not** in the user's records (and asks
   follow-ups: onset, severity 1–10, frequency), and never claims a
   diagnosis. Every rule-based reply carries the label: *"Note: I'm
   answering from your SheCare records with a built-in rule-based
   assistant (no AI model is connected right now)."*

- **LLM failure handling** — if a configured provider's call fails
  (network error, HTTP 429, empty response), that message cascades to
  the next provider, and finally to the rule-based responder with
  mode `rule-based (<provider>-error)`; chat never hard-fails on LLM
  error. Verified by unit tests with mocked OpenRouter HTTP and a
  mocked Gemini client (no real key exists in this workspace).
- **Modes reported by `GET /companion/status` and in each chat
  reply:** `openrouter`, `gemini`, `rule-based`,
  `rule-based (openrouter-error)`, `rule-based (gemini-error)`,
  `safety-urgent`.

## Safety rules (`backend/services/safety_service.py`)

- Urgent-symptom detection (severe/unbearable pain, heavy bleeding,
  fainting/loss of consciousness, chest pain, breathing difficulty,
  vomiting/coughing blood, seizure, stroke signs, very high fever,
  suicidal/self-harm thoughts) → immediate "seek urgent medical
  attention now" response (emergency number 108 in India / 112),
  before any LLM/fallback reply.
- No-diagnosis / no-prescription: replies are passed through
  `sanitize_reply()`, which rewrites diagnostic/prescriptive phrasing
  ("you have PCOS", "you should take…", "I diagnose/prescribe") into
  uncertainty wording and appends the disclaimer when missing:
  *"This is general health information only — not a diagnosis and not
  medical advice."*

## Consent + memory controls

- `POST /companion/consent` stores the per-user flag; chat returns
  **403** with a clear message until consent is `true`.
- `GET/PUT/DELETE /companion/memory[/<id>]` are the "My memory"
  controls (list / edit / delete facts). Deleting a fact removes it
  from future context retrieval.
- Revoking consent (`consented: false`) blocks chat again; stored
  conversations/messages/memory are kept (delete via the memory
  controls), they are simply no longer used for new replies.

## Frontend (`frontend/companion.js`, `COMPANION_UI.md`)

New file only — existing pages are untouched. `companion.js` renders
the "Ask SheCare AI" area inside the Messages tab (pink/Playfair,
reusing the app's CSS variables): chat history, new-conversation
button, suggested questions, typing indicator, timestamps,
"based on your records" + mode badges, loading/error states, consent
toggle, and the "My memory" view. It calls `/companion/*` with the
Supabase session access token. `COMPANION_UI.md` lists the exact
wiring points for `patient_dashboard.html` (script include, card
markup, `SheCareCompanion.init()` call, CSS block).

## Switching on live LLM

Set these in the **Vercel project environment variables**
(production). No code change is needed, and no key is ever committed
or put in frontend code:

| Env var | Required? | Value |
|---|---|---|
| `OPENROUTER_API_KEY` | Yes, for the primary path | The user's own OpenRouter API key — she creates it herself at openrouter.ai/keys (sign-in required; there is no public free key). Starts with `sk-or-…`. |
| `OPENROUTER_MODEL` | No (has a default) | A free model id, e.g. the default `google/gemma-4-31b-it:free`. Set this if the default leaves the free pool — pick any `:free` id from https://openrouter.ai/models. |
| `GEMINI_API_KEY` | No (alternative path) | A real Google Gemini key (starts with `AIza…`) — only if Gemini is wanted as a fallback. Never use a `vck_…` Vercel token here. |

Steps:
1. User creates her OpenRouter key (openrouter.ai → sign in → Keys).
2. Set `OPENROUTER_API_KEY` in Vercel env (production); optionally
   set `OPENROUTER_MODEL`. Redeploy (env changes need a redeploy).
3. Verify: `GET /companion/status` with a signed-in token should
   report `"mode": "openrouter"`, and a chat reply should no longer
   carry the rule-based label.
4. (Locally: add the same vars to `backend/.env` — see
   `backend/.env.example` — and restart the Flask app.)

If both keys are set, OpenRouter is tried first, then Gemini, then
the rule-based fallback.

## Files

- `backend/companion_schema.sql` — data model (applied live 2026-11-24)
- `backend/services/{__init__,supabase_rest,auth_service,health_data_service,memory_service,context_service,llm_service,safety_service,conversation_service,companion_routes}.py`
- `backend/app.py` — only change: guarded import + blueprint registration
- `backend/requirements.txt`, `api/requirements.txt`, `requirements.txt` — added `PyJWT[crypto]`, `google-generativeai`
- `frontend/companion.js`, `COMPANION_UI.md` — UI fragment + wiring guide
- `COMPANION_TEST_REPORT.md` — 3-account local test results
