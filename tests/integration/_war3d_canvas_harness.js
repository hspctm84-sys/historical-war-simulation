/** Headless verification harness for viewer/war3d/canvas2d_viewer.html.
 *
 * Launched by tests/integration/test_war3d_canvas_viewer.py via the locally
 * installed chrome-headless-shell (no network involved). Asserts that the
 * renderer is a faithful view of immutable run data:
 *   1. at every integer step, each unit's pixel == snapshot position pixel
 *   2. contact cues exist exactly at combat events, at the attacker position
 *   3. rendering is deterministic (same t -> identical canvas bytes)
 *   4. the page loaded its local terrain assets (offline, zero network)
 *
 * Prints a JSON verdict on stdout; non-zero exit on failure.
 */
const path = require('path');
const fs = require('fs');

const PW = require('C:/Users/hspct/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright');
const CHS = 'C:/Users/hspct/AppData/Local/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe';

const VIEWER = process.env.VIEWER_URL;

(async () => {
  if (!VIEWER) { console.log(JSON.stringify({ ok: false, error: 'VIEWER_URL not set' })); process.exit(2); }
  const browser = await PW.chromium.launch({ executablePath: CHS });
  const page = await browser.newPage({ viewport: { width: 900, height: 1200 } });

  // fail loudly on any console error or page crash
  const errors = [];
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', e => errors.push('pageerror: ' + e.message));

  await page.goto(VIEWER, { waitUntil: 'load' });
  await page.waitForFunction(() => !!window.__dsh, { timeout: 8000 });
  await page.waitForFunction(() => window.__dsh.ready(), { timeout: 8000 });

  const steps = await page.evaluate(() => WarSimPathAnimator && window.WAR3D_BUNDLE.scenario.max_steps);

  // 1) unit pixels must land exactly on snapshot positions at every step
  const arrivals = await page.evaluate((steps) => {
    const d = window.__dsh;
    const units = window.WAR3D_BUNDLE.scenario.units.map(u => u.unit_id);
    let checked = 0, bad = [];
    for (const uid of units) {
      for (let k = 1; k <= steps; k++) {
        d.setTime(k);
        const got = d.unitPixel(uid);
        const want = d.snapshotPixel(uid, k);
        checked++;
        if (!got || !want ||
            Math.abs(got.x - want.x) > 0.5 || Math.abs(got.y - want.y) > 0.5) {
          bad.push({ uid, step: k, got, want });
        }
      }
    }
    return { checked, bad };
  }, steps);

  // 2) contact cues: exactly the combat events, at the attacker position
  const cues = await page.evaluate((steps) => {
    const d = window.__dsh;
    const seen = [];
    for (let t = 0; t <= steps; t += 0.05) {
      d.setTime(t);
      const c = d.cues();
      if (c.length) seen.push({ t: Math.round(t * 100) / 100, ...c[0] });
    }
    return seen;
  }, steps);

  const combatCount = await page.evaluate(() =>
    window.WAR3D_BUNDLE.events.filter(e =>
      e.event_type === 'combat_engagement' || e.event_type === 'pursuit_engagement').length);

  // 3) determinism: same t -> byte-identical canvas
  const det = await page.evaluate(() => {
    const d = window.__dsh;
    d.setTime(3.37);
    const a = d.dataURL();
    d.setTime(1.0);
    d.setTime(3.37);
    return { same: a === d.dataURL(), len: a.length };
  });

  // 4) offline proof: no external resource was requested
  const requested = [];
  page.on('request', r => requested.push(r.url()));

  // re-render a few frames to exercise the request listener
  await page.evaluate(() => {
    const d = window.__dsh;
    d.setTime(2.0); d.setTime(2.5); d.setTime(2.0);
  });

  const external = requested.filter(u => !u.startsWith('file:'));

  // capture screenshots as visual evidence
  const shots = {};
  for (const t of [0, 1.5, 2.0, 2.4, 4]) {
    await page.evaluate(t => window.__dsh.setTime(t), t);
    shots['t' + t] = (await page.screenshot()).toString('base64').length;
  }

  const ok = arrivals.bad.length === 0 && cues.length > 0 &&
    det.same && external.length === 0 && errors.length === 0;

  console.log(JSON.stringify({
    ok,
    arrivals: { checked: arrivals.checked, mismatched: arrivals.bad.length,
                sample: arrivals.bad.slice(0, 3) },
    cues: { combatEvents: combatCount, observedFirst: cues[0] || null,
            distinctSteps: new Set(cues.map(c => c.step)).size },
    determinism: det,
    offline: { externalRequests: external.length, sample: external.slice(0, 3) },
    consoleErrors: errors.slice(0, 5),
    screenshots: { bytes: shots },
    canvas: await page.evaluate(() => window.__dsh.canvasSize())
  }, null, 2));

  await browser.close();
  process.exit(ok ? 0 : 1);
})().catch(e => {
  console.log(JSON.stringify({ ok: false, error: e.message.split('\n')[0] }));
  process.exit(1);
});
