"""E15 tests: real-DEM georeferenced Guju scenario (Copernicus GLO-30).

Validates the DEM-derived grid pipeline end-to-end: georeferenced terrain
classification, cell_km movement scaling, and the historical outcome on real
topography (Kusong river basin blocking position, northward rout to the Yalu).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from war_sim.batch import _build_scenario, _discover_scenarios, _load_scenario
from war_sim.engine import run_scenario

REPO = Path(__file__).parent.parent.parent
SCENARIO = REPO / "scenarios" / "goryeo_khitan_1019" / "guju_dem_validation.json"


@pytest.fixture(scope="module")
def dem_scenario():
    if not SCENARIO.exists():
        pytest.skip("DEM validation scenario not present")
    return _build_scenario(_load_scenario(SCENARIO))


class TestDemGridIntegrity:
    def test_grid_is_georeferenced(self, dem_scenario):
        geo = dem_scenario.grid["geo"]
        assert geo["crs"] == "EPSG:4326"
        assert geo["lon_min"] < geo["lon_max"]
        assert geo["lat_min"] < geo["lat_max"]
        assert dem_scenario.grid["cell_km"] == 1.0

    def test_cells_match_dimensions(self, dem_scenario):
        g = dem_scenario.grid
        assert len(g["rows"]) == g["height"]
        assert all(len(r) == g["width"] for r in g["rows"])

    def test_terrain_classes_valid(self, dem_scenario):
        from war_sim.terrain import TerrainType
        valid = {t.value for t in TerrainType}
        for row in dem_scenario.grid["rows"]:
            for cell in row:
                assert cell in valid


class TestDemScenarioOutcome:
    def test_historical_rout_northward(self, dem_scenario):
        """Khitan routed on flank shock and flees north (toward the Yalu)."""
        result = run_scenario(dem_scenario)
        khitan = next(u for u in result.final_units if u.unit_id == "UNIT-LIAO-KHITAN-MAIN")
        goryeo = next(u for u in result.final_units if u.unit_id == "UNIT-GORYEO-MAIN-GANG")
        assert khitan.current_order == "retreat"
        # S2 routing recalibration 2026-09-10: with terrain-aware pursuit (no
        # straight-line teleport), Khitan survivors rise from ~7% to ~50%.
        # Decisive defeat + north rout still hold; closing the gap to the
        # Goryeosa near-annihilation claim is an S3 calibration target, not
        # something to force by rule injection.
        assert khitan.personnel_scenario < 0.55 * 100000  # decisive defeat
        assert khitan.position_y < 10  # fled north (row 0 = lat_max)
        assert goryeo.personnel_scenario > 0.9 * 150000  # Goryeo prevails

    def test_movement_on_real_terrain(self, dem_scenario):
        result = run_scenario(dem_scenario)
        moves = [e for e in result.events if e.event_type == "movement"]
        assert len(moves) > 5, "DEM grid should produce real maneuver"
        # km_moved must respect cell_km scaling (<= ~40 km/day for heavy cav)
        for e in moves:
            assert e.payload["km_moved"] <= 45.0

    def test_determinism(self, dem_scenario):
        r1 = run_scenario(dem_scenario)
        r2 = run_scenario(dem_scenario)
        assert r1.run_hash == r2.run_hash

    def test_discovered_by_batch(self):
        assert any(p.name == "guju_dem_validation.json" for p in _discover_scenarios())
