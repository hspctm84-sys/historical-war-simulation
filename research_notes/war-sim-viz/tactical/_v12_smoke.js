/** V1.2 smoke check: land-cover overlay on the Guju (default) bundle.
 *  - overlay present in the default bundle, absent in the hansan bundle
 *  - forest/water cells resolve through __dsh.landcoverCell
 *  - forest-tinted + speckled pixels actually appear in the rendered canvas
 *    (forest tint = engine class colour lerped 0.7 toward [76,122,69], then
 *     multiplied by the Lambertian brightness 0.34..1.06)
 *  - offline + deterministic still hold
 */
const PW = require('C:/Users/hspct/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright');
const CHS = 'C:/Users/hspct/AppData/Local/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe';
const VIEWER = 'file:///D:/AI/Historical-War-Simulation/viewer/war3d/canvas2d_viewer.html';

const BUNDLES = [
  { name: 'guju', url: VIEWER, expectOverlay: true },
  { name: 'hansan', url: VIEWER + '?bundle=hansan', expectOverlay: false },
];

// distance of a pixel from the forest colour family (b = brightness)
function distForest(r, g, b) {
  // sample the tint range at a few brightnesses; take the minimum
  let best = 1e9;
  for (const bb of [0.4, 0.6, 0.8, 1.0]) {
    const fr = 76 * bb, fg = 122 * bb, fb = 69 * bb;
    const d = Math.abs(r - fr) + Math.abs(g - fg) + Math.abs(b - fb);
    if (d < best) best = d;
  }
  return best;
}
function distWater(r, g, b) {
  let best = 1e9;
  for (const bb of [0.4, 0.6, 0.8, 1.0]) {
    const wr = 111 * bb, wg = 159 * bb, wb = 196 * bb;
    const d = Math.abs(r - wr) + Math.abs(g - wg) + Math.abs(b - wb);
    if (d < best) best = d;
  }
  return best;
}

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

      out.present = await page.evaluate(() => window.__dsh.landcoverPresent());

      // probe cells: scan the grid for forest/water through the API
      out.cells = await page.evaluate(() => {
        const d = window.__dsh;
        const s = window.WAR3D_BUNDLE.scenario;
        const NX = s.grid.width, NY = s.grid.height;
        let forest = 0, water = 0, other = 0;
        for (let gy = 0; gy < NY; gy += 2)
          for (let gx = 0; gx < NX; gx += 2) {
            const c = d.landcoverCell(gx, gy);
            if (c === 10) forest++; else if (c === 80) water++; else if (c) other++;
          }
        return { forest, water, other, sampled: Math.ceil(NX / 2) * Math.ceil(NY / 2) };
      });

      // rendered pixels: sample the canvas on a grid and classify
      out.pixels = await page.evaluate(() => {
        const d = window.__dsh, cs = d.canvasSize();
        d.setFollowCamera(false);
        d.setTime(0);
        const ctx2 = document.getElementById('cv').getContext('2d');
        function distForest(r, g, b) {
          let best = 1e9;
          for (const bb of [0.4, 0.6, 0.8, 1.0]) {
            const d2 = Math.abs(r - 76 * bb) + Math.abs(g - 122 * bb) + Math.abs(b - 69 * bb);
            if (d2 < best) best = d2;
          }
          return best;
        }
        function distWater(r, g, b) {
          let best = 1e9;
          for (const bb of [0.4, 0.6, 0.8, 1.0]) {
            const d2 = Math.abs(r - 111 * bb) + Math.abs(g - 159 * bb) + Math.abs(b - 196 * bb);
            if (d2 < best) best = d2;
          }
          return best;
        }
        let forestPx = 0, waterPx = 0, total = 0;
        for (let y = 30; y < cs.h - 30; y += 9)
          for (let x = 30; x < cs.w - 30; x += 9) {
            const p = ctx2.getImageData(x, y, 1, 1).data;
            total++;
            if (distForest(p[0], p[1], p[2]) < 60) forestPx++;
            else if (distWater(p[0], p[1], p[2]) < 60) waterPx++;
          }
        return { forestPx, waterPx, total };
      });

      out.determinism = await page.evaluate(() => {
        const d = window.__dsh;
        d.setTime(1.5);
        const a = d.dataURL();
        d.setTime(0.5); d.setTime(1.5);
        return { same: a === d.dataURL() };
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
