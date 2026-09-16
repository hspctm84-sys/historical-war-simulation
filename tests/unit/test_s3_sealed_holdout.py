"""End-to-end proof for S3-R1 sealed holdout semantics."""

from __future__ import annotations

from pathlib import Path

import pytest

from war_sim.domain import MobilityClass, UnitState
from war_sim.engine import SimulationScenario, run_scenario
from war_sim.evaluation import (
    HistoricalObservationSet,
    UnitObservation,
    evaluate_frozen_candidate_holdout,
    execute_parameter_sweep,
    freeze_sweep_candidate,
)


def _scenario() -> SimulationScenario:
    return SimulationScenario(
        scenario_id="SCN-S3-SEALED-HOLDOUT",
        name="sealed holdout fixture",
        units=[
            UnitState(
                unit_id="BLUE",
                side="blue",
                mobility_class=MobilityClass.INFANTRY,
                personnel_min=1000,
                personnel_max=1000,
                personnel_scenario=1000,
                position_x=2.0,
                position_y=4.0,
                current_order="attack",
                order_target="RED",
            ),
            UnitState(
                unit_id="RED",
                side="red",
                mobility_class=MobilityClass.INFANTRY,
                personnel_min=1000,
                personnel_max=1000,
                personnel_scenario=1000,
                position_x=14.0,
                position_y=4.0,
                current_order="hold",
            ),
        ],
        max_steps=5,
        seed=9,
        grid={
            "width": 20,
            "height": 10,
            "cell_km": 1.0,
            "rows": [["plains"] * 20 for _ in range(10)],
        },
    )


def _observations() -> HistoricalObservationSet:
    return HistoricalObservationSet(
        observation_set_version="OBS-SEALED-V1",
        scenario_id="SCN-S3-SEALED-HOLDOUT",
        calibration_steps=[1, 2],
        holdout_steps=[4, 5],
        observations=[
            UnitObservation(unit_id="BLUE", step=2, personnel_range=(0, 1000)),
            UnitObservation(unit_id="RED", step=5, personnel_range=(0, 1000)),
        ],
    )


def _candidate_run(base: SimulationScenario) -> object:
    data = base.model_dump()
    data["dt_days"] = 1.0
    data["scenario_id"] = f"{base.scenario_id}-SWEEP-000"
    return run_scenario(SimulationScenario(**data))


def test_calibration_freeze_then_holdout_is_one_time_and_packet_bound(tmp_path):
    base = _scenario()
    observations = _observations()
    results = execute_parameter_sweep(
        base,
        {"dt_days": [1.0]},
        observations,
        store=None,
    )
    assert len(results) == 1
    candidate = results[0]
    assert candidate.calibration_eval.in_sample is True
    assert not hasattr(candidate, "holdout_eval")

    freeze_path = tmp_path / "freeze.json"
    receipt = freeze_sweep_candidate(
        candidate,
        observations,
        freeze_path,
        reviewer="S3 correction gate",
        selection_reason="single calibration candidate; holdout unseen",
    )
    assert receipt["run_id"] == candidate.run_id
    assert receipt["freeze_sha256"]

    run_result = _candidate_run(base)
    assert run_result.run_id == candidate.run_id
    assert run_result.run_hash == candidate.run_hash

    holdout_path = tmp_path / "holdout.json"
    holdout = evaluate_frozen_candidate_holdout(
        run_result,
        observations,
        freeze_path,
        holdout_path,
    )
    assert holdout.in_sample is False
    assert holdout_path.exists()

    with pytest.raises(ValueError, match="one-time holdout"):
        evaluate_frozen_candidate_holdout(
            run_result,
            observations,
            freeze_path,
            holdout_path,
        )

    changed = observations.model_copy(deep=True)
    changed.observation_set_version = "OBS-SEALED-V2-TAMPER"
    changed_path = tmp_path / "changed-holdout.json"
    with pytest.raises(ValueError, match="observation packet changed"):
        evaluate_frozen_candidate_holdout(
            run_result,
            changed,
            freeze_path,
            changed_path,
        )
