from __future__ import annotations

from pathlib import Path

ENGINE = Path("src/war_sim/engine.py")
VIEWER = Path("viewer/index.html")

text = ENGINE.read_text(encoding="utf-8")

old_import = "from war_sim.combat import CombatResult, resolve_combat"
new_import = "from war_sim.combat import CombatIntensity, CombatResult, resolve_combat"
if old_import not in text:
    raise SystemExit("engine import sentinel not found")
text = text.replace(old_import, new_import, 1)

helper_sentinel = "\n\nclass UnitSnapshot(BaseModel):"
if helper_sentinel not in text:
    raise SystemExit("UnitSnapshot sentinel not found")
helpers = r'''


def _effective_movement_budget_km(
    unit: UnitState,
    grid: Optional[Dict[str, Any]],
    dt_days: float,
) -> float:
    """Return the same terrain/supply/fatigue movement budget used by movement.

    Pursuit uses this only to decide whether contact can be maintained or closed;
    it does not grant a second movement action.
    """
    terrain = _terrain_at(grid, unit.position_x, unit.position_y)
    t_cost = _terrain_multiplier(terrain, unit.mobility_class)
    max_km = KM_PER_STEP_BY_MOBILITY.get(unit.mobility_class.value, 24.0) * dt_days
    eff = max_km / max(1.0, t_cost)
    if unit.supply_level < 0.3:
        eff *= 0.4 + 2.0 * unit.supply_level
    eff *= max(0.2, 1.0 - 0.5 * unit.fatigue)
    return max(0.0, eff)


def _distance_km_between(
    a_xy: Tuple[float, float],
    b_xy: Tuple[float, float],
    grid: Optional[Dict[str, Any]],
) -> float:
    try:
        cell_km = max(0.001, float((grid or {}).get("cell_km", 1.0)))
    except (TypeError, ValueError):
        cell_km = 1.0
    dx = b_xy[0] - a_xy[0]
    dy = b_xy[1] - a_xy[1]
    return ((dx * dx + dy * dy) ** 0.5) * cell_km


def _can_pursue(
    pursuer: UnitState,
    routed: UnitState,
    grid: Optional[Dict[str, Any]],
    dt_days: float,
    start_positions: Dict[str, Tuple[float, float]],
) -> bool:
    """Generic pursuit-contact gate; contains no scenario or historical constants."""
    if not grid or pursuer.personnel_scenario <= 0 or routed.personnel_scenario <= 0:
        return False
    if pursuer.side == routed.side or pursuer.surrendered or routed.surrendered:
        return False
    if pursuer.current_order != "attack" or pursuer.order_target != routed.unit_id:
        return False
    if routed.current_order != "retreat":
        return False

    p0 = start_positions.get(pursuer.unit_id, (pursuer.position_x, pursuer.position_y))
    r0 = start_positions.get(routed.unit_id, (routed.position_x, routed.position_y))
    start_gap_km = _distance_km_between(p0, r0, grid)

    try:
        engagement_km = max(0.0, float(grid.get("engagement_radius_km", ENGAGEMENT_RADIUS_KM)))
    except (TypeError, ValueError):
        engagement_km = ENGAGEMENT_RADIUS_KM

    pursuer_budget = _effective_movement_budget_km(pursuer, grid, dt_days)
    routed_budget = _effective_movement_budget_km(routed, grid, dt_days)
    closing_budget = max(0.0, pursuer_budget - routed_budget)
    return start_gap_km <= engagement_km + closing_budget + 1e-9


def _apply_combat_loss(
    unit: UnitState,
    loss: Any,
    *,
    preserve_retreat: bool = False,
) -> None:
    """Apply one resolver loss record while preserving personnel conservation."""
    act_lost = min(unit.personnel_scenario, loss.personnel_lost)
    if act_lost < loss.personnel_lost:
        scale = act_lost / max(1, loss.personnel_lost)
        killed = int(loss.killed * scale)
        wounded = int(loss.wounded * scale)
        captured = int(loss.captured * scale)
        routed_personnel = act_lost - (killed + wounded + captured)
    else:
        killed = loss.killed
        wounded = loss.wounded
        captured = loss.captured
        routed_personnel = loss.routed_personnel

    unit.personnel_scenario -= act_lost
    unit.casualties_killed += killed
    unit.casualties_wounded += wounded
    unit.casualties_captured += captured
    unit.casualties_routed += routed_personnel
    unit.morale = max(0.0, round(unit.morale + loss.morale_delta, 3))
    unit.cohesion = max(0.0, round(unit.cohesion + loss.cohesion_delta, 3))
    unit.fatigue = min(1.0, round(unit.fatigue + loss.fatigue_delta, 3))

    if getattr(loss, "surrendered", False):
        unit.surrendered = True
        unit.current_order = "hold"
        unit.order_target = None
    elif loss.routed or preserve_retreat:
        unit.current_order = "retreat"
        unit.order_target = None
'''
text = text.replace(helper_sentinel, helpers + helper_sentinel, 1)

