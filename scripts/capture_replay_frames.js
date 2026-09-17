/** Capture PNG frames of the offline replay for design review.

  node scripts/capture_replay_frames.js \
      --viewer viewer/war3d/canvas2d_viewer.html --outdir /tmp/frames

Uses the locally installed chrome-headless-shell; no network. The assertions
that matter live in tests/integration/_war3d_canvas_harness.js — this script
only produces pictures for human/visual review.
*/

const fs = require('fs');
const path = require('path');

const PW = require('C:/Users/hspct/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright');
const CHS = 'C:/Users/hspct/AppData/Local/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe';

function parse(argv) {
  const o = { viewer: null, outdir: '.', times: [0, 1, 2, 2.25, 2.5, 4, 6] };
  for (let i = 2; i < argv.length; i++) {
    if (argv[i] === '--viewer') o.viewer = argv[++i];
    else if (argv[i] === '--outdir') o.outdir = argv[++i];
    else if (argv[i] === '--times') o.times = argv[++i].split(',').map(Number);
  }
  return o;
}

(async () => {
  const a = parse(process.argv);
  if (!a.viewer) { console.error('usage: --viewer <html> --outdir <dir>'); process.exit(2); }
  const viewer = path.resolve(a.viewer);
  const out = path.resolve(a.outdir);
  fs.mkdirSync(out, { recursive: true });

  const browser = await PW.chromium.launch({ executablePath: CHS });
  const page = await browser.newPage({ viewport: { width: 900, height: 1200 } });
  await page.goto('file:///' + viewer.replace(/\\/g, '/'), { waitUntil: 'load' });
  await page.waitForFunction(() => window.__dsh && window.__dsh.ready(), { timeout: 8000 });
  for (const t of a.times) {
    await page.evaluate(t => window.__dsh.setTime(t), t);
    await page.waitForTimeout(120);
    const buf = await page.screenshot();
    const f = path.join(out, `frame_t${t}.png`);
    fs.writeFileSync(f, buf);
    console.log(`t=${t} -> ${f} (${buf.length} bytes)`);
  }
  await browser.close();
})().catch(e => { console.error('FAIL:', e.message.split('\n')[0]); process.exit(1); });
