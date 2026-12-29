"""S2 Physical Invariant and Behavioral Verification Suite."""
from __future__ import annotations

import math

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


def _infantry(uid, side, strength, **kwargs):
    return UnitState(
        unit_id=uid, side=side, mobility_class=MobilityClass.INFANTRY,
        personnel_min=strength, personnel_max=strength, personnel_scenario=strength,
        position_x=0, position_y=0, **kwargs,
    )


def test_cumulative_rout_and_nonholding_surrender():
    strong = _infantry("A", "blue", 100000)
    weak = _infantry("B", "red", 1000, current_order="attack")
    first = resolve_combat(strong, weak, 1).defender_loss
    assert first.personnel_lost == 600
    assert not first.routed  # Exactly 40% remain.
    weak.personnel_scenario -= first.personnel_lost
    weak.casualties_killed = first.killed
    weak.casualties_wounded = first.wounded
    weak.casualties_captured = first.captured
    weak.casualties_routed = first.routed_personnel
    assert resolve_combat(strong, weak, 2).defender_loss.routed

    weak.morale = 0.04
    assert not resolve_combat(weak, strong, 3).attacker_loss.surrendered
    weak.casualties_wounded += 360
    weak.personnel_scenario -= 360
    assert resolve_combat(weak, strong, 4).attacker_loss.surrendered


def test_surrendered_unit_with_remaining_personnel_cannot_engage():
    units = [_infantry("A", "blue", 100, surrendered=True), _infantry("B", "red", 100)]
    run = run_scenario(SimulationScenario(scenario_id="inactive", name="inactive", units=units))
    assert not any(e.event_type.endswith("_engagement") for e in run.events)


@pytest.mark.parametrize(("strengths", "expected_loss"), [((3000, 4000), 645), ((10000, 20000), 1000)])
def test_many_to_one_uses_same_defender_before_either_hit(strengths, expected_loss):
    def fight(left, right):
        units = [
            _infantry("A", "blue", left),
            _infantry("B", "blue", right),
            _infantry("Z", "red", 1000),
        ]
        run = run_scenario(SimulationScenario(
            scenario_id="pincer", name="pincer", units=units, max_steps=1,
        ))
        hits = [e.payload for e in run.events if e.event_type == "combat_engagement"]
        assert len(hits) == 2
        assert hits[0]["defender_power"] == hits[1]["defender_power"]
        a, b, defender = run.final_units
        lost = sum(h["defender_loss"]["personnel_lost"] for h in hits)
        # Each hit is individually capped at 60%. Together they trigger rout.
        assert defender.current_order == "retreat"
        assert all(h["defender_loss"]["routed"] for h in hits)
        assert lost == expected_loss
        assert lost == 1000 - defender.personnel_scenario
        assert lost == (defender.casualties_killed + defender.casualties_wounded
                        + defender.casualties_captured + defender.casualties_routed)
        return defender, {left: a.personnel_scenario, right: b.personnel_scenario}

    # Swap which attacker acts first even after the engine sorts unit IDs.
    assert fight(*strengths) == fight(*reversed(strengths))


def test_capped_loss_error_decreases_over_one_day():
    # Against overwhelming force, dN/dt = -0.6 N. Compare fractional
    # loss to the continuous solution over a fixed day, before rout.
    previous_error = 0.03
    for steps in (4, 8, 16):
        units = [_infantry("A", "blue", 1000000), _infantry("B", "red", 10000)]
        run = run_scenario(SimulationScenario(
            scenario_id="attrition", name="attrition", units=units,
            max_steps=steps, dt_days=1 / steps,
        ))
        error = abs(run.final_units[1].personnel_scenario / 10000 - math.exp(-0.6))
        assert error < previous_error
        previous_error = error
    assert error < 0.007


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


