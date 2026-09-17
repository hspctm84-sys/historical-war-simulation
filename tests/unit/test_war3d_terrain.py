"""V1.0 tests: war3d terrain asset pipeline (offline, deterministic).

Verifies the view-layer terrain pipeline that feeds the RTK13-style 3D
viewer: geometry/texture correctness, determinism, geo consistency with the
simulation grid contract, and the view-layer invariant that no simulation
truth is produced or mutated.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

pytest.importorskip("rasterio")

SCRIPT = ROOT / "scripts" / "build_war3d_terrain.py"
_spec = importlib.util.spec_from_file_location("build_war3d_terrain", SCRIPT)
w3d = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(w3d)


def _synthetic_dem(path: Path, lon_min: float, lat_max: float, w=40, h=30,
                   step=0.01, sea=False):
    """Write a tiny georeferenced DEM: land ramp, or half-sea for naval tests."""
    import rasterio
    from rasterio.transform import from_origin

    if sea:
        data = np.where(np.arange(h)[:, None] < h // 2, -5.0,
                        np.arange(h)[:, None] * 20.0).astype("float32")
    else:
        data = (np.arange(h)[:, None] * 25.0 + np.arange(w)[None, :] * 2.0).astype("float32")
    with rasterio.open(path, "w", driver="GTiff", width=w, height=h, count=1,
                       dtype="float32", transform=from_origin(lon_min, lat_max, step, step),
                       crs="EPSG:4326", nodata=-9999.0) as dst:
        dst.write(data, 1)
    return path


class TestClassifyMatrix:
    def test_land_bands(self):
        # values chosen off the classification boundaries to be unambiguous
        elev = np.array([[3.0, 50.0], [300.0, 800.0]])
        classes = w3d.classify_matrix(elev, None)
        assert list(classes.flatten()) == ["marsh", "plains", "hills", "mountain"]

    def test_sea_window(self):
        elev = np.array([[-10.0, 0.5], [3.0, 300.0]])
        classes = w3d.classify_matrix(elev, 0.5)
        assert list(classes.flatten()) == ["sea", "sea", "marsh", "hills"]


class TestBuildDeterminism:
    def test_rebuild_produces_identical_assets(self, tmp_path):
        dem = _synthetic_dem(tmp_path / "dem.tif", 125.0, 40.3)
        args = ["guju", "--dem", str(dem), "--outdir", str(tmp_path / "a")]
        assert w3d.main(args) == 0
        a = {p.name: p.read_bytes() for p in (tmp_path / "a").iterdir()}
        assert w3d.main(["guju", "--dem", str(dem),
                         "--outdir", str(tmp_path / "b")]) == 0
        b = {p.name: p.read_bytes() for p in (tmp_path / "b").iterdir()}
        assert a.keys() == b.keys()
        for name in a:
            assert a[name] == b[name], f"asset {name} is not deterministic"

    def test_too_small_grid_fails_closed(self, tmp_path):
        dem = _synthetic_dem(tmp_path / "dem.tif", 125.0, 40.3)
        out = tmp_path / "out"
        # a huge target resolution collapses the window to < 2 cells
        assert w3d.main(["guju", "--dem", str(dem), "--outdir", str(out),
                         "--res", "200"]) == 2
        assert not (out / "elev_matrix.json").exists()


class TestManifestContract:
    def test_manifest_records_geo_and_provenance(self, tmp_path):
        dem = _synthetic_dem(tmp_path / "dem.tif", 125.0, 40.3)
        out = tmp_path / "out"
        assert w3d.main(["guju", "--dem", str(dem), "--outdir", str(out)]) == 0
        manifest = json.loads((out / "assets.json").read_text(encoding="utf-8"))
        geo = manifest["geo"]
        for k in ("crs", "lon_min", "lon_max", "lat_min", "lat_max",
                  "cell_km", "row0_is_north", "width", "height"):
            assert k in geo, f"geo block missing {k}"
        assert geo["crs"] == "EPSG:4326"
        assert geo["lon_min"] < geo["lon_max"] and geo["lat_min"] < geo["lat_max"]
        assert manifest["terrain_summary"]
        # view-layer invariant: assets must declare they are not simulation truth
        assert "view_contract" in manifest
        assert "NOT historical" in manifest["provenance"]["terrain_classes"]

    def test_elev_matrix_matches_manifest_geo(self, tmp_path):
        dem = _synthetic_dem(tmp_path / "dem.tif", 125.0, 40.3)
        out = tmp_path / "out"
        w3d.main(["guju", "--dem", str(dem), "--outdir", str(out)])
        matrix = json.loads((out / "elev_matrix.json").read_text(encoding="utf-8"))
        manifest = json.loads((out / "assets.json").read_text(encoding="utf-8"))
        assert matrix["geo"] == manifest["geo"]
        assert len(matrix["elevation_m"]) == matrix["geo"]["height"]
        assert all(len(r) == matrix["geo"]["width"] for r in matrix["elevation_m"])

    def test_sea_window_emits_water_mask(self, tmp_path):
        dem = _synthetic_dem(tmp_path / "dem.tif", 128.3, 34.95, sea=True)
        out = tmp_path / "out"
        assert w3d.main(["hansan", "--dem", str(dem), "--outdir", str(out),
                        "--sea-level", "0.5"]) == 0
        assert (out / "water_mask.png").exists()
        matrix = json.loads((out / "elev_matrix.json").read_text(encoding="utf-8"))
        assert "sea" in json.loads((out / "assets.json").read_text())["terrain_summary"]
        assert matrix["stats"]["min_m"] < 0.0
