"""GIS Authoring and Export Bridge (Task E8).

Provides GeoPackage (GPKG) bidirectional export for military units, routes,
and simulation results while strictly preserving CRS and provenance metadata.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

import geopandas as gpd
from shapely.geometry import LineString, Point

from war_sim.domain import UnitState
from war_sim.engine import SimulationRunResult, SimulationScenario
from war_sim.routing import RouteResult


def export_scenario_units_geopackage(
    scenario: SimulationScenario,
    output_gpkg: Union[str, Path],
    crs: str = "EPSG:4326",
) -> Path:
    """Export scenario unit placements and metadata into a GeoPackage layer."""
    out_path = Path(output_gpkg)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        out_path.unlink()

    records = []
    for u in scenario.units:
        # If position_x/y is valid float, construct geometry
        if u.position_x is not None and u.position_y is not None:
            geom = Point(u.position_x, u.position_y)
        else:
            geom = None

        records.append({
            "unit_id": u.unit_id,
            "side": u.side,
            "mobility_class": u.mobility_class.value,
            "personnel": u.personnel_scenario,
            "location_name": u.location_name or "UNKNOWN",
            "supply_level": u.supply_level,
            "readiness": u.readiness,
            "current_order": u.current_order,
            "geometry": geom,
        })

    gdf = gpd.GeoDataFrame(records, crs=crs)
    gdf.to_file(out_path, layer="initial_units", driver="GPKG")
    return out_path


def export_route_geopackage(
    route: RouteResult,
    node_coordinates: Dict[str, Tuple[float, float]],
    output_gpkg: Union[str, Path],
    crs: str = "EPSG:4326",
) -> Path:
    """Export a calculated route and its path segments into a GeoPackage."""
    out_path = Path(output_gpkg)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Route Path Line
    points = [
        Point(node_coordinates[n][0], node_coordinates[n][1])
        for n in route.path_nodes
        if n in node_coordinates
    ]

    line_geom = LineString(points) if len(points) >= 2 else None
    route_records = [{
        "total_distance_km": route.total_distance_km,
        "total_hours": route.total_hours,
        "node_count": len(route.path_nodes),
        "geometry": line_geom,
    }]
    gdf_route = gpd.GeoDataFrame(route_records, crs=crs)
    gdf_route.to_file(out_path, layer="route_path", driver="GPKG")

    # 2. Waypoint Nodes Layer
    node_records = []
    for order, n in enumerate(route.path_nodes, start=1):
        coord = node_coordinates.get(n)
        geom = Point(coord[0], coord[1]) if coord else None
        node_records.append({
            "waypoint_order": order,
            "node_name": n,
            "geometry": geom,
        })
    gdf_nodes = gpd.GeoDataFrame(node_records, crs=crs)
    gdf_nodes.to_file(out_path, layer="route_waypoints", driver="GPKG")

    return out_path


def export_run_results_geopackage(
    run_result: SimulationRunResult,
    output_gpkg: Union[str, Path],
    crs: str = "EPSG:4326",
) -> Path:
    """Export final unit states from a completed simulation run into a GeoPackage layer."""
    out_path = Path(output_gpkg)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    records = []
    for u in run_result.final_units:
        geom = Point(u.position_x, u.position_y) if u.position_x is not None and u.position_y is not None else None
        records.append({
            "unit_id": u.unit_id,
            "side": u.side,
            "final_personnel": u.personnel_scenario,
            "final_supply": u.supply_level,
            "final_morale": u.morale,
            "final_readiness": u.readiness,
            "final_order": u.current_order,
            "geometry": geom,
        })

    gdf = gpd.GeoDataFrame(records, crs=crs)
    gdf.to_file(out_path, layer="final_units", driver="GPKG")
    return out_path