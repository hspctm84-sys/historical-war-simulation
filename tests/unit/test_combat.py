"""Unit tests for combat resolver and Lanchester power calculations."""

from __future__ import annotations
import pytest

from war_sim.domain import UnitState, MobilityClass
from war_sim.combat import (
    CombatIntensity,
    compute_effective_combat_power,
    resolve_combat,
)


class TestCombat:
    def test_power_calculation(self) -> None:
        u = UnitState(
            unit_id="U1",
            side="Goryeo",
            mobility_class=MobilityClass.HEAVY_CAVALRY,
            personnel_min=1000,
            personnel_max=1000,
            personnel_scenario=1000,
            position_x=126.0,
            position_y=37.0,
            readiness=1.0,
            morale=1.0,
            cohesion=1.0,
            supply_level=1.0,
        )
        pow_full = compute_effective_combat_power(u, 1.0)
        assert pow_full == 1000.0

        u.readiness = 0.5
        pow_half = compute_effective_combat_power(u, 1.0)
        assert pow_half == 500.0

    def test_combat_resolution_deterministic(self) -> None:
        atk = UnitState(
            unit_id="ATK",
            side="Goryeo",
            mobility_class=MobilityClass.HEAVY_CAVALRY,
            personnel_min=5000,
            personnel_max=5000,
            personnel_scenario=5000,
            position_x=126.0,
            position_y=37.0,
        )
        defe = UnitState(
            unit_id="DEF",
            side="Khitan",
            mobility_class=MobilityClass.LIGHT_CAVALRY,
            personnel_min=2000,
            personnel_max=2000,
            personnel_scenario=2000,
            position_x=126.0,
            position_y=37.0,
        )

        res1 = resolve_combat(atk, defe, step_index=1, seed=42)
        res2 = resolve_combat(atk, defe, step_index=1, seed=42)

        assert res1.attacker_loss.personnel_lost == res2.attacker_loss.personnel_lost
        assert res1.defender_loss.personnel_lost == res2.defender_loss.personnel_lost
        assert res1.winner_side == "Goryeo"
