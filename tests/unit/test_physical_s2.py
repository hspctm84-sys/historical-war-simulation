"""S2 Physical Invariant and Behavioral Verification Suite."""
from __future__ import annotations

import pytest
from war_sim.domain import UnitState, MobilityClass
from war_sim.combat import (
    CombatIntensity,
    partition_casualties,
    resolve_combat,
    compute_effective_combat_power,
)
from war_sim.engine import run_scenario, _advance_along_path, SimulationScenario
from war_sim.batch import _discover_scenarios, _load_scenario, _build_scenario


def test_partition_casualties_conservation():
    """Verify strict conservation across range of casualty figures and intensities."""
    for loss in [0, 1, 5, 10, 33, 100, 1000, 54321]:
        for intensity in [CombatIntensity.SKIRMISH, CombatIntensity.BATTLE, CombatIntensity.PURSUIT]:
            for surr in [False, True]:
                for routed in [False, True]:
                    k, w, c, r = partition_casualties(loss, intensity, surr, routed)
                    assert k + w + c + r == loss, f"Failed conservation for loss={loss}: {k}+{w}+{c}+{r} != {loss}"
                    assert k >= 0 and w >= 0 and c >= 0 and r >= 0


def test_surrender_reachability():
    """Verify units reach surrender under extreme collapse conditions (e.g. pinned/trapped while holding)."""
    atk = UnitState(
        unit_id="atk1",
        side="attacker",
        mobility_class=MobilityClass.HEAVY_CAVALRY,
        personnel_min=10000,
        personnel_max=10000,
        personnel_scenario=10000,
        position_x=10.0,
        position_y=10.0,
        morale=1.0,
        cohesion=1.0,
        current_order="attack",
    )
    defe = UnitState(
        unit_id="def1",
        side="defender",
        mobility_class=MobilityClass.INFANTRY,
        personnel_min=100,
        personnel_max=100,
        personnel_scenario=100,
        position_x=10.0,
        position_y=10.0,
        morale=0.01,
        cohesion=0.01,
        current_order="hold",
    )
    res = resolve_combat(atk, defe, step_index=1, location="Field", seed=42)
    assert res.defender_loss.routed is True
    assert res.defender_loss.surrendered is True
    assert res.defender_loss.captured > 0
    assert res.defender_loss.killed + res.defender_loss.wounded + res.defender_loss.captured == res.defender_loss.personnel_lost


def test_simultaneous_combat_invariance():
    """Verify combat calculations are invariant given symmetric power."""
    u1 = UnitState(
        unit_id="u1",
        side="blue",
        mobility_class=MobilityClass.HEAVY_INFANTRY,
        personnel_min=1000,
        personnel_max=1000,
        personnel_scenario=1000,
        position_x=10.0,
        position_y=10.0,
        morale=0.8,
        cohesion=0.8,
    )
    u2 = UnitState(
        unit_id="u2",
        side="red",
        mobility_class=MobilityClass.HEAVY_INFANTRY,
        personnel_min=1000,
        personnel_max=1000,
        personnel_scenario=1000,
        position_x=10.0,
        position_y=10.0,
        morale=0.8,
        cohesion=0.8,
    )
    res1 = resolve_combat(u1, u2, step_index=1, seed=100)
    res2 = resolve_combat(u2, u1, step_index=1, seed=100)
    assert res1.attacker_loss.personnel_lost == res2.attacker_loss.personnel_lost


def test_engine_simultaneous_order_invariance_permutations():
    """Verify simulation result is strictly invariant to unit permutation order."""
    import itertools
    import copy
    paths = _discover_scenarios()
    # Test on a representative grid scenario
    target_path = next(p for p in paths if "guju_dem_validation" in p.name)
    sc = _build_scenario(_load_scenario(target_path))
    base_run = run_scenario(sc)
    
    # Test all permutations of scenario units
    for perm in itertools.permutations(sc.units):
        sc_perm = copy.deepcopy(sc)
        sc_perm.units = list(perm)
        r_perm = run_scenario(sc_perm)
        assert r_perm.run_id == base_run.run_id, f"Order variance detected: {r_perm.run_id} != {base_run.run_id}"
        assert r_perm.run_hash == base_run.run_hash


def test_land_unit_cannot_cross_water_barrier():
    """Verify land unit movement is blocked by sea cells (unrouted straight-line)."""
    grid = {
        "width": 10,
        "height": 5,
        "cell_km": 1.0,
        "rows": [
            ["plains", "plains", "sea", "plains", "plains", "plains", "plains", "plains", "plains", "plains"]
            for _ in range(5)
        ],
    }
    sc = SimulationScenario(
        scenario_id="SCN-WATER-BARRIER",
        name="Water Barrier Test",
        units=[
            UnitState(
                unit_id="U_LAND",
                side="blue",
                mobility_class=MobilityClass.INFANTRY,
                personnel_min=100,
                personnel_max=100,
                personnel_scenario=100,
                position_x=0.0,
                position_y=2.0,
                current_order="retreat",
                retreat_objective=(5.0, 2.0),
            )
        ],
        max_steps=1,
        grid=grid,
    )
    res = run_scenario(sc)
    u_fin = res.final_units[0]
    # Unit should be stopped before or at the edge of the sea barrier at x=2.0
    assert u_fin.position_x < 2.0, f"Land unit crossed or entered water barrier: pos={u_fin.position_x}"


