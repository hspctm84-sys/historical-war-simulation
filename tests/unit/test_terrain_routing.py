"""Unit tests for terrain-cost routing."""

from __future__ import annotations
import pytest

from war_sim.domain import MobilityClass
from war_sim.terrain import TerrainType, get_terrain_cost
from war_sim.routing import create_war_network, add_road_edge, calculate_optimal_route


class TestTerrainRouting:
    def test_terrain_costs_bounded(self) -> None:
        cost_inf = get_terrain_cost(TerrainType.MOUNTAIN, MobilityClass.INFANTRY)
        cost_cav = get_terrain_cost(TerrainType.MOUNTAIN, MobilityClass.HEAVY_CAVALRY)
        assert cost_cav > cost_inf  # Cavalry heavily penalised in mountains
        assert cost_inf >= 1.0

    def test_routing_prefers_road_over_rough_mountain(self) -> None:
        g = create_war_network()
        # Direct path over mountain: 10 km
        add_road_edge(g, "Gaegyeong", "Pyongyang", distance_km=10.0, terrain=TerrainType.MOUNTAIN)
        # Detour path over road: 15 km
        add_road_edge(g, "Gaegyeong", "Anju", distance_km=8.0, terrain=TerrainType.ROAD)
        add_road_edge(g, "Anju", "Pyongyang", distance_km=7.0, terrain=TerrainType.ROAD)

        # For Heavy Cavalry:
        # Mountain: 10 * 4.5 / 4 = 11.25 hours
        # Road detour: 15 * 0.9 / 4 = 3.375 hours -> Road should win!
        route = calculate_optimal_route(g, "Gaegyeong", "Pyongyang", mobility=MobilityClass.HEAVY_CAVALRY)
        assert route is not None
        assert route.path_nodes == ["Gaegyeong", "Anju", "Pyongyang"]
        assert route.total_distance_km == 15.0
