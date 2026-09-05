"""E16: Terrain visualization data pipeline (Issue #31 roadmap support).

From the Copernicus DEM tiles (same window as the Guju grid), emits viewer
assets for the 1st milestone (real topographic base) and the final RTK13-style
3D vision:

  1. guju_hillshade.png      — 250 m grayscale hillshade (GDAL PNG driver)
  2. guju_hillshade.geo.json — georeferencing sidecar for image overlay
  3. guju_contours.geojson   — 100 m elevation contour segments (GeoJSON)
  4. guju_elev_matrix.json   — 1 km elevation matrix + geo block (3D mesh)

Usage:
  python scripts/build_terrain_viz_data.py \
      --dem data/geospatial/Copernicus_DSM_N39_E125.tif \
      --dem data/geospatial/Copernicus_DSM_N40_E125.tif \
      --outdir data/geospatial
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

WINDOW = {"lon_min": 125.0, "lon_max": 125.6, "lat_min": 39.7, "lat_max": 40.3}


def sample_dem(dem_paths, cell_km: float, window=None):
    """Sample DEM onto a north-up grid over `window` (default WINDOW) at cell_km resolution."""
    import rasterio

    w = window or WINDOW
    lon_min, lon_max = w["lon_min"], w["lon_max"]
    lat_min, lat_max = w["lat_min"], w["lat_max"]
    mid_lat = (lat_min + lat_max) / 2.0
    out_w = int(round((lon_max - lon_min) * 111.32 * np.cos(np.radians(mid_lat)) / cell_km))
    out_h = int(round((lat_max - lat_min) * 110.57 / cell_km))

    cell_lon = lon_min + (np.arange(out_w) + 0.5) * cell_km / (111.32 * np.cos(np.radians(mid_lat)))
    cell_lat = lat_max - (np.arange(out_h) + 0.5) * cell_km / 110.57
    lon_grid, lat_grid = np.meshgrid(cell_lon, cell_lat)

    elev = np.full((out_h, out_w), np.nan, dtype="float64")
    for p in dem_paths:
        with rasterio.open(p) as src:
            t = src.transform
            cols = (lon_grid - t.c) / t.a
            rows = (lat_grid - t.f) / t.e
            inb = (cols >= 0) & (cols < src.width) & (rows >= 0) & (rows < src.height)
            if not inb.any():
                continue
            r0 = max(0, int(np.floor(rows[inb].min())))
            r1 = min(src.height - 1, int(np.ceil(rows[inb].max())))
            c0 = max(0, int(np.floor(cols[inb].min())))
            c1 = min(src.width - 1, int(np.ceil(cols[inb].max())))
            data = src.read(1, window=((r0, r1 + 1), (c0, c1 + 1)))
            rr = np.clip(np.round(rows - r0).astype(int), 0, data.shape[0] - 1)
            cc = np.clip(np.round(cols - c0).astype(int), 0, data.shape[1] - 1)
            sampled = data[rr, cc].astype("float64")
            valid = inb & np.isfinite(sampled)
            if src.nodata is not None:
                valid &= sampled != src.nodata
            take = valid & np.isnan(elev)
            elev[take] = sampled[take]
    if np.isnan(elev).any():
        elev[np.isnan(elev)] = float(np.nanmedian(elev))
    return elev, cell_lon, cell_lat, cell_km


def hillshade(elev, cell_km):
    """Deterministic numpy hillshade (az 315 deg, alt 45 deg)."""
    gdy, gdx = np.gradient(elev)  # axis0 = rows (south+), axis1 = cols (east+)
    scale = 1000.0 / cell_km
    dx = gdx * scale              # d(elev)/d(east) meters per meter
    dy = -gdy * scale             # d(elev)/d(north): rows increase southward
    az = np.radians(315.0)
    alt = np.radians(45.0)
    slope = np.pi / 2.0 - np.arctan(np.hypot(dx, dy) * 0.02)  # 0.02 vertical exaggeration
    aspect = np.arctan2(dy, -dx)
    hs = (np.sin(alt) * np.cos(slope)
          + np.cos(alt) * np.sin(slope) * np.cos(np.radians(90.0) - az - aspect))
    hs = np.clip((hs - hs.min()) / max(1e-9, hs.max() - hs.min()), 0, 1)
    return (hs * 255).astype("uint8")


def marching_squares(elev, threshold):
    """Yield line segments [(x0,y0,x1,y1), ...] in cell coords where elev crosses threshold."""
    segs = []
    h, w = elev.shape
    for y in range(h - 1):
        row = elev[y]
        nxt = elev[y + 1]
        for x in range(w - 1):
            tl, tr, br, bl = row[x], row[x + 1], nxt[x + 1], nxt[x]
            idx = ((tl > threshold) << 3) | ((tr > threshold) << 2) | ((br > threshold) << 1) | (bl > threshold)
            if idx in (0, 15):
                continue

            def interp(va, vb):
                d = vb - va
                return 0.5 if abs(d) < 1e-12 else (threshold - va) / d

            pts = {}
            # edges: top(tl-tr), right(tr-br), bottom(bl-br), left(tl-bl)
            pts["T"] = (x + interp(tl, tr), y)
            pts["R"] = (x + 1, y + interp(tr, br))
            pts["B"] = (x + interp(bl, br), y + 1)
            pts["L"] = (x, y + interp(tl, bl))
            cases = {
                1: [("L", "B")], 2: [("B", "R")], 3: [("L", "R")], 4: [("T", "R")],
                5: [("T", "R"), ("L", "B")], 6: [("T", "B")], 7: [("T", "L")],
                8: [("T", "L")], 9: [("T", "B")], 10: [("T", "L"), ("B", "R")], 11: [("T", "R")],
                12: [("L", "R")], 13: [("B", "R")], 14: [("L", "B")],
            }
            for a, b in cases[idx]:
                (x0, y0), (x1, y1) = pts[a], pts[b]
                segs.append((x0, y0, x1, y1))
    return segs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="DEM -> viewer terrain assets")
    ap.add_argument("--dem", action="append", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--contour-interval", type=float, default=100.0)
    args = ap.parse_args(argv)

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    # 1a) 100 m elevation -> hillshade PNG (smooth overlay quality)
    elev_h, _, _, cell_km_h = sample_dem(args.dem, 0.1)
    hs = hillshade(elev_h, cell_km_h)
    import rasterio
    with rasterio.open(outdir / "guju_hillshade.png", "w", driver="PNG",
                       width=hs.shape[1], height=hs.shape[0], count=1, dtype="uint8") as dst:
        dst.write(hs, 1)

    geo = {
        "crs": "EPSG:4326",
        "lon_min": WINDOW["lon_min"], "lon_max": WINDOW["lon_max"],
        "lat_min": WINDOW["lat_min"], "lat_max": WINDOW["lat_max"],
        "cell_km": cell_km_h, "row0_is_north": True,
        "width": int(elev_h.shape[1]), "height": int(elev_h.shape[0]),
    }
    (outdir / "guju_hillshade.geo.json").write_text(json.dumps(geo, indent=2), encoding="utf-8")

    # 1b) 250 m elevation -> contour segments (GeoJSON, bounded size)
    elev_f, cell_lon, cell_lat, cell_km = sample_dem(args.dem, 0.25)

    def to_lonlat(x, y):
        i = int(np.clip(round(x), 0, len(cell_lon) - 1))
        j = int(np.clip(round(y), 0, len(cell_lat) - 1))
        return [float(cell_lon[i]), float(cell_lat[j])]

    features = []
    vmin, vmax = float(elev_f.min()), float(elev_f.max())
    level = np.ceil(vmin / args.contour_interval) * args.contour_interval
    while level <= vmax:
        segs = marching_squares(elev_f, level)
        if segs:
            features.append({
                "type": "Feature",
                "properties": {"elevation_m": float(level)},
                "geometry": {
                    "type": "MultiLineString",
                    "coordinates": [[[to_lonlat(s[0], s[1]), to_lonlat(s[2], s[3])] for s in segs]],
                },
            })
        level += args.contour_interval
    fc = {"type": "FeatureCollection", "name": "guju_contours", "features": features}
    (outdir / "guju_contours.geojson").write_text(
        json.dumps(fc, ensure_ascii=False), encoding="utf-8")

    # 2) 1 km elevation matrix for 3D mesh (final vision)
    elev_1k, lon_1k, lat_1k, _ = sample_dem(args.dem, 1.0)
    matrix = {
        "geo": {
            "crs": "EPSG:4326",
            "lon_min": WINDOW["lon_min"], "lon_max": WINDOW["lon_max"],
            "lat_min": WINDOW["lat_min"], "lat_max": WINDOW["lat_max"],
            "cell_km": 1.0, "row0_is_north": True,
            "width": int(elev_1k.shape[1]), "height": int(elev_1k.shape[0]),
        },
        "elevation_m": [[round(float(v), 1) for v in row] for row in elev_1k],
        "stats": {"min_m": float(elev_1k.min()), "max_m": float(elev_1k.max()),
                  "mean_m": round(float(elev_1k.mean()), 1)},
    }
    (outdir / "guju_elev_matrix.json").write_text(
        json.dumps(matrix, ensure_ascii=False), encoding="utf-8")

    print(f"hillshade {hs.shape[1]}x{hs.shape[0]} px, contours {len(features)} levels, matrix {elev_1k.shape[1]}x{elev_1k.shape[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
