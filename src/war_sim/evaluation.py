"""S3: Historical reconstruction evaluation, parameter sweep, and counterfactual IF branching.

Implements Stage 3 requirements per order WAR-SIM-SYSTEM-P0-20260908-v1:
- Calibration vs. Holdout Evaluation: evaluate simulation trajectory against observation set.
- Component residual calculation (positions, casualties, timings).
- Hard constraint violation checks.
- Structured Parameter Sweep (grid/sweep over candidate parameter ranges).
- Immutable Counterfactual IF branching with parent run provenance link (parent_run_id, fork_at_step).
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from pydantic import BaseModel, Field

from war_sim.contracts import (
    CommandRecord,
    EvaluationRecord,
    RunManifest,
    ScenarioRecord,
    SourceClaim,
    SCHEMA_CONTRACT_VERSION,
)
from war_sim.domain import UnitState
from war_sim.engine import (
    SimulationEvent,
    SimulationRunResult,
    SimulationScenario,
    run_scenario,
    run_scenario_and_store,
)
from war_sim.store import RunManifestStore, sha256_bytes


class UnitObservation(BaseModel):
    """Historical observation or bound for a unit at a given step."""
    unit_id: str
    step: int
    expected_position: Optional[Tuple[float, float]] = None
    max_position_error_cells: float = 5.0
    personnel_range: Optional[Tuple[int, int]] = None
    expected_order: Optional[str] = None
    expected_status: Optional[str] = None  # e.g., "routed", "surrendered", "active"
    source_claim_ids: List[str] = Field(default_factory=list)


class HistoricalObservationSet(BaseModel):
    """Observation packet for a battle scenario."""
    observation_set_version: str
    scenario_id: str
    calibration_steps: List[int] = Field(default_factory=list)
    holdout_steps: List[int] = Field(default_factory=list)
    observations: List[UnitObservation] = Field(default_factory=list)
    hard_constraints: List[Dict[str, Any]] = Field(default_factory=list)
    unsupported_assumptions: int = 0
    total_claims_count: int = 0
    covered_claims_count: int = 0


def evaluate_run_against_observations(
    run_result: SimulationRunResult,
    observations: HistoricalObservationSet,
    run_manifest_ref: str,
    evaluation_id: str,
    in_sample: bool = True,
) -> EvaluationRecord:
    """Compare a simulation run against historical observations.
    
    Distinguishes calibration steps (in_sample=True) from holdout steps (in_sample=False).
    Calculates component residuals and detects hard constraint violations without circular fitting.
    """
    target_steps = set(observations.calibration_steps if in_sample else observations.holdout_steps)
    
    # Map step -> snapshot units
    step_units: Dict[int, Dict[str, UnitState]] = {}
    for sn in run_result.unit_snapshots:
        step_units[sn.step] = {u.unit_id: u for u in sn.units}
    
    # If no snapshots, fallback to final step
    if not step_units:
        step_units[run_result.completed_steps] = {u.unit_id: u for u in run_result.final_units}

    position_residuals: List[float] = []
    personnel_residuals: List[float] = []
    hard_violations: List[str] = []

    for obs in observations.observations:
        if obs.step not in target_steps:
            continue
        
        step_u = step_units.get(obs.step, {})
        u = step_u.get(obs.unit_id)
        if u is None:
            hard_violations.append(f"Unit {obs.unit_id} missing at step {obs.step}")
            continue

        # Position residual
        if obs.expected_position is not None:
            dx = u.position_x - obs.expected_position[0]
            dy = u.position_y - obs.expected_position[1]
            dist = (dx * dx + dy * dy) ** 0.5
            position_residuals.append(dist)
            if dist > obs.max_position_error_cells:
                hard_violations.append(
                    f"Position error {dist:.2f} exceeds threshold {obs.max_position_error_cells} for {obs.unit_id} at step {obs.step}"
                )

        # Personnel bounds residual
        if obs.personnel_range is not None:
            p_min, p_max = obs.personnel_range
            cur_p = u.personnel_scenario
            if cur_p < p_min:
                err = float(p_min - cur_p)
                personnel_residuals.append(err)
                hard_violations.append(
                    f"Personnel {cur_p} below historical lower bound {p_min} for {obs.unit_id} at step {obs.step}"
                )
            elif cur_p > p_max:
                err = float(cur_p - p_max)
                personnel_residuals.append(err)
                hard_violations.append(
                    f"Personnel {cur_p} above historical upper bound {p_max} for {obs.unit_id} at step {obs.step}"
                )
            else:
                personnel_residuals.append(0.0)

        # Status / Order check
        if obs.expected_status == "routed":
            if u.morale >= 0.4 and u.current_order != "retreat":
                hard_violations.append(f"Expected routed status not met for {obs.unit_id} at step {obs.step}")
        elif obs.expected_status == "surrendered":
            if not getattr(u, "surrendered", False):
                hard_violations.append(f"Expected surrender not met for {obs.unit_id} at step {obs.step}")

    mean_pos_res = round(sum(position_residuals) / max(1, len(position_residuals)), 4)
    mean_p_res = round(sum(personnel_residuals) / max(1, len(personnel_residuals)), 2)

    coverage = (
        round(observations.covered_claims_count / max(1, observations.total_claims_count), 4)
        if observations.total_claims_count > 0
        else 1.0
    )

    return EvaluationRecord(
        evaluation_id=evaluation_id,
        observation_set_version=observations.observation_set_version,
        run_manifest_ref=run_manifest_ref,
        held_out_steps=observations.holdout_steps if in_sample else [],
        component_residuals={
            "mean_position_error_cells": mean_pos_res,
            "mean_personnel_boundary_error": mean_p_res,
            "evaluated_observations_count": float(len(position_residuals) + len(personnel_residuals)),
        },
        hard_constraint_violations=hard_violations,
        source_coverage=coverage,
        unsupported_assumptions=observations.unsupported_assumptions,
        in_sample=in_sample,
    )


@dataclass
class SweepCandidateResult:
    parameter_values: Dict[str, Any]
    run_id: str
    run_hash: str
    calibration_eval: EvaluationRecord
    holdout_eval: EvaluationRecord


def execute_parameter_sweep(
    base_scenario: SimulationScenario,
    parameter_grid: Dict[str, List[Any]],
    observation_set: HistoricalObservationSet,
    store: Optional[RunManifestStore] = None,
) -> List[SweepCandidateResult]:
    """Execute a controlled grid search across simulation parameters.
    
    Evaluates each candidate run against both calibration (in_sample=True)
    and holdout (in_sample=False) sets independently.
    """
    import itertools

    keys = list(parameter_grid.keys())
    value_combinations = list(itertools.product(*[parameter_grid[k] for k in keys]))

    results: List[SweepCandidateResult] = []

    for idx, combo in enumerate(value_combinations):
        param_dict = dict(zip(keys, combo))
        
        # Clone base scenario deeply
        scen_dict = base_scenario.model_dump()
        
        # Apply parameters
        for k, val in param_dict.items():
            if k == "dt_days":
                scen_dict["dt_days"] = float(val)
            elif k == "seed":
                scen_dict["seed"] = int(val)
            elif k.startswith("unit:"):
                # e.g. "unit:UNIT-LIAO-KHITAN-MAIN:morale"
                _, uid, attr = k.split(":")
                for u in scen_dict["units"]:
                    if u["unit_id"] == uid:
                        u[attr] = val
            elif k.startswith("grid:"):
                _, gkey = k.split(":")
                if scen_dict.get("grid"):
                    scen_dict["grid"][gkey] = val

        scen_dict["scenario_id"] = f"{base_scenario.scenario_id}-SWEEP-{idx:03d}"
        candidate_scenario = SimulationScenario(**scen_dict)

        run_res = run_scenario(candidate_scenario)
        manifest_ref = run_res.run_id

        if store is not None:
            grid = candidate_scenario.grid or {}
            map_ver = grid.get("map_version", "synthetic-grid-v1") if grid else "synthetic-grid-v1"
            manifest, _ = store.save_run(
                run_id=run_res.run_id,
                scenario_data=candidate_scenario.model_dump(),
                events_data=[e.model_dump() for e in run_res.events],
                final_units_data=[u.model_dump() for u in run_res.final_units],
                snapshots_data=[s.model_dump() for s in run_res.unit_snapshots],
                map_version=map_ver,
                model_version="0.3.0",
                stochastic_policy=f"seeded:{candidate_scenario.seed}",
            )
            manifest_ref = manifest.run_id

        cal_eval = evaluate_run_against_observations(
            run_result=run_res,
            observations=observation_set,
            run_manifest_ref=manifest_ref,
            evaluation_id=f"EVAL-CAL-{manifest_ref}",
            in_sample=True,
        )

        hold_eval = evaluate_run_against_observations(
            run_result=run_res,
            observations=observation_set,
            run_manifest_ref=manifest_ref,
            evaluation_id=f"EVAL-HOLD-{manifest_ref}",
            in_sample=False,
        )

        results.append(
            SweepCandidateResult(
                parameter_values=param_dict,
                run_id=run_res.run_id,
                run_hash=run_res.run_hash,
                calibration_eval=cal_eval,
                holdout_eval=hold_eval,
            )
        )

    return results


def fork_counterfactual_run(
    parent_scenario: SimulationScenario,
    parent_run_result: SimulationRunResult,
    fork_at_step: int,
    command_records: List[CommandRecord],
    store: Optional[RunManifestStore] = None,
) -> Tuple[SimulationRunResult, RunManifest]:
    """Create an immutable counterfactual (IF) branch from a parent run at a specific step.
    
    Preserves parent run state up to `fork_at_step`, applies IF commands, and continues execution.
    The resulting RunManifest explicitly links `parent_run_id` and `fork_at_step`.
    """
    if fork_at_step < 1 or fork_at_step > parent_scenario.max_steps:
        raise ValueError(f"fork_at_step {fork_at_step} out of bounds [1, {parent_scenario.max_steps}]")

    # Find parent snapshot at fork_at_step
    parent_sn = next((sn for sn in parent_run_result.unit_snapshots if sn.step == fork_at_step), None)
    if parent_sn is None:
        raise ValueError(f"No unit snapshot available at fork step {fork_at_step} in parent run")

    # Deep copy units at fork
    forked_units = [u.model_copy(deep=True) for u in parent_sn.units]
    unit_map = {u.unit_id: u for u in forked_units}

    # Validate and apply command records
    validated_commands: List[CommandRecord] = []
    for cmd in sorted(command_records, key=lambda c: c.replay_order):
        if cmd.declared_time_step == fork_at_step:
            cmd_copy = cmd.model_copy()
            for uid in cmd.selected_units:
                if uid in unit_map:
                    u = unit_map[uid]
                    if cmd.action == "retreat":
                        u.current_order = "retreat"
                        u.order_target = None
                    elif cmd.action == "hold":
                        u.current_order = "hold"
                        u.order_target = None
                    elif cmd.action == "attack":
                        u.current_order = "attack"
                        tgt = cmd.parameters.get("target")
                        if tgt:
                            u.order_target = tgt
                    elif cmd.action == "move":
                        u.current_order = "march"
                        tgt = cmd.parameters.get("target")
                        if tgt:
                            u.order_target = tgt
                    cmd_copy.validation_result = "valid"
                else:
                    cmd_copy.validation_result = "rejected:unit_not_found"
            validated_commands.append(cmd_copy)
        else:
            validated_commands.append(cmd.model_copy())

    # Create child scenario
    child_scenario_id = f"{parent_scenario.scenario_id}-IF-STEP{fork_at_step}"
    remaining_steps = parent_scenario.max_steps - fork_at_step

    child_scenario = SimulationScenario(
        scenario_id=child_scenario_id,
        name=f"IF Branch of {parent_scenario.name} at Step {fork_at_step}",
        units=forked_units,
        max_steps=max(1, remaining_steps),
        seed=parent_scenario.seed + fork_at_step * 100,
        if_rules=copy.deepcopy(parent_scenario.if_rules),
        grid=copy.deepcopy(parent_scenario.grid),
        dt_days=parent_scenario.dt_days,
    )

    child_run = run_scenario(child_scenario)

    # Reconstruct whole timeline events & snapshots
    # 1. Events from parent before/at fork_at_step
    parent_events = [e.model_copy() for e in parent_run_result.events if e.step <= fork_at_step]
    
    # 2. Command event
    fork_event = SimulationEvent(
        step=fork_at_step,
        event_type="counterfactual_fork",
        description=f"Counterfactual IF branch created from {parent_run_result.run_id} at step {fork_at_step}",
        payload={
            "parent_run_id": parent_run_result.run_id,
            "fork_at_step": fork_at_step,
            "commands": [c.model_dump() for c in validated_commands],
        },
    )
    
    # 3. Shifted child events
    shifted_child_events: List[SimulationEvent] = []
    for e in child_run.events:
        shifted_e = e.model_copy()
        shifted_e.step = fork_at_step + e.step
        shifted_child_events.append(shifted_e)

    total_events = parent_events + [fork_event] + shifted_child_events

    # Snapshots
    parent_snapshots = [s.model_copy(deep=True) for s in parent_run_result.unit_snapshots if s.step <= fork_at_step]
    shifted_snapshots: List[Any] = []
    for sn in child_run.unit_snapshots:
        shifted_sn = sn.model_copy(deep=True)
        shifted_sn.step = fork_at_step + sn.step
        shifted_snapshots.append(shifted_sn)
    total_snapshots = parent_snapshots + shifted_snapshots

    # Unified RunResult
    events_dump = json.dumps([e.model_dump() for e in total_events], sort_keys=True)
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
    map_ver = grid.get("map_version", "synthetic-grid-v1") if grid else "synthetic-grid-v1"

    manifest_store = store or RunManifestStore("runs/contracts")
    manifest, _ = manifest_store.save_run(
        run_id=final_result.run_id,
        scenario_data=child_scenario.model_dump(),
        events_data=[e.model_dump() for e in final_result.events],
        final_units_data=[u.model_dump() for u in final_result.final_units],
        snapshots_data=[s.model_dump() for s in final_result.unit_snapshots],
        map_version=map_ver,
        model_version="0.3.0",
        rules_version=SCHEMA_CONTRACT_VERSION,
        command_log=validated_commands,
        parent_run_id=parent_run_result.run_id,
        fork_at_step=fork_at_step,
    )

    return final_result, manifest
