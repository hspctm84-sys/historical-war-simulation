"""Build the frozen Cannae blind-generalization evidence report.

The historical outcome is evaluated only after the frozen scenario is run.
No parameter search, candidate selection, or history-fitting occurs here.
Performance numbers are observational CI measurements, not deterministic gates.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from war_sim.cli import _scenario_fingerprint  # noqa: E402
from war_sim.contracts import SourceClaim, SourceVersion  # noqa: E402
from war_sim.engine import SimulationScenario, run_scenario  # noqa: E402
from war_sim.evaluation import (  # noqa: E402
    HistoricalObservationSet,
    evaluate_run_against_observations,
    observation_packet_sha256,
)
from war_sim.store import SourceClaimStore, SourceVersionStore  # noqa: E402

SOURCES = ROOT / "evidence" / "blind_generalization" / "cannae_reviewed_sources.json"
OBSERVATIONS = ROOT / "evidence" / "blind_generalization" / "cannae_observation_set_v1.json"
SCENARIO = ROOT / "scenarios" / "external_cannae_216" / "cannae_blind_v1.json"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _state_sha(run) -> str:
    payload = [u.model_dump(mode="json") for u in sorted(run.final_units, key=lambda x: x.unit_id)]
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _unit_report(unit) -> dict:
    return {
        "unit_id": unit.unit_id,
        "side": unit.side,
        "mobility_class": unit.mobility_class.value,
        "personnel": unit.personnel_scenario,
        "killed": unit.casualties_killed,
        "wounded": unit.casualties_wounded,
        "captured": unit.casualties_captured,
        "routed_personnel": unit.casualties_routed,
        "morale": unit.morale,
        "cohesion": unit.cohesion,
        "readiness": unit.readiness,
        "supply_level": unit.supply_level,
        "current_order": unit.current_order,
        "position": [unit.position_x, unit.position_y],
    }


def _variant(base: SimulationScenario, *, dt_days: float | None = None, seed: int | None = None) -> dict:
    raw = base.model_dump(mode="json")
    if dt_days is not None:
        raw["dt_days"] = dt_days
    if seed is not None:
        raw["seed"] = seed
    scenario = SimulationScenario(**raw)
    a = run_scenario(scenario)
    b = run_scenario(SimulationScenario(**raw))
    return {
        "dt_days": scenario.dt_days,
        "seed": scenario.seed,
        "scenario_fingerprint": _scenario_fingerprint(scenario),
        "run_id": a.run_id,
        "run_hash": a.run_hash,
        "final_state_sha256": _state_sha(a),
        "events": len(a.events),
        "deterministic_replay": a.model_dump() == b.model_dump(),
    }


def build_report(repeats: int) -> dict:
    source_artifact = _load(SOURCES)
    obs = HistoricalObservationSet(**_load(OBSERVATIONS))
    raw = _load(SCENARIO)
    scenario = SimulationScenario(**raw)

    if obs.calibration_steps:
        raise RuntimeError("blind report refuses non-empty calibration steps")
    if scenario.if_rules:
        raise RuntimeError("blind report refuses battle-specific IF rules")

    first = run_scenario(scenario)
    replay = run_scenario(SimulationScenario(**raw))
    if first.model_dump() != replay.model_dump():
        raise RuntimeError("baseline replay is not deterministic")

    with tempfile.TemporaryDirectory(prefix="cannae-blind-evidence-") as tmp:
        version_store = SourceVersionStore(Path(tmp))
        claim_store = SourceClaimStore(Path(tmp))
        for item in source_artifact["source_versions"]:
            version_store.put(SourceVersion(**item))
        for item in source_artifact["claims"]:
            claim_store.append(SourceClaim(**item))
        evaluation = evaluate_run_against_observations(
            first,
            obs,
            run_manifest_ref=first.run_id,
            evaluation_id="EVAL-CANNAE-BLIND-FIRST",
            in_sample=False,
            claim_store=claim_store,
            version_store=version_store,
        )

    # Controlled variable response: no historical score is used to select any
    # variant. These runs only verify that governed variables propagate into
    # identity/state and remain replay-deterministic.
    variants = [
        _variant(scenario, dt_days=0.02),
        _variant(scenario, dt_days=0.04),
        _variant(scenario, dt_days=0.08),
        _variant(scenario, seed=215),
        _variant(scenario, seed=216),
        _variant(scenario, seed=217),
    ]

    timings = []
    hashes = set()
    for _ in range(repeats):
        t0 = time.perf_counter()
        r = run_scenario(SimulationScenario(**raw))
        timings.append(time.perf_counter() - t0)
        hashes.add(r.run_hash)
    if len(hashes) != 1:
        raise RuntimeError("performance repeats changed deterministic run hash")

    return {
        "artifact_version": "blind_generalization.first_run.v1",
        "battle_id": "CANNAE-216-BCE",
        "policy": {
            "calibration": "NONE",
            "history_fit_after_first_run": False,
            "outcome_claims_used_for_construction": False,
            "map_semantics": "SYNTHETIC_TOPOLOGY_NOT_HISTORICAL_GIS",
        },
        "inputs": {
            "scenario_path": str(SCENARIO.relative_to(ROOT)),
            "scenario_sha256": _sha(SCENARIO),
            "source_packet_path": str(SOURCES.relative_to(ROOT)),
            "source_packet_sha256": _sha(SOURCES),
            "observation_path": str(OBSERVATIONS.relative_to(ROOT)),
            "observation_file_sha256": _sha(OBSERVATIONS),
            "observation_packet_sha256": observation_packet_sha256(obs),
            "scenario_fingerprint": _scenario_fingerprint(scenario),
        },
        "first_run": {
            "run_id": first.run_id,
            "run_hash": first.run_hash,
            "final_state_sha256": _state_sha(first),
            "completed_steps": first.completed_steps,
            "events": len(first.events),
            "rule_fires": sum(1 for e in first.events if e.event_type == "rule_triggered"),
            "deterministic_replay": first.model_dump() == replay.model_dump(),
            "final_units": [_unit_report(u) for u in sorted(first.final_units, key=lambda x: x.unit_id)],
        },
        "holdout_evaluation": evaluation.model_dump(mode="json"),
        "variable_response": {
            "variants": variants,
            "all_replay_deterministic": all(v["deterministic_replay"] for v in variants),
            "dt_fingerprints_distinct": len({v["scenario_fingerprint"] for v in variants[:3]}) == 3,
            "seed_fingerprints_distinct": len({v["scenario_fingerprint"] for v in variants[3:]}) == 3,
            "note": "Variants are diagnostic only; no holdout score is used for selection or tuning.",
        },
        "performance_observation": {
            "environment": {
                "python": platform.python_version(),
                "platform": platform.platform(),
                "github_sha": os.environ.get("GITHUB_SHA", "LOCAL_OR_UNKNOWN"),
            },
            "repeats": repeats,
            "mean_s": statistics.mean(timings),
            "median_s": statistics.median(timings),
            "min_s": min(timings),
            "max_s": max(timings),
            "runs_per_second_mean": repeats / sum(timings),
            "all_run_hashes_identical": len(hashes) == 1,
            "note": "Wall-clock measurements are environment-specific observations, not acceptance thresholds.",
        },
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--repeats", type=int, default=100)
    args = ap.parse_args(argv)
    if args.repeats < 1:
        raise SystemExit("--repeats must be >= 1")
    report = build_report(args.repeats)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
