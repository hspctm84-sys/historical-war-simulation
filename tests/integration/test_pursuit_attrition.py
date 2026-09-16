from __future__ import annotations

from war_sim.domain import MobilityClass, UnitState
from war_sim.engine import SimulationScenario, run_scenario


def _grid() -> dict:
    return {
        "width": 60,
        "height": 12,
        "cell_km": 1.0,
        "engagement_radius_km": 2.0,
        "retreat_edge": "east",
        "rows": [["plains"] * 60 for _ in range(12)],
    }


def _unit(uid: str, side: str, mobility: MobilityClass, x: float, order: str, target: str | None = None, *, supply: float = 1.0, fatigue: float = 0.0, morale: float = 1.0, cohesion: float = 1.0) -> UnitState:
    return UnitState(
        unit_id=uid,
        side=side,
        mobility_class=mobility,
        personnel_min=1000,
        personnel_max=1000,
        personnel_scenario=1000,
        position_x=x,
        position_y=5.0,
        current_order=order,
        order_target=target,
        supply_level=supply,
        fatigue=fatigue,
        morale=morale,
        cohesion=cohesion,
    )


def test_routed_force_under_real_pursuit_pressure_takes_additional_losses() -> None:
    pursuer = _unit("A-PURSUER", "A", MobilityClass.HEAVY_CAVALRY, 5.0, "attack", "B-ROUTED")
    routed = _unit(
        "B-ROUTED", "B", MobilityClass.LIGHT_CAVALRY, 15.0, "retreat",
        supply=0.10, fatigue=0.80, morale=0.10, cohesion=0.10,
    )
    run = run_scenario(SimulationScenario(
        scenario_id="PURSUIT-NEAR",
        name="Generic pursuit pressure",
        units=[pursuer, routed],
        grid=_grid(),
        max_steps=1,
        seed=7,
    ))
    events = [e for e in run.events if e.event_type == "pursuit_engagement"]
    assert len(events) == 1
    final = {u.unit_id: u for u in run.final_units}["B-ROUTED"]
    assert final.personnel_scenario < 1000
    assert final.casualties_killed + final.casualties_wounded + final.casualties_captured + final.casualties_routed == 1000 - final.personnel_scenario


def test_routed_force_without_pursuit_pressure_is_not_auto_attrited() -> None:
    pursuer = _unit("A-PURSUER", "A", MobilityClass.INFANTRY, 0.0, "hold")
    routed = _unit(
        "B-ROUTED", "B", MobilityClass.LIGHT_CAVALRY, 40.0, "retreat",
        supply=1.0, fatigue=0.0, morale=0.10, cohesion=0.10,
    )
    run = run_scenario(SimulationScenario(
        scenario_id="PURSUIT-FAR",
        name="No magical pursuit attrition",
        units=[pursuer, routed],
        grid=_grid(),
        max_steps=1,
        seed=7,
    ))
    assert not [e for e in run.events if e.event_type == "pursuit_engagement"]
    final = {u.unit_id: u for u in run.final_units}["B-ROUTED"]
    assert final.personnel_scenario == 1000
