# Session Handoff — Historical-War-Simulation (2026-09-17)

**Everything in this session is COMMITTED and PUSHED.** A new session can start
from a clean checkout of `origin/master` (`cc86fbd`) and continue without
reconstructing any state. This file is the only context needed.

---

## 0. Where things stand

| Item | Status |
|---|---|
| Branch / head | `master` @ `cc86fbd`, local == `origin/master` (no divergence) |
| Pushed commits | 9 total on origin: 7 through `0881171` + `4d80f75` (V1.1) + `cc86fbd` (V1.2) |
| Test suite | **350 passed / 0 failed** in ~43 s (`python -m pytest -q`) |
| Goal | `goal-fe3c7119-...` marked **complete** |
| Working tree leftovers | only `src/war_sim.egg-info/*` churn (never committed), `data/geospatial/war3d/guju/esa_worldcover_N39E123.tif` (69 MB, gitignored), and this `research_notes/` dir (untracked, local) |

## 1. What was delivered this session

### V1.1 — `4d80f75` (naval fleets + engagement camera)
- `mobility_class === "warship"` units render as **hull+sail fleets** scaled by
  survivors, bow waves, routed scatter; headings follow the route tangent.
- **Engagement-follow camera**: gaussian bump per contact (σ = 0.55 d), target
  is a **pure function of t** → byte-identical canvas for a given t. Default ON;
  `[follow]` toggles; wheel/drag/zoom/`[fit]` hand control to the user.
- `?bundle=<name>` switcher: `document.write` during parse (synchronous,
  file://-safe, zero network). **The DEFAULT Guju bundle is never swapped** so
  its contract tests keep passing.
- Files: `viewer/war3d/canvas2d_viewer.html`, `scripts/build_war3d_bundle.py`
  (`--out-name`), `viewer/war3d/run_bundle_hansan.js`.

### V1.2 — `cc86fbd` (land-cover overlay)
- **ESA WorldCover 10 m v100 (2020, CC BY 4.0)**, tile `N39E123`, downloaded
  ONCE from the public S3 mirror at **build** time; runtime stays offline.
- Guju window 205×265 @0.25 km → **forest 35 263 cells (65%), water 1 406,
  cropland 14 646**. Spatially sane (forest 82% north → 45% south; water in the
  southern estuary bands, longest run 4.8 km).
- **View-only**: tints the relief mesh + canopy speckle; never enters
  `scenario.grid.rows`, routing or combat. The engine grid still asserts
  **0 forest cells** — that is a standing pytest receipt for the
  modelling-assumption tag.
- Files: `scripts/build_war3d_landcover.py` (new),
  `data/geospatial/war3d/guju/landcover.json` (derived mask; raw tif gitignored),
  builder wiring, viewer overlay + legend.

## 2. Environment facts a new session must know

- Repo: `D:\AI\Historical-War-Simulation`, branch `master`.
- Headless verification: node + locally installed Playwright + chrome-headless-shell:
  - `PW = require('C:/Users/hspct/AppData/Roaming/npm/node_modules/@playwright/mcp/node_modules/playwright')`
  - `CHS = 'C:/Users/hspct/AppData/Local/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe'`
    (bundled Playwright wants build 1217 → **always pass executablePath**)
- Korean Windows locale → **cp949** codec:
  - set `$env:PYTHONIOENCODING="utf-8"` before Python prints non-ASCII;
  - pass `encoding="utf-8", errors="replace"` to every `subprocess.run`;
  - avoid em-dash/Non-ASCII in `print()` strings (crashed a builder print once).
- `page.evaluate()` runs in the BROWSER context — helper functions must be
  defined *inside* the evaluate callback, not in Node scope.
- Network egress IS available this session (S3 / hydrosheds / zenodo / copernicus
  all returned 200). An earlier round's note "all hosts fail TLS handshake" is
  superseded/outdated.
- Tests that touch the viewer: `tests/integration/test_war3d_canvas_viewer.py`
  (17 tests, ~4 s). Full suite: `python -m pytest -q` (~43 s).

## 3. Rebuild / re-verify recipes

```powershell
cd D:\AI\Historical-War-Simulation
$env:PYTHONIOENCODING = "utf-8"

# rebuild bundles (Guju default + Hansan opt-in)
python scripts/build_war3d_bundle.py --run runs/verified/contracts/RUN-SCN-GUJU-1019-DEM-VALIDATION-ead7f5ea2d01 --battle guju
python scripts/build_war3d_bundle.py --run runs/verified/contracts/RUN-SCN-HANSAN-1592-DEM-NAVAL-2665a5424fe3 --battle hansan --out-name run_bundle_hansan.js

# (re)derive the land-cover overlay from the cached raw tile
python scripts/build_war3d_landcover.py --battle guju --force

# verify
python -m pytest -q
node "D:/AI/project_j/research_notes/war-sim-viz/tactical/_v12_smoke.js"   # local smoke probe
```

Open the replay offline:
`file:///D:/AI/Historical-War-Simulation/viewer/war3d/canvas2d_viewer.html`
(Hansan: append `?bundle=hansan`).

## 4. Governing invariants (do not break these)

- **Determinism**: same t → byte-identical `dataURL`. The follow camera stays
  closed-form in t; never add eased/carried state to the camera.
- **Replay contract**: `payload.path` = FULL remaining route; step dest ==
  `payload.new_position` == snapshot arrival; combat at end-of-step. Events use
  top-level `step`; `step_index` lives INSIDE `payload`.
- **View-only layer**: never mutate `scenario.grid.rows` / saved runs. New
  terrain-derived visuals are tagged assumptions (design doc §7.3).
- Bundle must stay zero-external-asset (no images) so `toDataURL` is untainted;
  DEM geo bounds must equal scenario grid geo bounds (builder exit 5).
- `__dsh` API surface: `unitPixel` / `snapshotPixel` (0.5 px), `formationCount`
  6..48, `camera()` / `tacticalBox()` / `followCamera()` / `setFollowCamera()`
  / `engagement()` / `landcoverCell()` / `landcoverPresent()`.
- Git: no force-push, no history rewrite; push requires user approval
  (this session's push was pre-approved).

## 5. Honest open follow-ups (optional, not commitments)

1. **WorldCover licence verification before any redistribution** — the code and
   docs carry a "verify before redistribution" note; CC BY 4.0 believed correct.
2. **Promote land cover into engine truth** would require adding forest cells
   to a scenario *definition* with `assumption_ids` and RE-SIMULATING — that
   changes run_id/events and breaks the committed bundles + tests. That is why
   the overlay was deliberately view-only. Only do this on a NEW run, not the
   verified Guju/Hansan ones.
3. **Rivers as lines**: WorldCover water covers wide rivers/reservoirs only;
   narrow streams could come from OSM waterways (Overpass) or HydroRIVERS as a
   second build-time layer. Not needed for the current windows.
4. Design doc `docs/TERRAIN_VISUALIZATION_DESIGN.md` roadmap has no further
   scheduled phases after V1.2 — the next item is whatever the user asks for.

## 6. Records already written

- `D:\AI\memory\agent-memory\shared_agents\SHARED_SUCCESS_FAILURE_LOG.md` —
  round-5 entry with all 3 successes, 4 recorded failures/fixes, sha256
  prefixes of every deliverable, and "human action needed: none".
- `docs/TERRAIN_VISUALIZATION_DESIGN.md` — V1.1 and V1.2 marked ✅ delivered
  with implementation notes, receipts, and provenance; §4 item 4 records that
  option (a) was chosen view-only.
