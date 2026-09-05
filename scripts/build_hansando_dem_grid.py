"""T13: Build a georeferenced naval terrain grid for Hansando (閑山島, 1592).

Copernicus DEM GLO-30 tile N34_E128 -> 0.5 km north-up grid over the Hansando
strait window; elevation <= sea_level classifies as SEA (navigable), land
follows the standard hypsometric bands. Islands (Hansando itself, Geojedo to
the south, the Gadeokdo coast to the west) emerge as landmasses.

Usage:
  python scripts/build_hansando_dem_grid.py \
      --dem data/geospatial/Copernicus_DSM_N34_E128.tif \
      -o data/geospatial/hansando_dem_grid.json
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

_spec = importlib.util.spec_from_file_location(
    "build_terrain_viz_data", REPO / "scripts" / "build_terrain_viz_data.py")
viz = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(viz)

from war_sim.geogrid import build_grid_from_elevation, grid_summary  # noqa: E402

# Hansando strait window: lon 128.30-128.60 E, lat 34.75-34.95 N (~28 x 22 km)
WINDOW = {"lon_min": 128.30, "lon_max": 128.60, "lat_min": 34.75, "lat_max": 34.95}
CELL_KM = 0.5
SEA_LEVEL_M = 0.5  # DSM <= 0.5 m treated as navigable water


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="DEM -> georeferenced Hansando naval grid")
    ap.add_argument("--dem", required=True)
    ap.add_argument("-o", "--output", required=True)
    args = ap.parse_args(argv)

    elev, _, _, _ = viz.sample_dem([args.dem], CELL_KM, window=WINDOW)
    grid = build_grid_from_elevation(
        elev,
        thresholds={"sea_level": SEA_LEVEL_M},
        engagement_radius_km=1.5,
        retreat_edge="south",
    )
    grid["cell_km"] = CELL_KM
    grid["geo"] = {
        "crs": "EPSG:4326",
        "lon_min": WINDOW["lon_min"], "lon_max": WINDOW["lon_max"],
        "lat_min": WINDOW["lat_min"], "lat_max": WINDOW["lat_max"],
        "cell_km": CELL_KM,
        "row0_is_north": True,
        "note": "cell (x,y) -> lon = lon_min + (x+0.5)*cell_km/(111.32*cos(lat)), lat = lat_max - (y+0.5)*cell_km/110.57",
    }
    out = {
        "grid": grid,
        "meta": {
            "source": "Copernicus DEM GLO-30 N34_E128 (T13 naval window)",
            "window": WINDOW,
            "sea_level_m": SEA_LEVEL_M,
            "elevation_stats": {
                "min_m": float(min(min(r) for r in elev)),
                "max_m": float(max(max(r) for r in elev)),
            },
        },
        "terrain_summary": grid_summary(grid),
    }
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"grid {grid['width']}x{grid['height']} -> {args.output}")
    print(json.dumps(out["terrain_summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