def test_naval_unit_cannot_cross_land_barrier():
    """Verify naval unit movement is blocked by land/mountain cells."""
    grid = {
        "width": 10,
        "height": 5,
        "cell_km": 1.0,
        "rows": [
            ["sea", "sea", "mountain", "sea", "sea", "sea", "sea", "sea", "sea", "sea"]
            for _ in range(5)
        ],
    }
    sc = SimulationScenario(
        scenario_id="SCN-LAND-BARRIER",
        name="Land Barrier Test",
        units=[
            UnitState(
                unit_id="U_NAVY",
                side="blue",
                mobility_class=MobilityClass.WARSHIP,
                personnel_min=100,
                personnel_max=100,
                personnel_scenario=100,
                position_x=0.0,
                position_y=2.0,
                current_order="retreat",
                retreat_objective=(5.0, 2.0),
            )
        ],
        max_steps=1,
        grid=grid,
    )
    res = run_scenario(sc)
    u_fin = res.final_units[0]
    # Warship should be stopped before entering the mountain barrier at x=2.0
    assert u_fin.position_x < 2.0, f"Warship crossed or entered land barrier: pos={u_fin.position_x}"


def test_routing_around_terrain_barriers():
    """Verify Dijkstra routing steers around terrain obstacles rather than entering them."""
    # Place a wall in the middle: rows 1..3 at x=5 are mountain.
    rows = [["plains"] * 10 for _ in range(5)]
    rows[1][5] = "mountain"
    rows[2][5] = "mountain"
    rows[3][5] = "mountain"
    # Row 0 and Row 4 remain plains as open corridors.
    grid = {
        "width": 10,
        "height": 5,
        "cell_km": 1.0,
        "routing": True,
        "rows": rows,
    }
    sc = SimulationScenario(
        scenario_id="SCN-ROUTING-OBSTACLE",
        name="Routing Obstacle Test",
        units=[
            UnitState(
                unit_id="U_ROUTED",
                side="blue",
                mobility_class=MobilityClass.INFANTRY,
                personnel_min=100,
                personnel_max=100,
                personnel_scenario=100,
                position_x=3.0,
                position_y=2.0,
                current_order="retreat",
                retreat_objective=(7.0, 2.0),
            )
        ],
        max_steps=3,
        grid=grid,
    )
    res = run_scenario(sc)
    # Check that unit traversed around the wall via y=0 or y=4, never stepping on (5, 2)
    for e in res.events:
        if e.event_type == "movement":
            pos = e.payload.get("new_position", [])
            assert not (round(pos[0]) == 5 and round(pos[1]) in (1, 2, 3)), "Unit stepped into mountain barrier!"


def test_s2_personnel_conservation_in_all_discovered_scenarios():
    """Verify exact personnel conservation in every discovered scenario."""
    paths = _discover_scenarios()
    assert len(paths) >= 5
    for p in paths:
        data = _load_scenario(p)
        sc = _build_scenario(data)
        res = run_scenario(sc)
        init_total = sum(u.personnel_scenario for u in sc.units)
        final_personnel = sum(u.personnel_scenario for u in res.final_units)
        total_killed = sum(getattr(u, "casualties_killed", 0) for u in res.final_units)
        total_wounded = sum(getattr(u, "casualties_wounded", 0) for u in res.final_units)
        total_captured = sum(getattr(u, "casualties_captured", 0) for u in res.final_units)
        total_routed = sum(getattr(u, "casualties_routed", 0) for u in res.final_units)
        
        total_losses = total_killed + total_wounded + total_captured + total_routed
        assert init_total == final_personnel + total_losses, (
            f"Conservation violated in scenario {sc.scenario_id}: init={init_total}, "
            f"final={final_personnel}, losses={total_losses}"
        )


def test_retreat_objective_semantics():
    """Verify that setting retreat_objective directs movement to that point."""
    grid = {
        "width": 20,
        "height": 20,
        "rows": [["plains"] * 20 for _ in range(20)],
    }
    sc = SimulationScenario(
        scenario_id="SCN-RETREAT-OBJ",
        name="Retreat Objective Test",
        units=[
            UnitState(
                unit_id="U1",
                side="blue",
                mobility_class=MobilityClass.INFANTRY,
                personnel_min=100,
                personnel_max=100,
                personnel_scenario=100,
                position_x=10.0,
                position_y=10.0,
                current_order="retreat",
                retreat_objective=(15.0, 10.0),
            )
        ],
        max_steps=1,
        grid=grid,
    )
    res = run_scenario(sc)
    u_fin = res.final_units[0]
    # Unit should have moved east towards (15.0, 10.0)
    assert u_fin.position_x > 10.0
    assert u_fin.position_y == 10.0


def test_timestep_convergence():
    """Verify that multiple fractional steps or equivalent movements converge smoothly."""
    grid = {
        "width": 100,
        "height": 10,
        "rows": [["plains"] * 100 for _ in range(10)],
    }
    sc = SimulationScenario(
        scenario_id="SCN-CONV",
        name="Convergence Test",
        units=[
            UnitState(
                unit_id="U_MARCH",
                side="blue",
                mobility_class=MobilityClass.INFANTRY,
                personnel_min=1000,
                personnel_max=1000,
                personnel_scenario=1000,
                position_x=0.0,
                position_y=5.0,
                current_order="retreat",
                retreat_objective=(80.0, 5.0),
            )
        ],
        max_steps=4,
        grid=grid,
    )
    res = run_scenario(sc)
    snaps = res.unit_snapshots
    assert len(snaps) == 4
    # Monotonic advance without step boundary teleportation
    xs = [s.units[0].position_x for s in snaps]
    assert xs == sorted(xs)
    assert xs[0] < xs[1] < xs[2] < xs[3]
