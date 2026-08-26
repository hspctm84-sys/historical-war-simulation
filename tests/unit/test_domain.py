"""Unit tests for War Simulation domain models and formulas."""

from __future__ import annotations
import pytest

from war_sim.domain import UnitState, MobilityClass, MovementConfig, calculate_effective_speed


class TestDomainModels:
    def test_unit_state_creation_and_bounds(self) -> None:
        unit = UnitState(
            unit_id="UNIT-0001",
            side="Goryeo",
            parent_command="Northern Front",
            mobility_class=MobilityClass.HEAVY_CAVALRY,
            personnel_min=3000,
            personnel_max=5000,
            personnel_scenario=4000,
            position_x=126.5,
            position_y=38.0,
            location_name="Gaegyeong",
            supply_level=0.9,
            fatigue=0.1,
            morale=0.95,
            cohesion=0.9,
            readiness=0.9,
        )
        assert unit.unit_id == "UNIT-0001"
        assert unit.mobility_class == MobilityClass.HEAVY_CAVALRY

    def test_movement_speed_calculation(self) -> None:
        unit = UnitState(
            unit_id="UNIT-0002",
            side="Goryeo",
            mobility_class=MobilityClass.INFANTRY,
            personnel_min=1000,
            personnel_max=1000,
            personnel_scenario=1000,
            position_x=126.0,
            position_y=37.5,
            supply_level=1.0,
            fatigue=0.0,
        )
        # Normal terrain, clear weather
        speed_normal = calculate_effective_speed(unit, terrain_cost=1.0, weather_factor=1.0)
        assert speed_normal == 4.0

        # Rough terrain (cost 2.0)
        speed_rough = calculate_effective_speed(unit, terrain_cost=2.0, weather_factor=1.0)
        assert speed_rough == 2.0

        # Low supply (<0.3)
        unit.supply_level = 0.1
        speed_low_supply = calculate_effective_speed(unit, terrain_cost=1.0, weather_factor=1.0)
        assert speed_low_supply < 4.0
