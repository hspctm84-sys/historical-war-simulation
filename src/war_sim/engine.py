"""Simulation Engine Clock, Event Loop, Deterministic Replay, and Dynamic Rule Triggers."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field, model_validator

from war_sim.domain import UnitState, MobilityClass
from war_sim.terrain import TerrainType, get_terrain_cost
from war_sim.combat import (
    CombatIntensity, CombatLossRecord, CombatResult, collapse_status,
    partition_casualties, resolve_combat,
)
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
    # Temporal integration step size (days per step; default 1.0 preserves 1-step == 1-day)
    dt_days: float = Field(default=1.0, gt=0.0)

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

# S2 routing: cells at/above this terrain cost are impassable for the mobility
# class (open water for land powers, land for ships). Below it, cells are
# traversable with per-cell cost weighting.
IMPASSABLE_COST: float = 6.0

# Fixed neighbor order keeps Dijkstra tie-breaks deterministic across runs.
_NEIGHBOR_ORDER = ((0, -1), (1, 0), (0, 1), (-1, 0))  # N, E, S, W


def _grid_route(
    grid: Dict[str, Any],
    start: Tuple[float, float],
    goal: Tuple[float, float],
    mobility: MobilityClass,
) -> Optional[List[Tuple[float, float]]]:
    """Deterministic Dijkstra over grid cells weighted by terrain cost (S2).

    Returns a cell path from start to goal, or None when unreachable. Ships
    route around islands; land units avoid open water, because cells with cost
    >= IMPASSABLE_COST are blocked for that mobility class. Neighbor order is
    fixed (N,E,S,W) and heap ties compare (cost, x, y), so paths are stable.
    """
    import heapq

    width = int(grid.get("width", 0))
    height = int(grid.get("height", 0))
    sx = int(max(0, min(width - 1, round(start[0]))))
    sy = int(max(0, min(height - 1, round(start[1]))))
    gx = int(max(0, min(width - 1, round(goal[0]))))
    gy = int(max(0, min(height - 1, round(goal[1]))))
    if (sx, sy) == (gx, gy):
        return [(float(sx), float(sy))]

    dist: Dict[Tuple[int, int], float] = {(sx, sy): 0.0}
    prev: Dict[Tuple[int, int], Tuple[int, int]] = {}
    heap: List[Tuple[float, int, int]] = [(0.0, sx, sy)]
    found = False
    while heap:
        d, cx, cy = heapq.heappop(heap)
        if (cx, cy) == (gx, gy):
            found = True
            break
        if d > dist.get((cx, cy), float("inf")) + 1e-9:
            continue
        for dx, dy in _NEIGHBOR_ORDER:
            nx_, ny_ = cx + dx, cy + dy
            if not (0 <= nx_ < width and 0 <= ny_ < height):
                continue
            cost = get_terrain_cost(_terrain_at(grid, float(nx_), float(ny_)), mobility)
            if cost >= IMPASSABLE_COST:
                continue
            nd = d + cost
            if nd < dist.get((nx_, ny_), float("inf")) - 1e-9:
                dist[(nx_, ny_)] = nd
                prev[(nx_, ny_)] = (cx, cy)
                heapq.heappush(heap, (nd, nx_, ny_))
    if not found:
        return None
    path: List[Tuple[float, float]] = []
    node: Tuple[int, int] = (gx, gy)
    while node != (sx, sy):
        path.append((float(node[0]), float(node[1])))
        node = prev[node]
    path.append((float(sx), float(sy)))
    path.reverse()
    return path


def _advance_along_path(
    pos: Tuple[float, float],
    path: List[Tuple[float, float]],
    budget_cells: float,
    grid: Dict[str, Any],
    mobility: MobilityClass,
) -> Tuple[float, float, List[Tuple[float, float]]]:
    """Walk budget_cells of cost-weighted movement along path from pos.

    Returns (new_x, new_y, visited_waypoints). Each cell entry consumes that
    cell's terrain cost from the budget; movement stops mid-segment when the
    budget runs out.
    """
    remaining = budget_cells
    x, y = pos
    visited: List[Tuple[float, float]] = []
    moved = 0.0
    for (px, py) in path[1:]:
        seg = ((px - x) ** 2 + (py - y) ** 2) ** 0.5
        if seg < 1e-9:
            continue
        cost = get_terrain_cost(_terrain_at(grid, px, py), mobility)
        # distance we can cover this step (in cells) given remaining budget/cost
        reach = remaining / max(0.5, cost)
        if reach >= seg:
            x, y = px, py
            remaining -= seg * max(0.5, cost)
            moved += seg
            visited.append((x, y))
        else:
            x = round(x + (px - x) * (reach / seg), 3)
            y = round(y + (py - y) * (reach / seg), 3)
            moved += reach
            visited.append((x, y))
            return x, y, visited, moved
        if remaining <= 0:
            break
    return round(x, 3), round(y, 3), visited, moved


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


def _effective_step_km(unit: UnitState, grid: Dict[str, Any], dt_days: float) -> float:
    """Movement capacity used to determine whether a real pursuit can maintain pressure.

    This mirrors the movement model's terrain/supply/fatigue modifiers without
    moving either unit. It is a generic physical reach calculation, not a
    scenario-specific historical correction.
    """
    terrain = _terrain_at(grid, unit.position_x, unit.position_y)
    t_cost = _terrain_multiplier(terrain, unit.mobility_class)
    max_km = KM_PER_STEP_BY_MOBILITY.get(unit.mobility_class.value, 24.0) * dt_days
    eff = max_km / max(1.0, t_cost)
    if unit.supply_level < 0.3:
        eff *= 0.4 + 2.0 * unit.supply_level
    eff *= max(0.2, 1.0 - 0.5 * unit.fatigue)
    return max(0.0, eff)


def _move_unit(
    unit: UnitState,
    step_index: int,
    grid: Optional[Dict[str, Any]],
    events: List[SimulationEvent],
    units: Dict[str, UnitState],
    dt_days: float = 1.0,
) -> None:
    """Move a unit one step toward its order_target according to order + terrain.

    Mutates unit position in place and emits a movement event.
    """
    if unit.surrendered or unit.personnel_scenario <= 0 or unit.current_order not in ("attack", "march", "retreat"):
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
        if getattr(unit, "retreat_objective", None) is not None:
            target_coord = (float(unit.retreat_objective[0]), float(unit.retreat_objective[1]))
            target_label = f"retreat_objective:({target_coord[0]},{target_coord[1]})"
        else:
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

    # Grid scale: km per cell (default 1.0 preserves legacy km==cell semantics).
    try:
        cell_km = float(grid.get("cell_km", 1.0))
    except (TypeError, ValueError):
        cell_km = 1.0
    if cell_km <= 0:
        cell_km = 1.0

    terrain = _terrain_at(grid, unit.position_x, unit.position_y)
    t_cost = _terrain_multiplier(terrain, unit.mobility_class)
    max_km = KM_PER_STEP_BY_MOBILITY.get(unit.mobility_class.value, 24.0) * dt_days
    # Effective km this step: degrade with supply/fatigue (same spirit as speed formula)
    eff = max_km / max(1.0, t_cost)
    if unit.supply_level < 0.3:
        eff *= 0.4 + 2.0 * unit.supply_level
    eff *= max(0.2, 1.0 - 0.5 * unit.fatigue)
    # Convert the km budget into grid cells for this step.
    eff_cells = eff / cell_km

    routed_path: Optional[List[Tuple[float, float]]] = None
    if grid.get("routing"):
        # S2 terrain-aware routing: follow passable cells around obstacles.
        route = _grid_route(grid, (unit.position_x, unit.position_y),
                            target_coord, unit.mobility_class)
        if route and len(route) > 1:
            routed_path = route
            nx, ny, _visited, moved_cells = _advance_along_path(
                (unit.position_x, unit.position_y), route, eff_cells, grid, unit.mobility_class)
            unit.position_x, unit.position_y = nx, ny
        else:
            # Unreachable target (e.g. blockaded fleet): hold position this step.
            return

    if routed_path is None:
        dx = target_coord[0] - unit.position_x
        dy = target_coord[1] - unit.position_y
        dist = (dx * dx + dy * dy) ** 0.5
        if dist < 1e-6:
            return
        km = min(eff_cells, dist)
        
        # Enforce impassable barriers (e.g. water for land units, land for naval)
        # along the movement vector.
        num_checks = max(1, int(km * 2.0))
        actual_km = km
        curr_x, curr_y = unit.position_x, unit.position_y
        for step_i in range(1, num_checks + 1):
            frac = step_i / num_checks
            sample_km = km * frac
            sample_x = curr_x + (dx / dist) * sample_km
            sample_y = curr_y + (dy / dist) * sample_km
            cell_terrain = _terrain_at(grid, sample_x, sample_y)
            if get_terrain_cost(cell_terrain, unit.mobility_class) >= IMPASSABLE_COST:
                # Barrier encountered: clamp movement to last valid fraction
                prev_frac = (step_i - 1) / num_checks
                actual_km = km * prev_frac
                break
        
        if actual_km < 1e-6 and km > 0:
            # Blocked at current position by barrier
            return
        
        km = actual_km
        nx = unit.position_x + (dx / dist) * km
        ny = unit.position_y + (dy / dist) * km
        unit.position_x = round(nx, 3)
        unit.position_y = round(ny, 3)
    else:
        km = moved_cells  # actual distance covered along the route (cells)
    events.append(
        SimulationEvent(
            step=step_index,
            event_type="movement",
            description=(
                f"{unit.unit_id} moved {round(km * cell_km, 2)} km toward {target_label} "
                f"on {terrain.value} (cost {t_cost}) -> ({unit.position_x}, {unit.position_y})"
                + (" [routed]" if routed_path else "")
            ),
            payload={
                "unit_id": unit.unit_id,
                "km_moved": round(km * cell_km, 3),
                "cells_moved": round(km, 3),
                "terrain": terrain.value,
                "terrain_cost": t_cost,
                "target": target_label,
                "new_position": [unit.position_x, unit.position_y],
                "routed": bool(routed_path),
                "path": [[round(px, 2), round(py, 2)] for px, py in (routed_path or [])],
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


def _apply_combat_losses(unit: UnitState, contacts: list[CombatResult]) -> None:
    """Reconcile simultaneous hits once, keeping event totals equal to state deltas."""
    losses: list[CombatLossRecord] = []
    ratios = []
    for contact in contacts:
        if contact.attacker_loss.unit_id == unit.unit_id:
            losses.append(contact.attacker_loss)
            ratios.append(contact.attacker_power / max(0.1, contact.defender_power))
        else:
            losses.append(contact.defender_loss)
            ratios.append(contact.defender_power / max(0.1, contact.attacker_power))

    requested = sum(loss.personnel_lost for loss in losses)
    routed, surrendered = collapse_status(unit, requested, min(ratios))
    total = unit.personnel_scenario if surrendered else min(requested, unit.personnel_scenario)
    # Allocate the available personnel proportionally. Contacts arrive in
    # canonical unit order, which breaks ties between equal remainders.
    if total != requested:
        shares = [divmod(total * loss.personnel_lost, requested) for loss in losses]
        extra = total - sum(count for count, _ in shares)
        by_remainder = sorted(range(len(losses)), key=lambda i: shares[i][1], reverse=True)
        for rank, i in enumerate(by_remainder):
            losses[i].personnel_lost = shares[i][0] + int(rank < extra)

    for contact, loss in zip(contacts, losses):
        loss.routed = routed
        loss.surrendered = surrendered
        loss.killed, loss.wounded, loss.captured, loss.routed_personnel = partition_casualties(
            loss.personnel_lost, contact.intensity, surrendered, routed
        )
        unit.casualties_killed += loss.killed
        unit.casualties_wounded += loss.wounded
        unit.casualties_captured += loss.captured
        unit.casualties_routed += loss.routed_personnel

    unit.personnel_scenario -= total
    unit.morale = max(0.0, round(unit.morale + sum(loss.morale_delta for loss in losses), 3))
    unit.cohesion = max(0.0, round(unit.cohesion + sum(loss.cohesion_delta for loss in losses), 3))
    unit.fatigue = min(1.0, round(unit.fatigue + sum(loss.fatigue_delta for loss in losses), 3))
    if routed:
        unit.surrendered = surrendered
        # Preserve a recorded withdrawal if it ended in surrender. Surrendered
        # units cannot execute the order or participate in further combat.
        if unit.current_order != "retreat":
            unit.current_order = "hold" if surrendered else "retreat"
        unit.order_target = None


def run_scenario(scenario: SimulationScenario) -> SimulationRunResult:
    """Execute a deterministic simulation run with dynamic conditional triggers."""
    # Canonical unit order by unit_id guarantees engine-level order invariance
    # regardless of declaration order in scenario.units.
    canonical_units = sorted(scenario.units, key=lambda u: u.unit_id)
    units = {u.unit_id: u.model_copy() for u in canonical_units}
    initial_personnel = {u.unit_id: u.personnel_scenario for u in canonical_units}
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
                daily_consumption=0.05 * scenario.dt_days,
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
                _move_unit(unit, step, scenario.grid, events, units, dt_days=scenario.dt_days)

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
        #        ties keep canonical unit order) — fully deterministic, no set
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

        # Freeze post-movement strength, orders and eligibility for the entire step.
        unit_list = [
            unit.model_copy() for unit in units.values()
            if unit.personnel_scenario > 0 and not unit.surrendered
        ]
        engagements: list[CombatResult] = []
        contacts: dict[str, list[CombatResult]] = {}
        pair_done: set = set()  # frozenset({atk_id, defe_id}) resolved this step
        for atk in unit_list:
            best = None
            best_d = None
            best_is_pursuit = False
            for defe in unit_list:
                if defe.side == atk.side:
                    continue
                if frozenset((atk.unit_id, defe.unit_id)) in pair_done:
                    continue
                dx = defe.position_x - atk.position_x
                dy = defe.position_y - atk.position_y
                d = (dx * dx + dy * dy) ** 0.5
                is_pursuit = bool(
                    scenario.grid
                    and defe.current_order == "retreat"
                    and atk.current_order == "attack"
                    and atk.order_target == defe.unit_id
                )
                allowed_radius = engagement_radius
                if is_pursuit:
                    # During a routed withdrawal, contact can be maintained with
                    # stragglers/rear elements across the pursuer's physically
                    # available movement reach. This avoids sequential-movement
                    # artifacts without granting unlimited remote attrition.
                    pursuer_reach_km = _effective_step_km(
                        atk, scenario.grid, scenario.dt_days
                    )
                    allowed_radius = max(
                        allowed_radius, pursuer_reach_km / cell_km_eng
                    )
                if d > allowed_radius:
                    continue
                if best_d is None or d < best_d:
                    best, best_d, best_is_pursuit = defe, d, is_pursuit
            if best is None:
                continue
            defe = best
            pair_done.add(frozenset((atk.unit_id, defe.unit_id)))
            terrain = _terrain_at(scenario.grid, atk.position_x, atk.position_y)
            atk_mult = 1.0  # Attacker moves onto terrain at face value
            defender_terrain = _terrain_at(scenario.grid, defe.position_x, defe.position_y)
            def_mult = _defender_terrain_multiplier(defender_terrain, defe.mobility_class)
            c_res = resolve_combat(
                atk, defe, step_index=step,
                location=f"({atk.position_x}, {atk.position_y}) [{terrain.value}]",
                intensity=CombatIntensity.PURSUIT if best_is_pursuit else CombatIntensity.BATTLE,
                attacker_terrain_mult=atk_mult,
                defender_terrain_mult=def_mult,
                seed=scenario.seed + step,
                dt_days=scenario.dt_days,
            )

            engagements.append(c_res)
            contacts.setdefault(atk.unit_id, []).append(c_res)
            contacts.setdefault(defe.unit_id, []).append(c_res)

        for uid, hits in contacts.items():
            _apply_combat_losses(units[uid], hits)

        for result in engagements:
            atk = units[result.attacker_loss.unit_id]
            defe = units[result.defender_loss.unit_id]
            if result.attacker_loss.routed or result.defender_loss.routed:
                result.winner_side = None
                if not result.attacker_loss.routed:
                    result.winner_side = atk.side
                elif not result.defender_loss.routed:
                    result.winner_side = defe.side
            pursuit = result.intensity == CombatIntensity.PURSUIT
            events.append(
                SimulationEvent(
                    step=step,
                    event_type="pursuit_engagement" if pursuit else "combat_engagement",
                    description=(
                        f"{'Pursuit' if pursuit else 'Combat'} at {result.location}: "
                        f"{atk.side} vs {defe.side}. Winner: {result.winner_side}"
                    ),
                    payload=result.model_dump(),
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


def run_scenario_and_store(
    scenario: SimulationScenario,
    store_root: str | Path = "runs/contracts",
) -> Tuple[SimulationRunResult, Any, Path]:
    """Execute simulation engine and persist complete state into immutable RunManifestStore (S1)."""
    result = run_scenario(scenario)
    from war_sim.store import RunManifestStore
    store = RunManifestStore(store_root)
    grid = scenario.grid or {}
    map_ver = grid.get("map_version", "synthetic-grid-v1") if grid else "synthetic-grid-v1"
    manifest, manifest_path = store.save_run(
        run_id=result.run_id,
        scenario_data=scenario.model_dump(),
        events_data=[e.model_dump() for e in result.events],
        final_units_data=[u.model_dump() for u in result.final_units],
        snapshots_data=[s.model_dump() for s in result.unit_snapshots],
        map_version=map_ver,
        model_version="0.2.0",
        stochastic_policy=f"seeded:{scenario.seed}",
    )
    return result, manifest, manifest_path
