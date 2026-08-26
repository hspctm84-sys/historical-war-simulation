"""Transparent baseline combat resolver behind a replaceable interface."""

from __future__ import annotations

import random
from enum import Enum
from typing import Optional, Tuple
from pydantic import BaseModel, Field

from war_sim.domain import UnitState


class CombatIntensity(str, Enum):
    SKIRMISH = "skirmish"
    BATTLE = "battle"
    PURSUIT = "pursuit"
    SIEGE = "siege"


class CombatLossRecord(BaseModel):
    unit_id: str
    personnel_lost: int
    morale_delta: float
    cohesion_delta: float
    fatigue_delta: float
    routed: bool


class CombatResult(BaseModel):
    step_index: int
    location: str
    intensity: CombatIntensity
    attacker_power: float
    defender_power: float
    attacker_loss: CombatLossRecord
    defender_loss: CombatLossRecord
    winner_side: Optional[str] = None


def compute_effective_combat_power(unit: UnitState, terrain_multiplier: float = 1.0) -> float:
    """Effective combat power = personnel * readiness * morale * cohesion * supply * terrain."""
    base = float(unit.personnel_scenario)
    power = (
        base
        * max(0.1, unit.readiness)
        * max(0.1, unit.morale)
        * max(0.1, unit.cohesion)
        * max(0.2, unit.supply_level)
        * max(0.2, terrain_multiplier)
    )
    return round(power, 2)


def resolve_combat(
    attacker: UnitState,
    defender: UnitState,
    step_index: int,
    location: str = "Field of Battle",
    intensity: CombatIntensity = CombatIntensity.BATTLE,
    attacker_terrain_mult: float = 1.0,
    defender_terrain_mult: float = 1.2,  # Defender bonus
    seed: Optional[int] = None,
) -> CombatResult:
    """Deterministic combat resolver with explicit formulas."""
    rng = random.Random(seed) if seed is not None else random.Random(42)

    atk_pow = compute_effective_combat_power(attacker, attacker_terrain_mult)
    def_pow = compute_effective_combat_power(defender, defender_terrain_mult)

    total_pow = max(1.0, atk_pow + def_pow)
    atk_ratio = atk_pow / total_pow
    def_ratio = def_pow / total_pow

    # Base casualty rate: 5% for skirmish, 15% for battle, 25% for pursuit
    rate_map = {
        CombatIntensity.SKIRMISH: 0.05,
        CombatIntensity.BATTLE: 0.12,
        CombatIntensity.PURSUIT: 0.25,
        CombatIntensity.SIEGE: 0.08,
    }
    base_rate = rate_map.get(intensity, 0.10)

    # Loss is inversely proportional to relative power
    atk_loss_pct = min(0.6, base_rate * (def_ratio / max(0.1, atk_ratio)))
    def_loss_pct = min(0.6, base_rate * (atk_ratio / max(0.1, def_ratio)))

    atk_men_lost = int(attacker.personnel_scenario * atk_loss_pct)
    def_men_lost = int(defender.personnel_scenario * def_loss_pct)

    atk_routed = (attacker.personnel_scenario - atk_men_lost < attacker.personnel_scenario * 0.4)
    def_routed = (defender.personnel_scenario - def_men_lost < defender.personnel_scenario * 0.4)

    winner = attacker.side if (atk_pow > def_pow and not atk_routed) else (defender.side if not def_routed else None)

    return CombatResult(
        step_index=step_index,
        location=location,
        intensity=intensity,
        attacker_power=atk_pow,
        defender_power=def_pow,
        attacker_loss=CombatLossRecord(
            unit_id=attacker.unit_id,
            personnel_lost=atk_men_lost,
            morale_delta=-round(atk_loss_pct * 0.5, 3),
            cohesion_delta=-round(atk_loss_pct * 0.4, 3),
            fatigue_delta=0.3,
            routed=atk_routed,
        ),
        defender_loss=CombatLossRecord(
            unit_id=defender.unit_id,
            personnel_lost=def_men_lost,
            morale_delta=-round(def_loss_pct * 0.5, 3),
            cohesion_delta=-round(def_loss_pct * 0.4, 3),
            fatigue_delta=0.3,
            routed=def_routed,
        ),
        winner_side=winner,
    )
