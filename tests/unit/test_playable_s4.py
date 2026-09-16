"""S4 authoritative playable-session tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from war_sim.domain import MobilityClass, UnitState
from war_sim.engine import SimulationScenario
from war_sim.playable import PlayableSession


def mini_scenario() -> SimulationScenario:
    return SimulationScenario(
        scenario_id="SCN-S4-MINI",
        name="S4 mini",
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
                current_order="hold",
            ),
            UnitState(
                unit_id="BLUE-B",
                side="blue",
                mobility_class=MobilityClass.INFANTRY,
                personnel_min=800,
                personnel_max=800,
                personnel_scenario=800,
                position_x=3.0,
                position_y=5.0,
                current_order="hold",
            ),
            UnitState(
                unit_id="RED-A",
                side="red",
                mobility_class=MobilityClass.INFANTRY,
                personnel_min=1000,
                personnel_max=1000,
                personnel_scenario=1000,
                position_x=14.0,
                position_y=5.0,
                current_order="hold",
            ),
        ],
        max_steps=5,
        seed=44,
        grid={
            "width": 20,
            "height": 10,
            "cell_km": 1.0,
            "routing": False,
            "rows": [["plains"] * 20 for _ in range(10)],
        },
    )


def _unit(state: dict, unit_id: str) -> dict:
    return next(unit for unit in state["units"] if unit["unit_id"] == unit_id)


@pytest.mark.parametrize(
    ("action", "target", "expected_order", "expected_target"),
    [
        ("hold", None, "hold", None),
        ("retreat", None, "retreat", None),
        ("attack", "RED-A", "attack", "RED-A"),
        ("move", "BLUE-B", "march", "BLUE-B"),
    ],
)
def test_all_four_commands_enter_authoritative_engine_state(action, target, expected_order, expected_target):
    session = PlayableSession(mini_scenario(), faction="blue")
    record = session.issue_command("BLUE-A", action, target=target)
    assert record.validation_result == "valid"
    assert record.declared_time_step == 1

    state = session.advance()
    unit = _unit(state, "BLUE-A")
    assert unit["current_order"] == expected_order
    assert unit["order_target"] == expected_target
    assert any(
        event["event_type"] == "rule_triggered"
        and event["payload"].get("target_unit") == "BLUE-A"
        for event in state["events"]
    )


def test_invalid_ownership_or_attack_target_fails_without_mutation():
    session = PlayableSession(mini_scenario(), faction="blue")
    before = session.state()

    with pytest.raises(ValueError, match="faction"):
        session.issue_command("RED-A", "hold")
    with pytest.raises(ValueError, match="enemy target"):
        session.issue_command("BLUE-A", "attack", target="BLUE-B")
    with pytest.raises(ValueError, match="target"):
        session.issue_command("BLUE-A", "move", target="MISSING")

    after = session.state()
    assert after["state_identity"] == before["state_identity"]
    assert after["command_log"] == []


def test_save_resume_matches_uninterrupted_replay(tmp_path):
    scenario = mini_scenario()
    uninterrupted = PlayableSession(scenario, faction="blue")
    uninterrupted.issue_command("BLUE-A", "move", target="BLUE-B")
    uninterrupted.advance()

    save_path = tmp_path / "slot.json"
    saved = uninterrupted.save(save_path)
    assert saved["state_identity"] == uninterrupted.state()["state_identity"]

    uninterrupted.issue_command("BLUE-A", "attack", target="RED-A")
    expected = uninterrupted.advance(2)

    resumed = PlayableSession.load(save_path)
    assert resumed.state()["state_identity"] == saved["state_identity"]
    resumed.issue_command("BLUE-A", "attack", target="RED-A")
    actual = resumed.advance(2)

    assert actual["current_step"] == expected["current_step"]
    assert actual["state_identity"] == expected["state_identity"]
    assert actual["units"] == expected["units"]


def test_save_tamper_fails_closed(tmp_path):
    session = PlayableSession(mini_scenario(), faction="blue")
    session.issue_command("BLUE-A", "hold")
    session.advance()
    path = tmp_path / "slot.json"
    session.save(path)

    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace('"current_step": 1', '"current_step": 2'), encoding="utf-8")
    with pytest.raises(ValueError, match="identity|tamper|mismatch"):
        PlayableSession.load(path)


def test_compare_baseline_does_not_mutate_playable_session():
    session = PlayableSession(mini_scenario(), faction="blue")
    session.issue_command("BLUE-A", "retreat")
    session.advance()
    before = session.state()["state_identity"]

    comparison = session.compare_baseline()

    assert comparison["playable_identity"] == before
    assert comparison["baseline_identity"] != before
    assert "BLUE-A" in comparison["unit_deltas"]
    assert session.state()["state_identity"] == before
