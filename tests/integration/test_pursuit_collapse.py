"""General pursuit/collapse behavior after a unit has routed.

These tests are intentionally scenario-neutral: no Guju IDs, historical holdout
numbers, or battle-specific constants are used.
"""

from __future__ import annotations

from war_sim.domain import MobilityClass, UnitState
from war_sim.engine import SimulationScenario, run_scenario


def _plain_grid(width: int = 12, height: int = 12) -> dict:
    return {
        "width": width,
        "height": height,
        "cell_km": 1.0,
        "engagement_radius_km": 2.0,
        "retreat_edge": "north",
        "rows": [["plains" for _ in range(width)] for _ in range(height)],
    }


def _unit(
    unit_id: str,
    side: str,
    mobility: MobilityClass,
    personnel: int,
    x: float,
    y: float,
    *,
    order: str,
    target: str | None = None,
    morale: float = 1.0,
    cohesion: float = 1.0,
    supply: float = 1.0,
    fatigue: float = 0.0,
) -> UnitState:
    return UnitState(
        unit_id=unit_id,
        side=side,
        mobility_class=mobility,
        personnel_min=personnel,
        personnel_max=personnel,
        personnel_scenario=personnel,
        position_x=x,
        position_y=y,
        current_order=order,
        order_target=target,
        morale=morale,
        cohesion=cohesion,
        supply_level=supply,
        fatigue=fatigue,
    )


def test_routed_force_suffers_pursuit_when_enemy_can_close_after_retreat() -> None:
    pursuer = _unit(
        "A-PURSUER", "A", MobilityClass.HEAVY_CAVALRY, 2_000, 5.0, 8.0,
        order="attack", target="B-ROUTED",
    )
    routed = _unit(
        "B-ROUTED", "B", MobilityClass.INFANTRY, 1_000, 5.0, 7.0,
        order="retreat", morale=0.10, cohesion=0.10, supply=0.20, fatigue=0.80,
    )
    scenario = SimulationScenario(
        scenario_id="TEST-PURSUIT-CLOSE",
        name="Generic pursuit close",
        units=[pursuer, routed],
        max_steps=1,
        seed=7,
        grid=_plain_grid(),
    )

    result = run_scenario(scenario)
    pursuit = [e for e in result.events if e.event_type == "pursuit_engagement"]
    final = {u.unit_id: u for u in result.final_units}

    assert pursuit, "a faster nearby attacker should convert a routed retreat into pursuit contact"
    assert final["B-ROUTED"].personnel_scenario < 1_000
    assert final["B-ROUTED"].current_order in {"retreat", "hold"}
    total_losses = (
        final["B-ROUTED"].casualties_killed
        + final["B-ROUTED"].casualties_wounded
        + final["B-ROUTED"].casualties_captured
        + final["B-ROUTED"].casualties_routed
    )
    assert total_losses == 1_000 - final["B-ROUTED"].personnel_scenario


def test_routed_force_is_not_hit_when_pursuer_cannot_close() -> None:
    slow_pursuer = _unit(
        "A-SLOW", "A", MobilityClass.INFANTRY, 2_000, 5.0, 10.0,
        order="attack", target="B-FAST", supply=0.20, fatigue=0.90,
    )
    fast_routed = _unit(
        "B-FAST", "B", MobilityClass.LIGHT_CAVALRY, 1_000, 5.0, 7.0,
        order="retreat", morale=0.10, cohesion=0.10,
    )
    scenario = SimulationScenario(
        scenario_id="TEST-PURSUIT-ESCAPE",
        name="Generic pursuit escape",
        units=[slow_pursuer, fast_routed],
        max_steps=1,
        seed=8,
        grid=_plain_grid(),
    )

    result = run_scenario(scenario)

    assert not [e for e in result.events if e.event_type == "pursuit_engagement"]
    final = {u.unit_id: u for u in result.final_units}
    assert final["B-FAST"].personnel_scenario == 1_000


def test_pursuit_run_is_deterministic() -> None:
    units = [
        _unit(
            "A-CAV", "A", MobilityClass.LIGHT_CAVALRY, 1_500, 5.0, 8.0,
            order="attack", target="B-RETREAT",
        ),
        _unit(
            "B-RETREAT", "B", MobilityClass.HEAVY_INFANTRY, 1_200, 5.0, 7.0,
            order="retreat", morale=0.10, cohesion=0.15, supply=0.25, fatigue=0.70,
        ),
    ]
    scenario = SimulationScenario(
        scenario_id="TEST-PURSUIT-DETERMINISM",
        name="Generic pursuit determinism",
        units=units,
        max_steps=2,
        seed=99,
        grid=_plain_grid(),
    )

    first = run_scenario(scenario)
    second = run_scenario(scenario)
    assert first.run_hash == second.run_hash
    assert [e.model_dump() for e in first.events] == [e.model_dump() for e in second.events]