movement_sentinel = '''        # 2. Movement toward order targets (grid-based, terrain-costed)\n        if scenario.grid:\n            for uid, unit in list(units.items()):\n                _move_unit(unit, step, scenario.grid, events, units, dt_days=scenario.dt_days)\n\n        # 3. Check for contact / combat. With a grid, opposing units engage when\n'''
if movement_sentinel not in text:
    raise SystemExit("movement/combat sentinel not found")
pursuit_block = '''        # 2. Movement toward order targets (grid-based, terrain-costed)\n        pre_move_positions = {\n            uid: (unit.position_x, unit.position_y) for uid, unit in units.items()\n        }\n        if scenario.grid:\n            for uid, unit in list(units.items()):\n                _move_unit(unit, step, scenario.grid, events, units, dt_days=scenario.dt_days)\n\n        # 2b. Routed-force pursuit/collapse. One deterministic pursuer may resolve\n        #     against each routed target per step. Eligibility depends only on\n        #     orders, starting separation, relative effective movement, and terrain.\n        #     Existing CombatIntensity.PURSUIT provides the attrition formula.\n        pursuit_attackers: set = set()\n        pursuit_pairs: set = set()\n        if scenario.grid:\n            routed_targets = [\n                u for u in units.values()\n                if u.current_order == "retreat" and u.personnel_scenario > 0 and not u.surrendered\n            ]\n            for routed in routed_targets:\n                candidates = [\n                    p for p in units.values()\n                    if _can_pursue(p, routed, scenario.grid, scenario.dt_days, pre_move_positions)\n                    and p.unit_id not in pursuit_attackers\n                ]\n                if not candidates:\n                    continue\n                candidates.sort(\n                    key=lambda p: (\n                        _distance_km_between(\n                            pre_move_positions.get(p.unit_id, (p.position_x, p.position_y)),\n                            pre_move_positions.get(routed.unit_id, (routed.position_x, routed.position_y)),\n                            scenario.grid,\n                        ),\n                        p.unit_id,\n                    )\n                )\n                pursuer = candidates[0]\n                terrain = _terrain_at(scenario.grid, routed.position_x, routed.position_y)\n                p_res = resolve_combat(\n                    pursuer, routed, step_index=step,\n                    location=f"pursuit@({routed.position_x}, {routed.position_y}) [{terrain.value}]",\n                    intensity=CombatIntensity.PURSUIT,\n                    attacker_terrain_mult=1.0,\n                    defender_terrain_mult=_defender_terrain_multiplier(terrain, routed.mobility_class),\n                    seed=scenario.seed + step,\n                    dt_days=scenario.dt_days,\n                )\n                _apply_combat_loss(units[pursuer.unit_id], p_res.attacker_loss)\n                _apply_combat_loss(\n                    units[routed.unit_id], p_res.defender_loss, preserve_retreat=True\n                )\n                pursuit_attackers.add(pursuer.unit_id)\n                pursuit_pairs.add(frozenset((pursuer.unit_id, routed.unit_id)))\n                events.append(\n                    SimulationEvent(\n                        step=step,\n                        event_type="pursuit_engagement",\n                        description=(\n                            f"Pursuit at ({routed.position_x}, {routed.position_y}) [{terrain.value}]: "\n                            f"{pursuer.side} pursuing {routed.side}. Winner: {p_res.winner_side}"\n                        ),\n                        payload=p_res.model_dump(),\n                    )\n                )\n\n        # 3. Check for contact / combat. With a grid, opposing units engage when\n'''
text = text.replace(movement_sentinel, pursuit_block, 1)

