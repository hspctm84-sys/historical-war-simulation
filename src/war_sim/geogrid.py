"""E14a: Terrain grid generation from elevation data (geospatial -> scenario grid).

Pure-logic core (no rasterio dependency): classify a 2-D elevation array into
TerrainType grid cells, optionally carve road corridors, and emit a scenario
grid dict. The CLI wrapper (scripts/generate_grid_from_dem.py) applies this to
real DEM rasters when rasterio is available; the library path here is fully
testable with synthetic arrays.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from war_sim.terrain import TerrainType

# Default elevation classification thresholds (meters, WGS84-ish land elevations).
# Below sea_level -> marsh (coastal/estuary); banding follows standard hypsometry.
DEFAULT_THRESHOLDS: Dict[str, float] = {
    "sea_level": 0.0,
    "marsh_max": 5.0,
    "plains_max": 120.0,
    "hills_max": 400.0,
    "mountain_min": 400.0,
}


def classify_cell(elevation_m: float, thresholds: Optional[Dict[str, float]] = None) -> str:
    """Classify a single elevation sample into a TerrainType value string.

    T13: optional thresholds["sea_level"] (meters) classifies elev <= sea_level
    as SEA (for naval scenarios). Default absent -> legacy behavior (below
    sea_level -> marsh), so existing land grids are unchanged.
    """
    t = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
    e = elevation_m
    if "sea_level" in (thresholds or {}):
        if e <= float(t["sea_level"]):
            return TerrainType.SEA.value
    if e < t["sea_level"]:
        return TerrainType.MARSH.value
    if e <= t["marsh_max"]:
        return TerrainType.MARSH.value
    if e <= t["plains_max"]:
        return TerrainType.PLAINS.value
    if e <= t["hills_max"]:
        return TerrainType.HILLS.value
    return TerrainType.MOUNTAIN.value


def _points_along_line(p0: Tuple[float, float], p1: Tuple[float, float]) -> List[Tuple[int, int]]:
    """Integer cells along a straight segment (grid Bresenham-lite)."""
    x0, y0 = p0
    x1, y1 = p1
    n = max(abs(x1 - x0), abs(y1 - y0))
    if n == 0:
        return [(int(round(x0)), int(round(y0)))]
    cells = []
    for i in range(n + 1):
        t = i / n
        cells.append((int(round(x0 + (x1 - x0) * t)), int(round(y0 + (y1 - y0) * t))))
    return cells


def carve_roads(
    rows: List[List[str]],
    roads: Sequence[Tuple[Tuple[int, int], Tuple[int, int]]],
) -> List[List[str]]:
    """Overwrite cells along given line segments with ROAD (in place on a copy)."""
    out = [row[:] for row in rows]
    height = len(out)
    width = len(out[0]) if height else 0
    for (p0, p1) in roads:
        for (x, y) in _points_along_line(p0, p1):
            if 0 <= y < height and 0 <= x < width:
                out[y][x] = TerrainType.ROAD.value
    return out


def build_grid_from_elevation(
    elevation: Sequence[Sequence[float]],
    thresholds: Optional[Dict[str, float]] = None,
    roads: Optional[Sequence[Tuple[Tuple[int, int], Tuple[int, int]]]] = None,
    engagement_radius_km: float = 2.0,
    retreat_edge: str = "west",
) -> Dict[str, Any]:
    """Build a scenario grid dict from a 2-D elevation array (row-major, [y][x])."""
    rows = [
        [classify_cell(elevation[y][x], thresholds) for x in range(len(elevation[y]))]
        for y in range(len(elevation))
    ]
    if roads:
        rows = carve_roads(rows, roads)
    height = len(rows)
    width = len(rows[0]) if height else 0
    return {
        "width": width,
        "height": height,
        "engagement_radius_km": engagement_radius_km,
        "retreat_edge": retreat_edge,
        "rows": rows,
    }


def grid_summary(grid: Dict[str, Any]) -> Dict[str, int]:
    """Count cells per terrain class (for provenance/QA reporting)."""
    counts: Dict[str, int] = {}
    for row in grid["rows"]:
        for cell in row:
            counts[cell] = counts.get(cell, 0) + 1
    return counts
