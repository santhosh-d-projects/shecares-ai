// ─────────────────────────────────────────────────────────────
// SheCare AI — Supabase + API Configuration
// ─────────────────────────────────────────────────────────────
// FILL THESE IN from the NEW Supabase project once it is created
// (Supabase Dashboard -> Settings -> API). Do NOT reuse keys from
// any old project. Until they are filled in, the app runs in demo
// mode (localStorage login, rule-based prediction via the backend).
//
// API base URL:
//   Local dev default is http://localhost:5000.
//   On a deployed site (any non-localhost host) the default is '/api'
//   on the same origin, so frontend + backend work on one domain.
//   For deployment, override WITHOUT editing this file, in order:
//     1. window.SHECARE_API_BASE  (set before loading config.js), or
//     2. ?api=https://your-backend-url  (URL query param), or
//     3. localStorage 'shecare_api_base'
// ─────────────────────────────────────────────────────────────

(function () {
  var params = new URLSearchParams(window.location.search);
  var isLocal = /^(localhost|127\.0\.0\.1)$/.test(window.location.hostname);
  var apiBase =
    window.SHECARE_API_BASE ||
    params.get('api') ||
    window.localStorage.getItem('shecare_api_base') ||
    (isLocal ? 'http://localhost:5000' : '/api');

  window.SHECARE_CONFIG = {
    supabaseUrl:  'https://tdtpiupntjatwvtexqju.supabase.co',
    supabaseKey:  'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InRkdHBpdXBudGphdHd2dGV4cWp1Iiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTU1MjI2MzYsImV4cCI6MjExMTA5ODYzNn0.D-vvDxEsHOVOwScL7q9nJ0abrIPNEu7yyUZ1MTuAHPM',
    apiBase:      apiBase,
    redirectBase: window.location.origin
  };
})();
