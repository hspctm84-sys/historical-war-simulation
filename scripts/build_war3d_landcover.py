"""Derive a land-cover overlay (forest / water) for a war3d battle window.

The engine's terrain classes come from the DEM (geogrid.py) and are the
authoritative truth for routing and combat. That classification currently
produces ZERO forest cells for Guju and no river class at all — the clearest
visual-vs-engine mismatch (the engine defines a `forest` class the window
never uses).

This script closes the *visual* gap without touching simulation truth: it
acquires ESA WorldCover 10 m (v100, 2020) — a real land-cover product — for
the battle window, samples it onto the same grid the bundle's DEM uses, and
emits a VIEW-ONLY mask:

    data/geospatial/war3d/<battle>/landcover.json
      geo        bounds + cell_km (identical layout to elev_matrix.json)
      classes    flat row-major (north-up) WorldCover class codes, 0 = nodata
      counts     per-class cell counts (the receipt)
      provenance source product, URL, licence, acquisition date, method

The viewer tints forest/water quads with this mask and tags them as a
land-cover ASSUMPTION (design doc §7.3), visually distinct from the
engine-authoritative terrain classes, which are unchanged.

Usage:
  python scripts/build_war3d_landcover.py --battle guju

If the raw WorldCover tile is missing it is downloaded ONCE (build-time only;
the runtime replay stays 100% offline and bundle-self-contained).
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

WORLDCOVER_BASE = ("https://esa-worldcover.s3.eu-central-1.amazonaws.com/"
                   "v100/2020/map/ESA_WorldCover_10m_2020_v100_{tile}_Map.tif")
TILE_DEG = 3          # WorldCover tiles are 3x3 degrees, named N{lat}E{lon}

# WorldCover v100 discrete class codes (ESA WorldCover Product Definition
# Manual, v1.2). Only the classes the overlay needs are carried through.
CLASSES = {
    10: "tree_cover", 20: "shrubland", 30: "grassland", 40: "cropland",
    50: "built_up", 60: "bare_sparse", 70: "snow_ice", 80: "water",
    90: "herbaceous_wetland", 95: "mangroves", 100: "moss_lichen",
}
OVERLAY = {10: "forest", 80: "water"}   # what the viewer paints

TARGET_CELL_KM = 0.25                   # same grid as the bundled DEM


def tile_name(lon_min: float, lat_min: float) -> str:
    """WorldCover tile covering the window's south-west corner."""
    def part(v: float, hemi: str) -> str:
        n = int(v // TILE_DEG) * TILE_DEG
        return f"{hemi}{abs(n):02d}"
    return part(lat_min, "N") + part(lon_min, "E")


def sample_classes(src, geo: dict, tw: int, th: int) -> list[int]:
    """Majority (mode) WorldCover class per target cell — a class is areal, so
    the mode of the ~1000 source pixels under a 250 m cell is the honest
    generalisation (a mean of class codes would invent classes)."""
    import numpy as np
    from affine import Affine

    # source window covering the asset geo window (1-px margin), read ONCE
    b_inv = ~src.transform
    c0, r0 = b_inv * (geo["lon_min"], geo["lat_max"])
    c1, r1 = b_inv * (geo["lon_max"], geo["lat_min"])
    wc0 = max(0, int(np.floor(min(c0, c1))) - 1)
    wc1 = min(src.width, int(np.ceil(max(c0, c1))) + 1)
    wr0 = max(0, int(np.floor(min(r0, r1))) - 1)
    wr1 = min(src.height, int(np.ceil(max(r0, r1))) + 1)
    band = src.read(1, window=((wr0, wr1), (wc0, wc1))).astype(np.int16)

    # divide the in-memory window evenly into the target grid; the grid spans
    # the same geographic bounds as the bundled DEM, so the viewer's
    # bounds-exact indexing (round(gx*(W-1)/(NX-1))) keeps landcover cells
    # aligned with DEM cells by construction.
    sy_per, sx_per = band.shape[0] / th, band.shape[1] / tw
    out = [0] * (tw * th)
    for j in range(th):
        rA, rB = int(j * sy_per), max(int(j * sy_per) + 1, int((j + 1) * sy_per))
        for i in range(tw):
            cA, cB = int(i * sx_per), max(int(i * sx_per) + 1, int((i + 1) * sx_per))
            block = band[rA:rB, cA:cB]
            vals = block[block > 0]
            if vals.size:
                codes, counts = np.unique(vals, return_counts=True)
                out[j * tw + i] = int(codes[np.argmax(counts)])
            else:
                out[j * tw + i] = 0
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build the war3d land-cover overlay.")
    ap.add_argument("--battle", required=True, choices=["guju", "hansan"])
    ap.add_argument("--force", action="store_true",
                    help="re-derive even if landcover.json exists")
    args = ap.parse_args(argv)

    asset_dir = ROOT / "data" / "geospatial" / "war3d" / args.battle
    elev_path = asset_dir / "elev_matrix.json"
    if not elev_path.exists():
        print(f"ERROR: terrain asset missing: {elev_path}\n"
              f"       run scripts/build_war3d_terrain.py {args.battle} first",
              file=sys.stderr)
        return 4

    full = json.loads(elev_path.read_text(encoding="utf-8"))
    geo = full["geo"]
    fcell = float(geo["cell_km"])
    tw = max(2, int(round(int(geo["width"]) * fcell / TARGET_CELL_KM)))
    th = max(2, int(round(int(geo["height"]) * fcell / TARGET_CELL_KM)))

    out_path = asset_dir / "landcover.json"
    if out_path.exists() and not args.force:
        print(f"landcover.json exists ({out_path}); use --force to re-derive")
        return 0

    tile = tile_name(float(geo["lon_min"]), float(geo["lat_min"]))
    tif_path = asset_dir / f"esa_worldcover_{tile}.tif"
    url = WORLDCOVER_BASE.format(tile=tile)
    if not tif_path.exists():
        print(f"acquiring {url} -> {tif_path} (one-time, build-time only)")
        import urllib.request
        try:
            urllib.request.urlretrieve(url, tif_path)
        except Exception as e:                                   # noqa: BLE001
            print(f"ERROR: could not download {url}: {e}\n"
                  f"       the runtime replay stays offline; this is a "
                  f"build-time data acquisition only", file=sys.stderr)
            return 6
    print(f"source tile: {tif_path} ({tif_path.stat().st_size} bytes)")
    try:
        import rasterio
    except ImportError:
        print("ERROR: rasterio is required (pip install rasterio)",
              file=sys.stderr)
        return 7

    with rasterio.open(tif_path) as src:
        classes = sample_classes(src, geo, tw, th)

    from collections import Counter
    counts_raw = Counter(classes)
    counts = {str(k): counts_raw.get(k, 0) for k in sorted(CLASSES)}
    counts["0_nodata"] = counts_raw.get(0, 0)
    overlay_counts = {
        OVERLAY[k]: counts_raw.get(k, 0) for k in OVERLAY if counts_raw.get(k)}

    out = {
        "geo": {
            "crs": "EPSG:4326",
            "lon_min": geo["lon_min"], "lon_max": geo["lon_max"],
            "lat_min": geo["lat_min"], "lat_max": geo["lat_max"],
            "cell_km": TARGET_CELL_KM,
            "row0_is_north": True,
            "width": tw, "height": th,
            "note": ("same bounds-exact grid as the bundled DEM "
                     "(scripts/build_war3d_bundle.py), so a viewer can index "
                     "landcover exactly like the elevation matrix"),
        },
        "classes": classes,          # flat row-major (north-up, east+)
        "overlay": OVERLAY,          # class code -> overlay layer name
        "counts": counts,
        "overlay_counts": overlay_counts,
        "provenance": {
            "product": "ESA WorldCover 10 m, v100 (2020)",
            "tile": tile,
            "source_url": url,
            "licence": ("ESA WorldCover is free and open access "
                        "(CC BY 4.0); see esa-worldcover.org — verify before "
                        "any redistribution"),
            "acquired": _dt.date.today().isoformat(),
            "method": ("majority (mode) class of the 10 m source pixels under "
                       "each 250 m target cell; bounds-exact sampling matching "
                       "the DEM downsample in build_war3d_bundle.py"),
            "role": "VIEW-ONLY overlay: tints the terrain mesh. It never "
                    "enters scenario.grid.rows, routing costs or combat — "
                    "the engine's own terrain classes stay authoritative. "
                    "Forest/water shown with this mask are a documented "
                    "modelling assumption, not simulation truth.",
        },
    }
    out_path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")

    print(f"landcover -> {out_path}")
    print(f"  window lon {geo['lon_min']}-{geo['lon_max']} "
          f"lat {geo['lat_min']}-{geo['lat_max']} -> {tw}x{th} @ {TARGET_CELL_KM} km")
    print(f"  classes: " +
          ", ".join(f"{CLASSES[int(k)]}={v}" for k, v in
                    sorted(counts.items(), key=lambda kv: -kv[1]) if v))
    print(f"  overlay layers: " +
          (", ".join(f"{k}={v} cells" for k, v in overlay_counts.items())
           or "NONE — no forest/water in this window"))
    if not overlay_counts:
        print("  NOTE: no overlay layers; the viewer will not tint anything "
              "for this battle", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
