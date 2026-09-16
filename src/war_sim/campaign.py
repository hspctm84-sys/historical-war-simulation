"""S6 campaign-only location and supply state.

This module deliberately has no battle-engine dependency. CampaignSession is
only authoritative for declared campaign routes, formation location/supply,
campaign time, and its validated action log.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator


CAMPAIGN_SESSION_VERSION = "s6.campaign_session.v1"
MAX_LOCATIONS = 64
MAX_ROUTES = 256
MAX_FORMATIONS = 128
DEFAULT_MAX_ACTIONS = 256
MAX_IDENTIFIER_LENGTH = 128
_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]*$"


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _sha256(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


class CampaignLocation(BaseModel):
    location_id: str = Field(min_length=1, max_length=MAX_IDENTIFIER_LENGTH, pattern=_ID_PATTERN)
    name: str = Field(min_length=1, max_length=MAX_IDENTIFIER_LENGTH)
    x: float
    y: float
    supply_hub: bool = False
    battle_id: Optional[str] = Field(default=None, min_length=1, max_length=MAX_IDENTIFIER_LENGTH, pattern=_ID_PATTERN)


class CampaignRoute(BaseModel):
    route_id: str = Field(min_length=1, max_length=MAX_IDENTIFIER_LENGTH, pattern=_ID_PATTERN)
    from_location: str = Field(min_length=1, max_length=MAX_IDENTIFIER_LENGTH, pattern=_ID_PATTERN)
    to_location: str = Field(min_length=1, max_length=MAX_IDENTIFIER_LENGTH, pattern=_ID_PATTERN)
    supply_cost: float = Field(ge=0.0, le=1.0)
    travel_steps: int = Field(ge=1)
    bidirectional: bool = False


class CampaignFormation(BaseModel):
    formation_id: str = Field(min_length=1, max_length=MAX_IDENTIFIER_LENGTH, pattern=_ID_PATTERN)
    side: str = Field(min_length=1, max_length=MAX_IDENTIFIER_LENGTH, pattern=_ID_PATTERN)
    current_location: str = Field(min_length=1, max_length=MAX_IDENTIFIER_LENGTH, pattern=_ID_PATTERN)
    supply_level: float = Field(default=1.0, ge=0.0, le=1.0)
    battle_unit_ids: List[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_battle_unit_ids(self) -> "CampaignFormation":
        if any(not item or len(item) > MAX_IDENTIFIER_LENGTH for item in self.battle_unit_ids):
            raise ValueError(f"battle unit identifiers must be 1..{MAX_IDENTIFIER_LENGTH} characters")
        if len(self.battle_unit_ids) != len(set(self.battle_unit_ids)):
            raise ValueError("battle_unit_ids must be unique within a formation")
        return self


class CampaignActionRecord(BaseModel):
    action_id: str
    issuing_side: str
    formation_id: str
    action: Literal["move", "resupply"]
    declared_campaign_step: int = Field(ge=0)
    parameters: Dict[str, Any] = Field(default_factory=dict)
    validation_result: Literal["valid"] = "valid"
    replay_order: int = Field(ge=0)


class CampaignScenario(BaseModel):
    campaign_id: str = Field(min_length=1, max_length=MAX_IDENTIFIER_LENGTH, pattern=_ID_PATTERN)
    campaign_version: str = Field(min_length=1, max_length=MAX_IDENTIFIER_LENGTH)
    label: str = Field(min_length=1, max_length=256)
    evidence_class: str = Field(min_length=1, max_length=MAX_IDENTIFIER_LENGTH)
    notes: str = Field(default="", max_length=4096)
    locations: List[CampaignLocation]
    routes: List[CampaignRoute]
    formations: List[CampaignFormation]

    @model_validator(mode="after")
    def validate_campaign_graph(self) -> "CampaignScenario":
        if len(self.locations) > MAX_LOCATIONS:
            raise ValueError(f"campaign supports at most {MAX_LOCATIONS} locations")
        if len(self.routes) > MAX_ROUTES:
            raise ValueError(f"campaign supports at most {MAX_ROUTES} routes")
        if len(self.formations) > MAX_FORMATIONS:
            raise ValueError(f"campaign supports at most {MAX_FORMATIONS} formations")

        location_ids = [item.location_id for item in self.locations]
        route_ids = [item.route_id for item in self.routes]
        formation_ids = [item.formation_id for item in self.formations]
        if len(location_ids) != len(set(location_ids)):
            raise ValueError("campaign location IDs must be unique")
        if len(route_ids) != len(set(route_ids)):
            raise ValueError("campaign route IDs must be unique")
        if len(formation_ids) != len(set(formation_ids)):
            raise ValueError("campaign formation IDs must be unique")

        known_locations = set(location_ids)
        for route in self.routes:
            if route.from_location not in known_locations or route.to_location not in known_locations:
                raise ValueError(f"route {route.route_id} references an unknown location")
            if route.from_location == route.to_location:
                raise ValueError(f"route {route.route_id} must connect distinct locations")
        for formation in self.formations:
            if formation.current_location not in known_locations:
                raise ValueError(f"formation {formation.formation_id} references an unknown location")
        return self


class CampaignSession:
    """Deterministic campaign location/supply session for one faction."""

    def __init__(
        self,
        scenario: CampaignScenario,
        faction: str,
        max_actions: int = DEFAULT_MAX_ACTIONS,
    ) -> None:
        if not isinstance(max_actions, int) or max_actions < 1:
            raise ValueError("max_actions must be a positive integer")
        self.scenario = scenario.model_copy(deep=True)
        self.faction = str(faction)
        sides = {formation.side for formation in self.scenario.formations}
        if self.faction not in sides:
            raise ValueError(f"unknown campaign faction {self.faction!r}; available={sorted(sides)}")
        self.max_actions = max_actions
        self.campaign_step = 0
        self._formations: Dict[str, CampaignFormation] = {
            item.formation_id: item.model_copy(deep=True) for item in self.scenario.formations
        }
        self.action_log: List[CampaignActionRecord] = []

    def _ordered_formations(self) -> List[CampaignFormation]:
        return [self._formations[key] for key in sorted(self._formations)]

    def _state_payload(self) -> Dict[str, Any]:
        return {
            "scenario": self.scenario.model_dump(),
            "faction": self.faction,
            "campaign_step": self.campaign_step,
            "formations": [item.model_dump() for item in self._ordered_formations()],
            "action_log": [item.model_dump() for item in self.action_log],
        }

    def state(self) -> Dict[str, Any]:
        formations = [item.model_dump() for item in self._ordered_formations()]
        actions = [item.model_dump() for item in self.action_log]
        return {
            "session_version": CAMPAIGN_SESSION_VERSION,
            "campaign_id": self.scenario.campaign_id,
            "campaign_version": self.scenario.campaign_version,
            "label": self.scenario.label,
            "evidence_class": self.scenario.evidence_class,
            "notes": self.scenario.notes,
            "faction": self.faction,
            "campaign_step": self.campaign_step,
            "locations": [item.model_dump() for item in self.scenario.locations],
            "routes": [item.model_dump() for item in self.scenario.routes],
            "formations": formations,
            "action_log": actions,
            "state_identity": _sha256(self._state_payload()),
        }

    def _check_capacity(self) -> None:
        if len(self.action_log) >= self.max_actions:
            raise ValueError(f"campaign action limit reached ({self.max_actions})")

    def _owned_formation(self, formation_id: str) -> CampaignFormation:
        formation = self._formations.get(str(formation_id))
        if formation is None:
            raise ValueError(f"unknown formation {formation_id!r}")
        if formation.side != self.faction:
            raise ValueError(f"formation {formation_id} is not owned by selected faction {self.faction}")
        return formation

    def _route_for(self, origin: str, destination: str) -> Optional[CampaignRoute]:
        for route in self.scenario.routes:
            if route.from_location == origin and route.to_location == destination:
                return route
            if route.bidirectional and route.to_location == origin and route.from_location == destination:
                return route
        return None

    def _record(
        self,
        *,
        formation: CampaignFormation,
        action: Literal["move", "resupply"],
        parameters: Dict[str, Any],
    ) -> CampaignActionRecord:
        replay_order = len(self.action_log)
        return CampaignActionRecord(
            action_id=(
                f"S6-{self.scenario.campaign_id}-{replay_order:04d}-"
                f"{formation.formation_id}-{action}"
            ),
            issuing_side=self.faction,
            formation_id=formation.formation_id,
            action=action,
            declared_campaign_step=self.campaign_step,
            parameters=parameters,
            replay_order=replay_order,
        )

    def move(self, formation_id: str, destination: str) -> CampaignActionRecord:
        """Move an owned formation along one declared route after full validation."""
        self._check_capacity()
        formation = self._owned_formation(formation_id)
        destination = str(destination)
        if destination not in {item.location_id for item in self.scenario.locations}:
            raise ValueError(f"unknown destination {destination!r}")
        route = self._route_for(formation.current_location, destination)
        if route is None:
            raise ValueError(
                f"no declared route from {formation.current_location!r} to {destination!r}"
            )
        if formation.supply_level + 1e-12 < route.supply_cost:
            raise ValueError("insufficient supply for campaign movement")

        new_supply = round(formation.supply_level - route.supply_cost, 6)
        record = self._record(
            formation=formation,
            action="move",
            parameters={"destination": destination, "route_id": route.route_id},
        )

        formation.current_location = destination
        formation.supply_level = new_supply
        self.campaign_step += route.travel_steps
        self.action_log.append(record)
        return record.model_copy(deep=True)

    def resupply(self, formation_id: str) -> CampaignActionRecord:
        """Restore an owned formation's supply at a declared supply hub."""
        self._check_capacity()
        formation = self._owned_formation(formation_id)
        location = next(
            (item for item in self.scenario.locations if item.location_id == formation.current_location),
            None,
        )
        if location is None or not location.supply_hub:
            raise ValueError("resupply requires the formation to be at a supply hub")

        record = self._record(
            formation=formation,
            action="resupply",
            parameters={"location_id": location.location_id},
        )
        formation.supply_level = 1.0
        self.action_log.append(record)
        return record.model_copy(deep=True)
