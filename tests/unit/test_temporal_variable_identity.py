from __future__ import annotations

from war_sim.batch import _build_scenario
from war_sim.cli import _scenario_fingerprint
from war_sim.domain import UnitState
from war_sim.engine import SimulationScenario


def _unit() -> UnitState:
    return UnitState(
        unit_id="UNIT-A",
        side="a",
        mobility_class="infantry",
        personnel_min=100,
        personnel_max=100,
        personnel_scenario=100,
        position_x=0.0,
        position_y=0.0,
    )


def test_batch_builder_preserves_dt_days() -> None:
    data = {
        "scenario_id": "SCN-TEMPORAL-BATCH",
        "name": "temporal batch probe",
        "max_steps": 2,
        "seed": 1,
        "dt_days": 0.04,
        "units": [_unit().model_dump(mode="json")],
    }

    scenario = _build_scenario(data)

    assert scenario.dt_days == 0.04


def test_scenario_fingerprint_changes_when_dt_days_changes() -> None:
    common = dict(
        scenario_id="SCN-TEMPORAL-ID",
        name="temporal identity probe",
        units=[_unit()],
        max_steps=2,
        seed=1,
    )
    one_day = SimulationScenario(**common, dt_days=1.0)
    tactical = SimulationScenario(**common, dt_days=0.04)

    assert _scenario_fingerprint(one_day) != _scenario_fingerprint(tactical)
