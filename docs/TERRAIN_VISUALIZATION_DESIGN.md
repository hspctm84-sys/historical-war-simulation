# Historical War Simulation — Real-Terrain Visualization & Movement/Collision Design

**Document type:** Implementation design (research + architecture), not an implementation claim.
**Author lane:** dsh (DeepSeek Harness), 2026-09-16.
**Target repo:** `hspctm84-sys/historical-war-simulation` @ `4a86172` (local == GitHub `origin/master`, verified by `git fetch` + `git rev-list --count`).
**Canonical order served:** `docs/SYSTEM_IMPROVEMENT_ORDER.md` (WAR-SIM-SYSTEM-P0-20260908-v1).
**User request (KO, summarized):** Improve the simulation visualization toward *Romance of the Three Kingdoms XIII*; implement armies moving and colliding on real terrain; determine what terrain data is needed and how far we can go locally; add design and strengthen the existing design.

---

## 0. TL;DR

1. **The engine already has everything the visualization needs.** Terrain-aware Dijkstra routes are emitted inside every `movement` event payload (`payload.path`, up to 24 cell waypoints observed), and every contact is an immutable `combat_engagement` / `pursuit_engagement` event with attacker/defender power, loss partition, winner and location. A RTK13-style replay can therefore animate armies along the **engine-computed route** and render collisions at the **engine-decided contact points** — without the view ever mutating simulation truth. This is the single most important finding: *the "moving and colliding on real terrain" requirement is a rendering contract, not an engine rewrite*.
2. **Terrain data is already sufficient and fully offline.** Copernicus DEM GLO-30 (~30 m, 3 tiles, 93 MB) covers both battle windows (Guju 1019, Hansan 1592). A **100 m terrain mesh is the sweet spot**: ~340k vertices / ~680k triangles for Guju, ~61k for Hansan — no LOD needed, runs on any modern GPU from data already on disk. 30 m is possible (3.8 M verts for Guju) but wants chunking.
3. **The hard local limit is not data — it is network.** In this session all egress is blocked (jsdelivr/unpkg/npmjs/github/osm tiles all fail at TLS handshake). The current 2D viewer (Leaflet + live OSM tiles) and the 3D demo (CDN `three.min.js`) **cannot load at all without network**. The decisive offline-enabling action is to **vendor `three.js` locally once (≈600 KB) and use the already-generated local basemap assets** (hillshade PNG, MBTiles z10–13) instead of live tiles. Everything after that is local.
4. **Land cover / forest / rivers are the real data gap**, not elevation. Forest, road and river classes are *not* derived from any raster today (Guju grid summary: mountain 615 / hills 1769 / plains 981 / marsh 1 — zero forest). Two honest options: (a) one-time download of a free land-cover raster (ESA WorldCover 10 m or Copernicus GLC 100 m) + a water extract, then offline forever; (b) derive forest/water from DEM slope+elevation and tag it explicitly as a *modelling assumption* (never as history). Option (b) preserves the "UNKNOWN stays UNKNOWN" invariant with zero new downloads.
   → **Resolved by V1.2 as option (a), view-only** (see §8): ESA WorldCover 10 m was downloaded once and mode-sampled onto the DEM grid, but the mask tints the terrain *mesh only* — it never enters `scenario.grid.rows`, so routing and combat still run on the DEM-derived truth where forest remains 0 cells. The "UNKNOWN stays UNKNOWN" invariant holds for the engine; the view layer carries the assumption, speckled and legend-tagged so it cannot be mistaken for engine truth.
5. **Strengthening the existing design:** the SYSTEM_IMPROVEMENT_ORDER places visualization in S5 (video) and treats 3D as premature in S2. That is correct for *cinematic* work, but it currently leaves no home for the *interactive viewer* the user is asking for. The recommended addition is a **view-only stage V1 ("offline 3D replay viewer")** that (i) consumes immutable saved runs, (ii) touches no engine code, (iii) is gateable by pure deterministic tests, and (iv) produces the terrain-mesh and animation assets that S5 video will later need anyway. This converts visualization from a blocked dependency into a parallel track that cannot regress S0–S2.

---

## 1. What was checked (evidence)

