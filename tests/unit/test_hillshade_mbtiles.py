"""E20 tests: hillshade MBTiles builder (mercator math + end-to-end small run)."""

from __future__ import annotations

import importlib.util
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).parent.parent.parent
sys.path.insert(0, str(REPO / "src"))

rasterio = pytest.importorskip("rasterio")

_spec = importlib.util.spec_from_file_location(
    "build_hillshade_mbtiles", REPO / "scripts" / "build_hillshade_mbtiles.py")
mb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mb)


class TestMercatorMath:
    def test_roundtrip(self):
        for lon, lat in [(125.25, 39.97), (125.0, 39.7), (125.6, 40.3), (0.0, 0.0)]:
            for z in (10, 13):
                x, y = mb.deg2tile(lon, lat, z)
                lon2, lat2 = mb.tile2deg(x, y, z)
                assert abs(lon2 - lon) < 1e-6
                assert abs(lat2 - lat) < 1e-6

    def test_tile_ordering(self):
        # north (higher lat) -> smaller y at any zoom
        _, y_north = mb.deg2tile(125.3, 40.2, 12)
        _, y_south = mb.deg2tile(125.3, 39.8, 12)
        assert y_north < y_south


class TestMbtilesBuild:
    def test_end_to_end_small(self, tmp_path, monkeypatch):
        import rasterio
        from rasterio.transform import from_origin

        w, h = 60, 60
        data = np.array([[x * 20.0 + y * 5.0 for x in range(w)] for y in range(h)], dtype="float32")
        dem = tmp_path / "ramp.tif"
        with rasterio.open(dem, "w", driver="GTiff", width=w, height=h, count=1,
                           dtype="float32", transform=from_origin(125.0, 40.3, 0.01, 0.01),
                           crs="EPSG:4326", nodata=-9999.0) as dst:
            dst.write(data, 1)

        monkeypatch.setattr(mb, "ZOOM_MIN", 12)
        monkeypatch.setattr(mb, "ZOOM_MAX", 13)
        out = tmp_path / "hs.mbtiles"
        rc = mb.main(["--dem", str(dem), "-o", str(out)])
        assert rc == 0
        assert out.exists()

        con = sqlite3.connect(out)
        meta = dict(con.execute("SELECT name, value FROM metadata"))
        assert meta["format"] == "png"
        assert meta["minzoom"] == "12" and meta["maxzoom"] == "13"
        n = con.execute("SELECT COUNT(*) FROM tiles").fetchone()[0]
        assert n > 0
        blob = con.execute("SELECT tile_data FROM tiles LIMIT 1").fetchone()[0]
        assert blob[:8] == b"\x89PNG\r\n\x1a\n"
        # TMS row ordering: all rows within valid range for their zoom
        for z, r in con.execute("SELECT zoom_level, tile_row FROM tiles"):
            assert 0 <= r < 2 ** z
        con.close()
