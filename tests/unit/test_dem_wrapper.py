"""E14b tests: DEM raster -> scenario grid CLI wrapper (real GeoTIFF via rasterio)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

rasterio = pytest.importorskip("rasterio")


REPO = Path(__file__).parent.parent.parent
SCRIPT = REPO / "scripts" / "generate_grid_from_dem.py"


@pytest.fixture()
def synthetic_dem(tmp_path):
    """8x4-cell GeoTIFF with a west-to-east elevation ramp (meters)."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    w, h = 8, 4
    data = np.array([[x * 200.0 + 10.0 for x in range(w)] for _ in range(h)], dtype="float32")
    path = tmp_path / "dem.tif"
    with rasterio.open(
        path, "w", driver="GTiff", width=w, height=h, count=1, dtype="float32",
        transform=from_origin(126.0, 38.0, 0.01, 0.01), crs="EPSG:4326", nodata=-9999.0,
    ) as dst:
        dst.write(data, 1)
    return path


class TestDemToGrid:
    def test_cli_reads_real_geotiff(self, synthetic_dem, tmp_path):
        sys.path.insert(0, str(SCRIPT.parent))
        import importlib.util

        spec = importlib.util.spec_from_file_location("generate_grid_from_dem", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        out_path = tmp_path / "grid.json"
        rc = mod.main([str(synthetic_dem), "-o", str(out_path), "--step", "1",
                       "--road", "0,2:7,2", "--retreat-edge", "east"])
        assert rc == 0
        out = json.loads(out_path.read_text(encoding="utf-8"))
        grid = out["grid"]
        assert grid["width"] == 8 and grid["height"] == 4
        assert grid["retreat_edge"] == "east"
        # Ramp: 10 m -> plains; 210 m -> hills; 410 m -> mountain
        assert grid["rows"][0][0] == "plains"
        assert grid["rows"][0][1] == "hills"
        assert grid["rows"][0][2] == "mountain"
        assert sum(r.count("road") for r in grid["rows"]) == 8
        assert out["meta"]["crs"] == "EPSG:4326"

    def test_cli_synthetic_mode(self, tmp_path):
        import importlib.util

        spec = importlib.util.spec_from_file_location("generate_grid_from_dem", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        out_path = tmp_path / "grid.json"
        rc = mod.main(["--synthetic", "10x5", "-o", str(out_path)])
        assert rc == 0
        grid = json.loads(out_path.read_text(encoding="utf-8"))["grid"]
        assert grid["width"] == 10 and grid["height"] == 5
