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
    # S2 Physical Invariants & Detailed Casualty Tracking
    killed: int = 0
    wounded: int = 0
    captured: int = 0
    routed_personnel: int = 0
    surrendered: bool = False


class CombatResult(BaseModel):
    step_index: int
    location: str
    intensity: CombatIntensity
    attacker_power: float
    defender_power: float
    attacker_loss: CombatLossRecord
    defender_loss: CombatLossRecord
    winner_side: Optional[str] = None


def partition_casualties(
    total_loss: int,
    intensity: CombatIntensity = CombatIntensity.BATTLE,
    surrendered: bool = False,
    routed: bool = False,
) -> Tuple[int, int, int, int]:
    """Partition total personnel lost into (killed, wounded, captured, routed_personnel).
    
    Conservation Invariant: killed + wounded + captured + routed_personnel == total_loss.
    """
    if total_loss <= 0:
        return 0, 0, 0, 0
    
    if surrendered:
        k = int(total_loss * 0.05)
        w = int(total_loss * 0.05)
        c = total_loss - (k + w)
        return k, w, c, 0
        
    if intensity == CombatIntensity.PURSUIT or routed:
        k = int(total_loss * 0.35)
        w = int(total_loss * 0.25)
        c = int(total_loss * 0.20)
        r = total_loss - (k + w + c)
        return k, w, c, r

    # Standard pitched battle / skirmish
    k = int(total_loss * 0.30)
    w = int(total_loss * 0.50)
    c = int(total_loss * 0.10)
    r = total_loss - (k + w + c)
    return k, w, c, r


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


def collapse_status(unit: UnitState, lost: int, power_ratio: float) -> tuple[bool, bool]:
    """Compare survivors to strength before all recorded combat losses."""
    strength = (
        unit.personnel_scenario + unit.casualties_killed + unit.casualties_wounded
        + unit.casualties_captured + unit.casualties_routed
    )
    remaining = unit.personnel_scenario - lost
    routed = remaining < strength * 0.4 or unit.morale < 0.25 or unit.cohesion < 0.20
    surrendered = (
        routed and power_ratio < 0.05 and unit.morale <= 0.05
        and (remaining < strength * 0.02 or unit.current_order == "hold")
    )
    return routed, surrendered


def resolve_combat(
    attacker: UnitState,
    defender: UnitState,
    step_index: int,
    location: str = "Field of Battle",
    intensity: CombatIntensity = CombatIntensity.BATTLE,
    attacker_terrain_mult: float = 1.0,
    defender_terrain_mult: float = 1.2,  # Defender bonus
    seed: Optional[int] = None,
    dt_days: float = 1.0,
) -> CombatResult:
    """Deterministic combat resolver with explicit formulas."""
    rng = random.Random(seed) if seed is not None else random.Random(42)

    atk_pow = compute_effective_combat_power(attacker, attacker_terrain_mult)
    def_pow = compute_effective_combat_power(defender, defender_terrain_mult)

    total_pow = max(1.0, atk_pow + def_pow)
    atk_ratio = atk_pow / total_pow
    def_ratio = def_pow / total_pow

    # Base casualty rate: 5% for skirmish, 12% for battle, 25% for pursuit
    rate_map = {
        CombatIntensity.SKIRMISH: 0.05,
        CombatIntensity.BATTLE: 0.12,
        CombatIntensity.PURSUIT: 0.25,
        CombatIntensity.SIEGE: 0.08,
    }
    base_rate = rate_map.get(intensity, 0.10) * dt_days

    # Loss is inversely proportional to relative power
    atk_loss_pct = min(0.6 * dt_days, base_rate * (def_ratio / max(0.1, atk_ratio)))
    def_loss_pct = min(0.6 * dt_days, base_rate * (atk_ratio / max(0.1, def_ratio)))

    atk_men_lost = min(attacker.personnel_scenario, int(attacker.personnel_scenario * atk_loss_pct))
    def_men_lost = min(defender.personnel_scenario, int(defender.personnel_scenario * def_loss_pct))

    atk_routed, atk_surrendered = collapse_status(attacker, atk_men_lost, atk_pow / max(0.1, def_pow))
    def_routed, def_surrendered = collapse_status(defender, def_men_lost, def_pow / max(0.1, atk_pow))
    # A surrender removes the entire remaining force from active strength.
    if atk_surrendered:
        atk_men_lost = attacker.personnel_scenario
    if def_surrendered:
        def_men_lost = defender.personnel_scenario

    atk_k, atk_w, atk_c, atk_r = partition_casualties(atk_men_lost, intensity, atk_surrendered, atk_routed)
    def_k, def_w, def_c, def_r = partition_casualties(def_men_lost, intensity, def_surrendered, def_routed)

    winner = attacker.side if (atk_pow > def_pow and not atk_routed and not atk_surrendered) else (
        defender.side if (not def_routed and not def_surrendered) else None
    )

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
            fatigue_delta=round(0.3 * dt_days, 3),
            routed=atk_routed,
            killed=atk_k,
            wounded=atk_w,
            captured=atk_c,
            routed_personnel=atk_r,
            surrendered=atk_surrendered,
        ),
        defender_loss=CombatLossRecord(
            unit_id=defender.unit_id,
            personnel_lost=def_men_lost,
            morale_delta=-round(def_loss_pct * 0.5, 3),
            cohesion_delta=-round(def_loss_pct * 0.4, 3),
            fatigue_delta=round(0.3 * dt_days, 3),
            routed=def_routed,
            killed=def_k,
            wounded=def_w,
            captured=def_c,
            routed_personnel=def_r,
            surrendered=def_surrendered,
        ),
        winner_side=winner,
    )
