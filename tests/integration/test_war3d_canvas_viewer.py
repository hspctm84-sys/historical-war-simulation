"""V1.0c/V1.1 tests: offline RTK13-style canvas replay, verified headlessly.

Loads viewer/war3d/canvas2d_viewer.html in the locally installed
chrome-headless-shell (no network — nothing is downloaded) and proves the
renderer is a faithful view of immutable run data:

  - every unit lands exactly on its snapshot position at every step;
  - contact cues correspond exactly to combat events, at the attacker position;
  - rendering is deterministic (same t -> byte-identical canvas);
  - the page fetched only local files (true zero-network offline replay).

V1.1 adds, for the DEFAULT (Guju) bundle:
  - the engagement-follow camera (pure in t) zooms onto combat and manual
    input overrides it;
and for the opt-in naval bundle (?bundle=hansan):
  - the Hansan fleets replay with the same truth contract (2 warship units,
    6 combats) and render as hull+sail silhouettes, not infantry blocks.

V1.2 adds, for the DEFAULT (Guju) bundle:
  - an ESA WorldCover 10 m forest/water overlay tints the relief mesh. The
    engine grid itself still has ZERO forest cells (asserted below as the
    receipt for the modelling assumption): the overlay is VIEW-ONLY, never
    entered into the engine's terrain classes, routing costs or combat.

Requires node + a local chrome-headless-shell; skipped otherwise.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
VIEWER = REPO / "viewer" / "war3d" / "canvas2d_viewer.html"
HARNESS = REPO / "tests" / "integration" / "_war3d_canvas_harness.js"
PW = Path("C:/Users/hspct/AppData/Roaming/npm/node_modules/@playwright/mcp"
          "/node_modules/playwright")
CHS = Path("C:/Users/hspct/AppData/Local/ms-playwright/"
           "chromium_headless_shell-1234/chrome-headless-shell-win64/"
           "chrome-headless-shell.exe")

_NODE = shutil.which("node")
_HAS_NODE = _NODE is not None
_HAS_PW = PW.is_dir()
_HAS_CHS = CHS.is_file()
_CAN_RUN = _HAS_NODE and _HAS_PW and _HAS_CHS

pytestmark = pytest.mark.skipif(
    not _CAN_RUN,
    reason=("headless canvas verification needs node, a local playwright and a "
            "local chrome-headless-shell (all checked at import time); "
            f"node={_HAS_NODE} playwright={_HAS_PW} chromium={_HAS_CHS}"))


@pytest.fixture(scope="module")
def verdict():
    """Run the headless harness once and return its JSON verdict."""
    env = dict(__import__("os").environ, VIEWER_URL=VIEWER.as_uri())
    proc = subprocess.run([_NODE, str(HARNESS)], capture_output=True,
                          text=True, timeout=180, env=env, cwd=str(REPO),
                          encoding="utf-8", errors="replace")
    out = proc.stdout.strip()
    # harness prints JSON; keep the last JSON object if log noise precedes it
    start = out.find("{")
    data = json.loads(out[start:]) if start >= 0 else {}
    data["_exit"] = proc.returncode
    data["_stderr"] = proc.stderr.strip()[-2000:]
    return data


def test_headless_replay_is_faithful_to_truth(verdict):
    assert verdict.get("_exit") == 0, (
        f"headless harness failed: {verdict.get('_stderr')[:800]}")
    assert verdict["ok"] is True, f"renderer contract violated: {json.dumps(verdict)[:1200]}"


def test_units_land_on_snapshots(verdict):
    a = verdict["arrivals"]
    assert a["checked"] >= 3 * 8, "expected at least 24 step/unit arrivals"
    assert a["mismatched"] == 0, f"{a['mismatched']} units missed snapshots"


def test_contact_cues_match_combat_events(verdict):
    c = verdict["cues"]
    assert c["combatEvents"] == 1
    assert c["observedFirst"] is not None
    assert c["observedFirst"]["intensity"] == "battle"


def test_rendering_is_deterministic(verdict):
    assert verdict["determinism"]["same"] is True


def test_replay_used_no_network(verdict):
    assert verdict["offline"]["externalRequests"] == 0
    assert verdict["consoleErrors"] == []


def test_frames_were_drawn(verdict):
    shots = verdict["screenshots"]["bytes"]
    assert len(shots) == 5
    assert all(v > 2000 for v in shots.values()), "canvas produced empty frames"


@pytest.fixture(scope="module")
def tactical():
    """Probe the tactical camera + formation features the user asked for."""
    env = dict(__import__("os").environ, VIEWER_URL=VIEWER.as_uri())
    script = r"""
