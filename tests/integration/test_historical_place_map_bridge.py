from __future__ import annotations

import json
from pathlib import Path

import pytest

from war_sim.contracts import GeoLocation
from war_sim.engine import SimulationScenario, run_scenario
from war_sim.historical_geo import (
    HistoricalPlaceCandidate,
    apply_place_candidate_to_unit,
    grid_cell_to_lonlat,
    lonlat_to_grid_cell,
    resolve_place_candidate,
)

ROOT = Path(__file__).resolve().parents[2]
GUJU = ROOT / "scenarios" / "goryeo_khitan_1019" / "guju_dem_validation.json"


def _candidate(cid: str, name: str, lon: float, lat: float, *, reviewed: bool = True):
    return HistoricalPlaceCandidate(
        candidate_id=cid,
        location=GeoLocation(
            name=name,
            lon=lon,
            lat=lat,
            uncertainty_radius_km=2.5,
            provenance="DERIVED_GEOREFERENCE",
        ),
        source_claim_ids=[],
        review_state="reviewed" if reviewed else "unreviewed",
    )


def test_georeferenced_grid_roundtrip_and_existing_dem_run_equivalence():
    raw = json.loads(GUJU.read_text(encoding="utf-8"))
    manual = SimulationScenario(**raw)
    assert manual.grid and manual.grid.get("geo")

    unit = manual.units[0]
    lon, lat = grid_cell_to_lonlat(manual.grid, unit.position_x, unit.position_y)
    x, y = lonlat_to_grid_cell(manual.grid, lon, lat)
    assert x == pytest.approx(unit.position_x, abs=1e-6)
    assert y == pytest.approx(unit.position_y, abs=1e-6)

    candidate = _candidate("PLC-ROUNDTRIP-GUJU", "Guju validation point", lon, lat)
    placed, receipt = apply_place_candidate_to_unit(manual, unit.unit_id, candidate)
    assert receipt.candidate_id == candidate.candidate_id
    assert receipt.uncertainty_radius_km == 2.5
    assert receipt.uncertainty_radius_cells == pytest.approx(2.5)
    assert placed.model_dump() == manual.model_dump()
    assert run_scenario(placed).model_dump() == run_scenario(manual).model_dump()


def test_ambiguous_historical_name_fails_closed_until_candidate_selected():
    candidates = [
        _candidate("PLC-A", "고창", 128.7, 36.5),
        _candidate("PLC-B", "고창", 126.7, 35.4),
    ]
    with pytest.raises(ValueError, match="ambiguous"):
        resolve_place_candidate("고창", candidates)
    chosen = resolve_place_candidate("고창", candidates, candidate_id="PLC-A")
    assert chosen.candidate_id == "PLC-A"


def test_unreviewed_candidate_is_not_promoted():
    candidates = [_candidate("PLC-X", "공산", 128.6, 35.9, reviewed=False)]
    with pytest.raises(ValueError, match="reviewed"):
        resolve_place_candidate("공산", candidates, candidate_id="PLC-X")


def test_synthetic_grid_rejects_lonlat_placement():
    grid = {"width": 10, "height": 10, "cell_km": 1.0, "rows": [["plains"] * 10 for _ in range(10)]}
    with pytest.raises(ValueError, match="georeferenced"):
        lonlat_to_grid_cell(grid, 127.0, 36.0)


def test_wrong_crs_and_out_of_bounds_fail_closed():
    grid = {
        "width": 10,
        "height": 10,
        "cell_km": 1.0,
        "geo": {
            "crs": "EPSG:3857",
            "lon_min": 127.0,
            "lon_max": 127.2,
            "lat_min": 35.8,
            "lat_max": 36.0,
            "cell_km": 1.0,
            "row0_is_north": True,
        },
    }
    with pytest.raises(ValueError, match="EPSG:4326"):
        lonlat_to_grid_cell(grid, 127.1, 35.9)

    grid["geo"]["crs"] = "EPSG:4326"
    with pytest.raises(ValueError, match="outside"):
        lonlat_to_grid_cell(grid, 130.0, 35.9)


def test_later_three_kingdoms_fixture_ambiguity_and_review_state():
    fixture_path = ROOT / "data" / "source_cache" / "later_three_kingdoms_places.json"
    assert fixture_path.exists(), "Later Three Kingdoms places fixture must exist"
    raw_candidates = json.loads(fixture_path.read_text(encoding="utf-8"))
    candidates = [HistoricalPlaceCandidate(**item) for item in raw_candidates]

    # 1. Ambiguous toponym: "고창" matches both Andong and Jeonbuk candidates -> must fail closed
    with pytest.raises(ValueError, match="ambiguous historical placename '고창'"):
        resolve_place_candidate("고창", candidates)

    # Explicit candidate_id resolves unambiguously
    andong = resolve_place_candidate("고창", candidates, candidate_id="PLC-LTK-GOCHANG-ANDONG-REVIEWED")
    assert andong.candidate_id == "PLC-LTK-GOCHANG-ANDONG-REVIEWED"
    assert andong.location.lon == 128.7294
    assert andong.location.lat == 36.5684
    assert andong.location.uncertainty_radius_km == 5.0

    # 2. Unreviewed candidate: "조물성" is unreviewed -> fail closed
    with pytest.raises(ValueError, match="no reviewed coordinate candidate"):
        resolve_place_candidate("조물성", candidates)
    with pytest.raises(ValueError, match="is not reviewed"):
        resolve_place_candidate("조물성", candidates, candidate_id="PLC-LTK-UNREVIEWED-SAMPLE")

    # 3. Unambiguous reviewed toponym: "공산" resolves directly
    gongsan = resolve_place_candidate("공산", candidates)
    assert gongsan.candidate_id == "PLC-LTK-GONGSAN-PALGONGSAN-REVIEWED"
    assert gongsan.location.uncertainty_radius_km == 4.0
    assert "SRC-GORYEOSA-TAEJO-GONGSAN-927" in gongsan.source_claim_ids


