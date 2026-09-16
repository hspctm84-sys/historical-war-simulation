"""Batch Capacity Measurement & Automation (Task E11).

Measures per-batch processing capacity:
- Wall-clock time per scenario
- Total batch time for all scenarios
- Determinism verification (replay stability)
- GIS export verification
- Rule firing audit

Produces a JSON batch report at runs/BATCH_REPORT_<timestamp>.json
"""

from __future__ import annotations

import json
import time
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from war_sim.domain import MobilityClass, UnitState
from war_sim.engine import SimulationScenario, run_scenario
from war_sim.cli import _save_run_payload, _scenario_fingerprint
from war_sim.rules import SimulationRule, parse_cli_if_rule
from war_sim.terrain import TerrainType

SCENARIOS_DIR = Path(__file__).resolve().parent.parent.parent / "scenarios"
RUNS_DIR = Path(__file__).resolve().parent.parent.parent / "runs" / "verified"


def _discover_scenarios(scenarios_dir: Path = SCENARIOS_DIR) -> List[Path]:
    """Find all scenario JSON files under the scenarios directory."""
    return sorted(scenarios_dir.rglob("*.json"))


def _load_scenario(path: Path) -> Dict[str, Any]:
    """Load a scenario JSON file into a dict."""
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _build_units(raw_units: List[Dict[str, Any]]) -> List[UnitState]:
    """Convert raw unit dicts to UnitState models, filtering unknown fields."""
    allowed = set(UnitState.model_fields.keys())
    units = []
    for u in raw_units:
        filtered = {k: v for k, v in u.items() if k in allowed}
        units.append(UnitState(**filtered))
    return units


def _build_scenario(data: Dict[str, Any]) -> SimulationScenario:
    """Build a SimulationScenario from loaded JSON data.

    E12 fix: carries `if_rules` (legacy key `rules`) and `grid` into the
    scenario. Previously both were silently dropped, so batch runs reported
    rule_fires=0 and ignored grid-based movement/terrain.
    """
    units = _build_units(data.get("units", []))
    rules = _parse_rules(data.get("if_rules", data.get("rules", [])))
    return SimulationScenario(
        scenario_id=data["scenario_id"],
        name=data.get("name", "unnamed"),
        units=units,
        max_steps=data.get("max_steps", 5),
        seed=data.get("seed", 42),
        if_rules=rules,
        grid=data.get("grid"),
        dt_days=data.get("dt_days", 1.0),
    )


def _parse_rules(raw_rules: List[Dict[str, Any]]) -> List[SimulationRule]:
    """Parse rules from scenario JSON (if present in rules key)."""
    rules = []
    for i, r in enumerate(raw_rules, start=1):
        if "rule_id" in r and "condition_expr" in r:
            rules.append(SimulationRule(
                rule_id=r.get("rule_id", f"RULE-{i:03d}"),
                name=r.get("name", f"Rule {i}"),
                condition_expr=r["condition_expr"],
                actions=r.get("actions", []),
                recurring=r.get("recurring", False),
                fired=r.get("fired", False),
                assumption_id=r.get("assumption_id"),
            ))
    return rules


