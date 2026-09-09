"""T13 tests: sea terrain support + Hansando 1592 real-DEM naval scenario."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from war_sim.batch import _build_scenario, _discover_scenarios, _load_scenario
from war_sim.engine import run_scenario
from war_sim.geogrid import classify_cell
from war_sim.terrain import BASE_TERRAIN_COSTS, TerrainType, get_terrain_cost
from war_sim.domain import MobilityClass

REPO = Path(__file__).parent.parent.parent
SCENARIO = REPO / "scenarios" / "imjin_hansan_1592" / "hansan_dem_naval.json"


class TestSeaTerrainSupport:
    def test_sea_enum_and_costs(self):
        assert TerrainType.SEA.value == "sea"
        assert get_terrain_cost(TerrainType.SEA, MobilityClass.WARSHIP) == 1.0
        assert get_terrain_cost(TerrainType.SEA, MobilityClass.NAVAL_TRANSPORT) == 1.0
        assert get_terrain_cost(TerrainType.SEA, MobilityClass.HEAVY_INFANTRY) >= 6.0
        # SEA row explicitly covers all mobility classes (naval + land fallbacks)
        assert set(BASE_TERRAIN_COSTS[TerrainType.SEA]) == set(MobilityClass)
        # S2: ships are grounded on land terrains (routing treats them blocked)
        assert get_terrain_cost(TerrainType.PLAINS, MobilityClass.WARSHIP) == 9.0
        assert get_terrain_cost(TerrainType.MOUNTAIN, MobilityClass.NAVAL_TRANSPORT) == 9.0

    def test_classify_sea_only_when_opted_in(self):
        # legacy behavior unchanged (no sea_level key)
        assert classify_cell(-3.0) == "marsh"
        assert classify_cell(0.0) == "marsh"
        # naval mode: <= sea_level -> sea
        assert classify_cell(0.0, {"sea_level": 0.5}) == "sea"
        assert classify_cell(0.4, {"sea_level": 0.5}) == "sea"
        assert classify_cell(10.0, {"sea_level": 0.5}) == "plains"


class TestHansanNavalScenario:
    @pytest.fixture(scope="class")
    def scenario(self):
        assert SCENARIO.exists(), "hansan_dem_naval.json missing"
        return _build_scenario(_load_scenario(SCENARIO))

    def test_discovered_by_batch(self):
        assert any(p.name == "hansan_dem_naval.json" for p in _discover_scenarios())

    def test_grid_is_real_dem_naval(self, scenario):
        g = scenario.grid
        assert g["geo"]["crs"] == "EPSG:4326"
        assert g["cell_km"] == 0.5
        flat = [c for row in g["rows"] for c in row]
        assert "sea" in flat
        assert flat.count("sea") / len(flat) > 0.3  # strait-dominated window

    def test_units_start_on_sea(self, scenario):
        for u in scenario.units:
            assert scenario.grid["rows"][int(u.position_y)][int(u.position_x)] == "sea"

    def test_historical_outcome_japanese_annihilation(self, scenario):
        r = run_scenario(scenario)
        japan = next(u for u in r.final_units if u.unit_id == "UNIT-JAPAN-WAKIZAKA-FLEET")
        joseon = next(u for u in r.final_units if u.unit_id == "UNIT-JOSEON-COMBINED-NAVY")
        assert japan.current_order == "retreat"
        assert japan.personnel_scenario < 0.10 * 6000   # near-total destruction
        assert joseon.personnel_scenario > 0.80 * 4500  # light Joseon losses
        # crane wing fires at step 2, rout follows
        rout = next((e.step for e in r.events
                     if e.event_type == "rule_triggered" and "rout" in e.description.lower()), None)
        assert rout == 2
        # all combat on sea
        for e in r.events:
            if e.event_type == "combat_engagement":
                assert "[sea]" in e.description

    def test_determinism(self, scenario):
        assert run_scenario(scenario).run_id == run_scenario(scenario).run_id
