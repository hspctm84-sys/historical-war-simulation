"""Integration tests for Simulation Engine end-to-end runs and deterministic replay."""

from __future__ import annotations
import pytest

from war_sim.domain import UnitState, MobilityClass
from war_sim.engine import SimulationScenario, run_scenario


class TestSimulationEngine:
    def test_scenario_run_and_replay_determinism(self) -> None:
        u1 = UnitState(
            unit_id="GORYEO-01",
            side="Goryeo",
            mobility_class=MobilityClass.HEAVY_CAVALRY,
            personnel_min=3000,
            personnel_max=3000,
            personnel_scenario=3000,
            position_x=126.0,
            position_y=38.0,
            current_order="attack",
        )
        u2 = UnitState(
            unit_id="KHITAN-01",
            side="Khitan",
            mobility_class=MobilityClass.LIGHT_CAVALRY,
            personnel_min=2500,
            personnel_max=2500,
            personnel_scenario=2500,
            position_x=126.0,
            position_y=38.0,
            current_order="attack",
        )

        scenario = SimulationScenario(
            scenario_id="SCENARIO-GWIJU-01",
            name="Battle of Gwiju Synthetic Benchmark",
            units=[u1, u2],
            max_steps=5,
            seed=1018,
        )

        run1 = run_scenario(scenario)
        run2 = run_scenario(scenario)

        # Exact deterministic hash reproducibility
        assert run1.run_hash == run2.run_hash
        assert run1.completed_steps == 5
        assert len(run1.events) > 0
        # Casualties occurred
        assert run1.final_units[0].personnel_scenario < 3000
