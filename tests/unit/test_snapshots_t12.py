"""T12: per-step unit snapshots for viewer interpolation."""

from pathlib import Path

from war_sim.batch import _build_scenario, _load_scenario
from war_sim.domain import MobilityClass, UnitState
from war_sim.engine import SimulationScenario, run_scenario

REPO = Path(__file__).parent.parent.parent


def _mini_scenario():
    return SimulationScenario(
        scenario_id="T12-MINI",
        name="snapshot mini",
        max_steps=4,
        seed=42,
        grid={
            "width": 40,
            "height": 3,
            "cell_km": 1.0,
            "engagement_radius_km": 0.0,
            "rows": [["plains"] * 40 for _ in range(3)],
        },
        units=[
            UnitState(
                unit_id="A",
                side="A",
                mobility_class=MobilityClass.INFANTRY,
                personnel_min=1000,
                personnel_max=1000,
                personnel_scenario=1000,
                position_x=1.0,
                position_y=1.0,
                current_order="march",
                order_target="B",
            ),
            UnitState(
                unit_id="B",
                side="B",
                mobility_class=MobilityClass.INFANTRY,
                personnel_min=1000,
                personnel_max=1000,
                personnel_scenario=1000,
                position_x=30.0,
                position_y=1.0,
                current_order="hold",
            ),
        ],
    )


class TestSnapshots:
    def test_one_snapshot_per_completed_step(self):
        r = run_scenario(_mini_scenario())
        assert len(r.unit_snapshots) == r.completed_steps == 4
        assert [s.step for s in r.unit_snapshots] == [1, 2, 3, 4]

    def test_snapshot_has_all_units(self):
        r = run_scenario(_mini_scenario())
        for snap in r.unit_snapshots:
            assert {u.unit_id for u in snap.units} == {"A", "B"}

    def test_final_snapshot_matches_final_units(self):
        r = run_scenario(_mini_scenario())
        final_snapshot = {u.unit_id: u.model_dump() for u in r.unit_snapshots[-1].units}
        final_units = {u.unit_id: u.model_dump() for u in r.final_units}
        assert final_snapshot == final_units

    def test_snapshots_are_isolated_history(self):
        """A advances monotonically toward held B; early snapshots must keep
        their original positions (deep copies prove no history rewriting)."""
        r = run_scenario(_mini_scenario())
        a_pos = [{u.unit_id: u.position_x for u in s.units}["A"] for s in r.unit_snapshots]
        assert a_pos == sorted(a_pos)          # monotonic advance
        assert a_pos[0] > 1.0 and a_pos[0] < a_pos[-1]  # early snapshot not overwritten by later motion
        assert a_pos[-1] >= 25.0               # eventually reaches B

    def test_run_id_unchanged_by_snapshots(self):
        """Event-stream-only hash: the known DEM scenario run id must not move.

        Pin updated 2026-09-17 after the generic pursuit-engagement model added
        a real event to the Guju stream. Snapshot data remains excluded from the
        hash; pre-pursuit id: ead7f5ea2d01.
        """
        sc = _build_scenario(_load_scenario(
            REPO / "scenarios" / "goryeo_khitan_1019" / "guju_dem_validation.json"))
        r = run_scenario(sc)
        assert r.run_id == "RUN-SCN-GUJU-1019-DEM-VALIDATION-0e30f3fa0341"

    def test_snapshots_deterministic(self):
        r1 = run_scenario(_mini_scenario())
        r2 = run_scenario(_mini_scenario())
        assert ([s.model_dump() for s in r1.unit_snapshots]
                == [s.model_dump() for s in r2.unit_snapshots])
