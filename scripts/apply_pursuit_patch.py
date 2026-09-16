from pathlib import Path

engine = Path('src/war_sim/engine.py')
text = engine.read_text(encoding='utf-8')

old = 'from war_sim.combat import CombatResult, resolve_combat\n'
new = 'from war_sim.combat import CombatResult, CombatIntensity, resolve_combat\n'
assert old in text
text = text.replace(old, new, 1)

anchor = '''def _defender_terrain_multiplier(terrain: TerrainType, mobility: MobilityClass) -> float:\n    """Defender bonus: higher terrain cost for the defender's own mobility class\n    means stronger defensive position (map cost >= 1.0 onto combat bonus)."""\n    cost = get_terrain_cost(terrain, mobility)\n    # Plains/road (<= 1.2) give ~1.0-1.15; rough terrain scales up to ~2.0\n    return round(min(2.0, 0.75 + 0.5 * max(1.0, cost)), 2)\n\n\n'''
insert = anchor + '''def _effective_step_km(unit: UnitState, grid: Dict[str, Any], dt_days: float) -> float:\n    """Movement capacity used to determine whether a real pursuit can maintain pressure.\n\n    This mirrors the movement model's terrain/supply/fatigue modifiers without\n    moving either unit. It is a generic physical reach calculation, not a\n    scenario-specific historical correction.\n    """\n    terrain = _terrain_at(grid, unit.position_x, unit.position_y)\n    t_cost = _terrain_multiplier(terrain, unit.mobility_class)\n    max_km = KM_PER_STEP_BY_MOBILITY.get(unit.mobility_class.value, 24.0) * dt_days\n    eff = max_km / max(1.0, t_cost)\n    if unit.supply_level < 0.3:\n        eff *= 0.4 + 2.0 * unit.supply_level\n    eff *= max(0.2, 1.0 - 0.5 * unit.fatigue)\n    return max(0.0, eff)\n\n\n'''
assert anchor in text
text = text.replace(anchor, insert, 1)

old = '''            best = None\n            best_d = None\n            for defe in unit_list:\n                if defe.personnel_scenario <= 0 or defe.unit_id == atk.unit_id or defe.side == atk.side:\n                    continue\n                if frozenset((atk.unit_id, defe.unit_id)) in pair_done:\n                    continue\n                dx = defe.position_x - atk.position_x\n                dy = defe.position_y - atk.position_y\n                d = (dx * dx + dy * dy) ** 0.5\n                if d > engagement_radius:\n                    continue\n                if best_d is None or d < best_d:\n                    best, best_d = defe, d\n            if best is None:\n                continue\n            defe = best\n'''
new = '''            best = None\n            best_d = None\n            best_is_pursuit = False\n            for defe in unit_list:\n                if defe.personnel_scenario <= 0 or defe.unit_id == atk.unit_id or defe.side == atk.side:\n                    continue\n                if frozenset((atk.unit_id, defe.unit_id)) in pair_done:\n                    continue\n                dx = defe.position_x - atk.position_x\n                dy = defe.position_y - atk.position_y\n                d = (dx * dx + dy * dy) ** 0.5\n                is_pursuit = bool(\n                    scenario.grid\n                    and defe.current_order == "retreat"\n                    and atk.current_order == "attack"\n                    and atk.order_target == defe.unit_id\n                )\n                allowed_radius = engagement_radius\n                if is_pursuit:\n                    # A pursuer may keep pressure beyond normal contact only by\n                    # the positive movement-capacity advantage it has over the\n                    # routed force. No target linkage or no speed advantage ->\n                    # ordinary engagement radius only.\n                    pursuit_advantage_km = max(\n                        0.0,\n                        _effective_step_km(atk, scenario.grid, scenario.dt_days)\n                        - _effective_step_km(defe, scenario.grid, scenario.dt_days),\n                    )\n                    allowed_radius += pursuit_advantage_km / cell_km_eng\n                if d > allowed_radius:\n                    continue\n                if best_d is None or d < best_d:\n                    best, best_d, best_is_pursuit = defe, d, is_pursuit\n            if best is None:\n                continue\n            defe = best\n'''
assert old in text
text = text.replace(old, new, 1)

old = '''            c_res = resolve_combat(\n                atk, defe, step_index=step,\n                location=f"({atk.position_x}, {atk.position_y}) [{terrain.value}]",\n                attacker_terrain_mult=atk_mult,\n                defender_terrain_mult=def_mult,\n                seed=scenario.seed + step,\n                dt_days=scenario.dt_days,\n            )\n'''
new = '''            c_res = resolve_combat(\n                atk, defe, step_index=step,\n                location=f"({atk.position_x}, {atk.position_y}) [{terrain.value}]",\n                intensity=CombatIntensity.PURSUIT if best_is_pursuit else CombatIntensity.BATTLE,\n                attacker_terrain_mult=atk_mult,\n                defender_terrain_mult=def_mult,\n                seed=scenario.seed + step,\n                dt_days=scenario.dt_days,\n            )\n'''
assert old in text
text = text.replace(old, new, 1)

old = '''                    event_type="combat_engagement",\n                    description=f"Combat at ({atk.position_x}, {atk.position_y}) [{terrain.value}]: {atk.side} vs {defe.side}. Winner: {c_res.winner_side}",\n'''
new = '''                    event_type="pursuit_engagement" if best_is_pursuit else "combat_engagement",\n                    description=(\n                        f"{'Pursuit' if best_is_pursuit else 'Combat'} at "\n                        f"({atk.position_x}, {atk.position_y}) [{terrain.value}]: "\n                        f"{atk.side} vs {defe.side}. Winner: {c_res.winner_side}"\n                    ),\n'''
assert old in text
text = text.replace(old, new, 1)
engine.write_text(text, encoding='utf-8')

viewer = Path('viewer/index.html')
vtext = viewer.read_text(encoding='utf-8')
old = "    if (e.event_type === 'combat_engagement') badgeClass = 'combat';\n"
new = "    if (e.event_type === 'combat_engagement' || e.event_type === 'pursuit_engagement') badgeClass = 'combat';\n"
assert old in vtext
viewer.write_text(vtext.replace(old, new, 1), encoding='utf-8')
