"""S3 historical reconstruction, evaluation, calibration, and IF branching.

The S3 correction gate is deliberately fail-closed:
- parameter sweeps are calibration-only; holdout is unavailable until a
  candidate is durably frozen;
- counterfactual branches require a persisted, digest-verified parent run;
- command replay can be checked against the complete sealed child state;
- source coverage is resolved through SourceClaim -> SourceVersion when claim
  references are present, rather than trusting aggregate counters;
- declared observation constraints are either evaluated or rejected.
"""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from war_sim.contracts import (
    ClaimStatus,
    CommandRecord,
    EvaluationRecord,
    RunManifest,
    SCHEMA_CONTRACT_VERSION,
)
from war_sim.domain import UnitState
from war_sim.engine import (
    SimulationEvent,
    SimulationRunResult,
    SimulationScenario,
    UnitSnapshot,
    run_scenario,
)
from war_sim.store import (
    RunManifestStore,
    SourceClaimStore,
    SourceVersionStore,
    sha256_bytes,
)


class UnitObservation(BaseModel):
    """Historical observation or bounded comparison for one unit/step."""

    unit_id: str
    step: int
    expected_position: Optional[Tuple[float, float]] = None
    max_position_error_cells: float = 5.0
    personnel_range: Optional[Tuple[int, int]] = None
    expected_order: Optional[str] = None
    expected_status: Optional[str] = None
    source_claim_ids: List[str] = Field(default_factory=list)


class HistoricalObservationSet(BaseModel):
    """Versioned historical observation packet.

    ``total_claims_count`` and ``covered_claims_count`` are retained only for
    compatibility with older packets.  When observations reference concrete
    SourceClaim IDs, coverage is recomputed from the stores and these counters
    are ignored.
    """

    observation_set_version: str
    scenario_id: str
    calibration_steps: List[int] = Field(default_factory=list)
    holdout_steps: List[int] = Field(default_factory=list)
    observations: List[UnitObservation] = Field(default_factory=list)
    hard_constraints: List[Dict[str, Any]] = Field(default_factory=list)
    unsupported_assumptions: int = 0
    total_claims_count: int = 0
    covered_claims_count: int = 0


# ---------------------------------------------------------------------------
# Canonical hashing / source trace helpers
# ---------------------------------------------------------------------------


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def observation_packet_sha256(observations: HistoricalObservationSet) -> str:
    return sha256_bytes(_canonical_bytes(observations.model_dump()))


def _source_trace(
    observations: HistoricalObservationSet,
    claim_store: Optional[SourceClaimStore],
    version_store: Optional[SourceVersionStore],
) -> Tuple[float, List[Dict[str, Any]], List[str]]:
    claim_ids = sorted({cid for obs in observations.observations for cid in obs.source_claim_ids})

    # A packet with no claim references has no per-observation source links to
    # resolve.  Preserve legacy aggregate coverage only for these old packets;
    # it is never trusted once concrete SourceClaim IDs are declared.
    if not claim_ids:
        legacy_coverage = (
            round(observations.covered_claims_count / observations.total_claims_count, 4)
            if observations.total_claims_count > 0
            else 1.0
        )
        return legacy_coverage, [], []

    traces: List[Dict[str, Any]] = []
    unresolved: List[str] = []
    resolved_count = 0

    for cid in claim_ids:
        claim = claim_store.latest(cid) if claim_store is not None else None
        source_version = (
            version_store.resolve_claim(claim)
            if claim is not None and version_store is not None
            else None
        )
        resolved = bool(
            claim is not None
            and claim.status == ClaimStatus.REVIEWED_CLAIM
            and claim.source_version_id != "UNKNOWN"
            and claim.locator.strip()
            and claim.locator.strip().upper() != "UNKNOWN"
            and source_version is not None
            and source_version.verification_state == "reviewed"
        )
        if resolved:
            resolved_count += 1
        else:
            unresolved.append(cid)
        traces.append(
            {
                "claim_id": cid,
                "resolved": resolved,
                "status": claim.status.value if claim is not None else "unregistered",
                "source_version_id": claim.source_version_id if claim is not None else "UNKNOWN",
                "locator": claim.locator if claim is not None else "UNKNOWN",
                "source_version_locator": source_version.locator if source_version is not None else "UNKNOWN",
                "verification_state": source_version.verification_state if source_version is not None else "unverified",
            }
        )

    return round(resolved_count / len(claim_ids), 4), traces, unresolved


