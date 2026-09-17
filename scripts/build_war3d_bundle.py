"""Build an offline replay bundle for viewer/war3d/canvas2d_viewer.html.

Emits run_bundle.js: window.WAR3D_BUNDLE = { scenario, events, unit_snapshots,
elevation, terrainGeo }. The viewer renders the DEM height field as a shaded
3D surface itself (pure Canvas 2D), so the bundle carries a downsampled
elevation matrix rather than raster textures — the page is then 100% offline
(no CDN, no live tiles, no image origins) because every byte comes from saved
run data + the war3d DEM that is already on disk.

Usage:
  python scripts/build_war3d_bundle.py \
      --run runs/verified/contracts/RUN-SCN-GUJU-1019-DEM-VALIDATION-ead7f5ea2d01 \
      --battle guju --outdir viewer/war3d

  python scripts/build_war3d_bundle.py \
      --run runs/verified/contracts/RUN-SCN-HANSAN-1592-DEM-NAVAL-2665a5424fe3 \
      --battle hansan --out-name run_bundle_hansan.js

View (any static file server, or just open the file):
  viewer/war3d/canvas2d_viewer.html                  # default bundle
  viewer/war3d/canvas2d_viewer.html?bundle=hansan    # opt-in bundle
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Which war3d terrain assets match a given battle window.
BATTLE_ASSETS = {
    "guju": "guju",
    "hansan": "hansan",
}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build offline war3d replay bundle.")
    ap.add_argument("--run", required=True, help="saved run directory")
    ap.add_argument("--battle", required=True, choices=sorted(BATTLE_ASSETS))
    ap.add_argument("--outdir", default=None,
                    help="where to write the bundle (default: viewer/war3d)")
    ap.add_argument("--out-name", default="run_bundle.js",
                    help="output filename inside --outdir (default "
                         "run_bundle.js; use run_bundle_<battle>.js to make a "
                         "battle selectable via ?bundle=<battle>)")
    ap.add_argument("--elev-km", type=float, default=0.25,
                    help="resolution of the bundled DEM in km (default 0.25; "
                         "the full 100 m matrix is downsampled nearest-neighbour "
                         "to keep the bundle small — the viewer shades the mesh "
                         "itself, so no raster texture is needed)")
    args = ap.parse_args(argv)

    run_dir = Path(args.run)
    if not run_dir.is_absolute():
        run_dir = ROOT / run_dir
    if not run_dir.is_dir():
        print(f"ERROR: run dir not found: {run_dir}", file=sys.stderr)
        return 2

    scenario = json.loads((run_dir / "scenario.json").read_text(encoding="utf-8"))
    events = json.loads((run_dir / "events.json").read_text(encoding="utf-8"))
    snapshots = json.loads((run_dir / "snapshots.json").read_text(encoding="utf-8"))

    if not scenario.get("grid", {}).get("geo"):
        print("ERROR: scenario grid has no geo block; cannot place it on terrain",
              file=sys.stderr)
        return 3

    asset_dir = ROOT / "data" / "geospatial" / "war3d" / BATTLE_ASSETS[args.battle]
    elev_path = asset_dir / "elev_matrix.json"
    if not elev_path.exists():
        print(f"ERROR: terrain asset missing: {elev_path}\n"
              f"       run scripts/build_war3d_terrain.py {args.battle} first",
              file=sys.stderr)
        return 4

    full = json.loads(elev_path.read_text(encoding="utf-8"))
    fgeo, fmat = full["geo"], full["elevation_m"]
    # the DEM window MUST cover the same bounds as the scenario grid, or the
    # viewer's grid->DEM lookup would silently misplace the relief.
    for key in ("lon_min", "lon_max", "lat_min", "lat_max", "row0_is_north"):
        if abs(float(fgeo[key]) - float(scenario["grid"]["geo"][key])) > 1e-9:
            print(f"ERROR: DEM geo.{key} ({fgeo[key]}) does not match the "
                  f"scenario grid ({scenario['grid']['geo'][key]}); the relief "
                  f"would not align with the simulation truth", file=sys.stderr)
            return 5

    # Nearest-neighbour downsample to --elev-km. Bounds-exact: output cell i
    # samples the source cell whose centre shares the same relative position,
    # so the four corners of the window are preserved exactly.
    fw, fh = int(fgeo["width"]), int(fgeo["height"])
    tw = max(2, int(round(fw * float(fgeo["cell_km"]) / args.elev_km)))
    th = max(2, int(round(fh * float(fgeo["cell_km"]) / args.elev_km)))

    def sample(i: int, j: int) -> float:
        sx = min(fw - 1, int(round(i * (fw - 1) / (tw - 1))))
        sy = min(fh - 1, int(round(j * (fh - 1) / (th - 1))))
        return round(float(fmat[sy][sx]), 1)

    values = [sample(i, j) for j in range(th) for i in range(tw)]
    elevation = {
        "width": tw,
        "height": th,
        "cell_km": args.elev_km,
        "row0_is_north": True,
        "min_m": min(values),
        "max_m": max(values),
        # flat row-major (north-up, east+): the viewer indexes [y*W + x]
        "values": values,
    }

    # optional land-cover overlay (V1.2): ESA WorldCover forest/water mask on
    # the SAME grid as the bundled DEM. VIEW-ONLY — it tints the terrain mesh
    # and never enters the engine's terrain classes. Absent for battles whose
    # window has no meaningful land cover (e.g. Hansan = open sea).
    lc_path = asset_dir / "landcover.json"
    landcover = None
    if lc_path.exists():
        lc = json.loads(lc_path.read_text(encoding="utf-8"))
        landcover = {
            "width": lc["geo"]["width"], "height": lc["geo"]["height"],
            "cell_km": lc["geo"]["cell_km"],
            "classes": lc["classes"],          # flat row-major, north-up
            "overlay": lc["overlay"],          # class code -> layer name
            "counts": lc["counts"],
            "provenance": lc["provenance"],
        }

    bundle = {
        "run_id": run_dir.name,
        "scenario": scenario,
        "events": events,
        "unit_snapshots": snapshots,
        "elevation": elevation,
        "landcover": landcover,
        "terrainGeo": json.loads((asset_dir / "assets.json").read_text(
            encoding="utf-8"))["geo"],
    }

    outdir = Path(args.outdir) if args.outdir else ROOT / "viewer" / "war3d"
    outdir.mkdir(parents=True, exist_ok=True)
    out = outdir / args.out_name
    out.write_text(
        "// AUTO-GENERATED by scripts/build_war3d_bundle.py — offline replay bundle.\n"
        "// Contains an immutable saved run + a downsampled local DEM (view layer\n"
        "// only; never used to derive or mutate simulation truth).\n"
        "window.WAR3D_BUNDLE = " + json.dumps(bundle, ensure_ascii=False) + ";\n",
        encoding="utf-8")

    n_combat = sum(1 for e in events if e["event_type"] in
                   ("combat_engagement", "pursuit_engagement"))
    print(f"bundle -> {out}")
    print(f"  run {run_dir.name}: {len(scenario['units'])} units, "
          f"{scenario['max_steps']} steps, {len(events)} events, {n_combat} combat")
    print(f"  terrain: DEM {fw}x{fh} @ {fgeo['cell_km']} km -> {tw}x{th} "
          f"@ {args.elev_km} km ({min(values):.1f}..{max(values):.1f} m)")
    if landcover:
        print(f"  landcover overlay: {landcover['width']}x{landcover['height']} "
              f"@ {landcover['cell_km']} km - "
              + ", ".join(f"{k}={v} cells" for k, v in
                          lc["overlay_counts"].items()))
    else:
        print("  landcover overlay: none (no landcover.json for this battle)")
    bname = args.out_name[:-3] if args.out_name.endswith(".js") else args.out_name
    print(f"  open: {(outdir / 'canvas2d_viewer.html').resolve().as_uri()}"
          + (f"?bundle={bname.replace('run_bundle_', '')}"
             if bname != "run_bundle" else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
