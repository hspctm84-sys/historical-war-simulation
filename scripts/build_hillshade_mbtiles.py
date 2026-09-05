"""E20: Build an MBTiles hillshade tileset from the Copernicus DEM tiles.

Produces data/geospatial/guju_hillshade.mbtiles (z10-13, PNG grayscale) so the
viewer can use a native offline tile layer instead of a single image overlay.

Usage:
  python scripts/build_hillshade_mbtiles.py \
      --dem data/geospatial/Copernicus_DSM_N39_E125.tif \
      --dem data/geospatial/Copernicus_DSM_N40_E125.tif \
      -o data/geospatial/guju_hillshade.mbtiles
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import sqlite3
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

_spec = importlib.util.spec_from_file_location(
    "build_terrain_viz_data", REPO / "scripts" / "build_terrain_viz_data.py")
viz = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(viz)

ZOOM_MIN, ZOOM_MAX = 10, 13


def deg2tile(lon: float, lat: float, z: int):
    n = 2.0 ** z
    x = (lon + 180.0) / 360.0 * n
    lat_r = math.radians(lat)
    y = (1.0 - math.log(math.tan(lat_r) + 1.0 / math.cos(lat_r)) / math.pi) / 2.0 * n
    return x, y


def tile2deg(x: float, y: float, z: int):
    n = 2.0 ** z
    lon = x / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * y / n))))
    return lon, lat


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="DEM -> hillshade MBTiles")
    ap.add_argument("--dem", action="append", required=True)
    ap.add_argument("-o", "--output", required=True)
    args = ap.parse_args(argv)

    # High-res hillshade array over the window (50 m for crisp z13 tiles)
    elev, cell_lon, cell_lat, cell_km = viz.sample_dem(args.dem, 0.05)
    hs = viz.hillshade(elev, cell_km).astype("float64")
    lon_min, lon_max = float(cell_lon[0]), float(cell_lon[-1])
    lat_min, lat_max = float(cell_lat[-1]), float(cell_lat[0])  # cell_lat is north->south

    def sample_hillshade(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
        # nearest-cell index into the elevation grid
        ci = np.clip(np.round((lon - lon_min) / (lon_max - lon_min) * (len(cell_lon) - 1)).astype(int),
                     0, len(cell_lon) - 1)
        ri = np.clip(np.round((lat_max - lat) / (lat_max - lat_min) * (len(cell_lat) - 1)).astype(int),
                     0, len(cell_lat) - 1)
        return hs[ri, ci]

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    con = sqlite3.connect(out)
    con.executescript("""
        CREATE TABLE metadata (name TEXT, value TEXT);
        CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB);
        CREATE UNIQUE INDEX tile_index ON tiles (zoom_level, tile_column, tile_row);
    """)
    import rasterio
    import tempfile, os

    count = 0
    for z in range(ZOOM_MIN, ZOOM_MAX + 1):
        x0, y0 = deg2tile(viz.WINDOW["lon_min"], viz.WINDOW["lat_max"], z)
        x1, y1 = deg2tile(viz.WINDOW["lon_max"], viz.WINDOW["lat_min"], z)
        for tx in range(int(math.floor(x0)), int(math.ceil(x1))):
            for ty in range(int(math.floor(y0)), int(math.ceil(y1))):
                # 256x256 pixel grid of lon/lat for this tile (row 0 = north)
                gx = (tx + (np.arange(256) + 0.5) / 256.0) / (2.0 ** z) * 360.0 - 180.0
                lat_arr = np.array([
                    math.degrees(math.atan(math.sinh(
                        math.pi * (1.0 - 2.0 * (ty + (j + 0.5) / 256.0) / (2.0 ** z)))))
                    for j in range(256)
                ])
                lon_grid, lat_grid = np.meshgrid(gx, lat_arr)
                tile = sample_hillshade(lon_grid, lat_grid)
                # outside-window pixels -> mid gray
                outside = (lon_grid < lon_min - 1e-9) | (lon_grid > lon_max + 1e-9) | \
                          (lat_grid < lat_min - 1e-9) | (lat_grid > lat_max + 1e-9)
                tile[outside] = 128
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                    tmp = tf.name
                try:
                    with rasterio.open(tmp, "w", driver="PNG", width=256, height=256,
                                       count=1, dtype="uint8") as dst:
                        dst.write(tile.astype("uint8"), 1)
                    blob = open(tmp, "rb").read()
                finally:
                    os.unlink(tmp)
                # MBTiles uses TMS y (0 = south)
                con.execute("INSERT OR REPLACE INTO tiles VALUES (?,?,?,?)",
                            (z, tx, (2 ** z - 1) - ty, blob))
                count += 1
    for k, v in [("name", "guju_hillshade"), ("format", "png"), ("type", "overlay"),
                 ("version", "1.0"), ("description", "Copernicus DEM GLO-30 hillshade, Guju 1019 battlefield (E20)"),
                 ("bounds", f"{viz.WINDOW['lon_min']},{viz.WINDOW['lat_min']},{viz.WINDOW['lon_max']},{viz.WINDOW['lat_max']}"),
                 ("minzoom", str(ZOOM_MIN)), ("maxzoom", str(ZOOM_MAX))]:
        con.execute("INSERT INTO metadata VALUES (?,?)", (k, v))
    con.commit()
    con.close()
    print(f"mbtiles: {count} tiles (z{ZOOM_MIN}-{ZOOM_MAX}) -> {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