def write_observation_packet_artifact(
    path: str | Path,
    observations: HistoricalObservationSet,
    *,
    claim_store: Optional[SourceClaimStore] = None,
    version_store: Optional[SourceVersionStore] = None,
    reviewer: str = "UNASSIGNED",
) -> Dict[str, Any]:
    """Write a versioned, hashed observation packet + resolved source trace.

    UNKNOWN and conflicting/unreviewed claims are retained as unresolved rather
    than promoted.  Existing different content is rejected.
    """
    coverage, traces, unresolved = _source_trace(observations, claim_store, version_store)
    payload: Dict[str, Any] = {
        "artifact_version": "s3.observation_packet.v1",
        "observation_set_version": observations.observation_set_version,
        "observation_packet_sha256": observation_packet_sha256(observations),
        "reviewer": reviewer,
        "source_coverage": coverage,
        "unresolved_claim_ids": unresolved,
        "source_trace": traces,
        "observations": observations.model_dump(),
    }
    payload["artifact_sha256"] = sha256_bytes(_canonical_bytes(payload))
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if out.exists():
        existing = json.loads(out.read_text(encoding="utf-8"))
        if existing != payload:
            raise ValueError(f"observation packet artifact collision at {out}")
        return payload
    out.write_text(encoded, encoding="utf-8")
    return payload


# ---------------------------------------------------------------------------
# Evaluation / constraints
# ---------------------------------------------------------------------------


def _status_matches(unit: UnitState, expected: str) -> bool:
    if expected == "surrendered":
        return bool(getattr(unit, "surrendered", False))
    if expected == "routed":
        # casualties_routed counts individual personnel assigned to the
        # routed/dispersed casualty partition; it does not mean that the
        # surviving formation itself has routed. Unit-level rout requires
        # an actual retreat state or morale collapse.
        return bool(unit.current_order == "retreat" or unit.morale < 0.4)
    if expected == "active":
        return bool(
            unit.personnel_scenario > 0
            and not getattr(unit, "surrendered", False)
            and unit.current_order != "retreat"
        )
    raise ValueError(f"unsupported expected_status: {expected}")


