"""Simulation Engine Clock, Event Loop, Deterministic Replay, and Dynamic Rule Triggers."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from pydantic import BaseModel, Field

from war_sim.domain import UnitState
from war_sim.combat import CombatResult, resolve_combat
from war_sim.logistics import update_unit_logistics_and_fatigue, StateDeltaLog
from war_sim.rules import SimulationRule, evaluate_condition, apply_rule_actions


class SimulationEvent(BaseModel):
    step: int
    event_type: str
    description: str
    payload: Dict = Field(default_factory=dict)


class SimulationScenario(BaseModel):
    scenario_id: str
    name: str
    units: List[UnitState]
    max_steps: int = 10
    seed: int = 42
    if_rules: List[SimulationRule] = Field(default_factory=list)


class SimulationRunResult(BaseModel):
    run_id: str
    scenario_id: str
    completed_steps: int
    final_units: List[UnitState]
    events: List[SimulationEvent]
    run_hash: str


def run_scenario(scenario: SimulationScenario) -> SimulationRunResult:
    """Execute a deterministic simulation run with dynamic conditional triggers."""
    units = {u.unit_id: u.model_copy() for u in scenario.units}
    initial_personnel = {u.unit_id: u.personnel_scenario for u in scenario.units}
    rules = [r.model_copy() for r in scenario.if_rules]
    events: List[SimulationEvent] = []

    for step in range(1, scenario.max_steps + 1):
        # 0. Evaluate dynamic conditional If rules
        for rule in rules:
            if not rule.fired or rule.recurring:
                if evaluate_condition(rule.condition_expr, step, units, initial_personnel):
                    rule.fired = True
                    action_logs = apply_rule_actions(rule, units, step)
                    for l in action_logs:
                        events.append(
                            SimulationEvent(
                                step=step,
                                event_type="rule_triggered",
                                description=f"Rule '{rule.name}' triggered on {l['target_unit']}: {l['action']} -> {l['value']}",
                                payload=l,
                            )
                        )

        # 1. Logistics update for all units
        for uid, unit in list(units.items()):
            log_res = update_unit_logistics_and_fatigue(
                unit,
                step_index=step,
                is_marching=(unit.current_order == "march"),
                is_fighting=(unit.current_order == "attack"),
            )
            units[uid] = log_res.updated_unit
            for delta in log_res.delta_logs:
                events.append(
                    SimulationEvent(
                        step=step,
                        event_type="logistics_delta",
                        description=f"{uid} {delta.field_name}: {delta.old_value} -> {delta.new_value} ({delta.reason})",
                        payload=delta.model_dump(),
                    )
                )

        # 2. Check for contact / combat (if units on opposite sides in same position)
        positions: Dict[Tuple[float, float], List[UnitState]] = {}
        for u in units.values():
            pos = (u.position_x, u.position_y)
            positions.setdefault(pos, []).append(u)

        for pos, pos_units in positions.items():
            sides = {u.side for u in pos_units}
            if len(sides) >= 2:
                # Combat between first unit of side A and first unit of side B
                atk = next(u for u in pos_units if u.side == list(sides)[0])
                defe = next(u for u in pos_units if u.side == list(sides)[1])
                c_res = resolve_combat(atk, defe, step_index=step, seed=scenario.seed + step)
                
                # Apply casualties
                units[atk.unit_id].personnel_scenario -= c_res.attacker_loss.personnel_lost
                units[defe.unit_id].personnel_scenario -= c_res.defender_loss.personnel_lost

                events.append(
                    SimulationEvent(
                        step=step,
                        event_type="combat_engagement",
                        description=f"Combat at ({pos[0]}, {pos[1]}): {atk.side} vs {defe.side}. Winner: {c_res.winner_side}",
                        payload=c_res.model_dump(),
                    )
                )

    # Compute deterministic run hash
    payload_dump = json.dumps([e.model_dump() for e in events], sort_keys=True)
    r_hash = hashlib.sha256(payload_dump.encode("utf-8")).hexdigest()
    run_id = f"RUN-{scenario.scenario_id}-{r_hash[:8]}"

    return SimulationRunResult(
        run_id=run_id,
        scenario_id=scenario.scenario_id,
        completed_steps=scenario.max_steps,
        final_units=list(units.values()),
        events=events,
        run_hash=r_hash,
    )