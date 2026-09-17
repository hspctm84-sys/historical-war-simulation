"""V1.0 — RTK13-style 3D viewer terrain asset pipeline.

Produces the terrain geometry + textures the offline three.js viewer
(viewer/war3d/) consumes, at a resolution the current 1 km matrix cannot
deliver. Everything is derived from the LOCAL Copernicus DEM tiles, so the
build is fully offline and deterministic.

Outputs for a battle window (data/geospatial/war3d/<battle>/):

  elev_matrix.json   — elevation matrix at `--res` (default 100 m) + geo block
                       (the mesh displacement source; same geo contract as the
                       simulation grid, so viewer/geo.js maps units onto it)
  hillshade.png      — grayscale relief texture at the same resolution
  terrain_tint.png   — terrain-class colour texture (plains/hills/mountain/...,
                       classified by war_sim.geogrid from elevation)
  water_mask.png     — 1 = water (sea for naval windows), 0 = land
  assets.json        — manifest: sources, resolution, stats, provenance

Usage:
  python scripts/build_war3d_terrain.py guju \
      --dem data/geospatial/Copernicus_DSM_N39_E125.tif \
      --dem data/geospatial/Copernicus_DSM_N40_E125.tif
  python scripts/build_war3d_terrain.py hansan \
      --dem data/geospatial/Copernicus_DSM_N34_E128.tif --sea-level 0.5

This is a VIEW-LAYER asset builder. It reads DEM rasters and the terrain
classifier; it does not touch the simulation, run store or any saved truth.
Terrain classes derived from a modern DEM are GIS products, not historical
land cover — assets.json records that limitation as provenance.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

# Reuse the audited sampling + hillshade core (single source, no duplication).
_spec = importlib.util.spec_from_file_location(
    "build_terrain_viz_data", ROOT / "scripts" / "build_terrain_viz_data.py")
_viz = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_viz)

from war_sim.geogrid import classify_cell  # noqa: E402

# Battle windows: real extents of the two source-grounded scenarios.
BATTLE_WINDOWS = {
    "guju": {
        "geo": {"lon_min": 125.0, "lon_max": 125.6, "lat_min": 39.7, "lat_max": 40.3},
        "scenario": "scenarios/goryeo_khitan_1019/guju_dem_validation.json",
        "retreat_edge": "north",
    },
    "hansan": {
        "geo": {"lon_min": 128.3, "lon_max": 128.6, "lat_min": 34.75, "lat_max": 34.95},
        "scenario": "scenarios/imjin_hansan_1592/hansan_dem_naval.json",
        "retreat_edge": "south",
    },
}

# Must stay in sync with viewer TERRAIN_COLORS (mesh3d.js / war3d.js).
TERRAIN_RGB = {
    "plains": (143, 174, 98), "hills": (185, 160, 106),
    "mountain": (156, 143, 134), "forest": (76, 122, 69),
    "road": (216, 196, 138), "river_crossing": (111, 159, 196),
    "marsh": (122, 155, 142), "sea": (30, 79, 122),
}


def build_texture_png(path: Path, band: np.ndarray, rgb: bool = False) -> None:
    """Write a single-band grayscale or 3-band RGB PNG via rasterio."""
    import rasterio

    if rgb:
        stacked = np.stack([band[0], band[1], band[2]], axis=0)
        with rasterio.open(path, "w", driver="PNG", width=stacked.shape[2],
                           height=stacked.shape[1], count=3, dtype="uint8") as dst:
            dst.write(stacked)
    else:
        with rasterio.open(path, "w", driver="PNG", width=band.shape[1],
                           height=band.shape[0], count=1, dtype="uint8") as dst:
            dst.write(band, 1)


def classify_matrix(elev: np.ndarray, sea_level: float | None) -> np.ndarray:
    """Classify every elevation cell into a war_sim TerrainType string."""
    thresholds = {"sea_level": sea_level} if sea_level is not None else None
    return np.vectorize(lambda e: classify_cell(float(e), thresholds))(elev)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build war3d terrain assets (offline).")
    ap.add_argument("battle", choices=sorted(BATTLE_WINDOWS),
                    help="battle window to build")
    ap.add_argument("--dem", action="append", required=True,
                    help="Copernicus DEM tile path (repeatable; window may straddle tiles)")
    ap.add_argument("--outdir", default=None,
                    help="output dir (default data/geospatial/war3d/<battle>)")
    ap.add_argument("--res", type=float, default=0.1,
                    help="target resolution in km (default 0.1 = 100 m)")
    ap.add_argument("--sea-level", type=float, default=None,
                    help="sea level in metres; cells at/below are SEA (naval windows)")
    ap.add_argument("--contour-interval", type=float, default=100.0)
    args = ap.parse_args(argv)

    win = BATTLE_WINDOWS[args.battle]
    geo = dict(win["geo"])
    outdir = Path(args.outdir) if args.outdir else \
        ROOT / "data" / "geospatial" / "war3d" / args.battle
    outdir.mkdir(parents=True, exist_ok=True)

    # 1) sample the DEM onto the window grid at the target resolution
    elev, cell_lon, cell_lat, cell_km = _viz.sample_dem(args.dem, args.res, geo)
    if elev.shape[0] < 2 or elev.shape[1] < 2:
        print(f"ERROR: sampled grid too small ({elev.shape}) for res={args.res} km",
              file=sys.stderr)
        return 2

    geo_block = {
        "crs": "EPSG:4326",
        "lon_min": geo["lon_min"], "lon_max": geo["lon_max"],
        "lat_min": geo["lat_min"], "lat_max": geo["lat_max"],
        "cell_km": cell_km, "row0_is_north": True,
        "width": int(elev.shape[1]), "height": int(elev.shape[0]),
    }

    # 2) elevation matrix (mesh displacement source)
    matrix = {
        "battle": args.battle,
        "geo": geo_block,
        "elevation_m": [[round(float(v), 1) for v in row] for row in elev],
        "stats": {"min_m": round(float(elev.min()), 1),
                  "max_m": round(float(elev.max()), 1),
                  "mean_m": round(float(elev.mean()), 1)},
    }
    (outdir / "elev_matrix.json").write_text(
        json.dumps(matrix, ensure_ascii=False), encoding="utf-8")

    # 3) hillshade relief texture
    hs = _viz.hillshade(elev, cell_km)
    build_texture_png(outdir / "hillshade.png", hs)

    # 4) terrain-class tint texture (colours match viewer TERRAIN_COLORS)
    classes = classify_matrix(elev, args.sea_level)
    tint = np.zeros((3, classes.shape[0], classes.shape[1]), dtype="uint8")
    for name, (r, g, b) in TERRAIN_RGB.items():
        m = classes == name
        tint[0][m], tint[1][m], tint[2][m] = r, g, b
    build_texture_png(outdir / "terrain_tint.png", tint, rgb=True)

    # 5) water mask (1 = water, 0 = land); empty file set for land battles
    if args.sea_level is not None:
        water = (elev <= args.sea_level).astype("uint8") * 255
        build_texture_png(outdir / "water_mask.png", water)
    else:
        (outdir / "water_mask.json").write_text(
            json.dumps({"water": False,
                        "note": "no sea_level given; land battle window"}), encoding="utf-8")

    # 6) asset manifest + provenance (a GIS product is not historical land cover)
    counts: dict[str, int] = {}
    for row in classes:
        for c in row:
            counts[str(c)] = counts.get(str(c), 0) + 1
    manifest = {
        "battle": args.battle,
        "scenario_ref": win["scenario"],
        "sources": [str(p) for p in args.dem],
        "resolution_km": cell_km,
        "vertical_exaggeration_note":
            "vertical exaggeration is a viewer presentation choice, not a terrain claim",
        "provenance": {
            "elevation": "Copernicus DEM GLO-30 (modern surface model)",
            "terrain_classes": "war_sim.geogrid classification of modern elevation; "
                               "NOT historical 11th/16th-century land cover",
            "coastline": "modern DEM-derived where sea_level is set; modern shoreline, "
                         "not the historical shoreline",
        },
        "geo": geo_block,
        "elevation_stats": matrix["stats"],
        "terrain_summary": counts,
        "view_contract": "view-layer asset; must never be used to derive or "
                         "mutate simulation truth",
    }
    (outdir / "assets.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"war3d terrain [{args.battle}] @{cell_km} km -> {outdir}")
    print(f"  elev_matrix {geo_block['width']}x{geo_block['height']} "
          f"(min {matrix['stats']['min_m']} m, max {matrix['stats']['max_m']} m)")
    print(f"  terrain: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