def test_surrender_reachability_in_full_simulation():
    """Verify units reach surrender through normal run_scenario state evolution without manual injection."""
    grid = {
        "width": 10,
        "height": 10,
        "cell_km": 1.0,
        "rows": [["plains"] * 10 for _ in range(10)],
    }
    atk = UnitState(
        unit_id="ATK_CORPS",
        side="attacker",
        mobility_class=MobilityClass.HEAVY_CAVALRY,
        personnel_min=10000,
        personnel_max=10000,
        personnel_scenario=10000,
        position_x=5.0,
        position_y=5.0,
        morale=1.0,
        cohesion=1.0,
        current_order="attack",
        order_target="DEF_POCKET",
    )
    defe = UnitState(
        unit_id="DEF_POCKET",
        side="defender",
        mobility_class=MobilityClass.INFANTRY,
        personnel_min=100,
        personnel_max=100,
        personnel_scenario=100,
        position_x=5.0,
        position_y=5.0,
        morale=0.04,
        cohesion=0.04,
        current_order="hold",
    )
    sc = SimulationScenario(
        scenario_id="SCN-SURRENDER-FULL-SIM",
        name="Surrender Simulation Trajectory Test",
        units=[atk, defe],
        max_steps=2,
        grid=grid,
    )
    res = run_scenario(sc)
    assert [e.step for e in res.events if e.event_type.endswith("_engagement")] == [1]
    fin_defe = next(u for u in res.final_units if u.unit_id == "DEF_POCKET")
    assert getattr(fin_defe, "surrendered", False) is True, "Unit failed to reach surrendered state in full simulation"
    assert fin_defe.casualties_captured > 0, "No prisoners captured on surrender"
    assert fin_defe.current_order == "hold", "Surrendered unit must have order pinned to hold"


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
    """Verify simulation result is strictly invariant to unit permutation order across all 10 scenarios."""
    import itertools
    import copy
    import random
    paths = _discover_scenarios()
    assert len(paths) >= 10, f"Expected at least 10 scenarios, found {len(paths)}"

    for p in paths:
        sc = _build_scenario(_load_scenario(p))
        base_run = run_scenario(sc)

        # 1. Reverse unit order
        sc_rev = copy.deepcopy(sc)
        sc_rev.units.reverse()
        r_rev = run_scenario(sc_rev)
        assert r_rev.run_id == base_run.run_id, f"Order reverse variance in {p.name}: {r_rev.run_id} != {base_run.run_id}"
        assert r_rev.run_hash == base_run.run_hash, f"Hash mismatch on reverse in {p.name}"

        # 2. Permutations / Shuffles: if <= 4 units, all permutations; otherwise 10 random permutations
        if len(sc.units) <= 4:
            all_perms = list(itertools.permutations(sc.units))
            for perm in all_perms:
                sc_perm = copy.deepcopy(sc)
                sc_perm.units = list(perm)
                r_perm = run_scenario(sc_perm)
                assert r_perm.run_id == base_run.run_id, f"Permutation variance in {p.name}"
                assert r_perm.run_hash == base_run.run_hash
        else:
            for seed_i in range(10):
                sc_shuf = copy.deepcopy(sc)
                rng = random.Random(42 + seed_i)
                rng.shuffle(sc_shuf.units)
                r_shuf = run_scenario(sc_shuf)
                assert r_shuf.run_id == base_run.run_id, f"Shuffle variance in {p.name}"
                assert r_shuf.run_hash == base_run.run_hash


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
    """Verify that movement under different integration step sizes and time resolutions converges smoothly."""
    # 1. Monotonic progression across steps in run_scenario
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
    xs = [s.units[0].position_x for s in snaps]
    assert xs == sorted(xs)
    assert xs[0] < xs[1] < xs[2] < xs[3]

    # 2. Mathematical convergence under fractional sub-step integration (varying dt)
    # Total distance allocated: 24 cells along path
    path = [(0.0, 5.0), (10.0, 5.0), (25.0, 5.0), (50.0, 5.0)]
    
    # dt = 1.0 (1 step of 24)
    x1, y1, _, m1 = _advance_along_path((0.0, 5.0), path, 24.0, grid, MobilityClass.INFANTRY)

    # dt = 0.5 (2 steps of 12)
    pos2 = (0.0, 5.0)
    m2_tot = 0.0
    for _ in range(2):
        sub_path = [pos2] + [p for p in path if p[0] > pos2[0]]
        x, y, _, m = _advance_along_path(pos2, sub_path, 12.0, grid, MobilityClass.INFANTRY)
        pos2 = (x, y)
        m2_tot += m

    # dt = 0.25 (4 steps of 6)
    pos4 = (0.0, 5.0)
    m4_tot = 0.0
    for _ in range(4):
        sub_path = [pos4] + [p for p in path if p[0] > pos4[0]]
        x, y, _, m = _advance_along_path(pos4, sub_path, 6.0, grid, MobilityClass.INFANTRY)
        pos4 = (x, y)
        m4_tot += m

    # dt = 0.125 (8 steps of 3)
    pos8 = (0.0, 5.0)
    m8_tot = 0.0
    for _ in range(8):
        sub_path = [pos8] + [p for p in path if p[0] > pos8[0]]
        x, y, _, m = _advance_along_path(pos8, sub_path, 3.0, grid, MobilityClass.INFANTRY)
        pos8 = (x, y)
        m8_tot += m

    # Verify convergence: distances covered and final positions match within epsilon
    assert abs(m1 - m2_tot) < 1e-4, f"Mismatch dt=1 vs dt=0.5: {m1} vs {m2_tot}"
    assert abs(m1 - m4_tot) < 1e-4, f"Mismatch dt=1 vs dt=0.25: {m1} vs {m4_tot}"
    assert abs(m1 - m8_tot) < 1e-4, f"Mismatch dt=1 vs dt=0.125: {m1} vs {m8_tot}"
    assert abs(x1 - pos2[0]) < 1e-2, f"Pos mismatch dt=1 vs dt=0.5: {x1} vs {pos2[0]}"
    assert abs(x1 - pos4[0]) < 1e-2, f"Pos mismatch dt=1 vs dt=0.25: {x1} vs {pos4[0]}"
    assert abs(x1 - pos8[0]) < 1e-2, f"Pos mismatch dt=1 vs dt=0.125: {x1} vs {pos8[0]}"