old_sets = '''        attacked: set = set()   # units that already acted as attacker this step\n        pair_done: set = set()  # frozenset({atk_id, defe_id}) resolved this step\n        for atk in unit_list:\n            if atk.personnel_scenario <= 0 or atk.unit_id in attacked:\n                continue\n'''
new_sets = '''        attacked: set = set(pursuit_attackers)   # includes pursuit action this step\n        pair_done: set = set(pursuit_pairs)  # no double-counting pursuit as pitched battle\n        for atk in unit_list:\n            if (\n                atk.personnel_scenario <= 0\n                or atk.unit_id in attacked\n                or atk.current_order == "retreat"\n                or atk.surrendered\n            ):\n                continue\n'''
if old_sets not in text:
    raise SystemExit("normal-combat set sentinel not found")
text = text.replace(old_sets, new_sets, 1)

old_apply = '''            for u, loss in ((units[atk.unit_id], atk_loss), (units[defe.unit_id], def_loss)):\n                # Personnel conservation\n                act_lost = min(u.personnel_scenario, loss.personnel_lost)\n                if act_lost < loss.personnel_lost:\n                    scale = act_lost / max(1, loss.personnel_lost)\n                    k = int(loss.killed * scale)\n                    w = int(loss.wounded * scale)\n                    c = int(loss.captured * scale)\n                    r = act_lost - (k + w + c)\n                else:\n                    k, w, c, r = loss.killed, loss.wounded, loss.captured, loss.routed_personnel\n                \n                u.personnel_scenario -= act_lost\n                u.casualties_killed += k\n                u.casualties_wounded += w\n                u.casualties_captured += c\n                u.casualties_routed += r\n\n                u.morale = max(0.0, round(u.morale + loss.morale_delta, 3))\n                u.cohesion = max(0.0, round(u.cohesion + loss.cohesion_delta, 3))\n                u.fatigue = min(1.0, round(u.fatigue + loss.fatigue_delta, 3))\n\n                if getattr(loss, "surrendered", False):\n                    u.surrendered = True\n                    u.current_order = "hold"\n                    u.order_target = None\n                elif loss.routed:\n                    u.current_order = "retreat"\n                    u.order_target = None\n'''
new_apply = '''            _apply_combat_loss(units[atk.unit_id], atk_loss)\n            _apply_combat_loss(units[defe.unit_id], def_loss)\n'''
if old_apply not in text:
    raise SystemExit("combat-loss application sentinel not found")
text = text.replace(old_apply, new_apply, 1)

ENGINE.write_text(text, encoding="utf-8")

viewer = VIEWER.read_text(encoding="utf-8")
old_viewer = "if (e.event_type === 'combat_engagement') badgeClass = 'combat';"
new_viewer = "if (e.event_type === 'combat_engagement' || e.event_type === 'pursuit_engagement') badgeClass = 'combat';"
if old_viewer not in viewer:
    raise SystemExit("viewer event sentinel not found")
viewer = viewer.replace(old_viewer, new_viewer, 1)
VIEWER.write_text(viewer, encoding="utf-8")

print("pursuit/collapse engine + viewer patch applied")