(async () => {
  const PW = require('C:/Users/hspct/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright');
  const CHS = 'C:/Users/hspct/AppData/Local/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe';
  const b = await PW.chromium.launch({ executablePath: CHS });
  const pg = await b.newPage();
  await pg.goto(process.env.VIEWER_URL, { waitUntil: 'load' });
  await pg.waitForFunction(() => window.__dsh && window.__dsh.ready(), { timeout: 8000 });
  const r = await pg.evaluate(() => {
    const d = window.__dsh, cs = d.canvasSize();
    const followDefault = d.followCamera();
    const box = d.tacticalBox(), cam = d.camera();
    const corners = [[box.x0,box.y0],[box.x1,box.y0],[box.x0,box.y1],[box.x1,box.y1]]
      .map(c => ({x:(c[0]-cam.ox)*cam.scale+cs.w/2, y:(c[1]-cam.oy)*cam.scale+cs.h/2}));
    const onScreen = corners.every(c => c.x>=-1 && c.x<=cs.w+1 && c.y>=-1 && c.y<=cs.h+1);
    const uids = window.WAR3D_BUNDLE.scenario.units.map(u => u.unit_id);
    d.setTime(2.6);
    const formations = uids.map(u => d.formationCount(u));
    const survivors = uids.map(u => d.survivors(u));
    d.setTime(0);
    const before = uids.map(u => d.survivors(u));
    // engagement-follow camera: pure in t, so it tightens onto combat without
    // breaking the determinism contract; manual input must override it
    const ev = window.WAR3D_BUNDLE.events.find(e => e.event_type === 'combat_engagement');
    d.setTime(ev.step);
    const cam1 = d.camera();
    const ap = d.unitPixel(ev.payload.attacker_loss.unit_id);
    const asx = (ap.x - cam1.ox) * cam1.scale + cs.w / 2;
    const asy = (ap.y - cam1.oy) * cam1.scale + cs.h / 2;
    const combatantOnScreen = asx >= 0 && asx <= cs.w && asy >= 0 && asy <= cs.h;
    d.setFollowCamera(false);
    d.setTime(1.0);
    const cam2 = d.camera();
    const manualSticks = cam2.scale === cam1.scale && cam2.ox === cam1.ox && cam2.oy === cam1.oy;
    d.setFollowCamera(true);
    d.setTime(0);
    return { onScreen, cam, box, canvas: cs, formations, survivors, before,
             followDefault, t0scale: cam.scale, combatScale: cam1.scale,
             zoomsAtCombat: cam1.scale > cam.scale * 1.5,
             combatantOnScreen, manualSticks };
  });
  await b.close();
  console.log(JSON.stringify(r));
})().catch(e => { console.log(JSON.stringify({error: e.message.split('\n')[0]})); process.exit(1); });
"""
    proc = subprocess.run([_NODE, "-e", script], capture_output=True,
                          text=True, timeout=180, env=env, cwd=str(REPO),
                          encoding="utf-8", errors="replace")
    out = proc.stdout.strip()
    start = out.find("{")
    return json.loads(out[start:]) if start >= 0 else {}


def test_camera_fits_the_tactical_box(tactical):
    """The map no longer dwarfs the action: the whole battle fits the frame."""
    assert tactical.get("onScreen") is True, "tactical box escapes the viewport"


def test_formations_scale_with_losses(tactical):
    """Units render as formations sized by survivors, not single markers."""
    f = tactical["formations"]
    assert all(isinstance(n, int) and 6 <= n <= 48 for n in f), f
    # the side that lost the battle must show a smaller formation afterwards
    assert min(f) < max(f), "all formations identical despite asymmetric losses"


def test_survivors_decrease_after_combat(tactical):
    before, after = tactical["before"], tactical["survivors"]
    assert any(a < b for a, b in zip(after, before)), "no unit took losses"
    assert all(a >= 0 for a in after), "negative personnel"


def test_engagement_camera_zooms_to_combat(tactical):
    """The view follows the action: combat tightens the frame on the two
    combatants, and manual pan/zoom takes control back (V1.1)."""
    t = tactical
    assert t.get("followDefault") is True, "follow camera must be ON by default"
    assert t["zoomsAtCombat"] is True, "camera did not tighten onto the engagement"
    assert t["combatScale"] > t["t0scale"], "no zoom at the combat step"
    assert t["combatantOnScreen"] is True, "combatant left the viewport at contact"
    assert t["manualSticks"] is True, "manual input does not override the camera"


# ---------------------------------------------------------------- V1.1: hansan
# The opt-in naval bundle (?bundle=hansan) keeps the DEFAULT bundle untouched,
# so the contract tests above keep holding; these probe the naval battle.

@pytest.fixture(scope="module")
def hansan():
    """Headless verdict for the opt-in Hansan naval bundle."""
    env = dict(__import__("os").environ,
               VIEWER_URL=VIEWER.as_uri() + "?bundle=hansan")
    proc = subprocess.run([_NODE, str(HARNESS)], capture_output=True,
                          text=True, timeout=180, env=env, cwd=str(REPO),
                          encoding="utf-8", errors="replace")
    out = proc.stdout.strip()
    start = out.find("{")
    data = json.loads(out[start:]) if start >= 0 else {}
    data["_exit"] = proc.returncode
    data["_stderr"] = proc.stderr.strip()[-2000:]
    return data


def test_hansan_bundle_replays_offline(hansan):
    assert hansan.get("_exit") == 0, (
        f"headless harness failed: {hansan.get('_stderr')[:800]}")
    assert hansan["ok"] is True, f"hansan renderer contract violated: {json.dumps(hansan)[:1200]}"
    assert hansan["offline"]["externalRequests"] == 0
    assert hansan["consoleErrors"] == []


def test_hansan_naval_units_land_on_snapshots(hansan):
    a = hansan["arrivals"]
    assert a["checked"] == 2 * 6           # 2 fleets x 6 steps
    assert a["mismatched"] == 0


def test_hansan_has_six_naval_combats(hansan):
    assert hansan["cues"]["combatEvents"] == 6
    assert hansan["cues"]["distinctSteps"] >= 5
    assert hansan["determinism"]["same"] is True


@pytest.fixture(scope="module")
def hansan_fleets():
    """Probe the naval rendering: warship fleets as hull+sail silhouettes."""
    env = dict(__import__("os").environ,
               VIEWER_URL=VIEWER.as_uri() + "?bundle=hansan")
    script = r"""