def test_later_three_kingdoms_placename_to_simulation_end_to_end():
    fixture_path = ROOT / "data" / "source_cache" / "later_three_kingdoms_places.json"
    raw_candidates = json.loads(fixture_path.read_text(encoding="utf-8"))
    candidates = [HistoricalPlaceCandidate(**item) for item in raw_candidates]

    gongsan_cand = resolve_place_candidate("공산", candidates)
    ilcheon_cand = resolve_place_candidate("일리천", candidates)

    # Construct a real-DEM-compatible georeferenced scenario covering Gyeongsang province
    # Lon: 128.0 to 129.0 E, Lat: 35.8 to 36.6 N (covers Daegu/Palgongsan, Gumi/Ilcheon, Andong/Gochang)
    grid = {
        "width": 50,
        "height": 50,
        "cell_km": 2.0,
        "engagement_radius_km": 4.0,
        "retreat_edge": "south",
        "rows": [["hills"] * 50 for _ in range(50)],
        "geo": {
            "crs": "EPSG:4326",
            "lon_min": 128.0,
            "lon_max": 129.0,
            "lat_min": 35.8,
            "lat_max": 36.6,
            "cell_km": 2.0,
            "row0_is_north": True,
        },
        "routing": True,
    }

    base_scenario = SimulationScenario(
        scenario_id="SCN-LTK-SYNTH-TEST",
        name="Later Three Kingdoms Test Scenario",
        max_steps=3,
        seed=927,
        grid=grid,
        units=[
            {
                "unit_id": "UNIT-GORYEO-WANGGEON",
                "side": "goryeo",
                "mobility_class": "heavy_cavalry",
                "personnel_min": 5000,
                "personnel_max": 10000,
                "personnel_scenario": 8000,
                "position_x": 0.0,
                "position_y": 0.0,
                "location_name": "Unplaced",
                "supply_level": 0.9,
                "fatigue": 0.2,
                "morale": 0.9,
                "cohesion": 0.9,
                "readiness": 0.9,
                "current_order": "attack",
                "order_target": "UNIT-HUKBAEKJE-GYEONHWON",
            },
            {
                "unit_id": "UNIT-HUKBAEKJE-GYEONHWON",
                "side": "hubaekje",
                "mobility_class": "heavy_cavalry",
                "personnel_min": 8000,
                "personnel_max": 15000,
                "personnel_scenario": 10000,
                "position_x": 0.0,
                "position_y": 0.0,
                "location_name": "Unplaced",
                "supply_level": 0.9,
                "fatigue": 0.2,
                "morale": 0.9,
                "cohesion": 0.9,
                "readiness": 0.9,
                "current_order": "attack",
                "order_target": "UNIT-GORYEO-WANGGEON",
            },
        ],
    )

    # Place units using reviewed historical place candidates
    placed_scenario, r1 = apply_place_candidate_to_unit(base_scenario, "UNIT-GORYEO-WANGGEON", gongsan_cand)
    placed_scenario, r2 = apply_place_candidate_to_unit(placed_scenario, "UNIT-HUKBAEKJE-GYEONHWON", ilcheon_cand)

    assert r1.candidate_id == "PLC-LTK-GONGSAN-PALGONGSAN-REVIEWED"
    assert r1.uncertainty_radius_km == 4.0
    assert r1.grid_x > 0 and r1.grid_y > 0
    assert "SRC-GORYEOSA-TAEJO-GONGSAN-927" in placed_scenario.units[0].provenance_ids

    assert r2.candidate_id == "PLC-LTK-ILCHEONGANG-GUMI-REVIEWED"
    assert r2.uncertainty_radius_km == 5.0
    assert r2.grid_x > 0 and r2.grid_y > 0
    assert "SRC-GORYEOSA-TAEJO-ILCHEON-936" in placed_scenario.units[1].provenance_ids

    # Execute simulation through the standard engine
    sim_result = run_scenario(placed_scenario)
    assert sim_result.completed_steps == 3
    assert len(sim_result.final_units) == 2
    assert any(e.event_type == "movement" for e in sim_result.events)

