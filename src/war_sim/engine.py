"""Simulation Engine Clock, Event Loop, Deterministic Replay, and Dynamic Rule Triggers."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field, model_validator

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
    scenario_id: str = Field(min_length=1, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    name: str
    units: List[UnitState]
    max_steps: int = Field(default=10, ge=1)
    seed: int = Field(default=42, ge=0)
    if_rules: List[SimulationRule] = Field(default_factory=list)
    # Grid map (optional): rows of terrain cells. If present, the engine applies
    # terrain cost to movement and defender bonus to combat.
    grid: Optional[Dict[str, Any]] = None

    @model_validator(mode="after")
    def validate_units(self) -> SimulationScenario:
        ids = [u.unit_id for u in self.units]
        if not ids or any(not uid for uid in ids) or len(ids) != len(set(ids)):
            raise ValueError("scenario needs non-empty, unique unit IDs")
        for unit in self.units:
            if unit.personnel_min > unit.personnel_max:
                raise ValueError(f"{unit.unit_id}: personnel_min exceeds personnel_max")
            if unit.order_target is not None and unit.order_target not in ids:
                raise ValueError(f"{unit.unit_id}: unknown order_target {unit.order_target}")
        return self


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

# Default contact distance (km) at which opposing units resolve an engagement.
# Grid scenarios may override via grid["engagement_radius_km"]. Without a grid,
# the legacy exact-position contact is preserved (radius degenerates to 0).
ENGAGEMENT_RADIUS_KM: float = 2.0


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


def _move_unit(unit: UnitState, step_index: int, grid: Optional[Dict[str, Any]], events: List[SimulationEvent], units: Dict[str, UnitState]) -> None:
    """Move a unit one step toward its order_target according to order + terrain.

    Mutates unit position in place and emits a movement event.
    """
    if unit.personnel_scenario <= 0 or unit.current_order not in ("attack", "march", "retreat"):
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
    if target_id and target_id in units:
        t = units[target_id]
        target_coord = (t.position_x, t.position_y)
        target_label = target_id
    elif unit.current_order == "retreat":
        # Retreat toward a configured map edge. Default "west" preserves the
        # legacy own-edge behavior; grid["retreat_edge"] may be set to
        # "west" | "east" | "north" | "south" per scenario (e.g. a routed army
        # historically fleeing up a valley).
        edge = str(grid.get("retreat_edge", "west")).lower() if grid else "west"
        if edge == "east":
            target_coord = (float(width) - 1.0, unit.position_y)
        elif edge == "north":
            target_coord = (unit.position_x, 1.0)
        elif edge == "south":
            target_coord = (unit.position_x, float(height) - 1.0)
        else:
            target_coord = (1.0, unit.position_y)
        target_label = f"retreat_edge:{edge}"
    elif unit.current_order == "march" and target_id is None:
        return
    if target_coord is None:
        return

    dx = target_coord[0] - unit.position_x
    dy = target_coord[1] - unit.position_y
    dist = (dx * dx + dy * dy) ** 0.5
    if dist < 1e-6:
        return

    # Grid scale: km per cell (default 1.0 preserves legacy km==cell semantics).
    try:
        cell_km = float(grid.get("cell_km", 1.0))
    except (TypeError, ValueError):
        cell_km = 1.0
    if cell_km <= 0:
        cell_km = 1.0

    terrain = _terrain_at(grid, unit.position_x, unit.position_y)
    t_cost = _terrain_multiplier(terrain, unit.mobility_class)
    max_km = KM_PER_STEP_BY_MOBILITY.get(unit.mobility_class.value, 24.0)
    # Effective km this step: degrade with supply/fatigue (same spirit as speed formula)
    eff = max_km / max(1.0, t_cost)
    if unit.supply_level < 0.3:
        eff *= 0.4 + 2.0 * unit.supply_level
    eff *= max(0.2, 1.0 - 0.5 * unit.fatigue)
    # Convert the km budget into grid cells for this step.
    eff_cells = eff / cell_km
    km = min(eff_cells, dist)
    nx = unit.position_x + (dx / dist) * km
    ny = unit.position_y + (dy / dist) * km
    unit.position_x = round(nx, 3)
    unit.position_y = round(ny, 3)
    events.append(
        SimulationEvent(
            step=step_index,
            event_type="movement",
            description=(
                f"{unit.unit_id} moved {round(km * cell_km, 2)} km toward {target_label} "
                f"on {terrain.value} (cost {t_cost}) -> ({unit.position_x}, {unit.position_y})"
            ),
            payload={
                "unit_id": unit.unit_id,
                "km_moved": round(km * cell_km, 3),
                "cells_moved": round(km, 3),
                "terrain": terrain.value,
                "terrain_cost": t_cost,
                "target": target_label,
                "new_position": [unit.position_x, unit.position_y],
            },
        )
    )


class UnitSnapshot(BaseModel):
    """End-of-step state of all units (T12).

    Derived playback data: viewers interpolate unit icons between steps
    without replaying event deltas. Deliberately EXCLUDED from run_hash
    (which covers the event stream only), so adding snapshots never changes
    existing content-addressed run IDs.
    """
    step: int
    units: List[UnitState]


class SimulationRunResult(BaseModel):
    run_id: str
    scenario_id: str
    completed_steps: int
    final_units: List[UnitState]
    events: List[SimulationEvent]
    run_hash: str
    unit_snapshots: List[UnitSnapshot] = Field(default_factory=list)


def run_scenario(scenario: SimulationScenario) -> SimulationRunResult:
    """Execute a deterministic simulation run with dynamic conditional triggers."""
    units = {u.unit_id: u.model_copy() for u in scenario.units}
    initial_personnel = {u.unit_id: u.personnel_scenario for u in scenario.units}
    rules = [r.model_copy() for r in scenario.if_rules]
    events: List[SimulationEvent] = []
    snapshots: List[UnitSnapshot] = []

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
                _move_unit(unit, step, scenario.grid, events, units)

        # 3. Check for contact / combat. With a grid, opposing units engage when
        #    they close within engagement_radius_km (maneuver contact); this
        #    prevents pass-through. Without a grid the legacy exact-position
        #    contact is preserved.
        #
        #    E17 pair-based engagement (replaces single-pair-per-step):
        #      - each unit attacks at most once per step,
        #      - a defender may be attacked by MULTIPLE attackers (pincer /
        #        concentrated fire — e.g. Kim Zong-hyeon's cavalry joining the
        #        melee at Guju),
        #      - each unordered pair resolves at most once per step,
        #      - attackers pick their NEAREST eligible enemy (strict <, so
        #        ties keep scenario order) — fully deterministic, no set
        #        iteration, run hashes stable across processes.
        if scenario.grid:
            try:
                engagement_radius_km = max(
                    0.0, float(scenario.grid.get("engagement_radius_km", ENGAGEMENT_RADIUS_KM))
                )
            except (TypeError, ValueError):
                engagement_radius_km = ENGAGEMENT_RADIUS_KM
            try:
                cell_km_eng = max(0.001, float(scenario.grid.get("cell_km", 1.0)))
            except (TypeError, ValueError):
                cell_km_eng = 1.0
            # Positions are in grid cells; convert the km radius to cells.
            engagement_radius = engagement_radius_km / cell_km_eng
        else:
            engagement_radius = 0.0

        unit_list: List[UnitState] = list(units.values())  # scenario order (deterministic)
        attacked: set = set()   # units that already acted as attacker this step
        pair_done: set = set()  # frozenset({atk_id, defe_id}) resolved this step
        for atk in unit_list:
            if atk.personnel_scenario <= 0 or atk.unit_id in attacked:
                continue
            best = None
            best_d = None
            for defe in unit_list:
                if defe.personnel_scenario <= 0 or defe.unit_id == atk.unit_id or defe.side == atk.side:
                    continue
                if frozenset((atk.unit_id, defe.unit_id)) in pair_done:
                    continue
                dx = defe.position_x - atk.position_x
                dy = defe.position_y - atk.position_y
                d = (dx * dx + dy * dy) ** 0.5
                if d > engagement_radius:
                    continue
                if best_d is None or d < best_d:
                    best, best_d = defe, d
            if best is None:
                continue
            defe = best
            attacked.add(atk.unit_id)
            pair_done.add(frozenset((atk.unit_id, defe.unit_id)))
            terrain = _terrain_at(scenario.grid, atk.position_x, atk.position_y)
            atk_mult = 1.0  # Attacker moves onto terrain at face value
            defender_terrain = _terrain_at(scenario.grid, defe.position_x, defe.position_y)
            def_mult = _defender_terrain_multiplier(defender_terrain, defe.mobility_class)
            c_res = resolve_combat(
                atk, defe, step_index=step,
                location=f"({atk.position_x}, {atk.position_y}) [{terrain.value}]",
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
                    description=f"Combat at ({atk.position_x}, {atk.position_y}) [{terrain.value}]: {atk.side} vs {defe.side}. Winner: {c_res.winner_side}",
                    payload=c_res.model_dump(),
                )
            )

        # 4. T12: capture end-of-step snapshot for timeline playback.
        #    Deep-copied so later steps mutating `units` cannot rewrite history.
        snapshots.append(UnitSnapshot(
            step=step,
            units=[u.model_copy(deep=True) for u in units.values()],
        ))

    # Compute deterministic run hash
    payload_dump = json.dumps([e.model_dump() for e in events], sort_keys=True)
    r_hash = hashlib.sha256(payload_dump.encode("utf-8")).hexdigest()
    # Task 7 hardening: 12 hex chars (48-bit) content-addressed suffix. The ID
    # stays fully deterministic for replay verification; only the collision
    # margin grows (2^32 -> 2^48 distinct event streams).
    run_id = f"RUN-{scenario.scenario_id}-{r_hash[:12]}"

    return SimulationRunResult(
        run_id=run_id,
        scenario_id=scenario.scenario_id,
        completed_steps=scenario.max_steps,
        final_units=list(units.values()),
        events=events,
        run_hash=r_hash,
        unit_snapshots=snapshots,
    )
