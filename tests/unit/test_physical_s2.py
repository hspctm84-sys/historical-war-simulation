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
    """Verify units reach surrender or rout under extreme collapse conditions."""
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
    )
    res = resolve_combat(atk, defe, step_index=1, location="Field", seed=42)
    assert res.defender_loss.routed is True or res.defender_loss.surrendered is True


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
        "width": 50,
        "height": 10,
        "rows": [["plains"] * 50 for _ in range(10)],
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
                retreat_objective=(40.0, 5.0),
            )
        ],
        max_steps=2,
        grid=grid,
    )
    res = run_scenario(sc)
    snaps = res.unit_snapshots
    assert len(snaps) == 2
    assert snaps[0].units[0].position_x < snaps[1].units[0].position_x
