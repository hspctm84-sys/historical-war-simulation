"""Tests for movement + terrain integration (engine grid path)."""

from __future__ import annotations

import pytest

from war_sim.domain import UnitState, MobilityClass
from war_sim.engine import SimulationScenario, run_scenario
from war_sim.terrain import TerrainType, get_terrain_cost


# 12x6 grid: western half rough mountain, eastern half plains, a road column
_GRID = {
    "width": 12,
    "height": 6,
    "rows": [
        ["mountain"] * 6 + ["plains"] * 6,
        ["mountain"] * 6 + ["plains"] * 6,
        ["mountain"] * 6 + ["plains"] * 6,
        ["mountain"] * 6 + ["plains"] * 6,
        ["mountain"] * 6 + ["plains"] * 6,
        ["mountain"] * 6 + ["plains"] * 6,
    ],
}


def _unit(unit_id: str, side: str, x: float, y: float,
          order: str = "hold", target: str | None = None) -> UnitState:
    return UnitState(
        unit_id=unit_id,
        side=side,
        mobility_class=MobilityClass.INFANTRY,
        personnel_min=1000,
        personnel_max=1000,
        personnel_scenario=1000,
        position_x=x,
        position_y=y,
        current_order=order,
        order_target=target,
        supply_level=1.0,
    )


class TestMovementTerrain:
    def test_march_moves_toward_target_on_plains(self) -> None:
        """A marcher on mountain covers less ground than an identical marcher
        that starts on plains (same target, same remaining distance)."""
        target = _unit("KHITAN-01", "Khitan", 20.0, 1.0)  # far target, off-grid
        # Both 5 cells from the target; only the starting terrain differs.
        mtn = _unit("INF-M", "Goryeo", 0.0, 1.0, order="march", target="KHITAN-01")
        plains = _unit("INF-P", "Goryeo", 6.0, 1.0, order="march", target="KHITAN-01")

        scenario = SimulationScenario(
            scenario_id="SCN-MOVE-01",
            name="Movement terrain differential",
            units=[plains, mtn, target],
            max_steps=1,
            seed=7,
            grid=_GRID,
        )
        res = run_scenario(scenario)

        moved = {e.payload["unit_id"]: e.payload["km_moved"] for e in res.events
                 if e.event_type == "movement"}
        assert "INF-P" in moved and "INF-M" in moved
        # Neither reaches the target this step; step length is terrain-capped:
        # plains (1.1x) moves further than mountain (2.5x)
        assert moved["INF-P"] > moved["INF-M"]
        # Both capped below full infantry speed (24 km/step)
        assert moved["INF-P"] < 24.0 and moved["INF-M"] < 24.0

    def test_terrain_costs_table(self) -> None:
        assert get_terrain_cost(TerrainType.PLAINS, MobilityClass.INFANTRY) == 1.1
        assert get_terrain_cost(TerrainType.MOUNTAIN, MobilityClass.INFANTRY) == 2.5
        assert get_terrain_cost(TerrainType.ROAD, MobilityClass.LIGHT_CAVALRY) == 0.8
        # Cavalry suffers more on mountain than infantry
        assert get_terrain_cost(TerrainType.MOUNTAIN, MobilityClass.LIGHT_CAVALRY) > \
               get_terrain_cost(TerrainType.MOUNTAIN, MobilityClass.INFANTRY)
        # Road is cheaper than plains for cavalry (discount)
        assert get_terrain_cost(TerrainType.ROAD, MobilityClass.LIGHT_CAVALRY) < \
               get_terrain_cost(TerrainType.PLAINS, MobilityClass.LIGHT_CAVALRY)

    def test_combat_defender_terrain_bonus(self) -> None:
        """Defender in mountain loses fewer personnel than defender in plains
        when facing an identical attacker."""
        from war_sim.combat import resolve_combat
        from war_sim.engine import _defender_terrain_multiplier

        def _run(terrain: TerrainType) -> int:
            atk = UnitState(
                unit_id="ATK", side="Goryeo",
                mobility_class=MobilityClass.LIGHT_CAVALRY,
                personnel_min=3000, personnel_max=3000, personnel_scenario=3000,
                position_x=5.0, position_y=1.0,
            )
            defe = UnitState(
                unit_id="DEF", side="Khitan",
                mobility_class=MobilityClass.INFANTRY,
                personnel_min=3000, personnel_max=3000, personnel_scenario=3000,
                position_x=5.0, position_y=1.0,
            )
            res = resolve_combat(
                atk, defe, step_index=1,
                location=f"({terrain.value})",
                defender_terrain_mult=_defender_terrain_multiplier(terrain, MobilityClass.INFANTRY),
                seed=99,
            )
            return res.defender_loss.personnel_lost

        mtn_losses = _run(TerrainType.MOUNTAIN)
        plains_losses = _run(TerrainType.PLAINS)
        # Mountain defender bonus (2.0x, capped) vs plains (1.3x) -> fewer defender losses
        assert mtn_losses < plains_losses
        # Sanity: both under base 12% battle loss (360) — defender bonus shrinks the ratio
        assert plains_losses <= 360

    def test_movement_emits_events_with_terrain_payload(self) -> None:
        marcher = _unit("INF-A", "Goryeo", 1.0, 1.0, order="march", target="KHITAN-01")
        target = _unit("KHITAN-01", "Khitan", 11.0, 1.0)
        scenario = SimulationScenario(
            scenario_id="SCN-MOVE-02",
            name="Movement event payload",
            units=[marcher, target],
            max_steps=2,
            seed=1,
            grid=_GRID,
        )
        res = run_scenario(scenario)
        moves = [e for e in res.events if e.event_type == "movement"]
        assert len(moves) >= 2  # at least 2 steps of movement
        for e in moves:
            assert "terrain" in e.payload
            assert "km_moved" in e.payload

    def test_retreat_moves_away_without_target(self) -> None:
        """Retreat with no order_target moves toward the grid edge (x=1)."""
        u = _unit("RET-01", "Khitan", 10.0, 2.0, order="retreat")
        scenario = SimulationScenario(
            scenario_id="SCN-RET-01",
            name="Retreat to edge",
            units=[u],
            max_steps=2,
            seed=3,
            grid=_GRID,
        )
        res = run_scenario(scenario)
        final = res.final_units[0]
        assert final.position_x < 10.0  # moved west toward own edge
        assert res.final_units[0].current_order == "retreat"

    def test_no_grid_no_movement(self) -> None:
        """Without a grid, units stay put even with march orders."""
        u = _unit("STAY-01", "Goryeo", 3.0, 3.0, order="march", target="X-01")
        scenario = SimulationScenario(
            scenario_id="SCN-NOMOVE-01",
            name="No grid no movement",
            units=[u, _unit("X-01", "Khitan", 9.0, 3.0)],
            max_steps=2,
            seed=5,
        )
        res = run_scenario(scenario)
        assert res.final_units[0].position_x == 3.0
        assert not any(e.event_type == "movement" for e in res.events)

    def test_run_hash_deterministic_with_grid(self) -> None:
        u1 = _unit("A-01", "Goryeo", 1.0, 1.0, order="attack", target="B-01")
        u2 = _unit("B-01", "Khitan", 11.0, 1.0)
        scenario = SimulationScenario(
            scenario_id="SCN-DH-01",
            name="Deterministic grid run",
            units=[u1, u2],
            max_steps=4,
            seed=42,
            grid=_GRID,
        )
        r1, r2 = run_scenario(scenario), run_scenario(scenario)
        assert r1.run_hash == r2.run_hash
        assert r1.run_id == r2.run_id
