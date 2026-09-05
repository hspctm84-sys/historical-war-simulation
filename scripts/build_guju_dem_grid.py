"""E15 (T6): Build a georeferenced Guju (龜州 / modern Kusong) terrain grid
from Copernicus DEM GLO-30 tiles (sourced by Antigravity, Issue #31 T4).

Reads the two 1-degree tiles (N39_E125 south, N40_E125 north), samples each
onto a 1 km north-up cell grid over the battlefield window via explicit
georeferencing (no boundless/out_shape edge cases), classifies elevation into
TerrainType cells, and writes a grid JSON with geo metadata for the viewer.

Usage:
  python scripts/build_guju_dem_grid.py \
      --dem data/geospatial/Copernicus_DSM_N39_E125.tif \
      --dem data/geospatial/Copernicus_DSM_N40_E125.tif \
      -o data/geospatial/guju_dem_grid.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from war_sim.geogrid import classify_cell, grid_summary  # noqa: E402

# Battlefield window around Kusong (Guju): lon 125.0-125.6 E, lat 39.7-40.3 N
WINDOW = {"lon_min": 125.0, "lon_max": 125.6, "lat_min": 39.7, "lat_max": 40.3}
CELL_KM = 1.0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Copernicus DEM -> georeferenced Guju grid")
    ap.add_argument("--dem", action="append", required=True, help="DEM tile path (repeatable)")
    ap.add_argument("-o", "--output", required=True)
    args = ap.parse_args(argv)

    import rasterio

    lon_min, lon_max = WINDOW["lon_min"], WINDOW["lon_max"]
    lat_min, lat_max = WINDOW["lat_min"], WINDOW["lat_max"]
    mid_lat = (lat_min + lat_max) / 2.0
    out_w = int(round((lon_max - lon_min) * 111.32 * np.cos(np.radians(mid_lat)) / CELL_KM))
    out_h = int(round((lat_max - lat_min) * 110.57 / CELL_KM))

    # Output cell centers (north-up: row 0 = lat_max)
    cell_lon = lon_min + (np.arange(out_w) + 0.5) * CELL_KM / (111.32 * np.cos(np.radians(mid_lat)))
    cell_lat = lat_max - (np.arange(out_h) + 0.5) * CELL_KM / 110.57
    lon_grid, lat_grid = np.meshgrid(cell_lon, cell_lat)

    elev = np.full((out_h, out_w), np.nan, dtype="float64")
    meta = []

    for p in args.dem:
        with rasterio.open(p) as src:
            t = src.transform  # x = c + a*col + b*row ; y = f + d*col + e*row (north-up: b=d=0)
            cols = (lon_grid - t.c) / t.a
            rows = (lat_grid - t.f) / t.e
            inb = (cols >= 0) & (cols < src.width) & (rows >= 0) & (rows < src.height)
            if not inb.any():
                meta.append({"file": str(p), "valid_cells": 0})
                continue
            # Read only the needed sub-window at native resolution
            r0, r1 = int(np.floor(rows[inb].min())), int(np.ceil(rows[inb].max()))
            c0, c1 = int(np.floor(cols[inb].min())), int(np.ceil(cols[inb].max()))
            r0, c0 = max(0, r0), max(0, c0)
            r1, c1 = min(src.height - 1, r1), min(src.width - 1, c1)
            data = src.read(1, window=((r0, r1 + 1), (c0, c1 + 1)))  # legacy ((rows),(cols)) window
            # Nearest-sample within the read patch
            rr = np.clip(np.round(rows - r0).astype(int), 0, data.shape[0] - 1)
            cc = np.clip(np.round(cols - c0).astype(int), 0, data.shape[1] - 1)
            sampled = data[rr, cc].astype("float64")
            nodata = src.nodata
            valid = inb & np.isfinite(sampled)
            if nodata is not None:
                valid &= sampled != nodata
            take = valid & np.isnan(elev)
            elev[take] = sampled[take]
            meta.append({"file": str(p), "valid_cells": int(valid.sum())})

    holes = int(np.isnan(elev).sum())
    if holes:
        fill = float(np.median(elev)) if np.isfinite(elev).any() else 0.0
        elev[np.isnan(elev)] = fill
        meta.append({"hole_fill_median_m": fill, "holes": holes})

    rows = [[classify_cell(float(elev[y][x])) for x in range(out_w)] for y in range(out_h)]

    grid = {
        "width": out_w,
        "height": out_h,
        "cell_km": CELL_KM,
        "engagement_radius_km": 2.0,
        "retreat_edge": "north",
        "rows": rows,
        "geo": {
            "crs": "EPSG:4326",
            "lon_min": lon_min, "lon_max": lon_max,
            "lat_min": lat_min, "lat_max": lat_max,
            "cell_km": CELL_KM,
            "row0_is_north": True,
            "note": "cell (x,y) -> lon = lon_min + (x+0.5)*cell_km/(111.32*cos(lat)), lat = lat_max - (y+0.5)*cell_km/110.57",
        },
    }
    out = {
        "grid": grid,
        "meta": {
            "source": "Copernicus DEM GLO-30 (Antigravity T4, Issue #31)",
            "tiles": meta,
            "window": WINDOW,
            "elevation_stats": {
                "min_m": float(np.min(elev)),
                "max_m": float(np.max(elev)),
                "mean_m": float(np.mean(elev)),
            },
        },
        "terrain_summary": grid_summary(grid),
    }
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"grid {out_w}x{out_h} -> {args.output}")
    print(json.dumps(out["terrain_summary"], ensure_ascii=False))
    print(json.dumps(out["meta"]["elevation_stats"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
