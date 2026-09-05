"""E16 tests: terrain visualization data pipeline (hillshade, contours, matrix)."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "scripts"))

pytest.importorskip("rasterio")

import importlib.util

SCRIPT = Path(__file__).parent.parent.parent / "scripts" / "build_terrain_viz_data.py"
_spec = importlib.util.spec_from_file_location("build_terrain_viz_data", SCRIPT)
viz = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(viz)


@pytest.fixture()
def ramp_dem(tmp_path):
    """Small GeoTIFF inside the Guju window: elevation ramp 0->1000 m west-east."""
    import rasterio
    from rasterio.transform import from_origin

    w, h = 60, 40
    data = np.array([[x * 25.0 for x in range(w)] for _ in range(h)], dtype="float32")
    path = tmp_path / "ramp.tif"
    with rasterio.open(
        path, "w", driver="GTiff", width=w, height=h, count=1, dtype="float32",
        transform=from_origin(125.0, 40.3, 0.01, 0.01), crs="EPSG:4326", nodata=-9999.0,
    ) as dst:
        dst.write(data, 1)
    return path


class TestHillshade:
    def test_output_range_and_shape(self):
        elev = np.random.RandomState(7).rand(20, 30) * 500
        hs = viz.hillshade(elev, 0.25)
        assert hs.shape == (20, 30)
        assert hs.dtype == np.uint8
        assert hs.max() == 255 and hs.min() == 0  # normalized

    def test_flat_terrain_uniform(self):
        elev = np.full((10, 10), 200.0)
        hs = viz.hillshade(elev, 0.25)
        assert hs.max() - hs.min() <= 1  # no relief -> uniform


class TestMarchingSquares:
    def test_crossing_detected(self):
        elev = np.array([[0.0, 0.0], [200.0, 200.0]])
        segs = viz.marching_squares(elev, 100.0)
        assert len(segs) == 1
        (x0, y0, x1, y1) = segs[0]
        assert abs(y0 - 0.5) < 1e-9 and abs(y1 - 0.5) < 1e-9  # horizontal mid-cross

    def test_no_crossing(self):
        elev = np.zeros((4, 4))
        assert viz.marching_squares(elev, 100.0) == []


class TestSampleDem:
    def test_ramp_sampled_georeferenced(self, ramp_dem):
        elev, cell_lon, cell_lat, cell_km = viz.sample_dem([str(ramp_dem)], 1.0)
        assert elev.shape[0] == len(cell_lat) and elev.shape[1] == len(cell_lon)
        assert np.isfinite(elev).all()
        # West cells low, east cells high (ramp 0->1000 m across 0.6 deg)
        assert elev[0][0] < elev[0][-1]

    def test_full_pipeline_writes_assets(self, ramp_dem, tmp_path):
        outdir = tmp_path / "assets"
        rc = viz.main(["--dem", str(ramp_dem), "--outdir", str(outdir)])
        assert rc == 0
        for name in ("guju_hillshade.png", "guju_hillshade.geo.json",
                     "guju_contours.geojson", "guju_elev_matrix.json"):
            assert (outdir / name).exists(), name
        geo = (outdir / "guju_hillshade.geo.json").read_text(encoding="utf-8")
        assert '"EPSG:4326"' in geo
