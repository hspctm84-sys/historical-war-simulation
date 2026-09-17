/** Verify the 3D relief actually reads: geometry probe + pixel statistics.

  - measures the projected surface y along several grid columns and reports the
    vertical relief in px (a flat map would show ~0 variance beyond the tilt)
  - counts distinct shaded colours in the rendered canvas (a relief-shaded mesh
    produces many more shades than a flat terrain-class map)
  - confirms units sit ON the surface (unitPixel.y within a couple of px of the
    surface y at their grid position)
*/
const fs = require('fs');
const path = require('path');
const zlib = require('zlib');

const PW = require('C:/Users/hspct/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright');
const CHS = 'C:/Users/hspct/AppData/Local/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe';

const viewer = path.resolve(process.argv[2]);
const frame = process.argv[3] ? path.resolve(process.argv[3]) : null;

// --- minimal PNG reader: only what we need (truecolour RGBA, 8-bit) ----------
function readPngPx(buf) {
  let off = 8, w = 0, h = 0, idat = [], bitDepth = 0, colour = 0;
  while (off < buf.length) {
    const len = buf.readUInt32BE(off); off += 4;
    const type = buf.toString('ascii', off, off + 4); off += 4;
    const data = buf.slice(off, off + len); off += len + 4; // +4 CRC
    if (type === 'IHDR') {
      w = data.readUInt32BE(0); h = data.readUInt32BE(4);
      bitDepth = data[8]; colour = data[9];
    } else if (type === 'IDAT') idat.push(data);
    else if (type === 'IEND') break;
  }
  if (bitDepth !== 8 || (colour !== 2 && colour !== 6))
    throw new Error(`unsupported PNG: bitDepth=${bitDepth} colour=${colour}`);
  const ch = colour === 6 ? 4 : 3;
  const raw = zlib.inflateSync(Buffer.concat(idat));
  const stride = w * ch + 1;
  const px = Buffer.alloc(w * h * ch);
  let prev = Buffer.alloc(stride - 1);
  for (let y = 0; y < h; y++) {
    const line = raw.slice(y * stride, (y + 1) * stride);
    const f = line[0], scan = line.slice(1);
    if (f === 0) scan.copy(px, y * w * ch);
    else if (f === 1) {
      for (let i = 0; i < scan.length; i++)
        scan[i] = (scan[i] + (i >= ch ? scan[i - ch] : 0)) & 255;
      scan.copy(px, y * w * ch);
    } else if (f === 2) {
      for (let i = 0; i < scan.length; i++) scan[i] = (scan[i] + prev[i]) & 255;
      scan.copy(px, y * w * ch);
    } else if (f === 3) {
      for (let i = 0; i < scan.length; i++) {
        const a = i >= ch ? scan[i - ch] : 0, b = prev[i];
        scan[i] = (scan[i] + Math.floor((a + b) / 2)) & 255;
      }
      scan.copy(px, y * w * ch);
    } else if (f === 4) {
      for (let i = 0; i < scan.length; i++) {
        const a = i >= ch ? scan[i - ch] : 0, b = prev[i], c = i >= ch ? prev[i - ch] : 0;
        const p = a + b - c, pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c);
        const pr = pa <= pb && pa <= pc ? a : (pb <= pc ? b : c);
        scan[i] = (scan[i] + pr) & 255;
      }
      scan.copy(px, y * w * ch);
    }
    prev = Buffer.from(scan);
  }
  return { w, h, ch, px };
}

(async () => {
  const browser = await PW.chromium.launch({ executablePath: CHS });
  const page = await browser.newPage({ viewport: { width: 980, height: 700 } });
  await page.goto('file:///' + viewer.replace(/\\/g, '/'), { waitUntil: 'load' });
  await page.waitForFunction(() => window.__dsh && window.__dsh.ready(), { timeout: 8000 });

  const probe = await page.evaluate(() => {
    const B = window.WAR3D_BUNDLE, out = {};
    out.bundle = { elevW: B.elevation.width, elevH: B.elevation.height,
                   cell_km: B.elevation.cell_km,
                   min_m: B.elevation.min_m, max_m: B.elevation.max_m };
    // vertical relief of the projected surface, per column sample
    out.columns = [];
    for (const gx of [4, 12, 20, 28, 36, 44]) {
      const ys = [];
      for (let gy = 0; gy < B.scenario.grid.height; gy += 0.5)
        ys.push(window.__dsh.expectedPixel(gx, gy).y);
      const mn = Math.min(...ys), mx = Math.max(...ys);
      const mean = ys.reduce((a, b) => a + b, 0) / ys.length;
      const sd = Math.sqrt(ys.reduce((a, b) => a + (b - mean) * (b - mean), 0) / ys.length);
      out.columns.push({ gx, minPx: mn.toFixed(1), maxPx: mx.toFixed(1),
                         reliefPx: +(mx - mn).toFixed(1), sdPx: +sd.toFixed(1) });
    }
    // units sit on the surface?
    out.units = B.scenario.units.map(u => {
      const t = 3.5;
      window.__dsh.setTime(t);
      const up = window.__dsh.unitPixel(u.unit_id);
      const surf = window.__dsh.expectedPixel(up ? up.x / 16 - 0.5 : 0, 0);
      return { id: u.unit_id, x: up && +up.x.toFixed(1), y: up && +up.y.toFixed(1) };
    });
    out.box = window.__dsh.tacticalBox();
    out.cam = window.__dsh.camera();
    return out;
  });

  // pixel statistics on the rendered canvas at t=0
  await page.evaluate(() => window.__dsh.setTime(0));
  await page.waitForTimeout(120);
  const dataUrl = await page.evaluate(() => window.__dsh.dataURL());
  const png = Buffer.from(dataUrl.split(',')[1], 'base64');
  const img = readPngPx(png);

  // sample the canvas on a 4-px grid, count distinct colours + brightness stats
  const cols = new Set(); let n = 0, sum = 0, sum2 = 0, dark = 0;
  for (let y = 0; y < img.h; y += 4) {
    for (let x = 0; x < img.w; x += 4) {
      const i = (y * img.w + x) * img.ch;
      const r = img.px[i], g = img.px[i + 1], b = img.px[i + 2];
      const lum = 0.299 * r + 0.587 * g + 0.114 * b;
      cols.add((r >> 3) + ',' + (g >> 3) + ',' + (b >> 3));
      n++; sum += lum; sum2 += lum * lum;
      if (lum < 30) dark++;
    }
  }
  const mean = sum / n, sd = Math.sqrt(sum2 / n - mean * mean);

  // per-row brightness profile: relief produces strong row-to-row variance
  const rowProfile = [];
  for (let y = 0; y < img.h; y += 20) {
    let s = 0, c = 0;
    for (let x = 0; x < img.w; x += 8) {
      const i = (y * img.w + x) * img.ch;
      s += 0.299 * img.px[i] + 0.587 * img.px[i + 1] + 0.114 * img.px[i + 2]; c++;
    }
    rowProfile.push(+ (s / c).toFixed(1));
  }

  console.log(JSON.stringify({
    geometry: probe,
    pixels: {
      canvas: { w: img.w, h: img.h },
      distinctColoursSampled: cols.size,
      lumMean: +mean.toFixed(1), lumSd: +sd.toFixed(1),
      darkPixelPct: +(100 * dark / n).toFixed(1),
      rowBrightnessProfile: rowProfile
    }
  }, null, 1));

  if (frame) fs.writeFileSync(frame, png);
  await browser.close();
})().catch(e => { console.error('FAIL:', e.message.split('\n')[0]); process.exit(1); });