(async () => {
  const PW = require('C:/Users/hspct/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright');
  const CHS = 'C:/Users/hspct/AppData/Local/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe';
  const b = await PW.chromium.launch({ executablePath: CHS });
  const pg = await b.newPage();
  await pg.goto(process.env.VIEWER_URL, { waitUntil: 'load' });
  await pg.waitForFunction(() => window.__dsh && window.__dsh.ready(), { timeout: 8000 });
  const r = await pg.evaluate(() => {
    const d = window.__dsh, cs = d.canvasSize();
    const u = window.WAR3D_BUNDLE.scenario.units;
    const warships = u.filter(x => x.mobility_class === 'warship').length;
    const uids = u.map(x => x.unit_id);
    // fleets scale with survivors like land formations do
    d.setTime(3.5);
    const formations = uids.map(x => d.formationCount(x));
    const survivors = uids.map(x => d.survivors(x));
    d.setTime(0);
    const before = uids.map(x => d.survivors(x));
    // engagement camera frames the first combat
    const ev = window.WAR3D_BUNDLE.events.find(e => e.event_type === 'combat_engagement');
    d.setTime(ev.step);
    const cam = d.camera();
    // fleet pixels: sample a window around each fleet at engagement zoom and
    // count pixels that are NOT the sea background (hull/sail/shadow/wake)
    const cv = document.getElementById('cv');
    const ctx2 = cv.getContext('2d');
    const coverage = uids.map(uid => {
      const p = d.unitPixel(uid);
      const sx = Math.round((p.x - cam.ox) * cam.scale + cs.w / 2);
      const sy = Math.round((p.y - cam.oy) * cam.scale + cs.h / 2);
      if (sx < 10 || sy < 10 || sx > cs.w - 10 || sy > cs.h - 10) return null;
      const data = ctx2.getImageData(sx - 8, sy - 8, 17, 17).data;
      let nonBg = 0;
      for (let i = 0; i < data.length; i += 4) {
        const r = data[i], g = data[i+1], bl = data[i+2];
        if (Math.abs(r-30) + Math.abs(g-79) + Math.abs(bl-122) > 90) nonBg++;
      }
      return nonBg;
    });
    d.setTime(0);
    return { warships, formations, survivors, before, coverage, of: 17*17,
             zoom: cam.scale };
  });
  await b.close();
  console.log(JSON.stringify(r));
})().catch(e => { console.log(JSON.stringify({error: e.message.split('\n')[0]})); process.exit(1); });
"""
    proc = subprocess.run([_NODE, "-e", script], capture_output=True,
                          text=True, timeout=180, env=env, cwd=str(REPO),
                          encoding="utf-8", errors="replace")
    out = proc.stdout.strip()
    start = out.find("{")
    return json.loads(out[start:]) if start >= 0 else {}


def test_hansan_fleets_render_as_ships(hansan_fleets):
    f = hansan_fleets
    assert f.get("warships") == 2, "both Hansan units must be warships"
    assert all(isinstance(n, int) and 6 <= n <= 48 for n in f["formations"]), f
    assert min(f["formations"]) < max(f["formations"]), "identical fleet sizes despite losses"
    assert any(a < b for a, b in zip(f["survivors"], f["before"])), "no fleet took losses"
    # hull+sail silhouettes cover real pixels at engagement zoom
    assert all(c is not None and c > 20 for c in f["coverage"]), f["coverage"]
    assert f["zoom"] > 2.0, "engagement camera did not zoom onto the naval battle"


# ------------------------------------------------------------------- V1.2: land
# cover overlay. The engine's DEM classification yields ZERO forest cells for
# Guju (the receipt below), while the engine itself defines a forest class; an
# ESA WorldCover 10 m mask now tints forest/water onto the relief mesh as a
# VIEW-ONLY assumption -- the engine's terrain classes stay authoritative.

@pytest.fixture(scope="module")
def landcover():
    """Probe the land-cover overlay on the DEFAULT (Guju) bundle."""
    env = dict(__import__("os").environ, VIEWER_URL=VIEWER.as_uri())
    script = r"""