def _evaluate_declared_constraint(
    constraint: Dict[str, Any],
    step_units: Dict[int, Dict[str, UnitState]],
    target_steps: set[int],
) -> Optional[str]:
    ctype = constraint.get("type")
    supported = {
        "unit_order_equals",
        "unit_status_equals",
        "unit_personnel_range",
        "unit_position_radius",
    }
    if ctype not in supported:
        raise ValueError(f"unsupported hard constraint type: {ctype!r}")

    try:
        step = int(constraint["step"])
        unit_id = str(constraint["unit_id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid {ctype} constraint: step and unit_id are required") from exc

    if step not in target_steps:
        return None
    unit = step_units.get(step, {}).get(unit_id)
    if unit is None:
        return f"Hard constraint {ctype}: unit {unit_id} missing at step {step}"

    if ctype == "unit_order_equals":
        expected = str(constraint.get("value", constraint.get("expected_order", "")))
        if not expected:
            raise ValueError("unit_order_equals requires value/expected_order")
        if unit.current_order != expected:
            return f"Hard constraint order mismatch for {unit_id} at step {step}: {unit.current_order} != {expected}"
        return None

    if ctype == "unit_status_equals":
        expected = str(constraint.get("value", constraint.get("expected_status", "")))
        if not expected:
            raise ValueError("unit_status_equals requires value/expected_status")
        if not _status_matches(unit, expected):
            return f"Hard constraint status mismatch for {unit_id} at step {step}: expected {expected}"
        return None

    if ctype == "unit_personnel_range":
        if "min" not in constraint or "max" not in constraint:
            raise ValueError("unit_personnel_range requires min and max")
        lo, hi = int(constraint["min"]), int(constraint["max"])
        if lo > hi:
            raise ValueError("unit_personnel_range min exceeds max")
        if not lo <= unit.personnel_scenario <= hi:
            return f"Hard constraint personnel {unit.personnel_scenario} outside [{lo}, {hi}] for {unit_id} at step {step}"
        return None

    if ctype == "unit_position_radius":
        for key in ("x", "y", "max_error_cells"):
            if key not in constraint:
                raise ValueError(f"unit_position_radius requires {key}")
        dx = unit.position_x - float(constraint["x"])
        dy = unit.position_y - float(constraint["y"])
        dist = (dx * dx + dy * dy) ** 0.5
        limit = float(constraint["max_error_cells"])
        if dist > limit:
            return f"Hard constraint position error {dist:.2f} exceeds {limit} for {unit_id} at step {step}"
        return None

    raise AssertionError("unreachable")


def evaluate_run_against_observations(
    run_result: SimulationRunResult,
    observations: HistoricalObservationSet,
    run_manifest_ref: str,
    evaluation_id: str,
    in_sample: bool = True,
    *,
    claim_store: Optional[SourceClaimStore] = None,
    version_store: Optional[SourceVersionStore] = None,
) -> EvaluationRecord:
    """Compare one run with either calibration OR held-out observations."""
    target_steps = set(observations.calibration_steps if in_sample else observations.holdout_steps)

    step_units: Dict[int, Dict[str, UnitState]] = {
        sn.step: {u.unit_id: u for u in sn.units} for sn in run_result.unit_snapshots
    }
    if not step_units:
        step_units[run_result.completed_steps] = {u.unit_id: u for u in run_result.final_units}

    position_residuals: List[float] = []
    personnel_residuals: List[float] = []
    hard_violations: List[str] = []
    evaluated_observation_count = 0

    for obs in observations.observations:
        if obs.step not in target_steps:
            continue
        evaluated_observation_count += 1
        unit = step_units.get(obs.step, {}).get(obs.unit_id)
        if unit is None:
            hard_violations.append(f"Unit {obs.unit_id} missing at step {obs.step}")
            continue

        if obs.expected_position is not None:
            dx = unit.position_x - obs.expected_position[0]
            dy = unit.position_y - obs.expected_position[1]
            dist = (dx * dx + dy * dy) ** 0.5
            position_residuals.append(dist)
            if dist > obs.max_position_error_cells:
                hard_violations.append(
                    f"Position error {dist:.2f} exceeds threshold {obs.max_position_error_cells} "
                    f"for {obs.unit_id} at step {obs.step}"
                )

        if obs.personnel_range is not None:
            p_min, p_max = obs.personnel_range
            current = unit.personnel_scenario
            if current < p_min:
                personnel_residuals.append(float(p_min - current))
                hard_violations.append(
                    f"Personnel {current} below historical lower bound {p_min} for {obs.unit_id} at step {obs.step}"
                )
            elif current > p_max:
                personnel_residuals.append(float(current - p_max))
                hard_violations.append(
                    f"Personnel {current} above historical upper bound {p_max} for {obs.unit_id} at step {obs.step}"
                )
            else:
                personnel_residuals.append(0.0)

        if obs.expected_order is not None and unit.current_order != obs.expected_order:
            hard_violations.append(
                f"Expected order {obs.expected_order} not met for {obs.unit_id} at step {obs.step}; "
                f"actual={unit.current_order}"
            )

        if obs.expected_status is not None and not _status_matches(unit, obs.expected_status):
            hard_violations.append(
                f"Expected status {obs.expected_status} not met for {obs.unit_id} at step {obs.step}"
            )

    for constraint in observations.hard_constraints:
        violation = _evaluate_declared_constraint(constraint, step_units, target_steps)
        if violation is not None:
            hard_violations.append(violation)

    mean_pos_res = round(sum(position_residuals) / max(1, len(position_residuals)), 4)
    mean_p_res = round(sum(personnel_residuals) / max(1, len(personnel_residuals)), 2)
    coverage, _traces, _unresolved = _source_trace(observations, claim_store, version_store)

    return EvaluationRecord(
        evaluation_id=evaluation_id,
        observation_set_version=observations.observation_set_version,
        run_manifest_ref=run_manifest_ref,
        held_out_steps=list(observations.holdout_steps) if in_sample else [],
        component_residuals={
            "mean_position_error_cells": mean_pos_res,
            "mean_personnel_boundary_error": mean_p_res,
            "evaluated_observations_count": float(evaluated_observation_count),
        },
        hard_constraint_violations=hard_violations,
        source_coverage=coverage,
        unsupported_assumptions=observations.unsupported_assumptions,
        in_sample=in_sample,
    )


def write_residual_uncertainty_report(
    path: str | Path,
    *,
    run_result: SimulationRunResult,
    observations: HistoricalObservationSet,
    evaluation_record: EvaluationRecord,
    claim_store: Optional[SourceClaimStore] = None,
    version_store: Optional[SourceVersionStore] = None,
    reviewer: str = "UNASSIGNED",
) -> Dict[str, Any]:
    """Persist a hashed residual/uncertainty report bound to run + obs packet."""
    coverage, traces, unresolved = _source_trace(observations, claim_store, version_store)
    payload: Dict[str, Any] = {
        "artifact_version": "s3.residual_uncertainty.v1",
        "run_id": run_result.run_id,
        "run_hash": run_result.run_hash,
        "observation_set_version": observations.observation_set_version,
        "observation_packet_sha256": observation_packet_sha256(observations),
        "evaluation_id": evaluation_record.evaluation_id,
        "in_sample": evaluation_record.in_sample,
        "component_residuals": evaluation_record.component_residuals,
        "hard_constraint_violations": evaluation_record.hard_constraint_violations,
        "source_coverage": coverage,
        "source_trace": traces,
        "unresolved_claim_ids": unresolved,
        "unsupported_assumptions": observations.unsupported_assumptions,
        "reviewer": reviewer,
        "interpretation_note": evaluation_record.interpretation_note,
    }
    payload["artifact_sha256"] = sha256_bytes(_canonical_bytes(payload))
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        existing = json.loads(out.read_text(encoding="utf-8"))
        if existing != payload:
            raise ValueError(f"residual/uncertainty artifact collision at {out}")
        return payload
    out.write_text(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return payload


# ---------------------------------------------------------------------------
# Calibration-only sweep + sealed holdout
# ---------------------------------------------------------------------------


@dataclass
class SweepCandidateResult:
    parameter_values: Dict[str, Any]
    run_id: str
    run_hash: str
    calibration_eval: EvaluationRecord


def execute_parameter_sweep(
    base_scenario: SimulationScenario,
    parameter_grid: Dict[str, List[Any]],
    observation_set: HistoricalObservationSet,
    store: Optional[RunManifestStore] = None,
) -> List[SweepCandidateResult]:
    """Run a CALIBRATION-ONLY sweep.  Holdout data is not accessed here."""
    keys = list(parameter_grid.keys())
    value_combinations = list(itertools.product(*[parameter_grid[k] for k in keys]))
    results: List[SweepCandidateResult] = []

    for idx, combo in enumerate(value_combinations):
        param_dict = dict(zip(keys, combo))
        scenario_data = base_scenario.model_dump()
        for key, value in param_dict.items():
            if key == "dt_days":
                scenario_data["dt_days"] = float(value)
            elif key == "seed":
                scenario_data["seed"] = int(value)
            elif key.startswith("unit:"):
                _, unit_id, attr = key.split(":")
                for unit in scenario_data["units"]:
                    if unit["unit_id"] == unit_id:
                        unit[attr] = value
            elif key.startswith("grid:"):
                _, grid_key = key.split(":")
                if scenario_data.get("grid"):
                    scenario_data["grid"][grid_key] = value
            else:
                raise ValueError(f"unsupported sweep parameter: {key}")

        scenario_data["scenario_id"] = f"{base_scenario.scenario_id}-SWEEP-{idx:03d}"
        candidate = SimulationScenario(**scenario_data)
        run_result = run_scenario(candidate)
        manifest_ref = run_result.run_id

        if store is not None:
            grid = candidate.grid or {}
            map_version = grid.get("map_version", "synthetic-grid-v1") if grid else "synthetic-grid-v1"
            manifest, _ = store.save_run(
                run_id=run_result.run_id,
                scenario_data=candidate.model_dump(),
                events_data=[event.model_dump() for event in run_result.events],
                final_units_data=[unit.model_dump() for unit in run_result.final_units],
                snapshots_data=[snapshot.model_dump() for snapshot in run_result.unit_snapshots],
                map_version=map_version,
                model_version="0.3.0",
                stochastic_policy=f"seeded:{candidate.seed}",
            )
            manifest_ref = manifest.run_id

        calibration_eval = evaluate_run_against_observations(
            run_result=run_result,
            observations=observation_set,
            run_manifest_ref=manifest_ref,
            evaluation_id=f"EVAL-CAL-{manifest_ref}",
            in_sample=True,
        )
        results.append(
            SweepCandidateResult(
                parameter_values=param_dict,
                run_id=run_result.run_id,
                run_hash=run_result.run_hash,
                calibration_eval=calibration_eval,
            )
        )
    return results


def freeze_sweep_candidate(
    candidate: SweepCandidateResult,
    observations: HistoricalObservationSet,
    output_path: str | Path,
    *,
    reviewer: str,
    selection_reason: str,
) -> Dict[str, Any]:
    """Durably freeze a calibration-selected candidate before holdout access."""
    payload: Dict[str, Any] = {
        "receipt_version": "s3.calibration_freeze.v1",
        "observation_set_version": observations.observation_set_version,
        "observation_packet_sha256": observation_packet_sha256(observations),
        "parameter_values": candidate.parameter_values,
        "run_id": candidate.run_id,
        "run_hash": candidate.run_hash,
        "calibration_evaluation_id": candidate.calibration_eval.evaluation_id,
        "calibration_evaluation_sha256": sha256_bytes(_canonical_bytes(candidate.calibration_eval.model_dump())),
        "reviewer": reviewer,
        "selection_reason": selection_reason,
    }
    payload["freeze_sha256"] = sha256_bytes(_canonical_bytes(payload))
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        existing = json.loads(out.read_text(encoding="utf-8"))
        if existing != payload:
            raise ValueError(f"candidate freeze receipt collision at {out}")
        return payload
    out.write_text(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return payload


def evaluate_frozen_candidate_holdout(
    run_result: SimulationRunResult,
    observations: HistoricalObservationSet,
    freeze_receipt_path: str | Path,
    output_path: str | Path,
    *,
    claim_store: Optional[SourceClaimStore] = None,
    version_store: Optional[SourceVersionStore] = None,
) -> EvaluationRecord:
    """Perform the one-time holdout evaluation only after a durable freeze."""
    receipt = json.loads(Path(freeze_receipt_path).read_text(encoding="utf-8"))
    expected_hash = receipt.get("freeze_sha256")
    unhashed = {k: v for k, v in receipt.items() if k != "freeze_sha256"}
    if not expected_hash or sha256_bytes(_canonical_bytes(unhashed)) != expected_hash:
        raise ValueError("candidate freeze receipt digest mismatch")
    if receipt.get("run_id") != run_result.run_id or receipt.get("run_hash") != run_result.run_hash:
        raise ValueError("frozen candidate identity does not match supplied run")
    if receipt.get("observation_packet_sha256") != observation_packet_sha256(observations):
        raise ValueError("observation packet changed after calibration freeze")

    out = Path(output_path)
    if out.exists():
        raise ValueError(f"holdout evaluation already exists at {out}; one-time holdout is sealed")

    record = evaluate_run_against_observations(
        run_result=run_result,
        observations=observations,
        run_manifest_ref=run_result.run_id,
        evaluation_id=f"EVAL-HOLD-FROZEN-{run_result.run_id}",
        in_sample=False,
        claim_store=claim_store,
        version_store=version_store,
    )
    artifact = {
        "artifact_version": "s3.holdout.v1",
        "freeze_sha256": expected_hash,
        "run_id": run_result.run_id,
        "run_hash": run_result.run_hash,
        "observation_packet_sha256": observation_packet_sha256(observations),
        "evaluation": record.model_dump(),
    }
    artifact["artifact_sha256"] = sha256_bytes(_canonical_bytes(artifact))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(artifact, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return record


# ---------------------------------------------------------------------------
# Persisted parent / exact IF replay
# ---------------------------------------------------------------------------


def load_persisted_run_result(store: RunManifestStore, run_id: str) -> SimulationRunResult:
    """Load a SimulationRunResult only after canonical digest verification."""
    store.verify_run(run_id, fail_closed=True)
    manifest = store.get(run_id)
    if manifest is None:
        raise KeyError(run_id)
    package = store.export_package(run_id)
    snapshots = [UnitSnapshot(**raw) for raw in package.get("snapshots", [])]
    completed_steps = max(
        [snapshot.step for snapshot in snapshots]
        + [int(event.get("step", 0)) for event in package.get("events", [])]
        + [0]
    )
    return SimulationRunResult(
        run_id=run_id,
        scenario_id=package["scenario"]["scenario_id"],
        completed_steps=completed_steps,
        final_units=[UnitState(**raw) for raw in package["final_state"]],
        events=[SimulationEvent(**raw) for raw in package["events"]],
        run_hash=manifest.event_stream_sha256,
        unit_snapshots=snapshots,
    )


def load_persisted_scenario(store: RunManifestStore, run_id: str) -> SimulationScenario:
    store.verify_run(run_id, fail_closed=True)
    package = store.export_package(run_id)
    return SimulationScenario(**package["scenario"])


def _verify_parent_result_matches_store(
    parent_scenario: SimulationScenario,
    parent_run_result: SimulationRunResult,
    store: RunManifestStore,
) -> RunManifest:
    manifest = store.get(parent_run_result.run_id)
    if manifest is None:
        raise ValueError(f"parent run {parent_run_result.run_id} is not persisted")
    store.verify_run(parent_run_result.run_id, fail_closed=True)

    scenario_bytes = json.dumps(
        parent_scenario.model_dump(), indent=2, sort_keys=True, ensure_ascii=False
    ).encode("utf-8") + b"\n"
    event_bytes = json.dumps(
        [event.model_dump() for event in parent_run_result.events],
        indent=2,
        sort_keys=True,
        ensure_ascii=False,
    ).encode("utf-8") + b"\n"
    final_bytes = json.dumps(
        [unit.model_dump() for unit in parent_run_result.final_units],
        indent=2,
        sort_keys=True,
        ensure_ascii=False,
    ).encode("utf-8") + b"\n"
    snapshot_bytes = json.dumps(
        [snapshot.model_dump() for snapshot in parent_run_result.unit_snapshots],
        indent=2,
        sort_keys=True,
        ensure_ascii=False,
    ).encode("utf-8") + b"\n"

    checks = store.verify_digests(
        parent_run_result.run_id,
        event_bytes,
        final_bytes,
        snapshots_bytes=snapshot_bytes,
        scenario_bytes=scenario_bytes,
    )
    if not all(checks.values()):
        raise ValueError(f"parent run result does not match persisted canonical state: {checks}")
    return manifest


def _manifest_state_identity(manifest: RunManifest) -> Tuple[str, str, str, Optional[str]]:
    return (
        manifest.scenario_hash,
        manifest.event_stream_sha256,
        manifest.final_state_sha256,
        manifest.snapshots_sha256,
    )


def fork_counterfactual_run(
    parent_scenario: SimulationScenario,
    parent_run_result: SimulationRunResult,
    fork_at_step: int,
    command_records: List[CommandRecord],
    store: Optional[RunManifestStore] = None,
) -> Tuple[SimulationRunResult, RunManifest]:
    """Fork only from a persisted, verified immutable parent run."""
    if store is None:
        raise ValueError("S3 IF branching requires a persisted parent RunManifestStore")
    parent_manifest_before = _verify_parent_result_matches_store(parent_scenario, parent_run_result, store)

    if fork_at_step < 1 or fork_at_step > parent_scenario.max_steps:
        raise ValueError(f"fork_at_step {fork_at_step} out of bounds [1, {parent_scenario.max_steps}]")
    parent_snapshot = next(
        (snapshot for snapshot in parent_run_result.unit_snapshots if snapshot.step == fork_at_step),
        None,
    )
    if parent_snapshot is None:
        raise ValueError(f"No unit snapshot available at fork step {fork_at_step} in parent run")

    forked_units = [unit.model_copy(deep=True) for unit in parent_snapshot.units]
    unit_map = {unit.unit_id: unit for unit in forked_units}

    # Replay order is semantic.  Duplicate replay_order values are ambiguous and
    # rejected rather than relying on caller/list ordering.
    replay_orders = [command.replay_order for command in command_records]
    if len(replay_orders) != len(set(replay_orders)):
        raise ValueError("command_log contains duplicate replay_order values")

    validated_commands: List[CommandRecord] = []
    for command in sorted(command_records, key=lambda record: record.replay_order):
        command_copy = command.model_copy(deep=True)
        if command.declared_time_step != fork_at_step:
            command_copy.validation_result = "rejected:wrong_step"
            validated_commands.append(command_copy)
            continue

        any_missing = False
        for unit_id in command.selected_units:
            unit = unit_map.get(unit_id)
            if unit is None:
                any_missing = True
                continue
            if command.action == "retreat":
                unit.current_order = "retreat"
                unit.order_target = None
            elif command.action == "hold":
                unit.current_order = "hold"
                unit.order_target = None
            elif command.action == "attack":
                unit.current_order = "attack"
                target = command.parameters.get("target")
                if target:
                    unit.order_target = target
            elif command.action == "move":
                unit.current_order = "march"
                target = command.parameters.get("target")
                if target:
                    unit.order_target = target
        command_copy.validation_result = "rejected:unit_not_found" if any_missing else "valid"
        validated_commands.append(command_copy)

    child_scenario_id = f"{parent_scenario.scenario_id}-IF-STEP{fork_at_step}"
    child_scenario = SimulationScenario(
        scenario_id=child_scenario_id,
        name=f"IF Branch of {parent_scenario.name} at Step {fork_at_step}",
        units=forked_units,
        max_steps=max(1, parent_scenario.max_steps - fork_at_step),
        seed=parent_scenario.seed + fork_at_step * 100,
        if_rules=copy.deepcopy(parent_scenario.if_rules),
        grid=copy.deepcopy(parent_scenario.grid),
        dt_days=parent_scenario.dt_days,
    )
    child_run = run_scenario(child_scenario)

    parent_events = [event.model_copy(deep=True) for event in parent_run_result.events if event.step <= fork_at_step]
    fork_event = SimulationEvent(
        step=fork_at_step,
        event_type="counterfactual_fork",
        description=f"Counterfactual IF branch created from {parent_run_result.run_id} at step {fork_at_step}",
        payload={
            "parent_run_id": parent_run_result.run_id,
            "fork_at_step": fork_at_step,
            "commands": [command.model_dump() for command in validated_commands],
        },
    )
    shifted_events: List[SimulationEvent] = []
    for event in child_run.events:
        shifted = event.model_copy(deep=True)
        shifted.step = fork_at_step + event.step
        shifted_events.append(shifted)
    total_events = parent_events + [fork_event] + shifted_events

    parent_snapshots = [
        snapshot.model_copy(deep=True)
        for snapshot in parent_run_result.unit_snapshots
        if snapshot.step <= fork_at_step
    ]
    shifted_snapshots: List[UnitSnapshot] = []
    for snapshot in child_run.unit_snapshots:
        shifted = snapshot.model_copy(deep=True)
        shifted.step = fork_at_step + snapshot.step
        shifted_snapshots.append(shifted)
    total_snapshots = parent_snapshots + shifted_snapshots

    events_dump = json.dumps([event.model_dump() for event in total_events], sort_keys=True)
    branch_hash = hashlib.sha256(events_dump.encode("utf-8")).hexdigest()
    branch_run_id = f"RUN-{child_scenario_id}-{branch_hash[:12]}"
    final_result = SimulationRunResult(
        run_id=branch_run_id,
        scenario_id=child_scenario_id,
        completed_steps=fork_at_step + child_run.completed_steps,
        final_units=child_run.final_units,
        events=total_events,
        run_hash=branch_hash,
        unit_snapshots=total_snapshots,
    )

    grid = parent_scenario.grid or {}
    map_version = grid.get("map_version", "synthetic-grid-v1") if grid else "synthetic-grid-v1"
    manifest, _ = store.save_run(
        run_id=final_result.run_id,
        scenario_data=child_scenario.model_dump(),
        events_data=[event.model_dump() for event in final_result.events],
        final_units_data=[unit.model_dump() for unit in final_result.final_units],
        snapshots_data=[snapshot.model_dump() for snapshot in final_result.unit_snapshots],
        map_version=map_version,
        model_version="0.3.0",
        rules_version=SCHEMA_CONTRACT_VERSION,
        command_log=validated_commands,
        parent_run_id=parent_run_result.run_id,
        fork_at_step=fork_at_step,
        stochastic_policy=f"seeded:{child_scenario.seed}",
    )

    # Prove branching did not mutate the accepted parent.
    store.verify_run(parent_run_result.run_id, fail_closed=True)
    parent_manifest_after = store.get(parent_run_result.run_id)
    if parent_manifest_after is None or parent_manifest_after.model_dump() != parent_manifest_before.model_dump():
        raise ValueError("parent manifest changed during counterfactual fork")
    return final_result, manifest


def replay_counterfactual_from_manifest(
    child_run_id: str,
    store: RunManifestStore,
) -> Tuple[SimulationRunResult, RunManifest]:
    """Replay a sealed child command log from its persisted parent decision state.

    The replay must reproduce the same scenario/event/final/snapshot digests.
    """
    accepted_child = store.get(child_run_id)
    if accepted_child is None:
        raise KeyError(child_run_id)
    if accepted_child.parent_run_id is None or accepted_child.fork_at_step is None:
        raise ValueError(f"run {child_run_id} is not an IF branch manifest")

    parent = load_persisted_run_result(store, accepted_child.parent_run_id)
    parent_scenario = load_persisted_scenario(store, accepted_child.parent_run_id)
    replay_result, replay_manifest = fork_counterfactual_run(
        parent_scenario=parent_scenario,
        parent_run_result=parent,
        fork_at_step=accepted_child.fork_at_step,
        command_records=[command.model_copy(deep=True) for command in accepted_child.command_log],
        store=store,
    )
    if replay_result.run_id != child_run_id or _manifest_state_identity(replay_manifest) != _manifest_state_identity(accepted_child):
        raise ValueError("exact command replay failed complete-state identity check")
    return replay_result, replay_manifest
