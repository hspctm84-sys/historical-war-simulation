"""Unit tests for logistics and force-state progression."""

from __future__ import annotations
import pytest

from war_sim.domain import UnitState, MobilityClass
from war_sim.logistics import update_unit_logistics_and_fatigue


class TestLogisticsProgression:
    def test_daily_consumption_reduces_supply(self) -> None:
        unit = UnitState(
            unit_id="U-01",
            side="Goryeo",
            mobility_class=MobilityClass.INFANTRY,
            personnel_min=1000,
            personnel_max=1000,
            personnel_scenario=1000,
            position_x=126.0,
            position_y=37.0,
            supply_level=1.0,
            fatigue=0.0,
        )

        res = update_unit_logistics_and_fatigue(unit, step_index=1, is_marching=True)
        assert res.updated_unit.supply_level < 1.0
        assert res.updated_unit.fatigue > 0.0
        assert len(res.delta_logs) >= 2
        for log in res.delta_logs:
            assert log.step_index == 1
            assert log.unit_id == "U-01"

    def test_resupply_restores_supply(self) -> None:
        unit = UnitState(
            unit_id="U-01",
            side="Goryeo",
            mobility_class=MobilityClass.INFANTRY,
            personnel_min=1000,
            personnel_max=1000,
            personnel_scenario=1000,
            position_x=126.0,
            position_y=37.0,
            supply_level=0.4,
            fatigue=0.3,
        )

        res = update_unit_logistics_and_fatigue(unit, step_index=2, is_resupplied=True)
        assert res.updated_unit.supply_level == 0.7