def measure_batch(
    scenarios_dir: Path = SCENARIOS_DIR,
    runs_dir: Path = RUNS_DIR,
    verify_determinism: bool = True,
    verify_gis: bool = True,
) -> Dict[str, Any]:
    """Run full batch capacity measurement across all scenarios.

    Returns a batch report dict with:
    - batch_summary: total count, total time, avg per scenario
    - per_scenario: individual timing and outcome data
    - determinism: replay verification results
    - gis_export: GPKG export verification
    - capacity: derived capacity metrics
    """
    if runs_dir is None:
        runs_dir = RUNS_DIR
    if scenarios_dir is None:
        scenarios_dir = SCENARIOS_DIR
    runs_dir.mkdir(parents=True, exist_ok=True)
    scenario_files = _discover_scenarios(scenarios_dir)
    if not scenario_files:
        return {"batch_summary": {"error": "No scenarios found"}, "per_scenario": []}

    per_scenario: List[Dict[str, Any]] = []
    total_time_raw = 0.0  # unrounded, for accurate capacity calc
    total_time = 0.0      # rounded per-scenario sum
    determinism_results: List[Dict[str, Any]] = []
    gis_results: List[Dict[str, Any]] = []
    failures: List[Dict[str, Any]] = []
    current_data: Dict[str, Any] = {}

    for sf in scenario_files:
        rel = sf.relative_to(scenarios_dir.parent.parent)
        t0 = time.perf_counter()
        try:
            data = _load_scenario(sf)
            current_data = data
            scenario = _build_scenario(data)

            # Run 1: primary
            result1 = run_scenario(scenario)
            t1 = time.perf_counter()
            run_time_raw = t1 - t0
            run_time_rounded = max(round(run_time_raw, 6), 0.0001)
            total_time_raw += run_time_raw
            total_time += run_time_rounded

            # Determinism check: re-run with same seed
            if verify_determinism:
                result2 = run_scenario(scenario)
                fp1 = _scenario_fingerprint(scenario)
                fp2 = _scenario_fingerprint(scenario)
                # Compare final unit states
                u1 = {u.unit_id: (u.personnel_scenario, u.morale, u.supply_level) for u in result1.final_units}
                u2 = {u.unit_id: (u.personnel_scenario, u.morale, u.supply_level) for u in result2.final_units}
                deterministic = result1.model_dump() == result2.model_dump()
                determinism_results.append({
                    "scenario_id": data["scenario_id"],
                    "deterministic": deterministic,
                    "fingerprint_match": fp1 == fp2,
                    "state_match": u1 == u2,
                })

            # GIS export check (optional, requires geopandas)
            gis_ok = None
            if verify_gis:
                try:
                    from war_sim.gis import export_run_results_geopackage
                    gpkg_path = runs_dir / f"BATCH_GIS_{data['scenario_id']}.gpkg"
                    export_run_results_geopackage(result1, gpkg_path, scenario=scenario)
                    gis_ok = gpkg_path.exists() and gpkg_path.stat().st_size > 0
                except ImportError:
                    gis_ok = None  # geopandas not installed
                except Exception as e:
                    gis_ok = False
            gis_results.append(gis_ok)

            # Write run JSON
            runs_dir.mkdir(parents=True, exist_ok=True)
            run_id = result1.run_id
            run_path = runs_dir / f"{run_id}.json"
            run_payload = result1.model_dump()
            run_payload["scenario"] = scenario.model_dump()
            _save_run_payload(run_payload, run_path)

            from war_sim.store import RunManifestStore
            contract_store = RunManifestStore(runs_dir / "contracts")
            grid = scenario.grid or {}
            map_ver = grid.get("map_version", "synthetic-grid-v1") if grid else "synthetic-grid-v1"
            sc_dump = scenario.model_dump()
            if sc_dump.get("dt_days") == 1.0:
                sc_dump.pop("dt_days", None)
            contract_store.save_run(
                run_id=result1.run_id,
                scenario_data=sc_dump,
                events_data=[e.model_dump() for e in result1.events],
                final_units_data=[u.model_dump() for u in result1.final_units],
                snapshots_data=[s.model_dump() for s in result1.unit_snapshots],
                map_version=map_ver,
                model_version="0.2.0",
                stochastic_policy=f"seeded:{scenario.seed}",
            )

            # Rule fire count from events
            rule_fire_count = sum(1 for e in result1.events if e.event_type == "rule_triggered")

            entry = {
                "scenario_id": data["scenario_id"],
                "file": str(rel),
                "unit_count": len(data.get("units", [])),
                "max_steps": data.get("max_steps", 5),
                "seed": data.get("seed", 42),
                "run_time_s": run_time_rounded,
                "events_count": len(result1.events),
                "rule_fires": rule_fire_count,
                "run_id": run_id,
                "run_path": str(run_path),
                "gis_export": gis_ok,
            }
            per_scenario.append(entry)

        except Exception as e:
            failures.append({
                "scenario_id": current_data.get("scenario_id", str(sf)),
                "file": str(rel),
                "error": str(e),
            })

    # Build capacity metrics using unrounded total for accuracy
    n = len(per_scenario)
    avg_time_raw = total_time_raw / n if n > 0 else 0
    max_time = max((e["run_time_s"] for e in per_scenario), default=0)
    min_time = min((e["run_time_s"] for e in per_scenario), default=0)

    # Capacity: how many scenarios per minute can be processed (use raw time)
    scenarios_per_minute = (60.0 / avg_time_raw) if avg_time_raw > 0 else 0
    batch_capacity_per_hour = round(scenarios_per_minute * 60, 0)

    # Determinism summary
    det_summary = {
        "checked": len(determinism_results),
        "all_deterministic": all(d["deterministic"] for d in determinism_results),
        "failures": [d for d in determinism_results if not d["deterministic"]],
    }

    # GIS summary
    gis_checked = [g for g in gis_results if g is not None]
    gis_summary = {
        "checked": len(gis_checked),
        "all_ok": all(gis_checked) if gis_checked else False,
    }

    report = {
        "batch_summary": {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "total_scenarios": len(scenario_files),
            "successful": n,
            "failed": len(failures),
            "total_time_s": round(total_time_raw, 6),
            "avg_time_s": round(avg_time_raw, 6),
            "min_time_s": round(min_time, 4),
            "max_time_s": round(max_time, 4),
            "scenarios_per_minute": round(scenarios_per_minute, 1),
            "batch_capacity_per_hour": batch_capacity_per_hour,
        },
        "per_scenario": per_scenario,
        "determinism": det_summary,
        "gis_export": gis_summary,
        "failures": failures,
    }

    # Write batch report
    runs_dir.mkdir(parents=True, exist_ok=True)
    # Task 7 hardening: microsecond-resolution timestamp. The observed collision
    # (two BATCH_REPORT files written within the same second by rapid/looped
    # invocations) silently overwrote reports; %f removes that risk.
    batch_ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    batch_path = runs_dir / f"BATCH_REPORT_{batch_ts}.json"
    batch_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    report["batch_report_path"] = str(batch_path)

    return report