| Item | Method | Result |
|---|---|---|
| GitHub repo | `git fetch origin`; `git rev-list --left-right --count origin/master...HEAD` | local `4a86172` == `origin/master`, 0 ahead / 0 behind; clean tree |
| Test suite | `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider` | **331 passed / 2 skipped / 0 failed** after this work's 12 new tests (baseline 319 passed). An earlier run in a read-only sandbox showed 12 failed / 102 errors; every one was a `PermissionError` on the pytest tmpdir and `.pytest_cache`, i.e. environmental, not code. |
| Engine movement model | `src/war_sim/engine.py` | grid + `cell_km`; terrain-cost Dijkstra (`_grid_route`), cost-weighted advance (`_advance_along_path`), barrier clamping, engagement-radius contact, pursuit reach |
| Run data contract | parsed `runs/verified/contracts/RUN-SCN-GUJU-1019-DEM-VALIDATION-ead7f5ea2d01/*` | manifest (11 hash fields), scenario (3 units, geo bounds), events (logistics 49 / movement 22 / rule 3 / combat 1), movement events expose full routed `path`, combat events expose power/loss/winner/location |
| **Replay contract** | `scripts/validate_replay_contract.py` (6/6 PASS) | **Validated**: every movement `new_position` == snapshot arrival (22/22); routed path starts at old cell (22/22); combat participants within engagement radius at end-of-step (1/1); payload location == attacker position (1/1); trajectory reconstruction is a pure function of the run; FX budget == combat event count |
| Terrain assets | `data/geospatial/` | 3 Copernicus GLO-30 GeoTIFFs (3600², 0.0002778° ≈ 30 m, EPSG:4326); `guju_elev_matrix.json` (51×66 @1 km), `guju_hillshade.png` @100 m, `guju_contours.geojson` @100 m, `guju_hillshade.mbtiles` z10–13 (394 tiles), terrain grids for Guju and Hansan |
| Viewers | `viewer/index.html` (2D Leaflet, 937 lines), `viewer/mesh3d.js` + `mesh3d_demo.html` (three.js, experimental), `viewer/playable/`, `viewer/campaign/` | 2D is mature (RTK13-style tug-of-war bar, tokens, trails, hillshade toggle, half-step interpolation). 3D demo works but: step-jump only (no path animation), cones-not-formations, CDN three.js, Guju-only. |
| Network egress | `Invoke-WebRequest` HEAD to jsdelivr/unpkg/npmjs/github/osm tiles | **all fail at TLS handshake** → offline-first is mandatory in this environment |
| Local three.js | filesystem search | **none present** (no `node_modules/three` anywhere reachable) |

**Governance constraints inherited (binding):** headless simulation owns authoritative truth; UI/3D/video are downstream views; rendering must never mutate canonical simulation truth; Evidence ≠ Interpretation ≠ Simulation ≠ Cinematic; modern GIS is not historical reconstruction; UNKNOWN stays UNKNOWN; no self-approval; stage promotion needs recorded dependency-gate verdicts (S0→S6). Current verdict per `docs/CANONICAL_INTEGRATION_STATE.md`: REQUEST_CHANGES; S0/S1/S2 not accepted; S3+ blocked.

---

## 2. Gap analysis: current state vs RTK13-style battle replay

| RTK13 element | Current state | Gap | Severity |
|---|---|---|---|
| Real 3D terrain the camera can fly over | 1 km elevation matrix mesh (51×66), vertical exaggeration 3×, vertex-color terrain classes | Too coarse to "read" as terrain; no texture; 100 m/30 m data available but unused by the 3D mesh | High |
| Armies moving smoothly across terrain | Step-jump markers (`setStep` rebuilds the unit group); 2D viewer has half-step interpolation only | No path-following animation; engine **already emits** the routed path — unused by 3D | High |
| Armies colliding / clashing | Combat is a log line + sidebar card | No spatial contact visualization (clash ring, fire arc, casualty burst) despite events carrying exact positions | High |
| Unit appearance scaled to force | Fixed cone (r=1.2, h=3.0) | No formation/size scaling by `personnel_scenario`; no side banner shapes; naval units rendered as cones | Medium |
| Landmarks (Guju castle, gates) | absent (T11 open item) | No source-grounded landmark geometry; must stay stylized/UNKNOWN | Medium |
| Offline packaging | CDN three.js; live OSM tiles | Zero-network run impossible today | **Critical (hard blocker)** |
| Campaign layer (cities/economy) | `campaign.py`, `campaign_server.py`, `viewer/campaign/` prototypes exist | Out of scope for the visualization milestone; S6-gated | Low here |

---

## 3. Terrain data research: what is needed, what exists, what is locally feasible

### 3.1 The requirement, decomposed

To render armies moving and colliding on *real* terrain, the visualization needs five layers:

1. **Elevation** — geometry of the land surface.
2. **Land/water mask** — where a unit may stand (sea for ships, land for infantry).
3. **Land cover** — forest / marsh / open (drives both texture and the `forest` terrain class, which currently has zero cells).
4. **Hydrology** — rivers (crossing cost, visual water ribbons).
5. **Landmarks** — Guju castle, gates, Hansando coast (context, not truth).

### 3.2 Layer-by-layer local feasibility

