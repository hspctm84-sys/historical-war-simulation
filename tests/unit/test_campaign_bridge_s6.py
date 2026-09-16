"""S6 campaign-to-battle bridge contract tests."""

from __future__ import annotations

import hashlib
import json

import pytest

from war_sim.campaign import CampaignFormation, CampaignLocation, CampaignScenario, CampaignSession
from war_sim.campaign_bridge import CampaignBattleBridge
from war_sim.domain import MobilityClass, UnitState
from war_sim.engine import SimulationScenario
from war_sim.playable import PlayableSession


def _sha(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def mini_battle() -> SimulationScenario:
    return SimulationScenario(
        scenario_id="SCN-S6-BRIDGE",
        name="S6 bridge battle",
        units=[
            UnitState(
                unit_id="BLUE-A",
                side="blue",
                mobility_class=MobilityClass.INFANTRY,
                personnel_min=1000,
                personnel_max=1000,
                personnel_scenario=1000,
                position_x=2.0,
                position_y=5.0,
                supply_level=0.9,
                morale=0.8,
                readiness=0.85,
                current_order="hold",
            ),
            UnitState(
                unit_id="RED-A",
                side="red",
                mobility_class=MobilityClass.INFANTRY,
                personnel_min=900,
                personnel_max=900,
                personnel_scenario=900,
                position_x=12.0,
                position_y=5.0,
                supply_level=0.8,
                morale=0.75,
                readiness=0.8,
                current_order="hold",
            ),
        ],
        max_steps=4,
        seed=66,
        grid={"width": 16, "height": 10, "rows": [["plains"] * 16 for _ in range(10)]},
    )


def bridge_campaign(*, location: str = "BATTLE", mapped_unit: str = "BLUE-A") -> CampaignSession:
    scenario = CampaignScenario(
        campaign_id="S6-BRIDGE-CAMPAIGN",
        campaign_version="s6.v1",
        label="bridge synthetic",
        evidence_class="synthetic_validation",
        notes="test-only",
        locations=[
            CampaignLocation(location_id="REAR", name="Rear", x=0.0, y=0.0, supply_hub=True),
            CampaignLocation(location_id="BATTLE", name="Battle", x=1.0, y=0.0, battle_id="guju"),
        ],
        routes=[],
        formations=[
            CampaignFormation(
                formation_id="BLUE-FORM",
                side="blue",
                current_location=location,
                supply_level=0.35,
                battle_unit_ids=[mapped_unit],
            )
        ],
    )
    return CampaignSession(scenario, faction="blue")


def _unit(scenario: SimulationScenario, unit_id: str) -> UnitState:
    return next(unit for unit in scenario.units if unit.unit_id == unit_id)


def test_bridge_changes_only_mapped_supply_on_deep_copy_and_records_provenance():
    campaign = bridge_campaign()
    canonical = mini_battle()
    before_dump = canonical.model_dump()
    before_sha = _sha(before_dump)

    playable, receipt = CampaignBattleBridge().launch(campaign, "BLUE-FORM", "guju", canonical)

    assert isinstance(playable, PlayableSession)
    assert playable.faction == "blue"
    assert _unit(playable.base_scenario, "BLUE-A").supply_level == pytest.approx(0.35)
    assert _unit(playable.base_scenario, "RED-A").supply_level == pytest.approx(0.8)

    copied = playable.base_scenario.model_dump()
    expected = json.loads(json.dumps(before_dump))
    blue = next(unit for unit in expected["units"] if unit["unit_id"] == "BLUE-A")
    blue["supply_level"] = 0.35
    assert copied == expected

    assert canonical.model_dump() == before_dump
    assert _sha(canonical.model_dump()) == before_sha
    assert receipt["campaign_id"] == "S6-BRIDGE-CAMPAIGN"
    assert receipt["campaign_state_identity"] == campaign.state()["state_identity"]
    assert receipt["formation_id"] == "BLUE-FORM"
    assert receipt["battle_id"] == "guju"
    assert receipt["scenario_id"] == canonical.scenario_id
    assert receipt["canonical_battle_scenario_sha256"] == before_sha
    assert receipt["overrides"] == [
        {
            "unit_id": "BLUE-A",
            "field": "supply_level",
            "previous_value": 0.9,
            "new_value": 0.35,
        }
    ]
    assert len(receipt["receipt_sha256"]) == 64
    unhashed = {key: value for key, value in receipt.items() if key != "receipt_sha256"}
    assert receipt["receipt_sha256"] == _sha(unhashed)


def test_bridge_receipt_is_repeatable_for_identical_inputs():
    battle = mini_battle()
    _, first = CampaignBattleBridge().launch(bridge_campaign(), "BLUE-FORM", "guju", battle)
    _, second = CampaignBattleBridge().launch(bridge_campaign(), "BLUE-FORM", "guju", battle)
    assert first == second


def test_bridge_rejects_launch_from_wrong_location_without_mutation():
    campaign = bridge_campaign(location="REAR")
    battle = mini_battle()
    campaign_before = campaign.state()["state_identity"]
    battle_before = battle.model_dump()
    with pytest.raises(ValueError, match="anchor|location"):
        CampaignBattleBridge().launch(campaign, "BLUE-FORM", "guju", battle)
    assert campaign.state()["state_identity"] == campaign_before
    assert battle.model_dump() == battle_before


def test_bridge_rejects_enemy_unit_mapping_without_mutation():
    campaign = bridge_campaign(mapped_unit="RED-A")
    battle = mini_battle()
    campaign_before = campaign.state()["state_identity"]
    battle_before = battle.model_dump()
    with pytest.raises(ValueError, match="side|owned"):
        CampaignBattleBridge().launch(campaign, "BLUE-FORM", "guju", battle)
    assert campaign.state()["state_identity"] == campaign_before
    assert battle.model_dump() == battle_before
