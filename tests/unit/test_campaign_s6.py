"""S6 campaign-only state and validation tests."""

from __future__ import annotations

import pytest

from war_sim.campaign import (
    CampaignFormation,
    CampaignLocation,
    CampaignRoute,
    CampaignScenario,
    CampaignSession,
)


def mini_campaign() -> CampaignScenario:
    return CampaignScenario(
        campaign_id="S6-MINI",
        campaign_version="s6.v1",
        label="S6 synthetic mini",
        evidence_class="synthetic_validation",
        notes="test-only synthetic validation fixture",
        locations=[
            CampaignLocation(location_id="REAR", name="Rear", x=0.0, y=0.0, supply_hub=True),
            CampaignLocation(location_id="STAGE", name="Stage", x=1.0, y=0.0),
            CampaignLocation(location_id="BATTLE", name="Battle", x=2.0, y=0.0, battle_id="guju"),
        ],
        routes=[
            CampaignRoute(route_id="R1", from_location="REAR", to_location="STAGE", supply_cost=0.2, travel_steps=1, bidirectional=True),
            CampaignRoute(route_id="R2", from_location="STAGE", to_location="BATTLE", supply_cost=0.3, travel_steps=2, bidirectional=False),
        ],
        formations=[
            CampaignFormation(formation_id="BLUE-FORM", side="blue", current_location="REAR", supply_level=0.6, battle_unit_ids=["BLUE-A"]),
            CampaignFormation(formation_id="RED-FORM", side="red", current_location="BATTLE", supply_level=0.9, battle_unit_ids=["RED-A"]),
        ],
    )


def _formation(state: dict, formation_id: str) -> dict:
    return next(item for item in state["formations"] if item["formation_id"] == formation_id)


def test_campaign_state_is_deterministic_and_visibly_synthetic():
    a = CampaignSession(mini_campaign(), faction="blue")
    b = CampaignSession(mini_campaign(), faction="blue")
    assert a.state() == b.state()
    assert a.state()["evidence_class"] == "synthetic_validation"
    assert a.state()["campaign_step"] == 0
    assert a.state()["action_log"] == []
    assert len(a.state()["state_identity"]) == 64


def test_move_consumes_declared_supply_and_advances_time():
    session = CampaignSession(mini_campaign(), faction="blue")
    before = session.state()["state_identity"]
    record = session.move("BLUE-FORM", "STAGE")
    state = session.state()
    assert record.action == "move"
    assert record.replay_order == 0
    assert record.validation_result == "valid"
    assert record.parameters == {"destination": "STAGE", "route_id": "R1"}
    assert state["campaign_step"] == 1
    assert _formation(state, "BLUE-FORM")["current_location"] == "STAGE"
    assert _formation(state, "BLUE-FORM")["supply_level"] == pytest.approx(0.4)
    assert state["state_identity"] != before


def test_resupply_requires_owned_formation_at_supply_hub():
    session = CampaignSession(mini_campaign(), faction="blue")
    record = session.resupply("BLUE-FORM")
    assert record.replay_order == 0
    assert _formation(session.state(), "BLUE-FORM")["supply_level"] == 1.0

    session.move("BLUE-FORM", "STAGE")
    before = session.state()
    with pytest.raises(ValueError, match="supply hub"):
        session.resupply("BLUE-FORM")
    assert session.state()["state_identity"] == before["state_identity"]


def test_invalid_campaign_actions_fail_without_mutation():
    session = CampaignSession(mini_campaign(), faction="blue")
    before = session.state()
    for call in (
        lambda: session.move("RED-FORM", "STAGE"),
        lambda: session.move("BLUE-FORM", "BATTLE"),
        lambda: session.move("MISSING", "STAGE"),
    ):
        with pytest.raises(ValueError):
            call()
        assert session.state()["state_identity"] == before["state_identity"]
        assert session.state()["action_log"] == []


def test_move_rejects_insufficient_supply_before_mutation():
    scenario = mini_campaign().model_copy(deep=True)
    scenario.formations[0].supply_level = 0.1
    session = CampaignSession(scenario, faction="blue")
    before = session.state()["state_identity"]
    with pytest.raises(ValueError, match="supply"):
        session.move("BLUE-FORM", "STAGE")
    assert session.state()["state_identity"] == before


def test_action_cap_fails_before_257th_mutation():
    scenario = CampaignScenario(
        campaign_id="S6-CAP",
        campaign_version="s6.v1",
        label="cap",
        evidence_class="synthetic_validation",
        notes="test",
        locations=[CampaignLocation(location_id="HUB", name="Hub", x=0.0, y=0.0, supply_hub=True)],
        routes=[],
        formations=[CampaignFormation(formation_id="BLUE-FORM", side="blue", current_location="HUB", supply_level=0.5)],
    )
    session = CampaignSession(scenario, faction="blue", max_actions=256)
    for _ in range(256):
        session.resupply("BLUE-FORM")
    before = session.state()["state_identity"]
    assert len(session.state()["action_log"]) == 256
    with pytest.raises(ValueError, match="action limit"):
        session.resupply("BLUE-FORM")
    assert session.state()["state_identity"] == before
    assert len(session.state()["action_log"]) == 256


def test_scenario_object_caps_are_enforced():
    locations = [CampaignLocation(location_id=f"L{i}", name=str(i), x=float(i), y=0.0) for i in range(65)]
    with pytest.raises(ValueError, match="64"):
        CampaignScenario(
            campaign_id="TOO-MANY",
            campaign_version="s6.v1",
            label="too many",
            evidence_class="synthetic_validation",
            notes="test",
            locations=locations,
            routes=[],
            formations=[],
        )
