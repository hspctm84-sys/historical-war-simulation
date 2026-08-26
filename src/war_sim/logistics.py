"""Logistics, supply consumption, fatigue, and force-state progression."""

from __future__ import annotations

from typing import Any, Dict, List
from pydantic import BaseModel, Field

from war_sim.domain import UnitState


class StateDeltaLog(BaseModel):
    step_index: int
    unit_id: str
    field_name: str
    old_value: float
    new_value: float
    reason: str


class LogisticsUpdateResult(BaseModel):
    updated_unit: UnitState
    delta_logs: List[StateDeltaLog]


def update_unit_logistics_and_fatigue(
    unit: UnitState,
    step_index: int,
    is_marching: bool = False,
    is_fighting: bool = False,
    is_resupplied: bool = False,
    daily_consumption: float = 0.05,
) -> LogisticsUpdateResult:
    """Perform bounded deterministic update of supply, fatigue, morale, cohesion, readiness."""
    deltas: List[StateDeltaLog] = []
    u = unit.model_copy()

    # 1. Supply consumption / resupply
    old_supply = u.supply_level
    if is_resupplied:
        new_supply = min(1.0, old_supply + 0.3)
        reason = "resupply_received"
    else:
        new_supply = max(0.0, old_supply - daily_consumption)
        reason = "daily_consumption"

    if new_supply != old_supply:
        u.supply_level = round(new_supply, 3)
        deltas.append(
            StateDeltaLog(
                step_index=step_index,
                unit_id=u.unit_id,
                field_name="supply_level",
                old_value=old_supply,
                new_value=u.supply_level,
                reason=reason,
            )
        )

    # 2. Fatigue update
    old_fatigue = u.fatigue
    if is_fighting:
        new_fatigue = min(1.0, old_fatigue + 0.3)
        f_reason = "combat_strain"
    elif is_marching:
        new_fatigue = min(1.0, old_fatigue + 0.15)
        f_reason = "march_effort"
    else:
        new_fatigue = max(0.0, old_fatigue - 0.2)
        f_reason = "rest_and_recovery"

    if new_fatigue != old_fatigue:
        u.fatigue = round(new_fatigue, 3)
        deltas.append(
            StateDeltaLog(
                step_index=step_index,
                unit_id=u.unit_id,
                field_name="fatigue",
                old_value=old_fatigue,
                new_value=u.fatigue,
                reason=f_reason,
            )
        )

    # 3. Readiness derived from supply and fatigue
    old_readiness = u.readiness
    # Readiness degrades if supply < 0.3 or fatigue > 0.5
    supply_penalty = max(0.0, 0.3 - u.supply_level) * 1.5
    fatigue_penalty = max(0.0, u.fatigue - 0.5) * 0.8
    new_readiness = max(0.1, min(1.0, 1.0 - supply_penalty - fatigue_penalty))

    if round(new_readiness, 3) != old_readiness:
        u.readiness = round(new_readiness, 3)
        deltas.append(
            StateDeltaLog(
                step_index=step_index,
                unit_id=u.unit_id,
                field_name="readiness",
                old_value=old_readiness,
                new_value=u.readiness,
                reason="derived_from_supply_and_fatigue",
            )
        )

    return LogisticsUpdateResult(updated_unit=u, delta_logs=deltas)
