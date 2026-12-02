# Companion UI — wiring guide (for the parent agent)

`frontend/companion.js` is a NEW, standalone fragment. It does **not**
modify any existing page. Wire it into `patient_dashboard.html` only
— never into `login.html` or `doctor_dashboard.html`.

## 1. Include the script

In `patient_dashboard.html`, after `supabaseClient.js` / `db.js`:

```html
<script src="companion.js"></script>
```

## 2. Add the "Ask SheCare AI" area inside the Messages tab

Inside `<div id="panel-messages">`, BELOW the existing doctor-chat card
(the consultation-only chat, `#chat-box` / `#msg-input`, stays untouched
above it), add a second card:

```html
<div class="card fade-in-up" id="companion-card" style="margin-top:16px;">
  <h2 class="serif" style="font-size:17px;font-weight:700;color:var(--text-dark);margin-bottom:4px;">Ask SheCare AI</h2>
  <p style="font-size:13px;color:var(--text-light);margin-bottom:12px;">
    Your personal health companion — answers from your own records.
  </p>
  <p id="companion-mode-note" style="font-size:12px;color:var(--text-light);margin-bottom:12px;"></p>

  <!-- Consent -->
  <div id="companion-consent-banner" style="display:none;padding:10px 14px;border-radius:10px;margin-bottom:12px;font-size:13px;background:var(--pink-50);color:var(--text-mid);">
    The companion needs your permission to read your assessment records and remember facts.
  </div>
  <label style="display:flex;align-items:center;gap:8px;font-size:13px;color:var(--text-mid);margin-bottom:12px;">
    <input type="checkbox" id="companion-consent-toggle"> Use my health records for personalised answers
  </label>

  <!-- Header row: conversations + memory -->
  <div style="display:flex;gap:8px;margin-bottom:12px;">
    <button id="companion-new-btn" class="btn-outline-pink" type="button">+ New conversation</button>
    <button id="companion-memory-btn" class="btn-outline-pink" type="button">My memory</button>
  </div>
  <div id="companion-conv-list" style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px;"></div>

  <!-- Chat view -->
  <div id="companion-chat-view">
    <div id="companion-chat-box" class="chat-container" style="min-height:220px;"></div>
    <div id="companion-suggested" style="display:flex;flex-wrap:wrap;gap:6px;margin:10px 0;"></div>
    <div id="companion-error" style="display:none;padding:10px 14px;border-radius:10px;margin-bottom:12px;font-size:13px;background:#fdecec;color:#9b2c2c;"></div>
    <div class="chat-input-wrap">
      <input type="text" id="companion-input" class="form-input" placeholder="Ask about your health, symptoms or results…" />
      <button id="companion-send-btn" class="btn-pink" style="padding:11px 18px;" type="button">Send</button>
    </div>
  </div>

  <!-- "My memory" view -->
  <div id="companion-memory-view" style="display:none;">
    <button id="companion-memory-back" class="btn-outline-pink" type="button" style="margin-bottom:12px;">← Back to chat</button>
    <h3 class="serif" style="font-size:15px;margin-bottom:8px;">My memory</h3>
    <p style="font-size:12px;color:var(--text-light);margin-bottom:12px;">
      Facts the companion remembers about you. Edit or delete any of them — the companion stops using deleted facts.
    </p>
    <div id="companion-memory-list"></div>
  </div>
</div>
```

## 3. Initialise when the Messages tab opens

In `initMessages()` (or right after it), call once:

```js
if (window.SheCareCompanion) window.SheCareCompanion.init();
```

Guard it so it runs once even if the tab is opened repeatedly.

## 4. Styles (append to `styles.css`, or a `<style>` block in the page)

```css
.companion-msg { display:flex; flex-direction:column; margin-bottom:10px; }
.companion-msg-user { align-items:flex-end; }
.companion-msg-assistant { align-items:flex-start; }
.companion-bubble { max-width:85%; padding:10px 14px; border-radius:14px; font-size:13.5px; line-height:1.5; white-space:pre-wrap; }
.companion-msg-user .companion-bubble { background:var(--pink-600); color:#fff; border-bottom-right-radius:4px; }
.companion-msg-assistant .companion-bubble { background:var(--pink-50); color:var(--text-dark); border-bottom-left-radius:4px; }
.companion-meta { display:flex; gap:6px; align-items:center; font-size:11px; color:var(--text-light); margin-top:4px; }
.companion-badge { background:#fff; border:1px solid var(--pink-200); color:var(--pink-600); border-radius:20px; padding:1px 8px; font-size:11px; font-weight:600; }
.companion-badge-mode { color:var(--text-light); border-color:#e5d5dd; }
.companion-chip { border:1px solid var(--pink-200); background:#fff; color:var(--pink-600); border-radius:20px; padding:6px 12px; font-size:12px; cursor:pointer; font-family:'DM Sans',sans-serif; }
.companion-chip:hover { background:var(--pink-50); }
.companion-conv-item { border:1px solid var(--pink-200); background:#fff; color:var(--text-mid); border-radius:20px; padding:5px 12px; font-size:12px; cursor:pointer; font-family:'DM Sans',sans-serif; }
.companion-conv-item.active { background:var(--pink-600); color:#fff; border-color:var(--pink-600); }
.companion-typing span { display:inline-block; width:6px; height:6px; border-radius:50%; background:var(--pink-400); margin-right:3px; animation:companionBlink 1.2s infinite; }
.companion-typing span:nth-child(2) { animation-delay:.2s; } .companion-typing span:nth-child(3) { animation-delay:.4s; }
@keyframes companionBlink { 0%,80%,100% { opacity:.3; } 40% { opacity:1; } }
.companion-empty { font-size:13px; color:var(--text-light); }
.companion-memory-note { font-size:12px; color:var(--text-mid); background:var(--pink-50); border-radius:8px; padding:8px 10px; margin:6px 0; }
.companion-memory-row { display:flex; justify-content:space-between; gap:12px; padding:10px 0; border-bottom:1px solid var(--pink-100); font-size:13px; }
.companion-memory-value { color:var(--text-mid); margin-top:2px; }
.companion-memory-meta { font-size:11px; color:var(--text-light); margin-top:2px; }
.companion-memory-actions { display:flex; gap:6px; align-items:flex-start; }
.companion-mini-btn { padding:5px 10px; font-size:12px; }
```

## 5. Behaviour notes

- All `/companion/*` calls use the Supabase session access token
  (`sb.auth.getSession()`); if the session is gone the fragment shows
  "Please sign in again".
- Chat is blocked until consent is given (toggle → `POST /companion/consent`);
  the backend also enforces this with 403.
- Assistant replies carry a **"based on your records"** badge when the
  reply used the user's records/memory, and a mode badge
  (`rule-based` / `openrouter` / `gemini` / `safety-urgent`).
- The "My memory" view lists facts from `GET /companion/memory` with
  Edit (`PUT /companion/memory/<id>`) and Delete
  (`DELETE /companion/memory/<id>`).
- Nothing in this fragment touches the doctor chat (`#chat-box`,
  `#msg-input`, `handleSendMessage`, consultation polling).
