"""Simulation Engine Clock, Event Loop, Deterministic Replay, and Dynamic Rule Triggers."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field

from war_sim.domain import UnitState, MobilityClass
from war_sim.terrain import TerrainType, get_terrain_cost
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
    # Grid map (optional): rows of terrain cells. If present, the engine applies
    # terrain cost to movement and defender bonus to combat.
    grid: Optional[Dict[str, Any]] = None


# Movement parameters (km per step; one step = one day)
KM_PER_STEP_BY_MOBILITY: Dict[str, float] = {
    "infantry": 24.0,
    "heavy_infantry": 18.0,
    "light_cavalry": 40.0,
    "heavy_cavalry": 32.0,
    "archer": 22.0,
    "siege": 10.0,
    "supply_train": 14.0,
    "naval_transport": 80.0,
    "warship": 96.0,
}


def _terrain_at(grid: Optional[Dict[str, Any]], x: float, y: float) -> TerrainType:
    """Look up terrain for a continuous coordinate on the grid (clamp to bounds)."""
    if not grid:
        return TerrainType.PLAINS
    try:
        tx = int(round(x))
        ty = int(round(y))
    except (TypeError, ValueError):
        return TerrainType.PLAINS
    width = int(grid.get("width", 0))
    height = int(grid.get("height", 0))
    if width <= 0 or height <= 0:
        return TerrainType.PLAINS
    tx = max(0, min(width - 1, tx))
    ty = max(0, min(height - 1, ty))
    rows = grid.get("rows", [])
    if ty >= len(rows) or tx >= len(rows[ty]):
        return TerrainType.PLAINS
    try:
        return TerrainType(rows[ty][tx])
    except ValueError:
        return TerrainType.PLAINS


def _terrain_multiplier(terrain: TerrainType, mobility: MobilityClass) -> float:
    """Movement cost >= 0.8 (road discount) from the terrain table."""
    return get_terrain_cost(terrain, mobility)


def _defender_terrain_multiplier(terrain: TerrainType, mobility: MobilityClass) -> float:
    """Defender bonus: higher terrain cost for the defender's own mobility class
    means stronger defensive position (map cost >= 1.0 onto combat bonus)."""
    cost = get_terrain_cost(terrain, mobility)
    # Plains/road (<= 1.2) give ~1.0-1.15; rough terrain scales up to ~2.0
    return round(min(2.0, 0.75 + 0.5 * max(1.0, cost)), 2)


def _move_unit(unit: UnitState, step_index: int, grid: Optional[Dict[str, Any]], events: List[SimulationEvent]) -> None:
    """Move a unit one step toward its order_target according to order + terrain.

    Mutates unit position in place and emits a movement event.
    """
    if unit.current_order not in ("attack", "march", "retreat"):
        return
    if not grid:
        return
    target_id = unit.order_target
    width = float(grid.get("width", 0))
    height = float(grid.get("height", 0))
    if width <= 0 or height <= 0:
        return

    # Resolve target coordinate
    target_coord: Optional[Tuple[float, float]] = None
    target_label = ""
    if target_id and target_id in _UNITS_REGISTRY:
        t = _UNITS_REGISTRY[target_id]
        target_coord = (t.position_x, t.position_y)
        target_label = target_id
    elif unit.current_order == "retreat":
        # Retreat toward own starting side: move toward grid edge nearest to own start
        target_coord = (1.0, unit.position_y)
        target_label = "own_edge"
    elif unit.current_order == "march" and target_id is None:
        return
    if target_coord is None:
        return

    dx = target_coord[0] - unit.position_x
    dy = target_coord[1] - unit.position_y
    dist = (dx * dx + dy * dy) ** 0.5
    if dist < 1e-6:
        return

    terrain = _terrain_at(grid, unit.position_x, unit.position_y)
    t_cost = _terrain_multiplier(terrain, unit.mobility_class)
    max_km = KM_PER_STEP_BY_MOBILITY.get(unit.mobility_class.value, 24.0)
    # Effective km this step: degrade with supply/fatigue (same spirit as speed formula)
    eff = max_km / max(1.0, t_cost)
    if unit.supply_level < 0.3:
        eff *= 0.4 + 2.0 * unit.supply_level
    eff *= max(0.2, 1.0 - 0.5 * unit.fatigue)
    km = min(eff, dist)
    nx = unit.position_x + (dx / dist) * km
    ny = unit.position_y + (dy / dist) * km
    unit.position_x = round(nx, 3)
    unit.position_y = round(ny, 3)
    events.append(
        SimulationEvent(
            step=step_index,
            event_type="movement",
            description=(
                f"{unit.unit_id} moved {round(km, 2)} km toward {target_label} "
                f"on {terrain.value} (cost {t_cost}) -> ({unit.position_x}, {unit.position_y})"
            ),
            payload={
                "unit_id": unit.unit_id,
                "km_moved": round(km, 3),
                "terrain": terrain.value,
                "terrain_cost": t_cost,
                "target": target_label,
                "new_position": [unit.position_x, unit.position_y],
            },
        )
    )


# Module-level registry so _move_unit can resolve order targets
_UNITS_REGISTRY: Dict[str, UnitState] = {}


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

    # Registry for movement target resolution (updated each step)
    global _UNITS_REGISTRY
    _UNITS_REGISTRY = units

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

        # 2. Movement toward order targets (grid-based, terrain-costed)
        if scenario.grid:
            for uid, unit in list(units.items()):
                _move_unit(unit, step, scenario.grid, events)

        # 3. Check for contact / combat (if units on opposite sides in same position)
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
                terrain = _terrain_at(scenario.grid, pos[0], pos[1])
                atk_mult = 1.0  # Attacker moves onto terrain at face value
                def_mult = _defender_terrain_multiplier(terrain, defe.mobility_class)
                c_res = resolve_combat(
                    atk, defe, step_index=step,
                    location=f"({pos[0]}, {pos[1]}) [{terrain.value}]",
                    attacker_terrain_mult=atk_mult,
                    defender_terrain_mult=def_mult,
                    seed=scenario.seed + step,
                )
                
                # Apply casualties + morale/cohesion/fatigue deltas
                units[atk.unit_id].personnel_scenario -= c_res.attacker_loss.personnel_lost
                units[defe.unit_id].personnel_scenario -= c_res.defender_loss.personnel_lost
                for u, loss in ((units[atk.unit_id], c_res.attacker_loss), (units[defe.unit_id], c_res.defender_loss)):
                    u.morale = max(0.0, round(u.morale + loss.morale_delta, 3))
                    u.cohesion = max(0.0, round(u.cohesion + loss.cohesion_delta, 3))
                    u.fatigue = min(1.0, round(u.fatigue + loss.fatigue_delta, 3))
                # Routed units retreat
                if c_res.attacker_loss.routed:
                    units[atk.unit_id].current_order = "retreat"
                    units[atk.unit_id].order_target = None
                if c_res.defender_loss.routed:
                    units[defe.unit_id].current_order = "retreat"
                    units[defe.unit_id].order_target = None

                events.append(
                    SimulationEvent(
                        step=step,
                        event_type="combat_engagement",
                        description=f"Combat at ({pos[0]}, {pos[1]}) [{terrain.value}]: {atk.side} vs {defe.side}. Winner: {c_res.winner_side}",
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