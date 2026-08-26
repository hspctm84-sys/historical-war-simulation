"""Deterministic NetworkX graph routing using terrain costs."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple
import networkx as nx
from pydantic import BaseModel

from war_sim.domain import MobilityClass
from war_sim.terrain import TerrainType, get_terrain_cost


class RouteSegment(BaseModel):
    from_node: str
    to_node: str
    distance_km: float
    terrain: TerrainType
    travel_time_hours: float


class RouteResult(BaseModel):
    total_distance_km: float
    total_hours: float
    path_nodes: List[str]
    segments: List[RouteSegment]


def create_war_network() -> nx.Graph:
    """Create an empty networkx graph for war simulation routing."""
    return nx.Graph()


def add_road_edge(
    graph: nx.Graph,
    u: str,
    v: str,
    distance_km: float,
    terrain: TerrainType = TerrainType.ROAD,
) -> None:
    """Add an edge with distance and terrain attributes."""
    graph.add_edge(u, v, distance_km=distance_km, terrain=terrain)


def calculate_optimal_route(
    graph: nx.Graph,
    source: str,
    target: str,
    mobility: MobilityClass = MobilityClass.INFANTRY,
    base_speed_kmh: float = 4.0,
) -> Optional[RouteResult]:
    """Find deterministic shortest-time path over terrain-weighted graph."""
    if not graph.has_node(source) or not graph.has_node(target):
        return None

    # Weight edge by time = distance / (base_speed / terrain_cost) = distance * terrain_cost / base_speed
    def weight_fn(u: str, v: str, edge_attrs: Dict) -> float:
        d = edge_attrs.get("distance_km", 1.0)
        t = edge_attrs.get("terrain", TerrainType.PLAINS)
        cost = get_terrain_cost(t, mobility)
        return (d * cost) / base_speed_kmh

    try:
        path = nx.shortest_path(graph, source=source, target=target, weight=weight_fn)
    except nx.NetworkXNoPath:
        return None

    segments: List[RouteSegment] = []
    total_dist = 0.0
    total_time = 0.0

    for i in range(len(path) - 1):
        u, v = path[i], path[i + 1]
        attrs = graph[u][v]
        d = attrs.get("distance_km", 1.0)
        t = attrs.get("terrain", TerrainType.PLAINS)
        cost = get_terrain_cost(t, mobility)
        eff_speed = base_speed_kmh / cost
        seg_time = d / eff_speed

        total_dist += d
        total_time += seg_time
        segments.append(
            RouteSegment(
                from_node=u,
                to_node=v,
                distance_km=d,
                terrain=t,
                travel_time_hours=round(seg_time, 2),
            )
        )

    return RouteResult(
        total_distance_km=round(total_dist, 2),
        total_hours=round(total_time, 2),
        path_nodes=path,
        segments=segments,
    )