def test_authoritative_engine_resolution_convergence_across_combat_and_movement():
    """Verify authoritative run_scenario engine convergence across movement, combat, casualties, morale, and surrender under differing spatial resolutions."""
    def run_resolution(scale: float):
        # Scale grid spatial resolution (cell_km = 1.0/scale)
        grid = {
            "width": int(100 * scale),
            "height": int(20 * scale),
            "cell_km": 1.0 / scale,
            "rows": [["plains"] * int(100 * scale) for _ in range(int(20 * scale))],
        }
        atk = UnitState(
            unit_id="ATK",
            side="blue",
            mobility_class=MobilityClass.HEAVY_CAVALRY,
            personnel_min=10000,
            personnel_max=10000,
            personnel_scenario=10000,
            position_x=0.0,
            position_y=5.0 * scale,
            morale=1.0,
            cohesion=1.0,
            current_order="attack",
            order_target="DEF",
        )
        defe = UnitState(
            unit_id="DEF",
            side="red",
            mobility_class=MobilityClass.INFANTRY,
            personnel_min=100,
            personnel_max=100,
            personnel_scenario=100,
            position_x=10.0 * scale,
            position_y=5.0 * scale,
            morale=0.04,
            cohesion=0.04,
            current_order="hold",
        )
        sc = SimulationScenario(
            scenario_id="SCN-AUTHORITATIVE-RES-CONV",
            name="Authoritative Resolution Convergence",
            units=[atk, defe],
            max_steps=2,
            grid=grid,
            seed=42,
        )
        res = run_scenario(sc)
        fin_atk = next(u for u in res.final_units if u.unit_id == "ATK")
        fin_def = next(u for u in res.final_units if u.unit_id == "DEF")
        return {
            "atk_pos_km": fin_atk.position_x / scale,
            "def_pos_km": fin_def.position_x / scale,
            "atk_losses": 10000 - fin_atk.personnel_scenario,
            "def_losses": 100 - fin_def.personnel_scenario,
            "atk_morale": fin_atk.morale,
            "def_morale": fin_def.morale,
            "def_captured": fin_def.casualties_captured,
            "def_surrendered": getattr(fin_def, "surrendered", False),
        }

    r1 = run_resolution(1.0)
    r2 = run_resolution(2.0)
    r4 = run_resolution(4.0)

    # 1. Positional convergence in physical km space
    assert abs(r1["atk_pos_km"] - r2["atk_pos_km"]) < 1e-2
    assert abs(r1["atk_pos_km"] - r4["atk_pos_km"]) < 1e-2
    assert abs(r1["def_pos_km"] - r2["def_pos_km"]) < 1e-2

    # 2. Combat casualty convergence
    assert r1["atk_losses"] == r2["atk_losses"] == r4["atk_losses"]
    assert r1["def_losses"] == r2["def_losses"] == r4["def_losses"]

    # 3. Morale convergence
    assert abs(r1["atk_morale"] - r2["atk_morale"]) < 1e-3
    assert abs(r1["def_morale"] - r2["def_morale"]) < 1e-3

    # 4. Surrender / Rout state convergence
    assert r1["def_surrendered"] is True and r2["def_surrendered"] is True and r4["def_surrendered"] is True
    assert r1["def_captured"] == r2["def_captured"] == r4["def_captured"] == 90


