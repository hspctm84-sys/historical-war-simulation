"""Terrain and cost modeling for premodern movement."""

from __future__ import annotations

from enum import Enum
from typing import Dict
from pydantic import BaseModel

from war_sim.domain import MobilityClass


class TerrainType(str, Enum):
    PLAINS = "plains"
    ROAD = "road"
    HILLS = "hills"
    MOUNTAIN = "mountain"
    FOREST = "forest"
    RIVER_CROSSING = "river_crossing"
    MARSH = "marsh"
    SEA = "sea"  # T13: navigable water for naval scenarios (DEM elev <= sea_level)


# Base terrain cost table (>= 1.0)
BASE_TERRAIN_COSTS: Dict[TerrainType, Dict[MobilityClass, float]] = {
    TerrainType.ROAD: {
        MobilityClass.INFANTRY: 1.0,
        MobilityClass.HEAVY_INFANTRY: 1.0,
        MobilityClass.LIGHT_CAVALRY: 0.8,
        MobilityClass.HEAVY_CAVALRY: 0.9,
        MobilityClass.ARCHER: 1.0,
        MobilityClass.SIEGE: 1.2,
        MobilityClass.SUPPLY_TRAIN: 1.1,
            MobilityClass.WARSHIP: 9.0,
        MobilityClass.NAVAL_TRANSPORT: 9.0,
},
    TerrainType.PLAINS: {
        MobilityClass.INFANTRY: 1.1,
        MobilityClass.HEAVY_INFANTRY: 1.2,
        MobilityClass.LIGHT_CAVALRY: 1.0,
        MobilityClass.HEAVY_CAVALRY: 1.1,
        MobilityClass.ARCHER: 1.1,
        MobilityClass.SIEGE: 1.8,
        MobilityClass.SUPPLY_TRAIN: 1.5,
            MobilityClass.WARSHIP: 9.0,
        MobilityClass.NAVAL_TRANSPORT: 9.0,
},
    TerrainType.HILLS: {
        MobilityClass.INFANTRY: 1.5,
        MobilityClass.HEAVY_INFANTRY: 1.8,
        MobilityClass.LIGHT_CAVALRY: 1.7,
        MobilityClass.HEAVY_CAVALRY: 2.2,
        MobilityClass.ARCHER: 1.4,
        MobilityClass.SIEGE: 3.0,
        MobilityClass.SUPPLY_TRAIN: 2.5,
            MobilityClass.WARSHIP: 9.0,
        MobilityClass.NAVAL_TRANSPORT: 9.0,
},
    TerrainType.MOUNTAIN: {
        MobilityClass.INFANTRY: 2.5,
        MobilityClass.HEAVY_INFANTRY: 3.2,
        MobilityClass.LIGHT_CAVALRY: 3.0,
        MobilityClass.HEAVY_CAVALRY: 4.5,
        MobilityClass.ARCHER: 2.2,
        MobilityClass.SIEGE: 8.0,
        MobilityClass.SUPPLY_TRAIN: 6.0,
            MobilityClass.WARSHIP: 9.0,
        MobilityClass.NAVAL_TRANSPORT: 9.0,
},
    TerrainType.FOREST: {
        MobilityClass.INFANTRY: 1.6,
        MobilityClass.HEAVY_INFANTRY: 2.0,
        MobilityClass.LIGHT_CAVALRY: 2.2,
        MobilityClass.HEAVY_CAVALRY: 3.0,
        MobilityClass.ARCHER: 1.5,
        MobilityClass.SIEGE: 4.0,
        MobilityClass.SUPPLY_TRAIN: 3.0,
            MobilityClass.WARSHIP: 9.0,
        MobilityClass.NAVAL_TRANSPORT: 9.0,
},
    TerrainType.RIVER_CROSSING: {
        MobilityClass.INFANTRY: 2.0,
        MobilityClass.HEAVY_INFANTRY: 2.5,
        MobilityClass.LIGHT_CAVALRY: 2.0,
        MobilityClass.HEAVY_CAVALRY: 2.8,
        MobilityClass.ARCHER: 2.0,
        MobilityClass.SIEGE: 5.0,
        MobilityClass.SUPPLY_TRAIN: 4.0,
            MobilityClass.WARSHIP: 9.0,
        MobilityClass.NAVAL_TRANSPORT: 9.0,
},
    TerrainType.MARSH: {
        MobilityClass.INFANTRY: 2.8,
        MobilityClass.HEAVY_INFANTRY: 3.8,
        MobilityClass.LIGHT_CAVALRY: 3.5,
        MobilityClass.HEAVY_CAVALRY: 5.5,
        MobilityClass.ARCHER: 2.5,
        MobilityClass.SIEGE: 9.0,
        MobilityClass.SUPPLY_TRAIN: 7.0,
    },
    # T13 sea: free for naval classes; land powers cannot maneuver on water
    # (very high cost = effectively stalled, kept finite so the engine never
    # divides by zero or hard-blocks legacy land scenarios).
    TerrainType.SEA: {
        MobilityClass.WARSHIP: 1.0,
        MobilityClass.NAVAL_TRANSPORT: 1.0,
        MobilityClass.INFANTRY: 9.0,
        MobilityClass.HEAVY_INFANTRY: 9.0,
        MobilityClass.LIGHT_CAVALRY: 9.0,
        MobilityClass.HEAVY_CAVALRY: 9.0,
        MobilityClass.ARCHER: 9.0,
        MobilityClass.SIEGE: 9.0,
        MobilityClass.SUPPLY_TRAIN: 9.0,
    },
}


def get_terrain_cost(terrain: TerrainType, mobility: MobilityClass) -> float:
    """Return explicit cost factor >= 1.0 (or road discount >= 0.8)."""
    table = BASE_TERRAIN_COSTS.get(terrain, {})
    return max(0.5, table.get(mobility, 1.5))
