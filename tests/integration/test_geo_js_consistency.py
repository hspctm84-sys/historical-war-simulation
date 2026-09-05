"""Cross-language consistency: viewer/geo.js must match the Python georeferencing.

The viewer derives basemap bounds and unit positions from geo.js; the engine
and DEM pipeline use the Python formulas in scripts/build_guju_dem_grid.py.
This test runs node (if available) and asserts both agree on the DEM scenario.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).parent.parent.parent
GEO_JS = REPO / "viewer" / "geo.js"
SCENARIO = REPO / "scenarios" / "goryeo_khitan_1019" / "guju_dem_validation.json"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
class TestGeoJsConsistency:
    def _python_latlon(self, geo, x, y):
        import math
        mid_lat = (geo["lat_min"] + geo["lat_max"]) / 2.0
        km_per_deg_lon = 111.32 * math.cos(math.radians(mid_lat))
        lon = geo["lon_min"] + (x + 0.5) * geo["cell_km"] / km_per_deg_lon
        lat = geo["lat_max"] - (y + 0.5) * geo["cell_km"] / 110.57
        return lon, lat

    def test_js_matches_python_on_dem_scenario(self):
        data = json.loads(SCENARIO.read_text(encoding="utf-8"))
        grid = data["grid"]
        cells = [[21.0, 36.0], [0.0, 0.0], [50.0, 65.0], [21.0, 1.0]]

        js = f"""
        const g = require({json.dumps(str(GEO_JS))});
        const grid = {{geo: {json.dumps(grid["geo"])}, engagement_radius_km: {json.dumps(grid["engagement_radius_km"])}}};
        const out = [];
        for (const [x, y] of {json.dumps(cells)}) {{
            const p = g.cellToLatLon(grid, x, y);
            out.push([p.lon, p.lat]);
        }}
        console.log(JSON.stringify({{
            bounds: g.gridBounds(grid),
            hasGeo: g.hasGeo(grid),
            radius_m: g.engagementRadiusMeters(grid),
            cells: out
        }}));
        """
        proc = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
        assert proc.returncode == 0, proc.stderr
        result = json.loads(proc.stdout)

        assert result["hasGeo"] is True
        assert result["radius_m"] == pytest.approx(2000.0)
        b = result["bounds"]
        assert b["west"] == grid["geo"]["lon_min"]
        assert b["north"] == grid["geo"]["lat_max"]

        for (x, y), (jlon, jlat) in zip(cells, result["cells"]):
            plon, plat = self._python_latlon(grid["geo"], x, y)
            assert jlon == pytest.approx(plon, abs=1e-9)
            assert jlat == pytest.approx(plat, abs=1e-9)

    def test_legacy_grid_without_geo_detected(self):
        js = f"""
        const g = require({json.dumps(str(GEO_JS))});
        console.log(JSON.stringify(g.hasGeo({{width: 4, height: 4, rows: []}})));
        """
        proc = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
        assert proc.returncode == 0, proc.stderr
        assert json.loads(proc.stdout) is False