def test_authoritative_engine_temporal_dt_convergence_across_physical_duration():
    """Verify authoritative run_scenario engine convergence under varying time-step sizes (Δt) over the exact same fixed physical duration (T = 2.0 days)."""
    def run_temporal(dt_days: float):
        total_physical_days = 2.0
        steps = int(round(total_physical_days / dt_days))
        grid = {
            "width": 100,
            "height": 20,
            "cell_km": 1.0,
            "rows": [["plains"] * 100 for _ in range(20)],
        }
        atk = UnitState(
            unit_id="ATK",
            side="blue",
            mobility_class=MobilityClass.HEAVY_CAVALRY,
            personnel_min=10000,
            personnel_max=10000,
            personnel_scenario=10000,
            position_x=0.0,
            position_y=5.0,
            morale=1.0,
            cohesion=1.0,
            current_order="attack",
            order_target="DEF",
        )
        defe = UnitState(
            unit_id="DEF",
            side="red",
            mobility_class=MobilityClass.INFANTRY,
            personnel_min=100,
            personnel_max=100,
            personnel_scenario=100,
            position_x=10.0,
            position_y=5.0,
            morale=0.04,
            cohesion=0.04,
            current_order="hold",
        )
        sc = SimulationScenario(
            scenario_id=f"SCN-DT-CONV-{int(dt_days * 100)}",
            name="Temporal dt convergence",
            units=[atk, defe],
            max_steps=steps,
            grid=grid,
            seed=42,
            dt_days=dt_days,
        )
        res = run_scenario(sc)
        fin_atk = next(u for u in res.final_units if u.unit_id == "ATK")
        fin_def = next(u for u in res.final_units if u.unit_id == "DEF")
        return {
            "dt_days": dt_days,
            "steps": steps,
            "atk_pos_km": fin_atk.position_x,
            "def_pos_km": fin_def.position_x,
            "atk_losses": 10000 - fin_atk.personnel_scenario,
            "def_losses": 100 - fin_def.personnel_scenario,
            "atk_morale": fin_atk.morale,
            "def_morale": fin_def.morale,
            "def_captured": fin_def.casualties_captured,
            "def_surrendered": getattr(fin_def, "surrendered", False),
        }

    # Compare Δt = 1.0 (2 steps), Δt = 0.5 (4 steps), Δt = 0.25 (8 steps) over T = 2.0 physical days
    r_dt10 = run_temporal(1.0)
    r_dt05 = run_temporal(0.5)
    r_dt25 = run_temporal(0.25)

    # 1. Exact positional convergence in physical km space at fixed physical time T
    assert r_dt10["atk_pos_km"] == r_dt05["atk_pos_km"] == r_dt25["atk_pos_km"] == 10.0
    assert r_dt10["def_pos_km"] == r_dt05["def_pos_km"] == r_dt25["def_pos_km"] == 10.0

    # 2. Morale and surrender state convergence: collapsing pocket surrenders across all temporal resolutions
    assert r_dt10["def_surrendered"] is True
    assert r_dt05["def_surrendered"] is True
    assert r_dt25["def_surrendered"] is True
    assert r_dt10["def_morale"] == r_dt05["def_morale"] == r_dt25["def_morale"] == 0.0

    # The entire pocket surrenders once, independent of the step size.
    for result in (r_dt10, r_dt05, r_dt25):
        assert result["def_losses"] == 100
        assert result["def_captured"] == 90
