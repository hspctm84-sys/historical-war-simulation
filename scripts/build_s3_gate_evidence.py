"""Build the durable S3 correction evidence bundle.

This script is intentionally stage-bounded.  It does not touch viewer/S4 work.
It proves the S3 exit properties with a reviewed Guju observation packet:
source trace -> calibration-only sweep -> candidate freeze -> one-time holdout ->
residual/uncertainty report -> immutable IF branch -> exact command replay.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from war_sim.batch import _build_scenario, _load_scenario
from war_sim.contracts import CommandRecord, SourceClaim, SourceVersion
from war_sim.engine import SimulationScenario, run_scenario, run_scenario_and_store
from war_sim.evaluation import (
    HistoricalObservationSet,
    evaluate_frozen_candidate_holdout,
    execute_parameter_sweep,
    freeze_sweep_candidate,
    replay_counterfactual_from_manifest,
    fork_counterfactual_run,
    write_observation_packet_artifact,
    write_residual_uncertainty_report,
)
from war_sim.store import RunManifestStore, SourceClaimStore, SourceVersionStore


REPO = Path(__file__).resolve().parent.parent


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _candidate_score(candidate) -> tuple:
    record = candidate.calibration_eval
    return (
        len(record.hard_constraint_violations),
        float(record.component_residuals.get("mean_personnel_boundary_error", 0.0)),
        float(record.component_residuals.get("mean_position_error_cells", 0.0)),
        candidate.run_id,
    )


def _rebuild_candidate(base: SimulationScenario, parameter_values: dict[str, Any], index: int):
    data = base.model_dump()
    for key, value in parameter_values.items():
        if key == "dt_days":
            data["dt_days"] = float(value)
        elif key == "seed":
            data["seed"] = int(value)
        else:
            raise ValueError(f"evidence builder only expects top-level controlled parameters, got {key}")
    data["scenario_id"] = f"{base.scenario_id}-SWEEP-{index:03d}"
    return run_scenario(SimulationScenario(**data))


def build(out_root: Path) -> dict[str, Any]:
    out_root.mkdir(parents=True, exist_ok=True)

    # 1. Register only reviewed source versions/claims.  Rights remain UNKNOWN
    # where the checked public page did not establish redistribution rights.
    registry_raw = _load_json(REPO / "evidence" / "s3" / "guju_reviewed_sources.json")
    supplement_raw = _load_json(REPO / "evidence" / "s3" / "guju_calibration_claims.json")
    source_root = out_root / "source_registry"
    version_store = SourceVersionStore(source_root)
    claim_store = SourceClaimStore(source_root)
    for item in registry_raw["source_versions"]:
        version_store.put(SourceVersion(**item))
    for item in registry_raw["claims"] + supplement_raw["claims"]:
        claim_store.append(SourceClaim(**item), note="S3 durable reviewed-source import")

    # 2. Freeze the reviewed observation packet independently of simulation output.
    observations = HistoricalObservationSet(
        **_load_json(REPO / "evidence" / "s3" / "guju_observation_set_v2.json")
    )
    observation_artifact = out_root / "observation_packet.json"
    observation_receipt = write_observation_packet_artifact(
        observation_artifact,
        observations,
        claim_store=claim_store,
        version_store=version_store,
        reviewer="ChatGPT supervisor / S3 correction evidence builder",
    )
    if observation_receipt["source_coverage"] != 1.0:
        raise ValueError(f"reviewed observation packet source coverage incomplete: {observation_receipt['source_coverage']}")

    # 3. Persist the immutable base parent used for IF branching.
    raw_scenario = _load_scenario(REPO / "scenarios" / "goryeo_khitan_1019" / "guju_dem_validation.json")
    scenario = _build_scenario(raw_scenario)
    run_store_root = out_root / "run_store"
    parent_result, parent_manifest, _ = run_scenario_and_store(scenario, store_root=run_store_root)
    parent_store = RunManifestStore(run_store_root)
    parent_store.verify_run(parent_result.run_id, fail_closed=True)
    parent_identity_before = parent_manifest.model_dump()

    # 4. Calibration-only parameter sweep.  The holdout path is inaccessible
    # inside execute_parameter_sweep by contract/test.
    sweep_store = RunManifestStore(out_root / "sweep_store")
    candidates = execute_parameter_sweep(
        scenario,
        {"dt_days": [1.0, 0.5]},
        observations,
        store=sweep_store,
    )
    selected = min(candidates, key=_candidate_score)
    selected_index = next(i for i, candidate in enumerate(candidates) if candidate.run_id == selected.run_id)

    freeze_path = out_root / "candidate_freeze.json"
    freeze_receipt = freeze_sweep_candidate(
        selected,
        observations,
        freeze_path,
        reviewer="S3 correction gate deterministic selector",
        selection_reason="minimum calibration hard violations/residuals; stable run-id tie-break; holdout unseen",
    )

    # Recreate the frozen candidate deterministically and assert identity before
    # exposing the holdout.
    selected_run = _rebuild_candidate(scenario, selected.parameter_values, selected_index)
    if selected_run.run_id != selected.run_id or selected_run.run_hash != selected.run_hash:
        raise ValueError("frozen calibration candidate could not be deterministically reproduced")

    holdout_path = out_root / "holdout_evaluation.json"
    holdout_record = evaluate_frozen_candidate_holdout(
        selected_run,
        observations,
        freeze_path,
        holdout_path,
        claim_store=claim_store,
        version_store=version_store,
    )
    residual_path = out_root / "residual_uncertainty.json"
    residual_receipt = write_residual_uncertainty_report(
        residual_path,
        run_result=selected_run,
        observations=observations,
        evaluation_record=holdout_record,
        claim_store=claim_store,
        version_store=version_store,
        reviewer="ChatGPT supervisor / S3 evidence builder",
    )

    # 5. Immutable IF branch and independent exact replay from the persisted
    # parent decision state and sealed command log.
    command = CommandRecord(
        command_id="CMD-S3-GUJU-IF-RETREAT-STEP3",
        issuing_side="khitan",
        selected_units=["UNIT-LIAO-KHITAN-MAIN"],
        declared_time_step=3,
        action="retreat",
        replay_order=0,
    )
    child_result, child_manifest = fork_counterfactual_run(
        parent_scenario=scenario,
        parent_run_result=parent_result,
        fork_at_step=3,
        command_records=[command],
        store=parent_store,
    )
    replay_result, replay_manifest = replay_counterfactual_from_manifest(child_result.run_id, parent_store)
    parent_store.verify_run(parent_result.run_id, fail_closed=True)
    parent_after = parent_store.get(parent_result.run_id)
    if parent_after is None or parent_after.model_dump() != parent_identity_before:
        raise ValueError("parent canonical state changed during IF/replay evidence generation")

    child_identity = {
        "scenario_hash": child_manifest.scenario_hash,
        "event_stream_sha256": child_manifest.event_stream_sha256,
        "final_state_sha256": child_manifest.final_state_sha256,
        "snapshots_sha256": child_manifest.snapshots_sha256,
    }
    replay_identity = {
        "scenario_hash": replay_manifest.scenario_hash,
        "event_stream_sha256": replay_manifest.event_stream_sha256,
        "final_state_sha256": replay_manifest.final_state_sha256,
        "snapshots_sha256": replay_manifest.snapshots_sha256,
    }
    if child_result.run_id != replay_result.run_id or child_identity != replay_identity:
        raise ValueError("exact replay receipt mismatch")

    artifacts = [
        observation_artifact,
        freeze_path,
        holdout_path,
        residual_path,
    ]
    receipt: dict[str, Any] = {
        "receipt_version": "s3.gate_receipt.v1",
        "git_sha": os.environ.get("GITHUB_SHA", "LOCAL_OR_UNKNOWN"),
        "scenario_id": scenario.scenario_id,
        "observation_set_version": observations.observation_set_version,
        "observation_packet_sha256": observation_receipt["observation_packet_sha256"],
        "source_coverage": observation_receipt["source_coverage"],
        "unresolved_claim_ids": observation_receipt["unresolved_claim_ids"],
        "calibration_candidate_count": len(candidates),
        "selected_run_id": selected.run_id,
        "selected_parameters": selected.parameter_values,
        "freeze_sha256": freeze_receipt["freeze_sha256"],
        "holdout_evaluation_id": holdout_record.evaluation_id,
        "holdout_hard_constraint_violations": holdout_record.hard_constraint_violations,
        "holdout_component_residuals": holdout_record.component_residuals,
        "residual_artifact_sha256": residual_receipt["artifact_sha256"],
        "parent_run_id": parent_result.run_id,
        "parent_unchanged": True,
        "child_run_id": child_result.run_id,
        "exact_replay_full_state_identity": True,
        "child_identity": child_identity,
        "artifact_files": {path.name: _sha256_file(path) for path in artifacts},
        "self_approval": False,
        "stage": "S3_CORRECTION_EVIDENCE_ONLY",
        "s4_started": False,
    }
    receipt_path = out_root / "gate_receipt.json"
    receipt_path.write_text(
        json.dumps(receipt, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("build/s3_gate_evidence"))
    args = parser.parse_args()
    receipt = build(args.out)
    print(json.dumps(receipt, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
