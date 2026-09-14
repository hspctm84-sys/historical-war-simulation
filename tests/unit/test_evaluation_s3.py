"""S3 Unit & Integration Tests: Historical Reconstruction, Calibration vs Holdout, Sweep, and IF Branching."""

from __future__ import annotations

from pathlib import Path
import pytest

from war_sim.batch import _build_scenario, _load_scenario
from war_sim.contracts import CommandRecord, EvaluationRecord, RunManifest
from war_sim.domain import MobilityClass, UnitState
from war_sim.engine import (
    SimulationScenario,
    run_scenario,
    run_scenario_and_store,
)
from war_sim.evaluation import (
    HistoricalObservationSet,
    UnitObservation,
    evaluate_run_against_observations,
    execute_parameter_sweep,
    fork_counterfactual_run,
)
from war_sim.store import RunManifestStore

REPO = Path(__file__).resolve().parent.parent.parent


@pytest.fixture
def mini_scenario() -> SimulationScenario:
    grid = {"width": 20, "height": 20, "cell_km": 1.0, "engagement_radius_km": 2.0, "rows": [["plains"] * 20 for _ in range(20)]}
    return SimulationScenario(
        scenario_id="SCN-TEST-S3-MINI",
        name="Mini S3 Scenario",
        units=[
            UnitState(
                unit_id="U1-BLUE",
                side="blue",
                mobility_class=MobilityClass.HEAVY_INFANTRY,
                personnel_min=1000,
                personnel_max=1000,
                personnel_scenario=1000,
                position_x=5.0,
                position_y=10.0,
                current_order="attack",
                order_target="U2-RED",
            ),
            UnitState(
                unit_id="U2-RED",
                side="red",
                mobility_class=MobilityClass.INFANTRY,
                personnel_min=1000,
                personnel_max=1000,
                personnel_scenario=1000,
                position_x=15.0,
                position_y=10.0,
                current_order="hold",
            ),
        ],
        max_steps=5,
        seed=42,
        grid=grid,
    )


def test_evaluation_calibration_vs_holdout_separation(mini_scenario):
    """Verify calibration (in_sample) vs holdout (out_of_sample) evaluations evaluate disjoint steps."""
    run_res = run_scenario(mini_scenario)
    assert len(run_res.unit_snapshots) == 5

    obs_set = HistoricalObservationSet(
        observation_set_version="OBS-S3-V1",
        scenario_id=mini_scenario.scenario_id,
        calibration_steps=[1, 2],
        holdout_steps=[3, 4, 5],
        observations=[
            UnitObservation(unit_id="U1-BLUE", step=2, expected_position=(7.0, 10.0), personnel_range=(900, 1000)),
            UnitObservation(unit_id="U2-RED", step=2, expected_position=(15.0, 10.0), personnel_range=(900, 1000)),
            UnitObservation(unit_id="U1-BLUE", step=5, expected_position=(10.0, 10.0), personnel_range=(800, 1000)),
            UnitObservation(unit_id="U2-RED", step=5, expected_position=(15.0, 10.0), personnel_range=(700, 1000)),
        ],
        unsupported_assumptions=1,
        total_claims_count=4,
        covered_claims_count=3,
    )

    cal_eval = evaluate_run_against_observations(run_res, obs_set, run_res.run_id, "EVAL-CAL-001", in_sample=True)
    assert cal_eval.in_sample is True
    assert cal_eval.held_out_steps == [3, 4, 5]
    assert cal_eval.source_coverage == 0.75
    assert cal_eval.unsupported_assumptions == 1
    assert "mean_position_error_cells" in cal_eval.component_residuals

    hold_eval = evaluate_run_against_observations(run_res, obs_set, run_res.run_id, "EVAL-HOLD-001", in_sample=False)
    assert hold_eval.in_sample is False
    assert hold_eval.held_out_steps == []
    assert "mean_position_error_cells" in hold_eval.component_residuals


def test_parameter_sweep_controlled_execution(tmp_path, mini_scenario):
    """Verify parameter sweep evaluates multiple candidates without circular fitting."""
    store = RunManifestStore(tmp_path / "contracts")
    obs_set = HistoricalObservationSet(
        observation_set_version="OBS-S3-V1",
        scenario_id=mini_scenario.scenario_id,
        calibration_steps=[1, 2],
        holdout_steps=[3, 4, 5],
        observations=[
            UnitObservation(unit_id="U1-BLUE", step=2, expected_position=(7.0, 10.0)),
        ],
    )

    param_grid = {
        "dt_days": [1.0, 0.5],
        "seed": [42, 43],
    }

    results = execute_parameter_sweep(mini_scenario, param_grid, obs_set, store=store)
    assert len(results) == 4
    run_ids = {r.run_id for r in results}
    assert len(run_ids) == 4  # All distinct runs

    for r in results:
        assert r.calibration_eval.in_sample is True
        assert r.holdout_eval.in_sample is False
        # Verify run persisted in store
        manifest = store.get(r.run_id)
        assert manifest is not None
        assert manifest.run_id == r.run_id


