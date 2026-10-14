/** V1.1 smoke check: Guju (default) + Hansan (?bundle=hansan) bundles.
 *  Verifies, for EACH bundle, headlessly in chrome-headless-shell:
 *    - page loads offline, zero console errors, zero external requests
 *    - every unit lands on its snapshot at every step (tolerance 0.5 px)
 *    - contact cues exist exactly at combat events
 *    - rendering is deterministic (same t -> identical canvas bytes)
 *    - follow camera: ON by default, zooms at combat, manual override sticks
 *    - naval branch: warship units render the fleet path (hansan only)
 *  Prints one JSON line per bundle. TEMP script (not committed as a test).
 */
const PW = require('C:/Users/hspct/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright');
const CHS = 'C:/Users/hspct/AppData/Local/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe';
const VIEWER = 'file:///D:/AI/Historical-War-Simulation/viewer/war3d/canvas2d_viewer.html';

const BUNDLES = [
  { name: 'guju', url: VIEWER },
  { name: 'hansan', url: VIEWER + '?bundle=hansan' },
];

(async () => {
  const browser = await PW.chromium.launch({ executablePath: CHS });
  for (const bnd of BUNDLES) {
    const out = { bundle: bnd.name };
    try {
      const page = await browser.newPage({ viewport: { width: 900, height: 1200 } });
      const errors = [];
      page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
      page.on('pageerror', e => errors.push('pageerror: ' + e.message));
      const requested = [];
      page.on('request', r => requested.push(r.url()));

      await page.goto(bnd.url, { waitUntil: 'load' });
      await page.waitForFunction(() => window.__dsh && window.__dsh.ready(), { timeout: 8000 });

      out.meta = await page.evaluate(() => {
        const s = window.WAR3D_BUNDLE.scenario;
        return {
          run_id: window.WAR3D_BUNDLE.run_id,
          units: s.units.map(u => ({ id: u.unit_id, mob: u.mobility_class, side: u.side })),
          max_steps: s.max_steps,
          combat: window.WAR3D_BUNDLE.events.filter(e =>
            e.event_type === 'combat_engagement' || e.event_type === 'pursuit_engagement').length,
          engageR: s.grid.engagement_radius_km,
        };
      });

      // arrivals
      out.arrivals = await page.evaluate(() => {
        const d = window.__dsh;
        const steps = window.WAR3D_BUNDLE.scenario.max_steps;
        const units = window.WAR3D_BUNDLE.scenario.units.map(u => u.unit_id);
        let checked = 0, bad = 0;
        for (const uid of units)
          for (let k = 1; k <= steps; k++) {
            d.setTime(k);
            const g = d.unitPixel(uid), w = d.snapshotPixel(uid, k);
            checked++;
            if (!g || !w || Math.abs(g.x - w.x) > 0.5 || Math.abs(g.y - w.y) > 0.5) bad++;
          }
        return { checked, mismatched: bad };
      });

      // cues: one per combat event, at the right steps
      out.cues = await page.evaluate(() => {
        const d = window.__dsh;
        const steps = window.WAR3D_BUNDLE.scenario.max_steps;
        const seen = new Set();
        for (let t = 0; t <= steps; t += 0.05) {
          d.setTime(t);
          d.cues().forEach(c => seen.add(c.step));
        }
        return { distinctSteps: seen.size, steps: [...seen].sort((a, b) => a - b) };
      });

      // determinism (follow cam is ON by default -> it must not break this)
      out.determinism = await page.evaluate(() => {
        const d = window.__dsh;
        d.setTime(2.37);
        const a = d.dataURL();
        d.setTime(0.5);
        d.setTime(2.37);
        return { same: a === d.dataURL(), len: a.length };
      });

      // follow camera: default ON, zooms at combat, manual override sticks
      out.camera = await page.evaluate(() => {
        const d = window.__dsh, cs = d.canvasSize();
        const res = {};
        res.followDefault = d.followCamera();
        // t=0 -> tactical fit; t=combatStep -> engagement zoom
        d.setTime(0);
        const c0 = d.camera();
        const ev = window.WAR3D_BUNDLE.events.find(e => e.event_type === 'combat_engagement');
        d.setTime(ev.step + 0.0);
        const c1 = d.camera();
        res.t0scale = c0.scale; res.combatScale = c1.scale;
        res.zoomsAtCombat = c1.scale > c0.scale * 1.5;
        // engagement box framed on screen
        const e1 = d.engagement(ev.step + 0.0);
        res.engagementFramed = !!e1 && e1.weight > 0.9;
        // combatant lands on screen while framed
        const uid = ev.payload.attacker_loss.unit_id;
        const p = d.unitPixel(uid);
        const sx = (p.x - c1.ox) * c1.scale + cs.w / 2, sy = (p.y - c1.oy) * c1.scale + cs.h / 2;
        res.combatantOnScreen = sx >= 0 && sx <= cs.w && sy >= 0 && sy <= cs.h;
        // manual override sticks (follow OFF -> setTime does not move the cam)
        d.setFollowCamera(false);
        d.setTime(1.0);
        const c2 = d.camera();
        res.manualSticks = c2.scale === c1.scale && c2.ox === c1.ox && c2.oy === c1.oy;
        d.setFollowCamera(true);
        d.setTime(0);
        return res;
      });

      // naval branch: warship units must render non-empty pixels in their own
      // colour region (hull/sail) — sampled from the canvas around the unit
      out.naval = await page.evaluate(() => {
        const d = window.__dsh, cs = d.canvasSize();
        const naval = window.WAR3D_BUNDLE.scenario.units
          .filter(u => u.mobility_class === 'warship');
        if (!naval.length) return { warships: 0 };
        const res = { warships: naval.length, samples: [] };
        const ev = window.WAR3D_BUNDLE.events.find(e => e.event_type === 'combat_engagement');
        // keep follow ON: the engagement camera frames the fleets close enough
        // that hulls/sails cover several pixels each
        d.setTime(ev ? ev.step + 0.0 : 0);
        const c = d.camera();
        const cv = document.getElementById('cv');
        const ctx2 = cv.getContext('2d');
        for (const u2 of naval) {
          const p = d.unitPixel(u2.unit_id);
          const sx = Math.round((p.x - c.ox) * c.scale + cs.w / 2);
          const sy = Math.round((p.y - c.oy) * c.scale + cs.h / 2);
          if (sx < 8 || sy < 8 || sx > cs.w - 8 || sy > cs.h - 8) {
            res.samples.push({ uid: u2.unit_id, offscreen: true }); continue;
          }
          const data = ctx2.getImageData(sx - 6, sy - 6, 13, 13).data;
          let nonBg = 0;
          for (let i = 0; i < data.length; i += 4) {
            // sea background is dark blue ~(30,79,122); sails are side colour
            // joseon #4d93e8 / japan #e8503d; hulls near-black
            const r = data[i], g = data[i + 1], bl = data[i + 2];
            if (Math.abs(r - 30) + Math.abs(g - 79) + Math.abs(bl - 122) > 90) nonBg++;
          }
          res.samples.push({ uid: u2.unit_id, nonBgPx: nonBg, of: 169 });
        }
        d.setFollowCamera(true);
        d.setTime(0);
        return res;
      });

      out.offline = requested.filter(u => !u.startsWith('file:')).length;
      out.consoleErrors = errors;
      await page.close();
    } catch (e) {
      out.error = e.message.split('\n')[0];
    }
    console.log(JSON.stringify(out));
  }
  await browser.close();
})().catch(e => { console.log(JSON.stringify({ fatal: e.message.split('\n')[0] })); process.exit(1); });
