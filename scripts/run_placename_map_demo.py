from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

from war_sim.contracts import GeoLocation
from war_sim.engine import SimulationScenario, run_scenario
from war_sim.gis import export_run_results_geopackage, export_scenario_units_geopackage
from war_sim.historical_geo import (
    HistoricalPlaceCandidate,
    apply_place_candidate_to_unit,
    grid_cell_to_lonlat,
)

ROOT = Path(__file__).resolve().parents[1]
SCENARIO_PATH = ROOT / "scenarios" / "goryeo_khitan_1019" / "guju_dem_validation.json"


def _unit_summary(unit):
    return {
        "unit_id": unit.unit_id,
        "side": unit.side,
        "personnel": unit.personnel_scenario,
        "position": [unit.position_x, unit.position_y],
        "morale": unit.morale,
        "cohesion": unit.cohesion,
        "supply_level": unit.supply_level,
        "current_order": unit.current_order,
        "killed": getattr(unit, "casualties_killed", 0),
        "wounded": getattr(unit, "casualties_wounded", 0),
        "captured": getattr(unit, "casualties_captured", 0),
        "routed_personnel": getattr(unit, "casualties_routed", 0),
    }


def build_demo(output_dir: Path) -> dict:
    raw = json.loads(SCENARIO_PATH.read_text(encoding="utf-8"))
    manual = SimulationScenario(**raw)
    if not manual.grid or not manual.grid.get("geo"):
        raise RuntimeError("Guju DEM scenario is not georeferenced")

    placed = manual.model_copy(deep=True)
    receipts = []
    labels = {
        "UNIT-GORYEO-MAIN-GANG": "귀주 검증 지명점-고려 본대",
        "UNIT-GORYEO-CAV-KIM": "귀주 검증 지명점-고려 기병",
        "UNIT-KHITAN-MAIN-XIAO": "귀주 검증 지명점-거란 본대",
    }

    for idx, source_unit in enumerate(manual.units, start=1):
        lon, lat = grid_cell_to_lonlat(manual.grid, source_unit.position_x, source_unit.position_y)
        candidate = HistoricalPlaceCandidate(
            candidate_id=f"DEMO-GUJU-PLC-{idx:02d}",
            location=GeoLocation(
                name=labels.get(source_unit.unit_id, f"귀주 검증 지명점-{source_unit.unit_id}"),
                lon=lon,
                lat=lat,
                uncertainty_radius_km=2.5,
                provenance="DERIVED_FROM_EXISTING_GUJU_DEM_FOR_PIPELINE_VALIDATION",
            ),
            source_claim_ids=[],
            review_state="reviewed",
        )
        placed, receipt = apply_place_candidate_to_unit(placed, source_unit.unit_id, candidate)
        receipts.append(receipt.model_dump())

    manual_run = run_scenario(manual)
    placename_run = run_scenario(placed)

    output_dir.mkdir(parents=True, exist_ok=True)
    initial_gpkg = output_dir / "guju_placename_demo_initial.gpkg"
    final_gpkg = output_dir / "guju_placename_demo_final.gpkg"
    export_scenario_units_geopackage(placed, initial_gpkg)
    export_run_results_geopackage(placename_run, final_gpkg, scenario=placed)

    event_counts = Counter(e.event_type for e in placename_run.events)
    timeline = []
    for snap in getattr(placename_run, "unit_snapshots", []):
        timeline.append({
            "step": snap.step,
            "units": [_unit_summary(u) for u in snap.units],
        })

    report = {
        "demo_version": "placename_map_demo.v1",
        "purpose": "mechanical feasibility demonstration only; not a new historical-location claim",
        "map": {
            "scenario_id": manual.scenario_id,
            "name": manual.name,
            "source_scenario_path": str(SCENARIO_PATH.relative_to(ROOT)),
            "grid_width": manual.grid["width"],
            "grid_height": manual.grid["height"],
            "cell_km": manual.grid["cell_km"],
            "geo": manual.grid["geo"],
        },
        "placename_placements": receipts,
        "input_equivalence": placed.model_dump() == manual.model_dump(),
        "simulation_equivalence": placename_run.model_dump() == manual_run.model_dump(),
        "canonical_run": {
            "run_id": manual_run.run_id,
            "run_hash": manual_run.run_hash,
            "completed_steps": manual_run.completed_steps,
        },
        "placename_run": {
            "run_id": placename_run.run_id,
            "run_hash": placename_run.run_hash,
            "completed_steps": placename_run.completed_steps,
            "events_count": len(placename_run.events),
            "event_counts": dict(sorted(event_counts.items())),
            "final_units": [_unit_summary(u) for u in placename_run.final_units],
        },
        "timeline": timeline,
        "event_log": [e.model_dump() for e in placename_run.events],
        "artifacts": {
            "initial_geopackage": initial_gpkg.name,
            "final_geopackage": final_gpkg.name,
        },
    }
    report_path = output_dir / "guju_placename_demo_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", default="demo_out")
    args = parser.parse_args()
    report = build_demo(Path(args.output_dir))
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
