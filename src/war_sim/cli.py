"""CLI for the Historical War Simulation Engine.

Provides five commands (per build plan Task E7):
  validate  — validate a scenario JSON file
  run       — run a scenario and save the result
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
from war_sim.engine import (
    SimulationScenario,
    SimulationRunResult,
    SimulationEvent,
    run_scenario,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_scenario(path: Path) -> SimulationScenario:
    """Load a scenario from a JSON file."""
    raw = json.loads(path.read_text(encoding="utf-8"))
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
    return json.loads(path.read_text(encoding="utf-8"))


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


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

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

    if errors:
        print("VALIDATION FAILED:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    print(f"OK: scenario '{scenario.scenario_id}' is valid")
    print(f"  units: {len(scenario.units)}")
    print(f"  max_steps: {scenario.max_steps}")
    print(f"  seed: {scenario.seed}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    """Run a scenario and save the result."""
    path = Path(args.scenario)
    scenario = _load_scenario(path)
    result = run_scenario(scenario)

    # Save the run result with scenario embedded for replay
    run_dir = Path("runs")
    run_file = run_dir / f"{result.run_id}.json"
    run_payload = result.model_dump()
    run_payload["scenario"] = scenario.model_dump()
    _save_json(run_payload, run_file)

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

    saved = SimulationRunResult(**_load_json(run_path))

    # Reconstruct scenario from the saved run's scenario_id
    # The run file must include the scenario for replay
    raw = _load_json(run_path)
    if "scenario" not in raw:
        print("ERROR: run file missing 'scenario' for replay (older format?)", file=sys.stderr)
        print("  Re-run the scenario with 'war-sim run' to get a replayable file.", file=sys.stderr)
        return 1

    scenario = SimulationScenario(**raw["scenario"])
    result = run_scenario(scenario)

    if result.run_hash == saved.run_hash:
        print(f"REPLAY OK: hash match")
        print(f"  run_hash: {result.run_hash}")
        print(f"  steps: {result.completed_steps}")
        print(f"  events: {len(result.events)}")
        return 0
    else:
        print("REPLAY FAILED: hash mismatch", file=sys.stderr)
        print(f"  saved hash:  {saved.run_hash}", file=sys.stderr)
        print(f"  replay hash: {result.run_hash}", file=sys.stderr)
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

    # Compare steps
    if run_a.completed_steps == run_b.completed_steps:
        print(f"  STEPS: MATCH ({run_a.completed_steps})")
    else:
        print(f"  STEPS: DIFFER ({run_a.completed_steps} vs {run_b.completed_steps})")

    # Compare event count
    if len(run_a.events) == len(run_b.events):
        print(f"  EVENTS: MATCH ({len(run_a.events)})")
    else:
        print(f"  EVENTS: DIFFER ({len(run_a.events)} vs {len(run_b.events)})")

    # Compare final unit states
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


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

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

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