def print_batch_summary(report: Dict[str, Any]) -> None:
    """Pretty-print batch report summary to stdout."""
    bs = report["batch_summary"]
    if "error" in bs:
        print(f"BATCH FAILED: {bs['error']}")
        return
    print("=" * 60)
    print("  WAR SIM - BATCH CAPACITY REPORT")
    print("=" * 60)
    print(f"  Timestamp:          {bs['timestamp']}")
    print(f"  Total scenarios:    {bs['total_scenarios']}")
    print(f"  Successful:         {bs['successful']}")
    print(f"  Failed:             {bs['failed']}")
    print(f"  Total time:         {bs['total_time_s']:.4f}s")
    print(f"  Avg per scenario:   {bs['avg_time_s'] * 1000:.1f}ms")
    print(f"  Min / Max:          {bs['min_time_s'] * 1000:.1f}ms / {bs['max_time_s'] * 1000:.1f}ms")
    print(f"  Capacity:           {bs['scenarios_per_minute']:.0f} scenarios/min")
    print(f"  Batch/hr estimate:  {bs['batch_capacity_per_hour']:.0f} scenarios")
    print("-" * 60)
    print(f"  Determinism:        {'ALL PASS' if report['determinism']['all_deterministic'] else 'FAILURES'} ({report['determinism']['checked']} checked)")
    gis = report.get("gis_export", {})
    gis_status = "ALL PASS" if gis.get("all_ok") else "CHECK"
    print(f"  GIS export:         {gis_status} ({gis.get('checked', 0)} checked)")
    print("-" * 60)
    for e in report["per_scenario"]:
        status = "OK"
        if e.get("gis_export") is False:
            status = "GIS_FAIL"
        det_mark = ""
        print(f"  {e['scenario_id']:<40} {e['unit_count']:>2}u {e['max_steps']:>2}st  {e['run_time_s'] * 1000:6.1f}ms  {status}{det_mark}")
    if report["failures"]:
        print("-" * 60)
        print("  FAILURES:")
        for f in report["failures"]:
            print(f"    {f['scenario_id']}: {f['error']}")
    print(f"  Report saved: {report.get('batch_report_path', 'N/A')}")
    print("=" * 60)
