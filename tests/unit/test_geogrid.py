"""E14a tests: elevation -> terrain grid pipeline (pure logic, synthetic data)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from war_sim.geogrid import (
    DEFAULT_THRESHOLDS,
    build_grid_from_elevation,
    carve_roads,
    classify_cell,
    grid_summary,
)
from war_sim.engine import run_scenario
from war_sim.batch import _build_scenario
from war_sim.domain import UnitState


class TestCellClassification:
    def test_bands(self):
        assert classify_cell(-3.0) == "marsh"        # below sea level
        assert classify_cell(3.0) == "marsh"         # coastal belt
        assert classify_cell(60.0) == "plains"
        assert classify_cell(250.0) == "hills"
        assert classify_cell(800.0) == "mountain"

    def test_custom_thresholds(self):
        t = dict(DEFAULT_THRESHOLDS, plains_max=50.0)
        assert classify_cell(80.0, t) == "hills"


class TestRoadCarving:
    def test_road_overwrites_line(self):
        rows = [["plains"] * 5 for _ in range(5)]
        out = carve_roads(rows, [((0, 2), (4, 2))])
        assert all(out[2][x] == "road" for x in range(5))
        assert out[1][2] == "plains"  # neighbors untouched

    def test_road_clamped_to_grid(self):
        rows = [["plains"] * 4 for _ in range(4)]
        out = carve_roads(rows, [((0, 0), (10, 0))])  # x beyond width
        assert all(out[0][x] == "road" for x in range(4))


class TestBuildGridFromElevation:
    def _synthetic_elevation(self, w=16, h=8):
        """West-to-east rising gradient: plains -> hills -> mountain (150 m/step)."""
        return [[x * 150.0 + 10.0 for x in range(w)] for _ in range(h)]

    def test_grid_shape_and_classes(self):
        grid = build_grid_from_elevation(self._synthetic_elevation())
        assert grid["width"] == 16 and grid["height"] == 8
        assert grid["rows"][0][0] == "plains"      # x=0 -> 10 m
        assert grid["rows"][0][1] == "hills"       # x=1 -> 160 m
        assert grid["rows"][0][15] == "mountain"   # x=15 -> 2260 m
        summary = grid_summary(grid)
        assert summary["plains"] == 8 and summary["hills"] == 16 and summary["mountain"] == 8 * 13

    def test_scenario_grid_runs_engine(self):
        grid = build_grid_from_elevation(
            self._synthetic_elevation(),
            roads=[((0, 4), (15, 4))],
            retreat_edge="east",
        )
        raw = {
            "scenario_id": "SCN-GEOGRID-SYNTH",
            "name": "synthetic elevation grid smoke",
            "max_steps": 3,
            "seed": 99,
            "grid": grid,
            "units": [
                {
                    "unit_id": "A", "side": "goryeo", "mobility_class": "heavy_infantry",
                    "personnel_min": 1000, "personnel_max": 1000, "personnel_scenario": 1000,
                    "position_x": 2.0, "position_y": 4.0, "current_order": "attack",
                    "order_target": "B", "supply_level": 1.0,
                },
                {
                    "unit_id": "B", "side": "khitan", "mobility_class": "heavy_cavalry",
                    "personnel_min": 1000, "personnel_max": 1000, "personnel_scenario": 1000,
                    "position_x": 14.0, "position_y": 4.0, "current_order": "attack",
                    "order_target": "A", "supply_level": 1.0,
                },
            ],
        }
        scenario = _build_scenario(raw)
        r1 = run_scenario(scenario)
        r2 = run_scenario(scenario)
        assert r1.run_hash == r2.run_hash
        assert any(e.event_type == "movement" for e in r1.events)

    def test_batch_loader_accepts_geogrid_scenario(self):
        grid = build_grid_from_elevation(self._synthetic_elevation(8, 4))
        raw = {
            "scenario_id": "SCN-GEOGRID-BATCH",
            "name": "batch loader smoke",
            "units": [
                {
                    "unit_id": "A", "side": "goryeo", "mobility_class": "infantry",
                    "personnel_min": 10, "personnel_max": 10, "personnel_scenario": 10,
                    "position_x": 1.0, "position_y": 1.0, "current_order": "hold",
                }
            ],
            "max_steps": 1,
            "seed": 1,
            "grid": grid,
        }
        scenario = _build_scenario(raw)
        assert scenario.grid is not None
        assert scenario.grid["width"] == 8