(async () => {
  const PW = require('C:/Users/hspct/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright');
  const CHS = 'C:/Users/hspct/AppData/Local/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe';
  const b = await PW.chromium.launch({ executablePath: CHS });
  const pg = await b.newPage();
  await pg.goto(process.env.VIEWER_URL, { waitUntil: 'load' });
  await pg.waitForFunction(() => window.__dsh && window.__dsh.ready(), { timeout: 8000 });
  const r = await pg.evaluate(() => {
    const d = window.__dsh, cs = d.canvasSize();
    const B = window.WAR3D_BUNDLE;
    const present = d.landcoverPresent();
    // the gap this overlay closes: the engine grid itself has 0 forest cells
    const rows = B.scenario.grid.rows;
    let engineForest = 0;
    for (const row of rows) for (const c of row) if (c === 'forest') engineForest++;
    // sample the overlay at engine-cell resolution
    const NX = B.scenario.grid.width, NY = B.scenario.grid.height;
    let forest = 0, water = 0;
    for (let gy = 0; gy < NY; gy += 2)
      for (let gx = 0; gx < NX; gx += 2) {
        const c = d.landcoverCell(gx, gy);
        if (c === 10) forest++; else if (c === 80) water++;
      }
    // rendered pixels: forest tint = engine colour lerped 0.7 toward
    // [76,122,69], then multiplied by the Lambertian brightness 0.34..1.06
    d.setFollowCamera(false);
    d.setTime(0);
    const ctx2 = document.getElementById('cv').getContext('2d');
    let forestPx = 0, total = 0;
    for (let y = 30; y < cs.h - 30; y += 9)
      for (let x = 30; x < cs.w - 30; x += 9) {
        const p = ctx2.getImageData(x, y, 1, 1).data;
        total++;
        let best = 1e9;
        for (const bb of [0.4, 0.6, 0.8, 1.0]) {
          const dd = Math.abs(p[0]-76*bb) + Math.abs(p[1]-122*bb) + Math.abs(p[2]-69*bb);
          if (dd < best) best = dd;
        }
        if (best < 60) forestPx++;
      }
    const prov = B.landcover && B.landcover.provenance;
    return { present, engineForest, forest, water,
             sampled: Math.ceil(NX/2) * Math.ceil(NY/2),
             forestPx, total, provenance: prov && prov.product };
  });
  await b.close();
  console.log(JSON.stringify(r));
})().catch(e => { console.log(JSON.stringify({error: e.message.split('\n')[0]})); process.exit(1); });
"""
    proc = subprocess.run([_NODE, "-e", script], capture_output=True,
                          text=True, timeout=180, env=env, cwd=str(REPO),
                          encoding="utf-8", errors="replace")
    out = proc.stdout.strip()
    start = out.find("{")
    return json.loads(out[start:]) if start >= 0 else {"error": "no JSON from probe"}


def test_landcover_overlay_present_on_default_bundle(landcover):
    """Guju's relief now shows forest/water from real land-cover data."""
    assert landcover.get("present") is True, "land-cover overlay missing"
    assert "WorldCover" in (landcover.get("provenance") or ""), \
        "provenance must name the source product"


def test_landcover_overlay_closes_the_forest_gap(landcover):
    """The engine grid has 0 forest cells; the overlay supplies them, and the
    supplied counts must be a real share of the window (not noise)."""
    assert landcover["engineForest"] == 0, \
        "the engine grid now has forest cells; the assumption tag is stale"
    assert landcover["forest"] > 0.25 * landcover["sampled"], \
        f"forest share too low: {landcover['forest']}/{landcover['sampled']}"
    assert landcover["water"] > 0, "no water/river cells at all"


def test_landcover_overlay_actually_renders(landcover):
    """The tint is visible on the canvas, not just present in the data."""
    share = landcover["forestPx"] / landcover["total"]
    assert share > 0.20, f"forest-tinted pixels only {share:.1%} of the canvas"


