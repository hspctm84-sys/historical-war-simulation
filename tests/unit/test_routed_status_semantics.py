from war_sim.domain import MobilityClass, UnitState
from war_sim.evaluation import _status_matches


def _unit(**overrides):
    data = dict(
        unit_id="U-ROUT-SEMANTICS",
        side="test",
        mobility_class=MobilityClass.HEAVY_INFANTRY,
        personnel_min=1000,
        personnel_max=1000,
        personnel_scenario=990,
        position_x=0.0,
        position_y=0.0,
        morale=0.9,
        cohesion=0.9,
        readiness=0.9,
        current_order="attack",
        casualties_routed=10,
    )
    data.update(overrides)
    return UnitState(**data)


def test_partial_routed_casualties_do_not_mean_entire_unit_routed():
    unit = _unit(casualties_routed=10, current_order="attack", morale=0.9)
    assert _status_matches(unit, "routed") is False


def test_unit_level_retreat_or_morale_collapse_means_routed():
    assert _status_matches(_unit(casualties_routed=0, current_order="retreat"), "routed") is True
    assert _status_matches(_unit(casualties_routed=0, current_order="attack", morale=0.3), "routed") is True
