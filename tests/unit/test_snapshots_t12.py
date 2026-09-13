"""T12 tests: per-step unit snapshots (timeline playback data).

Contract:
- one snapshot per step, end-of-step state;
- final snapshot == final_units;
- snapshots are deep copies (history cannot be rewritten by later steps);
- run_hash/run_id are UNCHANGED by snapshot addition (event-stream-only hash)
  — guarded against the known DEM scenario run id;
- deterministic across runs.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from war_sim.batch import _build_scenario, _load_scenario
from war_sim.engine import SimulationScenario, run_scenario

REPO = Path(__file__).parent.parent.parent


def _mini_scenario() -> SimulationScenario:
    grid = {"width": 40, "height": 4, "rows": [["plains"] * 40 for _ in range(4)]}
    return SimulationScenario(
        scenario_id="SCN-SNAP-MINI",
        name="snapshot mini",
        units=[
            {"unit_id": "A", "side": "goryeo", "mobility_class": "heavy_infantry",
             "personnel_min": 1000, "personnel_max": 1000, "personnel_scenario": 1000,
             "position_x": 1.0, "position_y": 2.0, "current_order": "attack",
             "order_target": "B", "supply_level": 1.0},
            {"unit_id": "B", "side": "khitan", "mobility_class": "heavy_cavalry",
             "personnel_min": 1000, "personnel_max": 1000, "personnel_scenario": 1000,
             "position_x": 30.0, "position_y": 2.0, "current_order": "hold",
             "order_target": None, "supply_level": 1.0},
        ],
        max_steps=4, seed=21, grid=grid,
    )


class TestSnapshots:
    def test_one_snapshot_per_step(self):
        r = run_scenario(_mini_scenario())
        assert [s.step for s in r.unit_snapshots] == [1, 2, 3, 4]
        assert all(len(s.units) == 2 for s in r.unit_snapshots)

    def test_final_snapshot_equals_final_units(self):
        r = run_scenario(_mini_scenario())
        last = {u.unit_id: (u.personnel_scenario, u.morale, u.position_x, u.position_y)
                for u in r.unit_snapshots[-1].units}
        fin = {u.unit_id: (u.personnel_scenario, u.morale, u.position_x, u.position_y)
               for u in r.final_units}
        assert last == fin

    def test_snapshots_are_isolated_history(self):
        """A advances monotonically toward held B; early snapshots must keep
        their original positions (deep copies prove no history rewriting)."""
        r = run_scenario(_mini_scenario())
        a_pos = [{u.unit_id: u.position_x for u in s.units}["A"] for s in r.unit_snapshots]
        assert a_pos == sorted(a_pos)          # monotonic advance
        assert a_pos[0] > 1.0 and a_pos[0] < 20.0  # step-1 snapshot not overwritten by later motion
        assert a_pos[-1] >= 25.0               # eventually reaches B

    def test_run_id_unchanged_by_snapshots(self):
        """Event-stream-only hash: the known DEM scenario run id must not move.

        Pin updated 2026-09-12 for S2 physical model correction (casualty breakdown,
        simultaneous resolution, personnel conservation, reachable rout/surrender);
        pre-S2 id: a9160dc91dc1.
        """
        sc = _build_scenario(_load_scenario(
            REPO / "scenarios" / "goryeo_khitan_1019" / "guju_dem_validation.json"))
        r = run_scenario(sc)
        # Pin updated 2026-09-13 for S2 physical model correction (order invariance
        # via canonical unit ordering; pre-invariance id: 9cab59a8c4c7).
        assert r.run_id == "RUN-SCN-GUJU-1019-DEM-VALIDATION-ead7f5ea2d01"

    def test_snapshots_deterministic(self):
        r1 = run_scenario(_mini_scenario())
        r2 = run_scenario(_mini_scenario())
        assert ([s.model_dump() for s in r1.unit_snapshots]
                == [s.model_dump() for s in r2.unit_snapshots])
