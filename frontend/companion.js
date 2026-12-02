// ─────────────────────────────────────────────────────────────
// SheCare AI — Personalized AI Health Companion (frontend fragment)
// NEW file — the parent agent wires it into patient_dashboard.html
// (see COMPANION_UI.md). Do NOT edit the existing pages to use this
// until that wiring step; this file is safe to load on its own.
//
// What it does:
//   * "Ask SheCare AI" chat inside the Messages tab, next to (never
//     replacing) the consultation-only doctor chat.
//   * Calls /companion/* with the Supabase session access token in the
//     Authorization header. Identity always comes from that token.
//   * Chat history, new-conversation button, suggested questions,
//     typing indicator, timestamps, "based on your records" indicator,
//     loading/error states, consent toggle, "My memory" view
//     (list / edit / delete facts).
// Styling: premium pink + Playfair Display, reusing the app's CSS
// variables (--pink-*, --text-*) from styles.css — no new palette.
// ─────────────────────────────────────────────────────────────
(function () {
  'use strict';

  var API = (window.SHECARE_CONFIG && window.SHECARE_CONFIG.apiBase) || '/api';

  var state = {
    conversationId: null,
    conversations: [],
    consented: false,
    mode: 'rule-based',
    loading: false,
  };

  var SUGGESTED_QUESTIONS = [
    'What does my latest assessment say?',
    'My cycle is usually irregular — what should I know?',
    'I have pain during periods, what can help?',
    'What foods support hormonal health?',
  ];

  // ── Session / auth ────────────────────────────────────────────
  async function getAccessToken() {
    var sb = (typeof getSupabase === 'function') ? getSupabase() : window._supabase;
    if (!sb) return null;
    var res = await sb.auth.getSession();
    return (res.data && res.data.session) ? res.data.session.access_token : null;
  }

  async function companionFetch(path, options) {
    options = options || {};
    var token = await getAccessToken();
    if (!token) throw new Error('Please sign in again to use the companion.');
    var res = await fetch(API + path, {
      method: options.method || 'GET',
      headers: {
        'Authorization': 'Bearer ' + token,
        'Content-Type': 'application/json',
      },
      body: options.body ? JSON.stringify(options.body) : undefined,
    });
    var data = null;
    try { data = await res.json(); } catch (e) { /* non-JSON body */ }
    if (!res.ok) {
      var msg = (data && (data.message || data.error)) || ('Request failed (' + res.status + ')');
      var err = new Error(msg);
      err.status = res.status;
      err.code = data && data.error;
      throw err;
    }
    return data;
  }

  // ── Rendering ─────────────────────────────────────────────────
  function el(id) { return document.getElementById(id); }

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function fmtTime(iso) {
    try { return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }); }
    catch (e) { return ''; }
  }

  function renderMessage(role, content, meta) {
    var box = el('companion-chat-box');
    if (!box) return;
    var wrap = document.createElement('div');
    wrap.className = 'companion-msg companion-msg-' + role;
    var time = meta && meta.created_at ? fmtTime(meta.created_at) : fmtTime(new Date().toISOString());
    var badge = '';
    if (role === 'assistant' && meta) {
      if (meta.based_on_records) badge = '<span class="companion-badge">based on your records</span>';
      if (meta.mode) badge += '<span class="companion-badge companion-badge-mode">' + esc(meta.mode) + '</span>';
    }
    var sourcesLine = '';
    if (role === 'assistant' && meta && meta.sources && meta.sources.length) {
      sourcesLine = '<div class="companion-sources">Sources: ' + meta.sources.map(function (s) {
        var label = esc(s.source_title || 'SheCare knowledge base');
        if (s.section) label += ' (' + esc(s.section) + ')';
        return label;
      }).join(', ') + '</div>';
    }
    wrap.innerHTML =
      '<div class="companion-bubble">' + esc(content).replace(/\n/g, '<br>') + '</div>' +
      sourcesLine +
      '<div class="companion-meta">' + badge + '<span>' + esc(time) + '</span></div>';
    box.appendChild(wrap);
    box.scrollTop = box.scrollHeight;
  }

  function showTyping() {
    var box = el('companion-chat-box');
    if (!box) return;
    var t = document.createElement('div');
    t.id = 'companion-typing';
    t.className = 'companion-msg companion-msg-assistant';
    t.innerHTML = '<div class="companion-bubble companion-typing"><span></span><span></span><span></span></div>';
    box.appendChild(t);
    box.scrollTop = box.scrollHeight;
  }

  function hideTyping() {
    var t = el('companion-typing');
    if (t) t.remove();
  }

  function showError(message) {
    var banner = el('companion-error');
    if (!banner) return;
    banner.textContent = message;
    banner.style.display = 'block';
  }

  function hideError() {
    var banner = el('companion-error');
    if (banner) banner.style.display = 'none';
  }

  function setLoading(loading) {
    state.loading = loading;
    var btn = el('companion-send-btn');
    var input = el('companion-input');
    if (btn) btn.disabled = loading;
    if (input) input.disabled = loading;
  }

  function renderSuggested() {
    var row = el('companion-suggested');
    if (!row) return;
    row.innerHTML = '';
    SUGGESTED_QUESTIONS.forEach(function (q) {
      var chip = document.createElement('button');
      chip.type = 'button';
      chip.className = 'companion-chip';
      chip.textContent = q;
      chip.onclick = function () { sendMessage(q); };
      row.appendChild(chip);
    });
  }

  function renderConversations() {
    var list = el('companion-conv-list');
    if (!list) return;
    list.innerHTML = '';
    if (!state.conversations.length) {
      list.innerHTML = '<p class="companion-empty">No conversations yet — ask your first question below.</p>';
      return;
    }
    state.conversations.forEach(function (c) {
      var item = document.createElement('button');
      item.type = 'button';
      item.className = 'companion-conv-item' + (c.id === state.conversationId ? ' active' : '');
      item.textContent = c.title || 'Conversation';
      item.onclick = function () { openConversation(c.id); };
      list.appendChild(item);
    });
  }

  // ── API flows ─────────────────────────────────────────────────
  async function refreshStatus() {
    try {
      var s = await companionFetch('/companion/status');
      state.consented = !!s.consented;
      state.mode = s.mode || 'rule-based';
      var toggle = el('companion-consent-toggle');
      if (toggle) toggle.checked = state.consented;
      var modeNote = el('companion-mode-note');
      if (modeNote) {
        modeNote.textContent = state.mode === 'openrouter'
          ? 'AI companion (OpenRouter) — answers use your records.'
          : state.mode === 'gemini'
          ? 'AI companion (Gemini) — answers use your records.'
          : 'Rule-based companion — answers are built from your records, no AI model connected yet.';
      }
      updateConsentBanner();
    } catch (e) {
      showError(e.message);
    }
  }

  function updateConsentBanner() {
    var banner = el('companion-consent-banner');
    var input = el('companion-input');
    var sendBtn = el('companion-send-btn');
    if (banner) banner.style.display = state.consented ? 'none' : 'block';
    if (input) input.disabled = !state.consented || state.loading;
    if (sendBtn) sendBtn.disabled = !state.consented || state.loading;
    if (input) {
      input.placeholder = state.consented
        ? 'Ask about your health, symptoms or results…'
        : 'Turn on record access below to start chatting…';
    }
  }

  async function setConsent(consented) {
    try {
      hideError();
      await companionFetch('/companion/consent', { method: 'POST', body: { consented: consented } });
      state.consented = consented;
      updateConsentBanner();
    } catch (e) {
      showError(e.message);
      var toggle = el('companion-consent-toggle');
      if (toggle) toggle.checked = state.consented;
    }
  }

  async function loadConversations() {
    try {
      state.conversations = await companionFetch('/companion/conversations');
      renderConversations();
    } catch (e) { showError(e.message); }
  }

  async function openConversation(id) {
    try {
      hideError();
      state.conversationId = id;
      var box = el('companion-chat-box');
      if (box) box.innerHTML = '';
      var messages = await companionFetch('/companion/conversations/' + id + '/messages');
      messages.forEach(function (m) {
        renderMessage(m.role, m.content, {
          created_at: m.created_at,
          based_on_records: m.role === 'assistant' && m.context_used &&
            ((m.context_used.record_ids || []).length > 0 || (m.context_used.memory_keys || []).length > 0),
          mode: m.role === 'assistant' ? state.mode : null,
        });
      });
      renderConversations();
    } catch (e) { showError(e.message); }
  }

  async function newConversation() {
    try {
      hideError();
      var conv = await companionFetch('/companion/conversations/new', { method: 'POST', body: {} });
      state.conversationId = conv.id;
      state.conversations.unshift(conv);
      var box = el('companion-chat-box');
      if (box) box.innerHTML = '';
      renderConversations();
      renderSuggested();
    } catch (e) { showError(e.message); }
  }

  async function sendMessage(text) {
    var input = el('companion-input');
    var message = (text != null ? text : (input ? input.value : '')).trim();
    if (!message || state.loading) return;
    if (!state.consented) {
      showError('Please turn on “Use my health records” first — the companion needs your permission to read your records.');
      return;
    }
    hideError();
    setLoading(true);
    renderMessage('user', message, { created_at: new Date().toISOString() });
    if (input) input.value = '';
    var suggested = el('companion-suggested');
    if (suggested) suggested.style.display = 'none';
    showTyping();
    var started = performance.now();
    try {
      var res = await companionFetch('/companion/chat', {
        method: 'POST',
        body: { message: message, conversation_id: state.conversationId },
      });
      hideTyping();
      state.conversationId = res.conversation_id;
      renderMessage('assistant', res.reply, {
        created_at: new Date().toISOString(),
        based_on_records: !!res.based_on_records,
        mode: res.mode,
        sources: res.sources || [],
      });
      if (res.memory_updated && res.memory_updated.length) {
        renderMemoryNote(res.memory_updated);
      }
      await loadConversations();
      return { ms: Math.round(performance.now() - started) };
    } catch (e) {
      hideTyping();
      if (e.status === 403 && e.code === 'consent_required') {
        state.consented = false;
        updateConsentBanner();
      }
      showError(e.message);
      return { ms: Math.round(performance.now() - started), error: e.message };
    } finally {
      setLoading(false);
    }
  }

  function renderMemoryNote(updated) {
    var box = el('companion-chat-box');
    if (!box) return;
    var note = document.createElement('div');
    note.className = 'companion-memory-note';
    note.textContent = 'Remembered: ' + updated.map(function (u) {
      return u.fact_key.replace(/_/g, ' ') + ' — ' + u.fact_value + (u.updated ? ' (updated)' : '');
    }).join('; ') + '. See “My memory” to edit or delete it.';
    box.appendChild(note);
    box.scrollTop = box.scrollHeight;
  }

  // ── "My memory" view ──────────────────────────────────────────
  async function loadMemory() {
    var list = el('companion-memory-list');
    if (!list) return;
    list.innerHTML = '<p class="companion-empty">Loading…</p>';
    try {
      var facts = await companionFetch('/companion/memory');
      list.innerHTML = '';
      if (!facts.length) {
        list.innerHTML = '<p class="companion-empty">Nothing remembered yet. Facts you share in chat (like allergies) will appear here.</p>';
        return;
      }
      facts.forEach(function (f) {
        var row = document.createElement('div');
        row.className = 'companion-memory-row';
        row.innerHTML =
          '<div><strong>' + esc(f.fact_key.replace(/_/g, ' ')) + '</strong>' +
          '<div class="companion-memory-value">' + esc(f.fact_value) + '</div>' +
          '<div class="companion-memory-meta">from ' + esc(f.source) + ' · ' +
          fmtTime(f.updated_at || f.created_at) + '</div></div>' +
          '<div class="companion-memory-actions">' +
          '<button type="button" class="btn-outline-pink companion-mini-btn" data-act="edit">Edit</button>' +
          '<button type="button" class="btn-outline-pink companion-mini-btn" data-act="delete">Delete</button>' +
          '</div>';
        row.querySelector('[data-act="edit"]').onclick = async function () {
          var next = window.prompt('Update this fact:', f.fact_value);
          if (next == null || !next.trim() || next.trim() === f.fact_value) return;
          try {
            await companionFetch('/companion/memory/' + f.id, { method: 'PUT', body: { fact_value: next.trim() } });
            loadMemory();
          } catch (e) { showError(e.message); }
        };
        row.querySelector('[data-act="delete"]').onclick = async function () {
          if (!window.confirm('Delete this remembered fact?')) return;
          try {
            await companionFetch('/companion/memory/' + f.id, { method: 'DELETE' });
            loadMemory();
          } catch (e) { showError(e.message); }
        };
        list.appendChild(row);
      });
    } catch (e) { showError(e.message); }
  }

  function toggleMemoryView(show) {
    var view = el('companion-memory-view');
    var chat = el('companion-chat-view');
    if (view) view.style.display = show ? 'block' : 'none';
    if (chat) chat.style.display = show ? 'none' : 'block';
    if (show) loadMemory();
  }

  // ── Public init (called by patient_dashboard.html wiring) ─────
  async function initCompanion() {
    renderSuggested();
    await refreshStatus();
    await loadConversations();
    var sendBtn = el('companion-send-btn');
    if (sendBtn) sendBtn.onclick = function () { sendMessage(); };
    var input = el('companion-input');
    if (input) input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') sendMessage();
    });
    var newBtn = el('companion-new-btn');
    if (newBtn) newBtn.onclick = newConversation;
    var toggle = el('companion-consent-toggle');
    if (toggle) toggle.onchange = function () { setConsent(toggle.checked); };
    var memBtn = el('companion-memory-btn');
    if (memBtn) memBtn.onclick = function () { toggleMemoryView(true); };
    var backBtn = el('companion-memory-back');
    if (backBtn) backBtn.onclick = function () { toggleMemoryView(false); };
  }

  window.SheCareCompanion = {
    init: initCompanion,
    sendMessage: sendMessage,
    newConversation: newConversation,
    loadMemory: loadMemory,
    toggleMemoryView: toggleMemoryView,
  };
})();
