"""E14b: DEM raster -> war_sim scenario grid CLI wrapper.

Reads a GeoTIFF DEM (single band, meters), samples it onto a coarser
simulation grid, classifies terrain via war_sim.geogrid, optionally carves
road corridors, and writes a scenario-grid JSON ready for inclusion in a
scenario file's "grid" field.

Usage:
  python scripts/generate_grid_from_dem.py dem.tif -o grid.json --step 8 \
      --road 4,12:20,12 --engagement-radius 2.0 --retreat-edge east

Without a DEM path, --synthetic WxH emits a deterministic synthetic gradient
grid (for pipeline smoke tests without data).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from war_sim.geogrid import build_grid_from_elevation, grid_summary  # noqa: E402


def _read_dem_band(dem_path: Path):
    """Return (2-D elevation array in meters, transform, crs) from a raster band 1."""
    import rasterio  # optional dependency; ImportError surfaces a clear message

    with rasterio.open(dem_path) as src:
        band = src.read(1)
        nodata = src.nodata
        if nodata is not None:
            import numpy as np

            mask = band == nodata
            if mask.any():
                fill = float(np.nanmedian(band[~mask])) if (~mask).any() else 0.0
                band = band.astype("float64")
                band[mask] = fill
        return band.tolist(), src.transform, src.crs


def _sample_array(arr, step: int):
    """Downsample [y][x] by taking every `step`-th cell (deterministic)."""
    return [row[::step] for row in arr[::step]]


def _parse_road(spec: str):
    """'x0,y0:x1,y1' -> ((x0,y0),(x1,y1)) in grid-cell coordinates."""
    a, b = spec.split(":")
    x0, y0 = (int(v) for v in a.split(","))
    x1, y1 = (int(v) for v in b.split(","))
    return ((x0, y0), (x1, y1))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="DEM -> scenario grid JSON")
    ap.add_argument("dem", nargs="?", help="DEM raster path (GeoTIFF, band 1, meters)")
    ap.add_argument("-o", "--output", required=True, help="output grid JSON path")
    ap.add_argument("--step", type=int, default=8, help="sampling step (DEM cells per grid cell)")
    ap.add_argument("--road", action="append", default=[], help="road segment 'x0,y0:x1,y1' (repeatable, grid cells)")
    ap.add_argument("--engagement-radius", type=float, default=2.0)
    ap.add_argument("--retreat-edge", choices=["west", "east", "north", "south"], default="west")
    ap.add_argument("--synthetic", help="no-DEM mode: 'WxH' synthetic gradient grid")
    args = ap.parse_args(argv)

    if args.synthetic:
        w, h = (int(v) for v in args.synthetic.lower().split("x"))
        elevation = [[x * 150.0 + 10.0 for x in range(w)] for _ in range(h)]
        meta = {"source": f"synthetic:{args.synthetic}"}
    elif args.dem:
        try:
            band, transform, crs = _read_dem_band(Path(args.dem))
        except ImportError:
            print("rasterio not installed in this venv; cannot read DEM", file=sys.stderr)
            return 2
        band = _sample_array(band, max(1, args.step))
        elevation = band
        meta = {
            "source": str(args.dem),
            "sampling_step": args.step,
            "crs": str(crs) if crs else None,
            "transform": list(transform)[:6] if transform else None,
        }
    else:
        print("provide a DEM path or --synthetic WxH", file=sys.stderr)
        return 2

    roads = [_parse_road(r) for r in args.road]
    grid = build_grid_from_elevation(
        elevation,
        roads=roads,
        engagement_radius_km=args.engagement_radius,
        retreat_edge=args.retreat_edge,
    )
    out = {"grid": grid, "meta": meta, "terrain_summary": grid_summary(grid)}
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"grid {grid['width']}x{grid['height']} -> {args.output}")
    print(json.dumps(grid_summary(grid), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
