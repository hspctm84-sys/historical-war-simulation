# Historical War Simulation Engine

Evidence-aware premodern war simulation engine.
Current P0 execution order: [System Improvement Order](docs/SYSTEM_IMPROVEMENT_ORDER.md).
AI contributors should read that canonical order and claim its shared Workshare task before implementation.
Its evidence/contract-first stage gates supersede the previous engine-first battle expansion sequence.

## Current scope

This is a deterministic scenario prototype with a real-map playback viewer.
Source IDs resolve to candidate citation metadata; historical passage verification
and statistical compatibility with historical records are not implemented.
IF rules are modelling assumptions. Simulation output must not be presented as a historical record.

## Local setup and verification

Use Python 3.12+ and Node.js for the viewer consistency tests. From this repository:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev,gis,terrain]"
.venv\Scripts\python.exe -m pytest tests -q
.venv\Scripts\python.exe -m war_sim.cli batch --json
```

Batch requires all requested checks to succeed. Use `--no-gis` explicitly when
intentionally running without the GIS extras. Dependencies are not yet locked.

## Replay on a real map

```powershell
.venv\Scripts\python.exe -m war_sim.cli run scenarios\imjin_hansan_1592\hansan_dem_naval.json --runs-dir runs\verified
.venv\Scripts\python.exe -m http.server 8767 --bind 127.0.0.1
```

Open `http://127.0.0.1:8767/viewer/index.html` and use **Run JSON** to select the
generated `runs/verified/RUN-*.json`. Batch also writes to `runs/verified` by default.
Import a complete run containing its scenario and
per-step snapshots. Standalone scenarios and old snapshot-free runs must be
regenerated. Synthetic scenarios without georeferencing are not real-map inputs.
Basemap tiles and browser libraries currently require network access.

Use `war-sim replay runs/<run-file>.json` to check saved events, final states and
available snapshots against a fresh computation. This is an integrity check,
not historical verification. Legacy event-only run hashes remain supported.
Distinct inputs sharing a legacy event ID are rejected instead of overwriting
history. Use a new scenario ID for a new branch, or a fresh `--runs-dir` when
regenerating a legacy run whose snapshots were never saved.

The separate `viewer/mesh3d_demo.html` is an experimental terrain demo; it does
not yet provide the complete command/replay workflow of the 2D viewer.

## Data and attribution

The land-cover overlay (`data/geospatial/war3d/guju/esa_worldcover_N39E123.tif`)
comes from **ESA WorldCover 10 m 2020 v100**, licensed **CC BY 4.0**. Required
attribution: *© ESA WorldCover project 2020 / Contains modified Copernicus
Sentinel data (2020) processed by ESA WorldCover consortium* (Zanaga et al.,
2021, https://doi.org/10.5281/zenodo.5571936). Elevation is derived from the
Copernicus GLO-30 DEM (© ESA/DLR). Full provenance, licence texts and citation
details are in [data/DATA_LICENSE.md](data/DATA_LICENSE.md).
