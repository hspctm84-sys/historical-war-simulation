"""CLI for the Historical War Simulation Engine.

Provides five commands (per build plan Task E7 & E10):
  validate  — validate a scenario JSON file
  run       — run a scenario and save the result (supports --if rules)
  replay    — re-run a saved run and verify determinism
  inspect   — inspect run provenance (inputs, seed, hash)
  compare   — compare two runs (hash, unit states, events)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

from war_sim import __version__
from war_sim.domain import UnitState, MobilityClass
from war_sim.terrain import TerrainType
from war_sim.engine import (
    SimulationScenario,
    SimulationRunResult,
    SimulationEvent,
    run_scenario,
)
from war_sim.rules import parse_cli_if_rule


def _scenario_fingerprint(scenario: SimulationScenario) -> str:
    """SHA-256 fingerprint of the scenario's core state (units + rules).

    Preserve legacy/default ``dt_days == 1.0`` identities, while making
    non-default temporal integration part of scenario identity.
    """
    import hashlib as _hl
    identity = [
        [u.model_dump() for u in scenario.units],
        [r.model_dump() for r in scenario.if_rules],
        scenario.max_steps,
        scenario.seed,
        scenario.grid,
    ]
    if scenario.dt_days != 1.0:
        identity.append({"dt_days": scenario.dt_days})
    payload = json.dumps(identity, sort_keys=True)
    return _hl.sha256(payload.encode("utf-8")).hexdigest()[:12]


def _run_id_for(scenario: SimulationScenario) -> str:
    """Deterministic run ID derived from scenario_id + fingerprint."""
    import hashlib as _hl
    return f"RUN-{scenario.scenario_id}-{_scenario_fingerprint(scenario)}"


def _load_scenario(path: Path) -> SimulationScenario:
    """Load a scenario from a JSON file."""
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if "scenario_id" not in raw:
        raise ValueError(f"Scenario file missing 'scenario_id': {path}")
    if "units" not in raw:
        raise ValueError(f"Scenario file missing 'units': {path}")
    return SimulationScenario(**raw)


def _save_json(obj: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False),
        encoding="utf-8",
    )


def _load_json(path: Path) -> Dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _save_run_payload(payload: Dict, path: Path) -> None:
    """Never overwrite distinct inputs/states that share a legacy event-only ID."""
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False)
    try:
        with path.open("x", encoding="utf-8") as output:
            output.write(content)
    except FileExistsError:
        existing = _load_json(path)
        if existing != payload:
            # Normalize backward-compatible default dt_days
            norm_existing = json.loads(json.dumps(existing))
            norm_payload = json.loads(json.dumps(payload))
            if norm_existing.get("scenario", {}).get("dt_days") is None:
                norm_existing.setdefault("scenario", {})["dt_days"] = 1.0
            if norm_payload.get("scenario", {}).get("dt_days") is None:
                norm_payload.setdefault("scenario", {})["dt_days"] = 1.0
            if norm_existing != norm_payload:
                raise ValueError(f"Run identity collision at {path}; preserve the existing run and use a new scenario_id or output directory")


def _provenance_summary(run: SimulationRunResult) -> Dict[str, Any]:
    """Build a provenance summary for a run."""
    return {
        "engine_version": __version__,
        "run_id": run.run_id,
        "scenario_id": run.scenario_id,
        "run_hash": run.run_hash,
        "completed_steps": run.completed_steps,
        "event_count": len(run.events),
        "units": [
            {
                "unit_id": u.unit_id,
                "side": u.side,
                "personnel_scenario": u.personnel_scenario,
                "position": [u.position_x, u.position_y],
                "supply_level": u.supply_level,
                "fatigue": u.fatigue,
                "morale": u.morale,
                "cohesion": u.cohesion,
                "readiness": u.readiness,
                "provenance_ids": u.provenance_ids,
                "assumption_ids": u.assumption_ids,
            }
            for u in run.final_units
        ],
    }


def cmd_validate(args: argparse.Namespace) -> int:
    """Validate a scenario JSON file."""
    path = Path(args.scenario)
    if not path.exists():
        print(f"ERROR: scenario file not found: {path}", file=sys.stderr)
        return 1
    try:
        scenario = _load_scenario(path)
    except Exception as exc:
        print(f"ERROR: failed to parse scenario: {exc}", file=sys.stderr)
        return 1

    errors: List[str] = []
    if not scenario.scenario_id:
        errors.append("scenario_id is empty")
    if not scenario.units:
        errors.append("no units defined")
    if scenario.max_steps < 1:
        errors.append(f"max_steps={scenario.max_steps} < 1")
    if scenario.seed < 0:
        errors.append(f"seed={scenario.seed} < 0")

    seen_ids: set = set()
    for u in scenario.units:
        if not u.unit_id:
            errors.append("unit with empty unit_id")
        if u.unit_id in seen_ids:
            errors.append(f"duplicate unit_id: {u.unit_id}")
        seen_ids.add(u.unit_id)
        if u.personnel_scenario < 0:
            errors.append(f"{u.unit_id}: personnel_scenario < 0")
        if u.personnel_min > u.personnel_max:
            errors.append(f"{u.unit_id}: personnel_min > personnel_max")
        # Movement order sanity: attack/retreat with a unit target should reference an existing unit
        if u.order_target is not None:
            if u.current_order not in ("attack", "march", "retreat"):
                errors.append(f"{u.unit_id}: order_target set but current_order={u.current_order}")
            elif u.order_target not in seen_ids and u.order_target not in {x.unit_id for x in scenario.units}:
                errors.append(f"{u.unit_id}: order_target '{u.order_target}' not found in scenario units")

    if scenario.grid is not None:
        g = scenario.grid
        if not isinstance(g.get("width"), int) or not isinstance(g.get("height"), int):
            errors.append("grid requires integer 'width' and 'height'")
        else:
            rows = g.get("rows", [])
            if len(rows) != g.get("height", -1):
                errors.append(f"grid rows length {len(rows)} != height {g.get('height')}")
            elif any(len(r) != g.get("width", -1) for r in rows):
                errors.append("grid rows have inconsistent widths")
            else:
                valid = {t.value for t in TerrainType}
                for r in rows:
                    for c in r:
                        if c not in valid:
                            errors.append(f"grid cell '{c}' is not a valid TerrainType")
                            break

    if errors:
        print("VALIDATION FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    print(f"OK: scenario '{scenario.scenario_id}' is valid")
    print(f"  units: {len(scenario.units)}")
    print(f"  max_steps: {scenario.max_steps}")
    print(f"  seed: {scenario.seed}")
    print(f"  if_rules: {len(scenario.if_rules)}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    """Run a scenario and save the result."""
    path = Path(args.scenario)
    scenario = _load_scenario(path)

    # Ingest CLI --if rules
    if getattr(args, "if_rules", None):
        for idx, r_str in enumerate(args.if_rules, start=len(scenario.if_rules) + 1):
            rule_obj = parse_cli_if_rule(r_str, index=idx)
            scenario.if_rules.append(rule_obj)

    result = run_scenario(scenario)

    run_dir = Path(getattr(args, "runs_dir", None) or "runs")
    run_file = run_dir / f"{result.run_id}.json"
    run_payload = result.model_dump()
    run_payload["scenario"] = scenario.model_dump()
    _save_run_payload(run_payload, run_file)

    try:
        from war_sim.store import RunManifestStore
        contract_store = RunManifestStore(run_dir / "contracts")
        grid = scenario.grid or {}
        map_ver = grid.get("map_version", "synthetic-grid-v1") if grid else "synthetic-grid-v1"
        contract_store.save_run(
            run_id=result.run_id,
            scenario_data=scenario.model_dump(),
            events_data=[e.model_dump() for e in result.events],
            final_units_data=[u.model_dump() for u in result.final_units],
            snapshots_data=[s.model_dump() for s in result.unit_snapshots],
            map_version=map_ver,
            model_version=__version__,
            stochastic_policy=f"seeded:{scenario.seed}",
        )
    except Exception as exc:
        print(f"ERROR: failed to store canonical contract manifest (fail-closed): {exc}", file=sys.stderr)
        return 1

    print(f"RUN COMPLETE: {result.run_id}")
    print(f"  scenario: {result.scenario_id}")
    print(f"  steps: {result.completed_steps}")
    print(f"  events: {len(result.events)}")
    print(f"  run_hash: {result.run_hash}")
    print(f"  saved to: {run_file}")
    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    """Re-run a saved run and verify determinism."""
    run_path = Path(args.run_file)
    if not run_path.exists():
        print(f"ERROR: run file not found: {run_path}", file=sys.stderr)
        return 1
    raw = _load_json(run_path)
    if "scenario" not in raw:
        print(f"ERROR: run file missing embedded scenario: {run_path}", file=sys.stderr)
        return 1

    scenario = SimulationScenario(**raw["scenario"])
    original_result = SimulationRunResult(**raw)

    replay_result = run_scenario(scenario)
    stored = original_result.model_dump()
    replayed = replay_result.model_dump()
    # Older runs predate snapshots; verify every field that was actually saved.
    if "unit_snapshots" not in raw:
        stored.pop("unit_snapshots")
        replayed.pop("unit_snapshots")
    if replayed == stored:
        print(f"REPLAY OK: {original_result.run_id}")
        print(f"  hash match: {replay_result.run_hash}")
        return 0
    else:
        differing = [key for key in replayed if replayed[key] != stored[key]]
        print(f"REPLAY FAIL: result mismatch for {original_result.run_id}: {', '.join(differing)}", file=sys.stderr)
        print(f"  original: {original_result.run_hash}", file=sys.stderr)
        print(f"  replay:   {replay_result.run_hash}", file=sys.stderr)
        return 1


def cmd_inspect(args: argparse.Namespace) -> int:
    """Inspect run provenance."""
    run_path = Path(args.run_file)
    if not run_path.exists():
        print(f"ERROR: run file not found: {run_path}", file=sys.stderr)
        return 1
    raw = _load_json(run_path)
    run = SimulationRunResult(**raw)
    prov = _provenance_summary(run)

    print("PROVENANCE")
    print(f"  engine_version: {prov['engine_version']}")
    print(f"  run_id: {prov['run_id']}")
    print(f"  scenario_id: {prov['scenario_id']}")
    print(f"  run_hash: {prov['run_hash']}")
    print(f"  completed_steps: {prov['completed_steps']}")
    print(f"  event_count: {prov['event_count']}")
    print()
    print("  UNITS:")
    for u in prov["units"]:
        print(f"    {u['unit_id']} ({u['side']}): personnel={u['personnel_scenario']}, "
              f"pos=({u['position'][0]}, {u['position'][1]}), "
              f"supply={u['supply_level']:.2f}, fatigue={u['fatigue']:.2f}, "
              f"morale={u['morale']:.2f}, cohesion={u['cohesion']:.2f}")
        if u["provenance_ids"]:
            print(f"      provenance_ids: {u['provenance_ids']}")
        if u["assumption_ids"]:
            print(f"      assumption_ids: {u['assumption_ids']}")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    """Compare two run files."""
    path_a = Path(args.run_a)
    path_b = Path(args.run_b)
    for p in (path_a, path_b):
        if not p.exists():
            print(f"ERROR: run file not found: {p}", file=sys.stderr)
            return 1

    raw_a = _load_json(path_a)
    raw_b = _load_json(path_b)
    run_a = SimulationRunResult(**raw_a)
    run_b = SimulationRunResult(**raw_b)

    print("COMPARE")
    print(f"  run_a: {run_a.run_id}  hash={run_a.run_hash}")
    print(f"  run_b: {run_b.run_id}  hash={run_b.run_hash}")
    print()

    if run_a.run_hash == run_b.run_hash:
        print("  HASH: MATCH (identical runs)")
    else:
        print("  HASH: DIFFER")

    if run_a.completed_steps == run_b.completed_steps:
        print(f"  STEPS: MATCH ({run_a.completed_steps})")
    else:
        print(f"  STEPS: DIFFER ({run_a.completed_steps} vs {run_b.completed_steps})")

    if len(run_a.events) == len(run_b.events):
        print(f"  EVENTS: MATCH ({len(run_a.events)})")
    else:
        print(f"  EVENTS: DIFFER ({len(run_a.events)} vs {len(run_b.events)})")

    print("  FINAL UNITS:")
    units_a = {u.unit_id: u for u in run_a.final_units}
    units_b = {u.unit_id: u for u in run_b.final_units}
    all_ids = sorted(set(units_a) | set(units_b))
    for uid in all_ids:
        ua = units_a.get(uid)
        ub = units_b.get(uid)
        if ua is None:
            print(f"    {uid}: only in run_b (personnel={ub.personnel_scenario})")
        elif ub is None:
            print(f"    {uid}: only in run_a (personnel={ua.personnel_scenario})")
        else:
            if ua.personnel_scenario == ub.personnel_scenario:
                print(f"    {uid}: MATCH (personnel={ua.personnel_scenario})")
            else:
                print(f"    {uid}: DIFFER (personnel={ua.personnel_scenario} vs {ub.personnel_scenario})")
    return 0


def cmd_batch(args: argparse.Namespace) -> int:
    """Measure batch capacity across all scenarios."""
    import json as _json
    from pathlib import Path as _P
    from war_sim.batch import measure_batch, print_batch_summary

    scenarios_dir = _P(args.scenarios_dir) if args.scenarios_dir else None
    runs_dir = _P(args.runs_dir) if args.runs_dir else None

    report = measure_batch(
        scenarios_dir=scenarios_dir,
        runs_dir=runs_dir,
        verify_determinism=not args.no_determinism,
        verify_gis=not args.no_gis,
    )

    if args.json:
        print(_json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print_batch_summary(report)

    summary = report["batch_summary"]
    total = summary.get("total_scenarios", 0)
    ok = total > 0 and summary.get("successful") == total and summary.get("failed") == 0
    if not args.no_determinism:
        det = report.get("determinism", {})
        ok = ok and det.get("all_deterministic") is True and det.get("checked") == total
    if not args.no_gis:
        gis = report.get("gis_export", {})
        ok = ok and gis.get("all_ok") is True and gis.get("checked") == total
    return 0 if ok else 1


def cmd_summary(args: argparse.Namespace) -> int:
    """T14: run a scenario and emit the charter §5 battle_summary.json."""
    from war_sim.summary import build_battle_summary

    path = Path(args.scenario)
    raw = _load_json(path)
    scenario = _load_scenario(path)
    run = run_scenario(scenario)
    summary = build_battle_summary(scenario, run, source_note=str(raw.get("notes", "")))

    out = Path(args.output) if args.output else Path("battle_summaries") / f"{scenario.scenario_id}.json"
    _save_json(summary, out)
    outcome = summary["outcome"]
    print(f"BATTLE SUMMARY: {scenario.scenario_id}")
    print(f"  winner: {outcome['winner']} | loser: {outcome['loser']} | decisive: {outcome['decisive']}")
    for name, side in summary["sides"].items():
        print(f"  {name}: {side['personnel_initial']} -> {side['personnel_final']} "
              f"(loss {side['losses']}, {side['loss_rate']:.1%}, routed={side['routed']})")
    print(f"  saved to: {out}")
    return 0


def cmd_evaluate(args: argparse.Namespace) -> int:
    """S3: Evaluate a scenario run against historical observations (in-sample vs out-of-sample)."""
    from war_sim.batch import _build_scenario
    from war_sim.evaluation import (
        HistoricalObservationSet,
        UnitObservation,
        evaluate_run_against_observations,
    )

    path = Path(args.scenario)
    raw = _load_json(path)
    scenario = _build_scenario(raw)
    run_res = run_scenario(scenario)

    obs_path = Path(args.observations)
    obs_raw = _load_json(obs_path)
    obs_set = HistoricalObservationSet(**obs_raw)

    eval_rec = evaluate_run_against_observations(
        run_result=run_res,
        observations=obs_set,
        run_manifest_ref=run_res.run_id,
        evaluation_id=f"EVAL-{run_res.run_id}",
        in_sample=not args.holdout,
    )

    if args.json:
        print(json.dumps(eval_rec.model_dump(), indent=2, ensure_ascii=False))
    else:
        mode_str = "CALIBRATION (IN-SAMPLE)" if eval_rec.in_sample else "HOLDOUT (OUT-OF-SAMPLE)"
        print(f"EVALUATION: {eval_rec.evaluation_id} [{mode_str}]")
        print(f"  run_manifest_ref: {eval_rec.run_manifest_ref}")
        print(f"  observation_set_version: {eval_rec.observation_set_version}")
        print(f"  source_coverage: {eval_rec.source_coverage:.1%}")
        print(f"  unsupported_assumptions: {eval_rec.unsupported_assumptions}")
        print("  component_residuals:")
        for k, v in eval_rec.component_residuals.items():
            print(f"    {k}: {v}")
        if eval_rec.hard_constraint_violations:
            print(f"  hard_constraint_violations ({len(eval_rec.hard_constraint_violations)}):")
            for viol in eval_rec.hard_constraint_violations:
                print(f"    - {viol}")
        else:
            print("  hard_constraint_violations: NONE")
    return 0 if not eval_rec.hard_constraint_violations else 1


def cmd_if_branch(args: argparse.Namespace) -> int:
    """S3: Fork an immutable counterfactual IF branch from a parent run at a specific step."""
    from war_sim.batch import _build_scenario
    from war_sim.contracts import CommandRecord
    from war_sim.evaluation import fork_counterfactual_run
    from war_sim.store import RunManifestStore

    path = Path(args.scenario)
    raw = _load_json(path)
    scenario = _build_scenario(raw)

    store = RunManifestStore(args.contracts_dir)
    # Run parent
    parent_res = run_scenario(scenario)

    commands: List[CommandRecord] = []
    if args.commands_file:
        cmds_raw = _load_json(Path(args.commands_file))
        for item in cmds_raw:
            commands.append(CommandRecord(**item))
    elif args.action and args.unit:
        cmd = CommandRecord(
            command_id=f"CMD-IF-{args.unit}-{args.fork_step}",
            issuing_side=args.side or "counterfactual",
            selected_units=[args.unit],
            declared_time_step=args.fork_step,
            action=args.action,
            replay_order=0,
        )
        commands.append(cmd)

    child_res, child_manifest = fork_counterfactual_run(
        parent_scenario=scenario,
        parent_run_result=parent_res,
        fork_at_step=args.fork_step,
        command_records=commands,
        store=store,
    )

    if args.json:
        print(json.dumps({
            "parent_run_id": parent_res.run_id,
            "child_run_id": child_res.run_id,
            "fork_at_step": args.fork_step,
            "manifest": child_manifest.model_dump(),
        }, indent=2, ensure_ascii=False))
    else:
        print(f"IF BRANCH CREATED:")
        print(f"  parent_run_id: {parent_res.run_id}")
        print(f"  child_run_id:  {child_res.run_id}")
        print(f"  fork_at_step:  {args.fork_step}")
        print(f"  completed_steps: {child_res.completed_steps}")
        print(f"  parent manifest verified: OK")
    return 0


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="war-sim",
        description="Historical War Simulation Engine CLI",
    )
    parser.add_argument(
        "--version", action="version", version=f"war-sim {__version__}"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # validate
    p_val = sub.add_parser("validate", help="Validate a scenario JSON file")
    p_val.add_argument("scenario", help="Path to scenario JSON")
    p_val.set_defaults(func=cmd_validate)

    # run
    p_run = sub.add_parser("run", help="Run a scenario and save the result")
    p_run.add_argument("scenario", help="Path to scenario JSON")
    p_run.add_argument("--runs-dir", default=None, help="Output directory; use a fresh directory when preserving a legacy run")
    p_run.add_argument("--if", dest="if_rules", action="append", help="Dynamic If rule (e.g. 'step=3:UNIT_ID.order=retreat')")
    p_run.set_defaults(func=cmd_run)

    # replay
    p_rep = sub.add_parser("replay", help="Re-run a saved run and verify determinism")
    p_rep.add_argument("run_file", help="Path to saved run JSON")
    p_rep.set_defaults(func=cmd_replay)

    # inspect
    p_ins = sub.add_parser("inspect", help="Inspect run provenance")
    p_ins.add_argument("run_file", help="Path to saved run JSON")
    p_ins.set_defaults(func=cmd_inspect)

    # compare
    p_cmp = sub.add_parser("compare", help="Compare two runs")
    p_cmp.add_argument("run_a", help="Path to first run JSON")
    p_cmp.add_argument("run_b", help="Path to second run JSON")
    p_cmp.set_defaults(func=cmd_compare)

    # batch
    p_batch = sub.add_parser(
        "batch",
        help="Measure batch capacity across all scenarios (timing, determinism, GIS)",
    )
    p_batch.add_argument("--scenarios-dir", type=str, default=None)
    p_batch.add_argument("--runs-dir", type=str, default=None)
    p_batch.add_argument("--no-determinism", action="store_true", help="Skip determinism replay check")
    p_batch.add_argument("--no-gis", action="store_true", help="Skip GIS export verification")
    p_batch.add_argument("--json", action="store_true", help="Output raw JSON report")
    p_batch.set_defaults(func=cmd_batch)

    # summary (T14, charter §5 battle_summary.json emission)
    p_sum = sub.add_parser(
        "summary",
        help="Run a scenario and emit the charter §5 battle_summary.json (Novel-OS P1 reference)",
    )
    p_sum.add_argument("scenario", help="Path to scenario JSON")
    p_sum.add_argument("-o", "--output", type=str, default=None,
                       help="Output path (default: battle_summaries/<scenario_id>.json)")
    p_sum.set_defaults(func=cmd_summary)

    # evaluate (S3)
    p_eval = sub.add_parser(
        "evaluate",
        help="Evaluate a simulation run against historical observations (S3 calibration vs holdout)",
    )
    p_eval.add_argument("scenario", help="Path to scenario JSON")
    p_eval.add_argument("observations", help="Path to historical observation set JSON")
    p_eval.add_argument("--holdout", action="store_true", help="Evaluate against holdout steps (default is calibration steps)")
    p_eval.add_argument("--json", action="store_true", help="Output raw JSON EvaluationRecord")
    p_eval.set_defaults(func=cmd_evaluate)

    # if-branch (S3)
    p_ifb = sub.add_parser(
        "if-branch",
        help="Fork an immutable counterfactual IF branch from a parent run at a decision step (S3)",
    )
    p_ifb.add_argument("scenario", help="Path to scenario JSON")
    p_ifb.add_argument("--fork-step", type=int, required=True, help="Step at which to fork execution")
    p_ifb.add_argument("--unit", type=str, help="Unit ID to receive counterfactual order")
    p_ifb.add_argument("--action", type=str, choices=["move", "hold", "attack", "retreat"], help="Action to execute")
    p_ifb.add_argument("--side", type=str, default="counterfactual", help="Issuing side")
    p_ifb.add_argument("--commands-file", type=str, help="Path to JSON file with CommandRecord list")
    p_ifb.add_argument("--contracts-dir", type=str, default="runs/contracts", help="RunManifestStore directory")
    p_ifb.add_argument("--json", action="store_true", help="Output raw JSON fork result")
    p_ifb.set_defaults(func=cmd_if_branch)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