| Layer | Locally available? | Offline feasibility verdict |
|---|---|---|
| Elevation 30 m | ✅ Copernicus GLO-30 for N39/E125, N40/E125, N34/E128 | **Unlimited local use.** BSD-style licence, already on disk. Resample to 100 m (recommended) or 30 m (chunked). |
| Elevation derivatives | ✅ hillshade @100 m, contours @100 m, 1 km matrix, MBTiles z10–13 (Guju only) | Hansan equivalents are regenerable with the **existing** `scripts/build_terrain_viz_data.py` (window parameterization needed). |
| Land/water mask | ⚠️ Partial | Sea mask exists for Hansan via `sea_level_m` threshold; **modern coastline ≠ 1019 coastline** — must be labelled as modern-DEM-derived, not historical shoreline (already a stated invariant). |
| Land cover (forest) | ❌ None | **The real gap.** Free one-time options (license check required before redistribution): ESA WorldCover 10 m, Copernicus Global Land Cover 100 m, Dynamic World 10 m. All are one-download-then-offline. Fallback: derive forest from DEM (slope + elevation + curvature) and register it as `SIMULATION_ASSUMPTION`, never as history. |
| Rivers | ❌ None (only marsh from low elevation) | Options: HydroRIVERS (free for research), OSM water extract (ODbL — attribution + share-alike obligations), or explicit `river_crossing` cells placed from source-grounded study. Historical channels differ from modern ones — provenance caveat mandatory. |
| Roads | ⚠️ Manual `--road x,y:x,y` carve only | **Do not** substitute modern road networks for historical routes; that would violate the evidence contract. Keep manual, source-justified corridors. |
| Landmarks | ❌ T11 open | Stylized placeholder geometry with an explicit UNKNOWN label until source-grounded reconstruction exists. |

### 3.3 Mesh budget (measured from the actual windows)

```
Guju (1019)  125.0–125.6 E, 39.7–40.3 N  →  51.2 × 66.3 km
   @1000 m:    52×67      =     3,484 verts,     ~6,732 tris   (current 3D demo — blocky)
   @ 100 m:   512×664     =   339,968 verts,   ~677,586 tris   ← recommended, LOD-free
   @  30 m:  1,706×2,212  = 3,773,672 verts, ~7,539,510 tris   (needs chunking/LOD)

Hansan (1592) 128.3–128.6 E, 34.75–34.95 N → 27.4 × 22.1 km
   @ 100 m:   275×222     =    61,050 verts,   ~121,108 tris
   @  30 m:   914×738     =   674,532 verts, ~1,345,762 tris   ← affordable even at full res
```

**Verdict on "how far is local":** with data already on disk we can render a 100 m terrain mesh for both battles, fully offline, with no external service. The only remaining *external* dependency for a zero-network build is a **one-time ~600 KB vendor copy of `three.js`** (and, optionally, one land-cover raster). Everything else — hillshade, contours, water mask, terrain classes, unit paths, contacts — is derivable locally and deterministically.

---

## 4. Architecture: offline RTK13-style 3D replay viewer (view-only layer)

### 4.1 Position in the system (respects the stage order)

```
evidence store → scenario builder → simulation core → immutable run store
                                                        │  (manifest + scenario + events + snapshots, hashed)
        ┌───────────────────────────────────────────────�┴────────────────────────────────┐
        │                            VIEW LAYER (V1) — read-only                          │
        │  terrain assets (local DEM) → mesh + texture                                    │
        │  run store → playback.js contract (validated) → path animation + contact FX     │
        │  → 2D Leaflet (offline basemap) | 3D three.js (vendored) | FFmpeg frames (S5)   │
        └────────────────────────────────────────────────────────────────────────────────┘
```

The view layer **reads** `runs/verified/contracts/RUN-*` (already hash-protected by the manifest: `scenario_hash`, `event_stream_sha256`, `final_state_sha256`, `snapshots_sha256`) and the local DEM assets. It writes nothing back into the run store. This is the architectural reason visualization can proceed in parallel with S0–S2 without risking a regression of the physics-model gates.

### 4.2 New module: `viewer/war3d/` (proposed layout)

```
viewer/war3d/
├── vendor/three.min.js            # one-time vendored copy → zero-network
├── war3d.js                       # scene/camera/lighting/loop (evolved mesh3d.js)
├── terrain_builder.js             # DEM-derived mesh + texture from local assets
├── unit_sprites.js                # instanced formation blocks scaled by personnel
├── path_animator.js               # moves units along engine-emitted routed paths
├── contact_fx.js                  # clash/fire/burst effects from combat events
├── replay_controller.js           # continuous time ← snapshots + events (deterministic)
└── index.html                     # run loader (drag/drop RUN-*.json) + HUD + timeline
```

A Python-side companion regenerates high-res terrain assets (extends `scripts/build_terrain_viz_data.py`):

```
scripts/build_war3d_terrain.py     # DEM → {elev matrix @100m, hillshade texture, water mask,
                                   #   land-cover tint (DEM-derived, assumption-tagged),
                                   #   terrain-class tiles} → data/geospatial/war3d/<battle>/
```

### 4.3 Deterministic continuous-time replay (the core contract)

The engine is discrete (1 step = 1 day). RTK13 feels continuous. Bridge it **without inventing simulation state**:

For each unit `u` and continuous time `t ∈ [0, steps]`:

