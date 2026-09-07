# War Simulation Engine — Status & Reproduction Guide

## 2026-09-06 audit correction

The milestone list below is historical implementation evidence, not proof of
source verification or historical validity. The audit found and repaired replay
integrity, batch artifact identity, GIS coordinate export, viewer data binding,
zero-value display and validation-gate failures. A separate audit report and
improvement proposal are tracked under Project J Harness run `20260906-war-sim-audit`.

Unresolved model limits: straight-line motion can cross impassable terrain;
campaign/battle time scales are conflated; combat automatic rout threshold is
unreachable under its loss cap; RNG seed currently does not vary outcomes;
retreat-based outcome classification is a heuristic. Candidate source fixtures
are not verified historical passages. No historical accuracy percentage, live
source-API readiness, full strategy-game functionality or video pipeline is claimed.

The new terrain installation extra declares rasterio and Pillow. Dependencies
remain unpinned; fresh-machine reproducibility beyond this audited environment
requires a future lock/install verification. See README for current commands.

- **Date**: 2026-09-05 (T14 closeout)
- **Owner lanes**: dsh (engine/scenarios/tests/pipeline) · Antigravity (viewer/visual QA/terrain sourcing) — coordination on monorepo issue **#31**
- **Origin**: https://github.com/hspctm84-sys/historical-war-simulation (private, master)

## Milestone chain (all verified, all pushed)

| ID | Deliverable | Evidence |
|---|---|---|
| E0–E11 | Core engine, CLI, GIS bridge, batch runner | ENGINE_RUNNABLE, 50/50 |
| E12 | Grid maneuver: engagement radius, retreat_edge, batch if_rules/grid loader fix, Guju grid scenario | 61/61, `audit/E12_GRID_VALIDATION_REPORT.md` |
| E13 | Delayed flank-shock what-if + compare sensitivity (timing decisive: survivors 75→6,775) | 64/64 |
| E14 | Elevation→grid core + DEM GeoTIFF wrapper (rasterio) | 73/73 |
| T7 | ID hardening: run_id 12-hex content-addressed, microsecond batch filenames (deterministic) | 77/77 |
| E15/T6 | Real Copernicus DEM → georeferenced Guju grid (51×66@1km) + cell_km scaling + DEM scenario (Khitan 100k→7.2k north rout) | 84/84 |
| E16 | Hillshade PNG @100m, contour GeoJSON @100m, 1km elevation matrix (3D-ready) | 90/90 |
| T9 | On-demand war-records adapters (Sillok env-key, fixture citations, provenance resolution gate) | 100/100 |
| E17 | Pair-based engagement (pincer/concentrated fire; Kim cav melee) | 102/102 |
| E17b | viewer/geo.js single-source georeferencing + cross-language 1e-9 consistency tests | 104/104 |
| E18 | Viewer provenance guard (embedded data == repo file == engine reproduction) | 108/108 |
| E19 | 3D terrain mesh loader (three.js) + demo, headless WebGL verified | 112/112 |
| E20 | Hillshade MBTiles z10–13 (394 tiles) | 115/115 |
| T12 | Per-step unit snapshots (run_hash event-only; existing run ids unchanged) | 120/120 |
| T13 | SEA terrain + Hansando 1592 real-DEM naval scenario (japan 6,000→159, all combat on sea) | 127/127 |
| T14 | battle_summary.json emission per isolation charter §5 (provenance quarantine, deterministic) | 135/135 |

## Reproduce everything

```powershell
cd D:\AI\Historical-War-Simulation
.venv\Scripts\python.exe -m pytest tests -q          # 135/135
.venv\Scripts\python.exe -m war_sim.cli batch --json # 10/10 scenarios, determinism+GIS green
.venv\Scripts\python.exe -m war_sim.cli summary scenarios\goryeo_khitan_1019\guju_dem_validation.json
.venv\Scripts\python.exe -m war_sim.cli summary scenarios\imjin_hansan_1592\hansan_dem_naval.json
# viewer: open viewer\index.html (2D real basemap) or serve repo root + viewer\mesh3d_demo.html (3D)
# DEM regeneration (raw .tif gitignored):
#   scripts\build_guju_dem_grid.py / build_hansando_dem_grid.py / build_terrain_viz_data.py / build_hillshade_mbtiles.py
```

Nightly gate: Windows task `ProjectJ-WarSim-Nightly` 04:30 KST (pytest + batch + report archive).

## Evidence discipline (binding)
- run_id/run_hash are content-addressed and deterministic — replay verification is the contract.
- Every scenario unit carries provenance_ids (citable locators, resolved by T9 fixture gate) and assumption_ids (SIMULATION_ASSUMPTION — never presentable as history; enforced in battle_summary.evidence_policy).
- Personnel figures are range-bounded claims (min/max preserved); simulation outcomes are not records.
- Viewer embedded data is guarded against drift (E18).

## Open items
- **T11 (Antigravity)**: 3D camera controls + landmark meshes (Guju castle, gates) — final-vision visual layer.
- **Optional (user)**: `HISTORI_API_KEY` registration enables live sillok/goryeosa fetches through T9 adapters.
- battle_summary schema review by Novel-OS supervising architect (v2 extension if needed).
