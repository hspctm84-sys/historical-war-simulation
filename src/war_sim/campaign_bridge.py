"""One-way S6 bridge from campaign state into an authoritative battle session.

The bridge never mutates the campaign session or canonical battle scenario. It
may only copy the selected campaign formation's supply level into explicitly
mapped, same-side battle units before constructing a normal PlayableSession.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Tuple

from war_sim.campaign import CampaignSession
from war_sim.engine import SimulationScenario
from war_sim.playable import PlayableSession


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _sha256(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


class CampaignBattleBridge:
    """Validate and materialize a campaign-to-battle supply handoff."""

    def launch(
        self,
        campaign: CampaignSession,
        formation_id: str,
        battle_id: str,
        battle_scenario: SimulationScenario,
    ) -> Tuple[PlayableSession, Dict[str, Any]]:
        campaign_state = campaign.state()
        formation = next(
            (item for item in campaign_state["formations"] if item["formation_id"] == str(formation_id)),
            None,
        )
        if formation is None:
            raise ValueError(f"unknown campaign formation {formation_id!r}")
        if formation["side"] != campaign.faction:
            raise ValueError(
                f"formation {formation_id} is not owned by selected campaign side {campaign.faction}"
            )

        location = next(
            (
                item
                for item in campaign_state["locations"]
                if item["location_id"] == formation["current_location"]
            ),
            None,
        )
        if location is None:
            raise ValueError("campaign formation location is missing")
        if location.get("battle_id") != str(battle_id):
            raise ValueError(
                f"formation location {location['location_id']!r} is not the requested battle anchor"
            )

        canonical_dump = battle_scenario.model_dump()
        canonical_sha = _sha256(canonical_dump)
        battle_sides = {unit.side for unit in battle_scenario.units}
        if campaign.faction not in battle_sides:
            raise ValueError(f"campaign side {campaign.faction!r} is not present in battle scenario")

        copied = battle_scenario.model_copy(deep=True)
        copied_units = {unit.unit_id: unit for unit in copied.units}
        overrides = []
        for unit_id in formation.get("battle_unit_ids", []):
            unit = copied_units.get(unit_id)
            if unit is None:
                raise ValueError(f"mapped battle unit {unit_id!r} does not exist")
            if unit.side != formation["side"] or unit.side != campaign.faction:
                raise ValueError(
                    f"mapped battle unit {unit_id!r} side {unit.side!r} is not owned by campaign side {campaign.faction!r}"
                )
            previous = unit.supply_level
            new_value = float(formation["supply_level"])
            overrides.append(
                {
                    "unit_id": unit.unit_id,
                    "field": "supply_level",
                    "previous_value": previous,
                    "new_value": new_value,
                }
            )

        # Mutation occurs only after all mappings have validated.
        for override in overrides:
            copied_units[override["unit_id"]].supply_level = override["new_value"]

        receipt: Dict[str, Any] = {
            "campaign_id": campaign_state["campaign_id"],
            "campaign_version": campaign_state["campaign_version"],
            "campaign_state_identity": campaign_state["state_identity"],
            "formation_id": formation["formation_id"],
            "battle_id": str(battle_id),
            "scenario_id": battle_scenario.scenario_id,
            "canonical_battle_scenario_sha256": canonical_sha,
            "overrides": overrides,
        }
        receipt["receipt_sha256"] = _sha256(receipt)

        playable = PlayableSession(copied, faction=campaign.faction)
        return playable, receipt
