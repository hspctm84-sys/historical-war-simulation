"""Regression gates for supervisor findings S3-R1..R5.

These tests intentionally encode the correction contract before production-code
changes.  They must be kept fail-closed: a passing gate must demonstrate the
required behaviour rather than merely assert that an artifact exists.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

import war_sim.evaluation as evaluation
from war_sim.contracts import ClaimStatus, CommandRecord, SourceClaim, SourceVersion
from war_sim.domain import MobilityClass, UnitState
from war_sim.engine import SimulationEvent, SimulationRunResult, SimulationScenario, UnitSnapshot, run_scenario, run_scenario_and_store
from war_sim.store import RunManifestStore, SourceClaimStore, SourceVersionStore


def _mini_scenario() -> SimulationScenario:
    grid = {
        "width": 20,
        "height": 20,
        "cell_km": 1.0,
        "engagement_radius_km": 2.0,
        "rows": [["plains"] * 20 for _ in range(20)],
    }
    return SimulationScenario(
        scenario_id="SCN-S3-CORRECTION-GATE",
        name="S3 correction gate",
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


def _obs_set() -> evaluation.HistoricalObservationSet:
    return evaluation.HistoricalObservationSet(
        observation_set_version="OBS-S3-GATE-V1",
        scenario_id="SCN-S3-CORRECTION-GATE",
        calibration_steps=[1, 2],
        holdout_steps=[3, 4, 5],
        observations=[
            evaluation.UnitObservation(
                unit_id="U1-BLUE",
                step=2,
                expected_position=(7.0, 10.0),
            ),
            evaluation.UnitObservation(
                unit_id="U1-BLUE",
                step=5,
                expected_position=(10.0, 10.0),
            ),
        ],
    )


def _reload_run_from_store(store: RunManifestStore, run_id: str) -> SimulationRunResult:
    """Rebuild the parent result only from the persisted canonical package."""
    store.verify_run(run_id)
    pkg = store.export_package(run_id)
    snapshots = [UnitSnapshot(**raw) for raw in pkg.get("snapshots", [])]
    completed = max((s.step for s in snapshots), default=0)
    return SimulationRunResult(
        run_id=run_id,
        scenario_id=pkg["scenario"]["scenario_id"],
        completed_steps=completed,
        final_units=[UnitState(**raw) for raw in pkg["final_state"]],
        events=[SimulationEvent(**raw) for raw in pkg["events"]],
        # fork_counterfactual_run must derive authority from sealed component
        # digests, not from this convenience field.
        run_hash="RELOADED_FROM_CANONICAL_STORE",
        unit_snapshots=snapshots,
    )


def _manifest_identity_tuple(manifest):
    return (
        manifest.scenario_hash,
        manifest.event_stream_sha256,
        manifest.final_state_sha256,
        manifest.snapshots_sha256,
    )


def test_s3_r1_parameter_sweep_is_calibration_only(monkeypatch, tmp_path):
    """A sweep must never read or emit holdout evaluation before freeze."""
    scenario = _mini_scenario()
    obs = _obs_set()
    store = RunManifestStore(tmp_path / "contracts")

    calls: list[bool] = []
    real_eval = evaluation.evaluate_run_against_observations

    def recording_eval(*args, **kwargs):
        in_sample = kwargs.get("in_sample", True)
        calls.append(bool(in_sample))
        return real_eval(*args, **kwargs)

    monkeypatch.setattr(evaluation, "evaluate_run_against_observations", recording_eval)
    results = evaluation.execute_parameter_sweep(
        scenario,
        {"dt_days": [1.0, 0.5]},
        obs,
        store=store,
    )

    assert results
    assert calls and all(calls), "parameter sweep accessed holdout evaluation before candidate freeze"
    assert all(not hasattr(result, "holdout_eval") for result in results), (
        "candidate-by-candidate holdout metrics must not be exposed by sweep results"
    )
    assert hasattr(evaluation, "freeze_sweep_candidate"), "durable freeze receipt API is missing"
    assert hasattr(evaluation, "evaluate_frozen_candidate_holdout"), "post-freeze holdout API is missing"


def test_s3_r2_if_branch_rejects_unpersisted_or_tampered_parent(tmp_path):
    """IF branching must derive from a verified immutable parent in RunManifestStore."""
    scenario = _mini_scenario()
    cmd = CommandRecord(
        command_id="CMD-S3-R2",
        issuing_side="red",
        selected_units=["U2-RED"],
        declared_time_step=3,
        action="retreat",
        replay_order=0,
    )

    empty_store = RunManifestStore(tmp_path / "empty")
    unpersisted = run_scenario(scenario)
    with pytest.raises((KeyError, ValueError), match="(?i)parent|manifest|persist|verify"):
        evaluation.fork_counterfactual_run(
            parent_scenario=scenario,
            parent_run_result=unpersisted,
            fork_at_step=3,
            command_records=[cmd],
            store=empty_store,
        )

    store = RunManifestStore(tmp_path / "tampered")
    parent, _manifest, _ = run_scenario_and_store(scenario, store_root=tmp_path / "tampered")
    events_path = tmp_path / "tampered" / parent.run_id / "events.json"
    events_path.write_bytes(events_path.read_bytes() + b"\n")

    with pytest.raises(ValueError, match="(?i)tamper|digest|verify"):
        evaluation.fork_counterfactual_run(
            parent_scenario=scenario,
            parent_run_result=parent,
            fork_at_step=3,
            command_records=[cmd],
            store=store,
        )


def test_s3_r3_replay_from_persisted_decision_state_is_full_state_identical(tmp_path):
    """Persisted command replay must reproduce all sealed child component digests."""
    scenario = _mini_scenario()
    store = RunManifestStore(tmp_path / "contracts")
    parent, _parent_manifest, _ = run_scenario_and_store(scenario, store_root=tmp_path / "contracts")
    persisted_parent = _reload_run_from_store(store, parent.run_id)

    commands = [
        CommandRecord(
            command_id="CMD-S3-R3-A",
            issuing_side="red",
            selected_units=["U2-RED"],
            declared_time_step=3,
            action="hold",
            replay_order=0,
        ),
        CommandRecord(
            command_id="CMD-S3-R3-B",
            issuing_side="red",
            selected_units=["U2-RED"],
            declared_time_step=3,
            action="retreat",
            replay_order=1,
        ),
    ]

    first_child, first_manifest = evaluation.fork_counterfactual_run(
        parent_scenario=scenario,
        parent_run_result=persisted_parent,
        fork_at_step=3,
        command_records=commands,
        store=store,
    )

    # Independent replay: reload the parent again from canonical bytes and use
    # the command log sealed in the first child manifest.
    replay_parent = _reload_run_from_store(store, parent.run_id)
    replay_child, replay_manifest = evaluation.fork_counterfactual_run(
        parent_scenario=scenario,
        parent_run_result=replay_parent,
        fork_at_step=3,
        command_records=[c.model_copy(deep=True) for c in first_manifest.command_log],
        store=store,
    )

    assert replay_child.run_id == first_child.run_id
    assert _manifest_identity_tuple(replay_manifest) == _manifest_identity_tuple(first_manifest)

    # Replay ordering is semantic and must not be silently normalized away.
    tampered = [c.model_copy(deep=True) for c in first_manifest.command_log]
    tampered[0].replay_order, tampered[1].replay_order = tampered[1].replay_order, tampered[0].replay_order
    tampered_parent = _reload_run_from_store(store, parent.run_id)
    tampered_child, tampered_manifest = evaluation.fork_counterfactual_run(
        parent_scenario=scenario,
        parent_run_result=tampered_parent,
        fork_at_step=3,
        command_records=tampered,
        store=store,
    )
    assert (
        tampered_child.run_id != first_child.run_id
        or _manifest_identity_tuple(tampered_manifest) != _manifest_identity_tuple(first_manifest)
    ), "modified replay ordering must not reproduce the accepted child identity"


def test_s3_r4_source_coverage_is_resolved_from_claim_store_not_caller_counters(tmp_path):
    """Coverage counts only reviewed claims that resolve to an exact SourceVersion/locator."""
    scenario = _mini_scenario()
    run = run_scenario(scenario)

    version_store = SourceVersionStore(tmp_path / "sources")
    claim_store = SourceClaimStore(tmp_path / "sources")
    version = SourceVersion(
        version_id="SV-GATE-1",
        source_title="Gate test source",
        locator="vol.1 p.1",
        verification_state="reviewed",
        reviewer="S3 gate fixture",
    )
    version_store.put(version)
    claim_store.append(SourceClaim(
        claim_id="CLAIM-REVIEWED",
        status=ClaimStatus.REVIEWED_CLAIM,
        source_version_id=version.version_id,
        locator="vol.1 p.1 line 1",
        original_passage="verified fixture passage",
    ))
    claim_store.append(SourceClaim(
        claim_id="CLAIM-UNRESOLVED",
        status=ClaimStatus.METADATA_ONLY,
        source_version_id="UNKNOWN",
        locator="UNKNOWN",
    ))

    obs = evaluation.HistoricalObservationSet(
        observation_set_version="OBS-S3-R4",
        scenario_id=scenario.scenario_id,
        calibration_steps=[1],
        observations=[
            evaluation.UnitObservation(
                unit_id="U1-BLUE",
                step=1,
                source_claim_ids=["CLAIM-REVIEWED", "CLAIM-UNRESOLVED"],
            )
        ],
        # Deliberately misleading legacy counters: evaluator must ignore these.
        total_claims_count=2,
        covered_claims_count=2,
    )

    params = inspect.signature(evaluation.evaluate_run_against_observations).parameters
    assert "claim_store" in params and "version_store" in params, (
        "evaluation must resolve SourceClaim -> SourceVersion itself instead of trusting aggregate counters"
    )
    record = evaluation.evaluate_run_against_observations(
        run,
        obs,
        run.run_id,
        "EVAL-S3-R4",
        in_sample=True,
        claim_store=claim_store,
        version_store=version_store,
    )
    assert record.source_coverage == 0.5

    assert hasattr(evaluation, "write_residual_uncertainty_report"), (
        "S3 needs a durable hashed residual/uncertainty artifact bound to run + observation packet"
    )


def test_s3_r5_expected_order_is_enforced_and_unknown_constraints_fail_closed():
    scenario = _mini_scenario()
    run = run_scenario(scenario)

    expected_order_obs = evaluation.HistoricalObservationSet(
        observation_set_version="OBS-S3-R5-ORDER",
        scenario_id=scenario.scenario_id,
        calibration_steps=[1],
        observations=[
            evaluation.UnitObservation(
                unit_id="U1-BLUE",
                step=1,
                expected_order="hold",
            )
        ],
    )
    order_eval = evaluation.evaluate_run_against_observations(
        run,
        expected_order_obs,
        run.run_id,
        "EVAL-S3-R5-ORDER",
        in_sample=True,
    )
    assert any("order" in msg.lower() for msg in order_eval.hard_constraint_violations)

    unsupported = evaluation.HistoricalObservationSet(
        observation_set_version="OBS-S3-R5-UNSUPPORTED",
        scenario_id=scenario.scenario_id,
        calibration_steps=[1],
        hard_constraints=[{"type": "future_constraint_not_implemented", "value": 1}],
    )
    with pytest.raises(ValueError, match="(?i)unsupported|constraint"):
        evaluation.evaluate_run_against_observations(
            run,
            unsupported,
            run.run_id,
            "EVAL-S3-R5-UNSUPPORTED",
            in_sample=True,
        )
