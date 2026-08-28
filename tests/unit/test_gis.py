"""Unit tests for Task E8: GIS Authoring Bridge & GeoPackage export."""

from __future__ import annotations

import tempfile
from pathlib import Path
import geopandas as gpd
import pytest

from war_sim.domain import MobilityClass, UnitState
from war_sim.engine import SimulationScenario, run_scenario
from war_sim.gis import (
    export_route_geopackage,
    export_run_results_geopackage,
    export_scenario_units_geopackage,
)
from war_sim.routing import RouteResult, RouteSegment
from war_sim.terrain import TerrainType


@pytest.fixture
def synthetic_scenario() -> SimulationScenario:
    u1 = UnitState(
        unit_id="U1",
        side="Joseon",
        mobility_class=MobilityClass.INFANTRY,
        personnel_min=800,
        personnel_max=1200,
        personnel_scenario=1000,
        position_x=128.43,
        position_y=34.79,
        location_name="Hansan Base",
        supply_level=1.0,
        current_order="march",
    )
    u2 = UnitState(
        unit_id="U2",
        side="Japan",
        mobility_class=MobilityClass.HEAVY_INFANTRY,
        personnel_min=1200,
        personnel_max=1800,
        personnel_scenario=1500,
        position_x=128.48,
        position_y=34.80,
        location_name="Gyeon-nae-ryang",
        supply_level=0.8,
        current_order="hold",
    )
    return SimulationScenario(
        scenario_id="SCEN_HANSAN_GIS",
        name="Hansando GIS Test Scenario",
        units=[u1, u2],
        max_steps=5,
        seed=42,
    )


def test_scenario_units_geopackage_export(synthetic_scenario: SimulationScenario):
    with tempfile.TemporaryDirectory() as tmp_dir:
        gpkg_path = Path(tmp_dir) / "scenario_units.gpkg"
        export_scenario_units_geopackage(synthetic_scenario, gpkg_path, crs="EPSG:4326")

        assert gpkg_path.exists()
        gdf = gpd.read_file(gpkg_path, layer="initial_units")
        assert len(gdf) == 2
        assert str(gdf.crs) == "EPSG:4326"
        assert gdf.loc[gdf["unit_id"] == "U1", "location_name"].values[0] == "Hansan Base"
        assert gdf.loc[gdf["unit_id"] == "U1", "geometry"].values[0].x == pytest.approx(128.43)


def test_route_geopackage_export():
    route = RouteResult(
        total_distance_km=18.0,
        total_hours=4.5,
        path_nodes=["Hansan", "Gyeon-nae-ryang", "Open Bay"],
        segments=[
            RouteSegment(from_node="Hansan", to_node="Gyeon-nae-ryang", distance_km=8.0, terrain=TerrainType.ROAD, travel_time_hours=2.0),
            RouteSegment(from_node="Gyeon-nae-ryang", to_node="Open Bay", distance_km=10.0, terrain=TerrainType.PLAINS, travel_time_hours=2.5),
        ],
    )
    coords = {
        "Hansan": (128.43, 34.79),
        "Gyeon-nae-ryang": (128.45, 34.82),
        "Open Bay": (128.48, 34.80),
    }

    with tempfile.TemporaryDirectory() as tmp_dir:
        gpkg_path = Path(tmp_dir) / "route_export.gpkg"
        export_route_geopackage(route, coords, gpkg_path, crs="EPSG:4326")

        assert gpkg_path.exists()
        gdf_route = gpd.read_file(gpkg_path, layer="route_path")
        gdf_waypoints = gpd.read_file(gpkg_path, layer="route_waypoints")

        assert len(gdf_route) == 1
        assert len(gdf_waypoints) == 3
        assert str(gdf_route.crs) == "EPSG:4326"
        assert gdf_route["total_distance_km"].values[0] == 18.0


def test_run_results_geopackage_export(synthetic_scenario: SimulationScenario):
    result = run_scenario(synthetic_scenario)

    with tempfile.TemporaryDirectory() as tmp_dir:
        gpkg_path = Path(tmp_dir) / "run_results.gpkg"
        export_run_results_geopackage(result, gpkg_path, crs="EPSG:4326")

        assert gpkg_path.exists()
        gdf = gpd.read_file(gpkg_path, layer="final_units")
        assert len(gdf) == 2
        assert str(gdf.crs) == "EPSG:4326"
        assert "final_personnel" in gdf.columns