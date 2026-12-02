// Wizard rebuild verification driver — Node 24, no npm deps.
// Launches the cached Chrome for Testing via CDP, serves frontend/ on
// :5500, runs the harness phases and reports pass/fail per check.
// Usage: node run.js [1280|390]   (default: both widths)
const { spawn, execSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const CHROME = path.join(process.env.HOME, '.cache/ms-playwright/chromium-1254/chrome-linux64/chrome');
const FRONTEND = path.join(process.env.HOME, 'workspace/shecares/frontend');
const HARNESS_SRC = path.join(__dirname, 'harness.html');
const HARNESS_DST = path.join(FRONTEND, '__wizard_test_harness.html');
// The harness page lives in tests/wizard/ (never deployed). Stage it into
// frontend/ for the run and remove it afterwards (same convention as the
// original 2026-11-25 harness, which was deleted after testing).
fs.copyFileSync(HARNESS_SRC, HARNESS_DST);
const PORT = 5500;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

class CDP {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.id = 0;
    this.pending = new Map();
    this.ready = new Promise((res, rej) => {
      this.ws.onopen = res;
      this.ws.onerror = rej;
    });
    this.ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { res, rej } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        msg.error ? rej(new Error(JSON.stringify(msg.error))) : res(msg.result);
      }
    };
  }
  async send(method, params) {
    await this.ready;
    const id = ++this.id;
    const p = new Promise((res, rej) => this.pending.set(id, { res, rej }));
    this.ws.send(JSON.stringify({ id, method, params: params || {} }));
    return p;
  }
  async eval(expr) {
    const r = await this.send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error('page exception: ' + JSON.stringify(r.exceptionDetails).slice(0, 500));
    return r.result.value;
  }
  close() { try { this.ws.close(); } catch (e) {} }
}

async function waitForTitle(cdp, want, timeoutMs) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    const t = await cdp.eval('document.title').catch(() => '');
    if (t === want) return true;
    await sleep(250);
  }
  return false;
}

async function runWidth(width, height, mobile) {
  const tag = width + 'px';
  console.log(`\n===== WIDTH ${tag} =====`);
  const profile = `/tmp/wizard-test-profile-${width}-${Date.now()}`;
  const chrome = spawn(CHROME, [
    '--headless=new', '--remote-debugging-port=9222', '--no-sandbox',
    '--disable-gpu', '--hide-scrollbars', `--user-data-dir=${profile}`,
    `--window-size=${width},${height}`, 'about:blank',
  ], { stdio: 'ignore' });
  try {
    // Wait for DevTools endpoint
    let targets = null;
    for (let i = 0; i < 40; i++) {
      await sleep(500);
      try {
        const res = await fetch('http://127.0.0.1:9222/json/list');
        targets = await res.json();
        if (targets && targets.length) break;
      } catch (e) { /* not up yet */ }
    }
    if (!targets) throw new Error('Chrome DevTools did not come up');

    const url = `http://localhost:${PORT}/__wizard_test_harness.html?phase=1`;
    const created = await (await fetch('http://127.0.0.1:9222/json/new?' + encodeURIComponent(url), { method: 'PUT' })).json();
    const cdp = new CDP(created.webSocketDebuggerUrl);
    await cdp.send('Page.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: !!mobile });
    await cdp.send('Page.navigate', { url });

    const allChecks = [];
    for (let phase = 1; phase <= 3; phase++) {
      const ok = await waitForTitle(cdp, 'TESTS_DONE', 90000);
      if (!ok) {
        const body = await cdp.eval('document.getElementById("test-results") ? document.getElementById("test-results").textContent : "no results el"').catch(() => '?');
        console.log(`  !! phase ${phase}: TIMEOUT waiting for TESTS_DONE. results so far:\n${String(body).slice(0, 2000)}`);
        allChecks.push({ name: `phase ${phase} timeout`, pass: false, detail: String(body).slice(0, 300) });
        break;
      }
      const raw = await cdp.eval('document.getElementById("test-results").textContent');
      let parsed = null;
      try { parsed = JSON.parse(raw); } catch (e) { parsed = { checks: [{ name: 'results parse', pass: false, detail: String(raw).slice(0, 300) }] }; }
      for (const c of parsed.checks) {
        allChecks.push(c);
        console.log(`  ${c.pass ? 'PASS' : 'FAIL'}  ${c.name}${c.detail ? '  -- ' + c.detail : ''}`);
      }
      if (phase < 3) {
        // wait for the navigation to the next phase (title resets)
        const t0 = Date.now();
        while (Date.now() - t0 < 15000) {
          const t = await cdp.eval('document.title').catch(() => '');
          if (t !== 'TESTS_DONE') break;
          await sleep(250);
        }
      }
    }
    cdp.close();
    const fails = allChecks.filter((c) => !c.pass);
    console.log(`----- ${tag}: ${allChecks.length - fails.length}/${allChecks.length} passed -----`);
    return fails.length === 0;
  } finally {
    try { chrome.kill('SIGKILL'); } catch (e) {}
    try { execSync(`rm -rf ${profile}`); } catch (e) {}
  }
}

(async function main() {
  const arg = process.argv[2];
  const widths = arg === '390' ? [[390, 844, true]] : arg === '1280' ? [[1280, 800, false]] : [[1280, 800, false], [390, 844, true]];
  // Static server for frontend/
  const server = spawn('python3', ['-m', 'http.server', String(PORT)], { cwd: FRONTEND, stdio: 'ignore' });
  try {
    for (let i = 0; i < 20; i++) {
      await sleep(300);
      try { const r = await fetch(`http://localhost:${PORT}/wizard.js`); if (r.ok) break; } catch (e) {}
    }
    let ok = true;
    for (const [w, h, m] of widths) {
      const pass = await runWidth(w, h, m);
      if (!pass) ok = false;
    }
    console.log(ok ? '\nALL WIDTHS GREEN' : '\nFAILURES PRESENT');
    // Set exitCode (do NOT call process.exit here: it would skip the
    // finally below that removes the staged harness page).
    process.exitCode = ok ? 0 : 1;
  } finally {
    try { server.kill('SIGKILL'); } catch (e) {}
    try { fs.unlinkSync(HARNESS_DST); } catch (e) {}
  }
})().catch((e) => { console.error('DRIVER ERROR:', e); process.exit(2); });
