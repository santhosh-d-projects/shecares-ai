// ─────────────────────────────────────────────────────────────
// SheCare AI — Supabase Client (shared singleton)
// Include AFTER config.js in every HTML page:
//   <script src="config.js"></script>
//   <script src="supabaseClient.js"></script>
// ─────────────────────────────────────────────────────────────

(function () {
  const cfg = window.SHECARE_CONFIG;
  // Unconfigured = missing config, or the YOUR_* placeholders from config.js
  // (a new Supabase project has not been wired in yet). Demo mode then applies.
  if (!cfg || !cfg.supabaseUrl || !cfg.supabaseKey ||
      cfg.supabaseUrl.indexOf('YOUR_PROJECT_REF') !== -1 ||
      cfg.supabaseKey.indexOf('YOUR_') === 0) {
    console.error('[SheCare] ⚠️  Supabase key not configured. Open frontend/config.js and paste your ANON KEY.');
    window._supabaseReady = false;
    return;
  }

  try {
    window._supabase = window.supabase.createClient(cfg.supabaseUrl, cfg.supabaseKey, {
      auth: {
        autoRefreshToken:    true,
        persistSession:      true,
        detectSessionInUrl:  true,
        storageKey:          'shecare_session'
      }
    });
    window._supabaseReady = true;
    console.log('[SheCare] ✅ Supabase client ready');
  } catch (e) {
    console.error('[SheCare] Supabase init error:', e.message);
    window._supabaseReady = false;
  }
})();

// Helper: get the shared client safely
function getSupabase() {
  if (!window._supabaseReady) {
    console.warn('[SheCare] Supabase not ready — check config.js');
    return null;
  }
  return window._supabase;
}
