"""Historical placename -> reviewed coordinate candidate -> simulation geogrid bridge.

Historical names are not coordinates.  This module therefore never geocodes or
silently chooses a modern location.  Callers provide candidate locations with
review state, provenance and uncertainty; ambiguous or unreviewed candidates
fail closed.  The selected coordinate is then projected into the same
north-up EPSG:4326 geogrid contract already used by DEM/GIS scenarios.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Literal, Tuple

from pydantic import BaseModel, Field

from war_sim.contracts import GeoLocation
from war_sim.engine import SimulationScenario


class HistoricalPlaceCandidate(BaseModel):
    """One explicit historical-location hypothesis for a placename."""

    candidate_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    location: GeoLocation
    source_claim_ids: List[str] = Field(default_factory=list)
    review_state: Literal["unreviewed", "reviewed"] = "unreviewed"


class PlacementReceipt(BaseModel):
    """Non-canonical audit receipt for one placename-derived placement."""

    candidate_id: str
    place_name: str
    lon: float
    lat: float
    grid_x: float
    grid_y: float
    uncertainty_radius_km: float
    uncertainty_radius_cells: float
    provenance: str
    source_claim_ids: List[str] = Field(default_factory=list)


def _validated_geo(grid: Dict[str, Any]) -> Tuple[Dict[str, Any], float, float, int, int]:
    if not isinstance(grid, dict):
        raise ValueError("a georeferenced grid is required")
    geo = grid.get("geo")
    if not isinstance(geo, dict):
        raise ValueError("a georeferenced grid is required")
    if geo.get("crs") != "EPSG:4326":
        raise ValueError("historical placename placement currently requires EPSG:4326 geogrid")
    if geo.get("row0_is_north") is not True:
        raise ValueError("historical placename placement requires row0_is_north=true")

    try:
        width = int(grid["width"])
        height = int(grid["height"])
        cell_km = float(geo.get("cell_km", grid.get("cell_km")))
        lon_min = float(geo["lon_min"])
        lon_max = float(geo["lon_max"])
        lat_min = float(geo["lat_min"])
        lat_max = float(geo["lat_max"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("invalid georeferenced grid metadata") from exc

    if width < 1 or height < 1 or cell_km <= 0:
        raise ValueError("invalid georeferenced grid dimensions/cell_km")
    if not lon_min < lon_max or not lat_min < lat_max:
        raise ValueError("invalid georeferenced grid geographic bounds")
    mid_lat = (lat_min + lat_max) / 2.0
    lon_km_per_degree = 111.32 * math.cos(math.radians(mid_lat))
    if lon_km_per_degree <= 0:
        raise ValueError("invalid georeferenced grid latitude")
    return geo, cell_km, lon_km_per_degree, width, height


def _clean_cell(value: float) -> float:
    """Stabilize exact grid-cell round trips without coarse snapping."""
    nearest = round(value)
    if abs(value - nearest) <= 1e-9:
        return float(nearest)
    return round(value, 9)


def grid_cell_to_lonlat(grid: Dict[str, Any], x: float, y: float) -> Tuple[float, float]:
    """Map a continuous grid coordinate to its WGS84 cell-center coordinate.

    This is the same contract used by ``war_sim.gis._unit_geometry``.
    """
    geo, cell_km, lon_km_per_degree, width, height = _validated_geo(grid)
    x = float(x)
    y = float(y)
    if not 0.0 <= x <= width - 1 or not 0.0 <= y <= height - 1:
        raise ValueError("grid coordinate is outside the georeferenced simulation grid")
    lon = float(geo["lon_min"]) + (x + 0.5) * cell_km / lon_km_per_degree
    lat = float(geo["lat_max"]) - (y + 0.5) * cell_km / 110.57
    return lon, lat


def lonlat_to_grid_cell(grid: Dict[str, Any], lon: float, lat: float) -> Tuple[float, float]:
    """Project WGS84 lon/lat into the existing continuous simulation grid."""
    geo, cell_km, lon_km_per_degree, width, height = _validated_geo(grid)
    lon = float(lon)
    lat = float(lat)
    x = (lon - float(geo["lon_min"])) * lon_km_per_degree / cell_km - 0.5
    y = (float(geo["lat_max"]) - lat) * 110.57 / cell_km - 0.5
    x = _clean_cell(x)
    y = _clean_cell(y)
    if not 0.0 <= x <= width - 1 or not 0.0 <= y <= height - 1:
        raise ValueError(
            f"historical location ({lon}, {lat}) is outside the georeferenced simulation grid"
        )
    return x, y


def resolve_place_candidate(
    place_name: str,
    candidates: Iterable[HistoricalPlaceCandidate],
    *,
    candidate_id: str | None = None,
) -> HistoricalPlaceCandidate:
    """Resolve one reviewed candidate without silently breaking ambiguity."""
    requested = place_name.strip()
    matches = [c for c in candidates if c.location.name.strip() == requested]

    if candidate_id is not None:
        selected = next((c for c in matches if c.candidate_id == candidate_id), None)
        if selected is None:
            raise ValueError(f"candidate {candidate_id!r} does not resolve placename {place_name!r}")
        if selected.review_state != "reviewed":
            raise ValueError(f"candidate {candidate_id!r} is not reviewed")
        return selected

    reviewed = [c for c in matches if c.review_state == "reviewed"]
    if not reviewed:
        raise ValueError(f"no reviewed coordinate candidate for historical placename {place_name!r}")
    if len(reviewed) > 1:
        ids = ", ".join(c.candidate_id for c in reviewed)
        raise ValueError(
            f"ambiguous historical placename {place_name!r}; explicitly select candidate_id from: {ids}"
        )
    return reviewed[0]


def apply_place_candidate_to_unit(
    scenario: SimulationScenario,
    unit_id: str,
    candidate: HistoricalPlaceCandidate,
) -> Tuple[SimulationScenario, PlacementReceipt]:
    """Return a deep-copied scenario with one unit placed from a reviewed candidate.

    The receipt retains the location uncertainty.  SourceClaim IDs, when
    supplied, are appended to unit provenance so the canonical scenario keeps
    evidence traceability; the input scenario is never mutated.
    """
    if candidate.review_state != "reviewed":
        raise ValueError(f"candidate {candidate.candidate_id!r} is not reviewed")
    if scenario.grid is None:
        raise ValueError("a georeferenced grid is required for placename placement")

    x, y = lonlat_to_grid_cell(
        scenario.grid,
        candidate.location.lon,
        candidate.location.lat,
    )
    placed = scenario.model_copy(deep=True)
    unit = next((u for u in placed.units if u.unit_id == unit_id), None)
    if unit is None:
        raise ValueError(f"unknown unit_id {unit_id!r}")
    unit.position_x = x
    unit.position_y = y
    for claim_id in candidate.source_claim_ids:
        if claim_id not in unit.provenance_ids:
            unit.provenance_ids.append(claim_id)

    geo = placed.grid["geo"]
    cell_km = float(geo.get("cell_km", placed.grid.get("cell_km")))
    receipt = PlacementReceipt(
        candidate_id=candidate.candidate_id,
        place_name=candidate.location.name,
        lon=candidate.location.lon,
        lat=candidate.location.lat,
        grid_x=x,
        grid_y=y,
        uncertainty_radius_km=candidate.location.uncertainty_radius_km,
        uncertainty_radius_cells=round(candidate.location.uncertainty_radius_km / cell_km, 9),
        provenance=candidate.location.provenance,
        source_claim_ids=list(candidate.source_claim_ids),
    )
    return placed, receipt
