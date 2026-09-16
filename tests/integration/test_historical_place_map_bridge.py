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