def test_immutable_counterfactual_if_branch_fork(tmp_path, mini_scenario):
    """Verify IF branch forks cleanly at decision time and records parent linkage."""
    store = RunManifestStore(tmp_path / "contracts")
    parent_res, parent_manifest, _ = run_scenario_and_store(mini_scenario, store_root=tmp_path / "contracts")

    # Counterfactual command at step 3: U2-RED retreats instead of holding
    cmd = CommandRecord(
        command_id="CMD-IF-001",
        issuing_side="red",
        selected_units=["U2-RED"],
        declared_time_step=3,
        action="retreat",
        replay_order=1,
    )

    child_res, child_manifest = fork_counterfactual_run(
        parent_scenario=mini_scenario,
        parent_run_result=parent_res,
        fork_at_step=3,
        command_records=[cmd],
        store=store,
    )

    # 1. Parent immutability check: parent run files and digest unchanged
    assert store.verify_run(parent_res.run_id)["all_ok"] is True
    assert child_res.run_id != parent_res.run_id

    # 2. Fork metadata verification
    assert child_manifest.parent_run_id == parent_res.run_id
    assert child_manifest.fork_at_step == 3
    assert len(child_manifest.command_log) == 1
    assert child_manifest.command_log[0].validation_result == "valid"

    # 3. Step timeline verification: child timeline contains fork event
    fork_events = [e for e in child_res.events if e.event_type == "counterfactual_fork"]
    assert len(fork_events) == 1
    assert fork_events[0].step == 3
    assert fork_events[0].payload["parent_run_id"] == parent_res.run_id

    # 4. Snapshots check
    assert len(child_res.unit_snapshots) == child_res.completed_steps


def test_guju_reconstruction_observation_evaluation(tmp_path):
    """Evaluate canonical Guju DEM scenario against historical Goryeosa observations."""
    store = RunManifestStore(tmp_path / "contracts")
    raw = _load_scenario(REPO / "scenarios" / "goryeo_khitan_1019" / "guju_dem_validation.json")
    scen = _build_scenario(raw)

    run_res = run_scenario(scen)

    guju_obs = HistoricalObservationSet(
        observation_set_version="OBS-GUJU-1019-HISTORICAL-V1",
        scenario_id=scen.scenario_id,
        calibration_steps=[1, 2, 3],  # Approach & initial clash
        holdout_steps=[4, 5, 6, 7, 8], # Flank shock & retreat/pursuit
        observations=[
            # Goryeosa: Goryeo main body blocked at Guju basin
            UnitObservation(
                unit_id="UNIT-GORYEO-MAIN-GANG",
                step=3,
                expected_position=(20.0, 45.0),
                max_position_error_cells=8.0,
                personnel_range=(100000, 208000),
                source_claim_ids=["SRC-GORYEOSA-GANGGAMCHAN-01"],
            ),
            # Liaoshi/Goryeosa: Khitan collapse and retreat north
            UnitObservation(
                unit_id="UNIT-LIAO-KHITAN-MAIN",
                step=8,
                expected_status="routed",
                personnel_range=(20000, 70000),  # Historical residual ~50,000 survivors fleeing north
                source_claim_ids=["SRC-LIAOSHI-XIAOPAIYA-01"],
            ),
        ],
        unsupported_assumptions=2,  # Start positions and shock timing are assumptions
        total_claims_count=3,
        covered_claims_count=3,
    )

    cal_eval = evaluate_run_against_observations(
        run_res, guju_obs, run_res.run_id, "EVAL-GUJU-CAL", in_sample=True
    )
    assert cal_eval.in_sample is True
    assert cal_eval.component_residuals["mean_position_error_cells"] <= 8.0

    hold_eval = evaluate_run_against_observations(
        run_res, guju_obs, run_res.run_id, "EVAL-GUJU-HOLD", in_sample=False
    )
    assert hold_eval.in_sample is False
    assert len(hold_eval.hard_constraint_violations) == 0
