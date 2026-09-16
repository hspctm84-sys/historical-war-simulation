"""Regression guard for intentional synthetic-grid GIS exports without a CRS."""

from __future__ import annotations

import warnings

import geopandas as gpd

from war_sim.engine import SimulationScenario
from war_sim.gis import export_scenario_units_geopackage


def _synthetic_scenario() -> SimulationScenario:
    return SimulationScenario(
        scenario_id="SYNTHETIC-NO-CRS",
        name="Synthetic no-CRS validation",
        max_steps=1,
        units=[
            {
                "unit_id": "SYNTHETIC-UNIT",
                "side": "validation",
                "mobility_class": "infantry",
                "personnel_min": 100,
                "personnel_max": 100,
                "personnel_scenario": 100,
                "position_x": 0,
                "position_y": 0,
                "current_order": "hold",
            }
        ],
        grid={"width": 2, "height": 1, "rows": [["plains", "plains"]]},
    )


def test_synthetic_export_is_quiet_without_claiming_geographic_crs(tmp_path):
    output = tmp_path / "synthetic-no-crs.gpkg"

    with warnings.catch_warnings():
        warnings.filterwarnings(
            "error",
            message=r"'crs' was not provided.*",
            category=UserWarning,
        )
        export_scenario_units_geopackage(_synthetic_scenario(), output)

    frame = gpd.read_file(output, layer="initial_units")
    assert frame.crs is None or frame.crs.to_epsg() is None
