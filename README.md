# Historical War Simulation

**Status: early, work-in-progress prototype (contracts-first stage).**
This repository is not a game, not a finished engine, and not a historical source. The engine runs and produces reproducible runs on real terrain, but the historical side is unverified — source passages are cited as candidates, not confirmed, and simulation output is a model result, never a record of what happened. Sections marked *Verified* below are the parts that actually run today.

An evidence-aware simulation of two premodern battles — Goryeo–Khitan 1019 (Guju) and the Imjin War 1592 naval battle at Hansando — built so that every number in a scenario can be traced to a source claim or explicitly labelled as an assumption, and replayed on a real map.

![Pipeline](assets/pipeline.svg)

## What actually works today

- **Deterministic scenarios.** A scenario is a JSON file: units, terrain grid, objectives, rules version. The same input produces the same run, including a full-state digest.
- **Real-map replay.** Saved runs open in a browser viewer (`viewer/index.html`) that plays the simulation back on a georeferenced map, step by step, with unit positions and events. A separate 3D terrain demo (`viewer/mesh3d_demo.html`) is experimental.
- **Run integrity checks.** `war-sim replay runs/<run>.json` recomputes a saved run and compares events, final states and snapshots against fresh computation. This checks that the file is intact and reproducible — it says nothing about historical accuracy.
- **Evidence-first gates.** The project moves through evidence and contract stages before adding simulation features: `docs/SYSTEM_IMPROVEMENT_ORDER.md` defines the required records (source claim, scenario, command, run manifest, evaluation) and the acceptance gate for each stage. Current work is at that contracts stage, not at campaign features.

## What it does not do yet

- **No historical validation.** There are no calibration or compatibility scores against historical records; that is a later stage in the order above. A "victory" in the engine is a model outcome.
- **Sources are candidates.** Source IDs resolve to candidate citation metadata. The passages themselves have not all been checked against the editions, and gaps stay marked as unknown instead of being filled in.
- **Counterfactual rules are assumptions.** Anything labelled IF is a modelling assumption, not evidence.
- **Not turnkey.** Dependencies are not locked; instructions below are PowerShell-first; basemap tiles and browser libraries need network access on first load.

## Quickstart

Python 3.12+ and Node.js (for the viewer consistency tests). From PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev,gis,terrain]"
.venv\Scripts\python.exe -m pytest tests -q          # test suite
.venv\Scripts\python.exe -m war_sim.cli batch --json # every requested check must pass
```

Run one battle and replay it on the map:

```powershell
.venv\Scripts\python.exe -m war_sim.cli run scenarios\imjin_hansan_1592\hansan_dem_naval.json --runs-dir runs\verified
.venv\Scripts\python.exe -m http.server 8767 --bind 127.0.0.1
```

Open `http://127.0.0.1:8767/viewer/index.html`, choose **Run JSON**, and select the generated `runs/verified/RUN-*.json`. The viewer needs a complete run — scenario plus per-step snapshots — so standalone scenarios and snapshot-free legacy runs have to be regenerated. Scenarios without georeferencing cannot be shown on the real map. Use `--no-gis` only when you deliberately run without the GIS extras.

Check a saved run:

```powershell
war-sim replay runs\verified\RUN-<id>.json
```

## Design in one minute

1. **Source claims** — each historical statement keeps its edition, locator, translation and reviewer, with contradictions kept side by side. Missing evidence stays `UNKNOWN`.
2. **Scenario** — which claims a battle uses, and which assumptions it adds, versioned separately so the two are never confused.
3. **Simulation core** — deterministic, time-stepped movement and contact on terrain; the engine runs headless and never needs a browser.
4. **Immutable run store** — every run keeps its manifest: source, scenario, map and model hashes, commands, and a complete-state digest, so a run can be recomputed and forked.
5. **Clients** — map viewer, and later a playable slice and video render, all reading saved states rather than the live engine.

The point of the ordering is that a simulated defeat can never be sold as a prediction, and a compatibility score is never a probability of historical truth.

## Why this repo might interest you

- It is an experiment in **building research software with several AI agents**: work is claimed through shared issues, and the repository keeps the contracts, gates and audit trail those agents had to follow.
- It takes **"evidence or nothing"** literally: unknown sources stay unknown rather than being patched with plausible text.
- The map layer is real GIS data (ESA WorldCover land cover, Copernicus GLO-30 elevation) driving a deterministic battle model, not a painted map.

## Data and attribution

The land-cover overlay (`data/geospatial/war3d/guju/esa_worldcover_N39E123.tif`) comes from **ESA WorldCover 10 m 2020 v100**, licensed **CC BY 4.0**. Required attribution: *© ESA WorldCover project 2020 / Contains modified Copernicus Sentinel data (2020) processed by ESA WorldCover consortium* (Zanaga et al., 2021, https://doi.org/10.5281/zenodo.5571936). Elevation derives from the Copernicus GLO-30 DEM (© ESA/DLR). Full provenance and licence texts are in [`data/DATA_LICENSE.md`](data/DATA_LICENSE.md). Modern elevation is not historical coastline or bathymetry.

## License and contributions

Code is MIT licensed ([LICENSE](LICENSE)); the map data keeps its own licences above. Early prototype, so the API moves. Issues with a source citation are more useful than feature requests: if you can point to an edition, page and passage for a claim, that is the most valuable contribution this project can receive right now.
