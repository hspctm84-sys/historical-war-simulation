"""Domain models for premodern war simulation engine.

UnitState, MobilityClass, Movement, Supply, and Force Status.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field


class MobilityClass(str, Enum):
    INFANTRY = "infantry"
    HEAVY_INFANTRY = "heavy_infantry"
    LIGHT_CAVALRY = "light_cavalry"
    HEAVY_CAVALRY = "heavy_cavalry"
    ARCHER = "archer"
    SIEGE = "siege"
    SUPPLY_TRAIN = "supply_train"
    NAVAL_TRANSPORT = "naval_transport"
    WARSHIP = "warship"


class UnitState(BaseModel):
    """Core state of a military unit at a given simulation time step."""

    unit_id: str
    side: str
    parent_command: Optional[str] = None
    mobility_class: MobilityClass
    personnel_min: int = Field(ge=0)
    personnel_max: int = Field(ge=0)
    personnel_scenario: int = Field(ge=0)
    
    # Position
    position_x: float
    position_y: float
    location_name: Optional[str] = None
    
    # State factors bounded [0, 1]
    supply_level: float = Field(default=1.0, ge=0.0, le=1.0)
    fatigue: float = Field(default=0.0, ge=0.0, le=1.0)
    morale: float = Field(default=1.0, ge=0.0, le=1.0)
    cohesion: float = Field(default=1.0, ge=0.0, le=1.0)
    readiness: float = Field(default=1.0, ge=0.0, le=1.0)
    
    # Orders and provenance
    current_order: str = "hold"
    order_target: Optional[str] = None  # unit_id of target for attack/march/retreat orders
    retreat_objective: Optional[Tuple[float, float]] = None
    provenance_ids: List[str] = Field(default_factory=list)
    assumption_ids: List[str] = Field(default_factory=list)

    # S2 Physical Invariants & Detailed Casualty Tracking
    casualties_killed: int = Field(default=0, ge=0)
    casualties_wounded: int = Field(default=0, ge=0)
    casualties_captured: int = Field(default=0, ge=0)
    casualties_routed: int = Field(default=0, ge=0)
    surrendered: bool = Field(default=False)


class MovementConfig(BaseModel):
    """Configuration factors for movement speed calculation."""

    base_speed_kmh: float = 4.0
    min_speed_kmh: float = 0.5


def calculate_effective_speed(
    unit: UnitState,
    terrain_cost: float = 1.0,
    weather_factor: float = 1.0,
    config: Optional[MovementConfig] = None,
) -> float:
    """Calculate effective speed using transparent multiplicative formula:
    effective_speed = (base_speed / terrain_cost) * weather * supply_factor * fatigue_factor
    """
    cfg = config or MovementConfig()
    t_cost = max(1.0, terrain_cost)
    w_factor = max(0.1, min(1.0, weather_factor))
    
    # Supply factor: <0.3 supply degrades speed linearly down to 0.4
    if unit.supply_level < 0.3:
        supply_factor = 0.4 + 2.0 * unit.supply_level
    else:
        supply_factor = 1.0
        
    # Fatigue factor: 1.0 - 0.5 * fatigue
    fatigue_factor = max(0.2, 1.0 - 0.5 * unit.fatigue)
    
    speed = (cfg.base_speed_kmh / t_cost) * w_factor * supply_factor * fatigue_factor
    return max(cfg.min_speed_kmh, round(speed, 3))