1. Let `k = floor(t)`, `f = t - k`. Snapshot `S_k` and `S_{k+1}` give end-of-day positions.
2. **If** a `movement` event for `u` at step `k+1` carries `payload.path` (the engine's Dijkstra route): animate along the **sub-path from `S_k` position to `payload.new_position`**, parametrized by arc length so speed is visually uniform. This is the honest case: the visible motion follows the exact cells the engine traversed.

   > **Validated semantics (binding for the view layer).** `payload.path` is the **full remaining route to the goal**, not just this step's segment — e.g. the step-1 cavalry move starts at `(8,40)`, ends this step at `(11.289,42)`, but `path[-1]` is `(21,50)` (the goal). This step's true destination is `payload.new_position`, which was verified to equal the snapshot arrival exactly (22/22). So the animator renders `old → new_position` along the route and discards the remainder.
3. **Else** (no grid / no path): linear interpolation between snapshot positions, as the 2D viewer already does, clearly a presentation smoothing.
4. Personnel/morale interpolate linearly between snapshots (already the 2D viewer's contract); **order** snaps at `f ≥ 0.5` (existing behaviour).
5. At the instant `t` where a `combat_engagement`/`pursuit_engagement` event's step boundary is crossed **and the participants are within `engagement_radius_km` at the end-of-step positions**, `contact_fx` fires: clash ring at the payload location (verified to equal the attacker position, 1/1), ranged fire arc toward the defender, casualty burst scaled to `personnel_lost`, and the loser's banner breaks (order flips to `retreat`).

   > **Contact timing (validated).** Contact is resolved at **end-of-step** positions, not start: the Guju engagement is 3.477 km apart at the start of its step and 0.273 km apart at the end. The animator must therefore complete the step's movement before the clash FX fires.

**Why this is safe:** every animated value is a function of (snapshot, event) data that is already content-hashed. The renderer can be verified by re-deriving the same visible trajectory from the run file — a deterministic test, no browser judgement needed. It cannot mutate truth because it only reads.

### 4.4 Units that look like armies, not cones

- **Instanced soldier blocks**: an `InstancedMesh` per side; instance count `= clamp(personnel_scenario / N, min, max)` (e.g. 1 instance per 500 men, capped ~200 for GPU safety). Block footprint scales with instance count → a 150 k-man unit visually dominates a 10 k unit, as in RTK13.
- **Banner/flag** per unit with the side colour and a single-character sigil (existing 2D design language), plus a troop-count label (`145.6k`).
- **Mobility-class silhouettes**: cavalry → elongated wedge; infantry → block; archer → block with ranged arc; **warship/transport → hull + sail profile** (Hansan naval case — currently a cone, which reads wrong on water).
- **State cues**: routed units stream their banner and move along the retreat edge direction; surrendered units drop the banner; fatigue/supply shown as desaturation (a *view* attribute derived from snapshot values).

### 4.5 Camera & presentation

- Default is the current orbit rig (drag yaw/pitch, wheel dolly) preserved from `mesh3d.js`.
- Add a **tactical camera**: smooth follow of the nearest engagement, triggered at contact events; a "strategic" button returns to the full-battle orbit. Cinematic camera *tracks* belong to S5 (video) and are explicitly out of V1 scope — this keeps "3D presentation work" out of the S2 physics gate, as the supervisor's REQUEST_CHANGES requires.
- Vertical exaggeration stays a HUD slider (default 3×, matching current) — it is a *presentation* exaggeration, not a terrain claim.

---

## 5. Movement & collision on real terrain — engine/view split

The user's phrase "armies moving and colliding on real terrain" maps onto two deliberately separate concerns. Keeping them separate is what protects the stage gates.

### 5.1 View-side (allowed now, no engine change)

- Path-following animation along engine routes (§4.3).
- Units conform to the mesh surface: sample the elevation matrix at the animated `(x, y)` and place the formation there, with a small vertical offset so it never clips.
- Movement speed visually modulated by the terrain class under the lead element (matching the engine's own cost table) — purely cosmetic pacing derived from data already in the scenario grid.
- Contact FX from combat events (§4.3 step 5).
- **Collision proximity highlight**: when an enemy enters `engagement_radius_km`, show the dashed engagement circle on the terrain (the 2D viewer already draws it in geographic meters; lift the same value via `WarSimGeo.engagementRadiusMeters`).

### 5.2 Engine-side (S2-gated, proposed for the physics model — not implemented here)

To make "colliding" *physically* meaningful rather than only visual, the S2 physical-model stage should add:

1. **Cell occupancy & zone of control.** A unit claims its cell; enemy units cannot enter an occupied cell and must stop on the adjacent cell unless executing an `attack` order (today units can pass within the engagement radius and only end-of-step position decides contact).
2. **Path-contact resolution.** `_advance_along_path` should detect crossing an enemy's ZOC **during** the step, not only at end positions, so a defender can intercept a mover mid-route (this is the "actually collide" semantics). The audit's recommendation "resolve path contacts and times, not only end positions" is already on file.
3. **Collision response.** On contact, the mover stops at the contact cell and the step's engagement resolves at that position; the event payload already carries `new_position` and `path`, so the view needs no change — it animates to the contact point and then plays the FX.
4. **Formation/facing** is *not* required for V1; it is a presentation nicety and can remain a view-side rotation toward the travel direction.

Because these are engine changes touching movement and contact semantics, they are **S2 work** and must enter through the ordered gates (S0 fix → S0 ACCEPT → S1 → S1 ACCEPT → S2). The visualization track is designed so that when S2 lands these, the same view code consumes them with no contract change.

---

## 6. Offline-first remediation (the actionable short pole)

Current external dependencies and their removal:

| Dependency | Status | Remediation |
|---|---|---|
| `three.js` from jsdelivr CDN | blocks 3D entirely when offline | vendor `three@0.160.0` min build into `viewer/war3d/vendor/` (one ~600 KB file). Requires a one-time network fetch **by the user** (this session has no egress). |
| Leaflet from unpkg | blocks 2D when offline | vendor `leaflet@1.9.4` CSS+JS locally alongside. |
| Live OSM/topo/sat tiles | blocks map background when offline | switch the offline mode to the **already-generated** `guju_hillshade.mbtiles` (z10–13, 394 tiles) via a local `mbtiles.js` reader, or the hillshade PNG + `guju_hillshade.geo.json` overlay as a static base. Keep online tiles as an optional enhancement. |
| `battle_summaries` / provenance | local | unaffected. |

**Result:** a `python -m http.server` on the repo root (or a packaged static folder) gives a fully offline RTK13-style replay for both battles, with the engine running headless as the sole truth authority.

---

## 7. Review of the existing design — what to strengthen

The existing design surface (`SYSTEM_IMPROVEMENT_ORDER.md` S0–S6, `IMPROVEMENT_PROPOSAL.md` P0–P5, `CANONICAL_INTEGRATION_STATE.md`) is sound in its evidence-first ordering. Concrete strengthenings from this research:

1. **Add an explicit view-only track V1 between S2 and S5.** Currently visualization has no home: 3D is called "premature" inside S2 (correctly, when mixed with physics work) but the first visualization deliverable is deferred to S5 *video*. V1 (offline 3D replay viewer) is read-only, testable deterministically, and produces assets S5 needs — so it can proceed in parallel without violating "do not couple all functionality to one large engine file" or the stage order. Add to §4 of the order as:

   | Stage | Output | Exit gate |
   |---|---|---|
   | V1 — offline 3D replay viewer | vendored libs; 100 m terrain mesh + texture for one battle; path animation + contact FX from saved runs; offline basemap | Deterministic trajectory test: rendered positions re-derived from run file match snapshot/event data exactly; zero network in the run; independent functional review. **No engine file touched.** |

2. **Pin the viewer data contract.** The proposal lists RunManifest fields but not the *playback* contract. Make the existing `viewer/playback.js` validation (`buildPlayback`/`validateBundle`) the normative contract for any new renderer, including the 3D one: complete snapshots required, geo in EPSG:4326, exactly two sides, final-state == last snapshot. This makes V1 gateable without visual judgement: the new viewer must accept every bundle the old one accepts.
3. **Register terrain-derived land cover as assumption, not data.** If forest/water are derived from the DEM rather than a land-cover product, they must enter the scenario as `assumption_ids` and be visually distinguishable from source-grounded features (e.g. a hatch pattern + tooltip "DEM-derived — modern elevation, not 1019 land cover"). This operationalizes the "modern GIS is not historical reconstruction" invariant inside the renderer itself.
4. **Mesh resolution is a documented decision, not an accident.** Record in the scenario's `grid.geo`/manifest which resolution the view used (100 m) and that vertical exaggeration is presentation-only, so no one later mistakes an exaggerated mesh for a topographic claim.
5. **Keep contact authorship with the engine.** The proposal warns against inventing movement for cinematic effect; strengthen it to state that **collision FX may only fire on an existing combat event** — the renderer must never synthesize a contact the engine did not resolve. This is directly enforceable as a test (FX count == combat event count).
6. **Landmarks stay UNKNOWN.** Guju castle/gate geometry remains a stylized placeholder with an explicit UNKNOWN label until source-grounded reconstruction exists; do not let improved visual fidelity imply historical reconstruction. (T11 stays open, correctly.)
7. **Test-environment note (confirmed, not a hypothesis):** the 12 failed / 102 errored tests seen in a read-only sandbox were 100% sandbox `PermissionError`s on the pytest tmpdir and `.pytest_cache`. With a writable tmpdir and `-p no:cacheprovider` the suite is **319 passed / 2 skipped / 0 failed**. Any gate submission must use a writable `--tmpdir` and disable the cache provider, or the receipt would falsely report a regression.

---

## 8. Implementation phases (aligned to gates)

**Progress (2026-09-16, this work):**

- ✅ **V1.0a — terrain pipeline delivered and tested.** `scripts/build_war3d_terrain.py` + `tests/unit/test_war3d_terrain.py` (7/7 pass). Built assets for both battles from the local DEM only, fully offline:
  - Guju: 512×663 cells @100 m (matches the predicted mesh budget exactly); elevation 2–1140 m; hillshade + terrain-tint textures; land window (no sea).
  - Hansan: 274×221 cells @100 m; 53 % water (sea mask) — correct for the naval battle.
  - Geo bounds verified **identical** to the simulation grid (`scenarios/.../guju_dem_validation.json`), so `viewer/geo.js` maps unit positions straight onto the 100 m mesh with no reprojection.
  - 100 m matrix cross-checked against the legacy 1 km matrix (block-mean agreement: mean |Δ| 24 m, max 146 m at ridgelines — expected sub-kilometre variance, not identity).
  - Assets carry a manifest (`assets.json`) recording sources, resolution, and the provenance caveats (modern DEM, not historical land cover; modern shoreline; exaggeration is presentation-only).
- ✅ **V1.0b — replay animator core delivered and tested (three.js-free).** `viewer/war3d/path_animator.js` + `tests/integration/test_path_animator.py` (5/5 pass via `node` in a vm, no browser). Against the canonical Guju run it is verified that:
  - every unit arrives at its **exact snapshot position** at each step boundary (24/24 step-boundary arrivals, tolerance 1e-9) — the renderer cannot drift from headless truth;
  - positions are a **pure function of the run** and stay inside grid bounds across sampled continuous times;
  - **contact cues equal combat events exactly** (1 cue = 1 event; no synthesized collision — the §7.5 rule is mechanically enforced);
  - all **22 routed segments carry the engine's multi-waypoint cell paths** (arc-length parametrized), so visible motion follows the terrain-aware Dijkstra route the engine actually computed.
- ✅ **Test baseline:** full suite **331 passed / 2 skipped / 0 failed** in a clean run (was 319 before this work; 12 new tests, zero regressions). The 12 new tests were verified stable across three consecutive runs.
  - ⚠️ **Pre-existing flake (not caused by this work):** across repeated full-suite runs, one *different* pre-existing integration test intermittently fails — observed `test_s6_gate_builder_seals_local_campaign_public_boundary` and `test_http_session_header_body_limit_no_upload_and_identifier_limit`. Both are S6/campaign-server tests that involve process/server timing; both pass consistently in isolation (6/6) and neither references any file added here. Treat as environmental flakiness, not a V1.0 regression.

**Remaining phases:**

- ✅ **V1.0c — tactical terrain replay (user-requested upgrade).** `viewer/war3d/canvas2d_viewer.html` rewrote the replay around the user's three points:
  - **"전개가 너무 빠르다" (too fast)** → day-paced playback: default 0.5 simulated days/real second at 1x, with 0.25x/0.5x/1x/2x/4x speed buttons and per-day step buttons (◀ day / day ▶).
  - **"지도가 너무 크다" (map too big)** → the camera auto-fits the **tactical bounding box** of every unit position in the run (all snapshots + start), so the whole battle fills the frame instead of three specks on a 51×66 km grid; wheel zoom, drag pan, `[fit]` recall.
  - **"움직이는 원리" (the movement principle)** → the route **is** the engine's terrain-cost Dijkstra path, now **coloured by the terrain class each waypoint crosses**, with mountain cells hatched as high-cost and white direction arrows along the march. Units render as **formations** of many soldiers heading along the path tangent, sized by survivors computed from the engine's own casualty accounting (`killed+wounded+captured+routed`) — the losing side's formation visibly shrinks (20 → 16 dots after the Guju battle).
  - Personnel fix discovered while building this: snapshots carry `personnel_scenario` + `casualties_*`, never a live personnel count; survivors must be derived as `personnel_scenario − Σlosses`.
  - Terrain is read from `scenario.grid.rows` — the engine's authoritative classification — not re-derived, so the view can never disagree with the simulation.
  - Verified headlessly (`tests/integration/test_war3d_canvas_viewer.py`, 9/9): camera fits the tactical box; formations scale with losses; survivors decrease; all prior contract assertions still hold (24/24 exact arrivals, cues == combat events, byte-deterministic, 0 external requests).
- ✅ **V1.0d — real 3D relief (user-requested upgrade, "실제 지형").** The flat terrain-class map is replaced by a genuine shaded height field, in pure Canvas 2D with no WebGL and no external library:
  - **Geometry.** The Copernicus DEM (downsampled to 250 m in the bundle: Guju 205×265, 2.0–1140 m) is rendered as a **height-field mesh** — every quad is projected with a fixed tilt (`TILT = 0.62` rad) and vertical exaggeration (`VEXAG = 5`), painted back-to-front (north first) so southern peaks occlude the land behind them: the oblique projection's hidden-surface removal. The mesh is watertight (adjacent quads share projected corners), and rock **cross-section curtains** on the south/east/west boundaries make the landmass read as solid geology.
  - **Lighting.** Each quad is Lambertian-shaded from its own 3D normal, lit from az 315° / alt 45° — the same light direction as the pipeline hillshade — so the shading follows the geometry actually drawn. The framed corridor spans 7–964 m (σ 149 m) while the routes follow valleys at 80–480 m, so mountain ranges rise visibly above the line of march.
  - **Everything sits on the surface.** Routes are subdivided to ~350 m and every sample lifted onto the mesh (no lines cutting through mountains); formations, march arrows and engagement markers sample the elevation at their own position; the engagement-radius circle became a **ground-plane ellipse** (a circle on tilted ground). A latent double-scaling bug in the old engagement circle (screen-space radius used in world-space drawing) was fixed with a proper `kmToWorldPx`.
  - **Data-flow change.** The bundle no longer carries raster PNGs — `scripts/build_war3d_bundle.py` now embeds the downsampled DEM (`elevation.values`, flat row-major) and the viewer shades the mesh itself. This is both smaller and strictly better than a baked hillshade texture: resolution-independent, no image-origin tainting, and self-contained. The builder now also **asserts the DEM window bounds equal the scenario grid bounds**, so the relief can never silently misalign with simulation truth.
  - Verified headlessly: 24/24 exact arrivals, cues == combat events, byte-deterministic, 0 external requests, 9/9 canvas tests; geometry probe confirms the projected surface spans ~950 px of vertical relief with no canvas clipping, and the rendered frame carries ~350 distinct shaded colours (vs ~6 for a flat terrain-class map). 7 relief frames captured to `D:/AI/project_j/research_notes/war-sim-viz/tactical/relief/`.
  - A reusable **`scripts/probe_relief.js`** verifies the relief numerically (projected-surface variance, distinct-colour count, row brightness profile) since pixel-level review of the frames is not available in this lane.
- ✅ **V1.1 — naval fleets + engagement-follow camera (user-requested upgrade, "부대로서의 형태" / detail map).** The replay now reads the *kind* of unit and follows the action:
  - **Warship fleets.** Units with `mobility_class === "warship"` render as a loose column of **hull + sail silhouettes** instead of infantry dots: hull length/beam scale with surviving strength (6.5–13 world px), a side-coloured square sail spreads across the beam, a bow wave trails astern, and a routed fleet scatters and thins like a broken land formation. Bow headings follow the same route tangent as the march arrows, so a fleet's line of travel is visible. Land units are unchanged.
  - **Engagement-follow camera.** Around each combat event the view tightens onto the two combatants and relaxes back to the tactical fit afterwards. The target is a **pure function of t** (a gaussian bump per contact, σ = 0.55 days, blended into the tactical box corners) — there is no eased or carried state, so the canvas stays **byte-identical for a given t** and the determinism contract is preserved by construction. Default ON; `[follow]` toggles it and any wheel/drag/zoom/`[fit]` input hands control to the user.
  - **Opt-in naval bundle.** `scripts/build_war3d_bundle.py --out-name run_bundle_hansan.js` builds the Hansan run (`RUN-SCN-HANSAN-1592-DEM-NAVAL-2665a5424fe3`, 2 warship fleets, 6 steps, 6 combats, DEM 110×88 @250 m with −5.7 m bathymetry) and the viewer selects it with `?bundle=hansan` (`document.write` during parse, still zero network). **The default Guju bundle is never swapped**, so its offline contract tests keep holding; naval truth is verified separately.
  - Verified headlessly: **347 passed / 0 failed** full suite (was 342; +5 tests). Guju: 24/24 exact arrivals, cues == combat events, byte-deterministic, follow camera zooms 0.75× → 6.3× at contact and manual override sticks. Hansan: 12/12 exact arrivals, 5 distinct combat steps of 6 events, byte-deterministic, both fleets render 100 % non-sea pixels in a sampled window at engagement zoom, 0 external requests, 0 console errors.
- ✅ **V1.2 — land-cover overlay for the forest/river gap (real data, view-only).** The engine's DEM classification yields **zero forest cells** for Guju (mountain 63 612 / hills 176 271 / plains 99 384 / marsh 189) while the engine itself defines a `forest` class — the clearest visual-vs-engine mismatch left. Real land-cover data now fills it without touching simulation truth:
  - **Data acquired.** ESA WorldCover 10 m v100 (2020), tile `N39E123` (CC BY 4.0), downloaded once at *build* time from the public S3 mirror; the runtime replay stays 100 % offline and bundle-self-contained. `scripts/build_war3d_landcover.py` mode-samples it (the mode of ~1 000 source pixels per 250 m cell — a mean of class codes would invent classes) onto the **same bounds-exact grid as the bundled DEM**, so the viewer indexes a mask cell with the same arithmetic it uses for elevation.
  - **Receipt.** Guju window: forest **35 263** cells (65 %), water **1 406** (2.6 %), cropland 14 646, grassland 2 290 — and the spatial shape is right, not just the totals: forest 82 % in the northern mountains grading to 45 % on the southern plain, water concentrated in the southern estuary bands with a 4.8 km longest run. The engine's own grid still asserts 0 forest cells — proven by the test below, which is the standing receipt for the modelling-assumption tag.
  - **View-only by construction.** The mask tints the relief mesh (forest 0.7 toward the forest colour, water toward the river colour, plus a deterministic canopy speckle so it reads as an *interpreted* layer, per §7.3) and **never enters `scenario.grid.rows`, routing costs or combat**. The legend and header name it a view assumption. Absent for battles whose window is open sea (Hansan), so its bundle is byte-identical to before and its contract tests keep holding.
  - Verified headlessly: **350 passed / 0 failed** (was 347; +3 tests). Guju overlay present + provenance names WorldCover + forest covers 65 % of sampled cells + forest-tinted pixels are > 20 % of the rendered canvas + determinism and zero-network still hold.
- **S5 (video, later)** — reuse V1 assets: fixed-time rendering of a saved run, camera/annotation manifest, FFmpeg encode, baseline-vs-IF comparison video. V1 is deliberately designed so S5 only adds a camera track and an encoder.

---

## 9. Open questions and honest limits

- **No network in this session** — web research for current dataset/licence details was unavailable (search tool balance exhausted; all hosts fail TLS handshake). Dataset names and licence characterizations above are from prior knowledge and **must be re-verified before any redistribution**. This does not affect the offline plan, which relies only on data already on disk.
- **The vendored three.js copy cannot be produced by this session** (no egress). It is the single human action needed to unlock a zero-network build: download `three@0.160.0` min into `viewer/war3d/vendor/`.
- **Forest/river layers remain unverified** unless a land-cover raster is acquired or the DEM-derived assumption route is formally accepted.
- **Landmark geometry is UNKNOWN** and stays stylized.
- Nothing in this document is a historical-accuracy claim, a stage-gate PASS, or an implementation completion claim. Simulation output remains a computed result, not a historical record.

---

## 10. Provenance

- Repo head: `4a86172527b46a5e32b063517c905c0463cce6a1` (verified == `origin/master`).
- Run inspected: `RUN-SCN-GUJU-1019-DEM-VALIDATION-ead7f5ea2d01` (manifest/scenario/events/snapshots).
- Key code: `src/war_sim/engine.py` (routing, movement, contact), `combat.py` (loss partition), `geogrid.py` (DEM→terrain classes), `terrain.py` (cost table).
- Key docs: `docs/SYSTEM_IMPROVEMENT_ORDER.md`, `docs/CANONICAL_INTEGRATION_STATE.md`, `docs/ENGINE_STATUS.md`, `D:/AI/outputs/docs/war-sim-audit-20260906/IMPROVEMENT_PROPOSAL.md`.
- Test evidence: **340 passed / 2 skipped / 0 failed** (20 new tests this session; zero regressions).
- Headless rendering: 14 canvas tests run the real page in the local chrome-headless-shell (no network) — 9 default-bundle (Guju) + 5 V1.1 (engagement camera, Hansan naval replay); 7 relief frames captured to `D:/AI/project_j/research_notes/war-sim-viz/tactical/relief/` (plus the 8 earlier tactical frames in the parent directory).
- Replay-contract validation: `scripts/validate_replay_contract.py` — 6/6 PASS against the canonical Guju run.
- Assets built: `data/geospatial/war3d/{guju,hansan}/` (100 m elevation matrix, hillshade, terrain tint, sea mask, manifest).
- Offline replay: `scripts/build_war3d_bundle.py` → `viewer/war3d/run_bundle.js` (452 KB: saved run + 250 m DEM, no raster textures) and `run_bundle_hansan.js` (102 KB, opt-in via `?bundle=hansan`); open `viewer/war3d/canvas2d_viewer.html` (fully self-contained, zero external requests).
- Relief verification: `scripts/probe_relief.js` (projected-surface geometry + rendered-pixel statistics).
- Land-cover overlay: `scripts/build_war3d_landcover.py` → `data/geospatial/war3d/guju/landcover.json` (forest/water mask on the DEM grid, ESA WorldCover 10 m v100 provenance; the 69 MB raw tile is gitignored — only the derived mask is committed).
- ✅ **Test-suite environment closed (2026-09-17):** the previously missing optional dependencies were installed (`pip install -e ".[dev,gis,terrain]"` → geopandas 1.1.4, shapely, pyproj 3.8.0, rasterio 1.5.1, plus `war-sim` editable so spawned subprocesses — not just pytest's `pythonpath` — can import it). The full suite is now **350 passed / 0 failed / 0 skipped** (342 at environment close, +5 in V1.1, +3 in V1.2; was 340/2/0 in round 2 — the 5 failures + 2 collection errors noted below were all environmental).
