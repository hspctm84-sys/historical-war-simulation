"""Unit tests for Task E10: Dynamic Conditional Rules Engine."""

from __future__ import annotations

import pytest

from war_sim.domain import UnitState, MobilityClass
from war_sim.rules import (
    RuleAction,
    SimulationRule,
    apply_rule_actions,
    evaluate_condition,
    parse_cli_if_rule,
)


@pytest.fixture
def sample_units():
    return {
        "UNIT-A": UnitState(
            unit_id="UNIT-A",
            side="joseon",
            mobility_class=MobilityClass.WARSHIP,
            personnel_min=1000,
            personnel_max=2000,
            personnel_scenario=1500,
            position_x=10.0,
            position_y=10.0,
            morale=0.9,
            supply_level=1.0,
            current_order="attack",
        ),
        "UNIT-B": UnitState(
            unit_id="UNIT-B",
            side="japan",
            mobility_class=MobilityClass.WARSHIP,
            personnel_min=1000,
            personnel_max=3000,
            personnel_scenario=2000,
            position_x=10.0,
            position_y=10.0,
            morale=0.6,
            supply_level=0.5,
            current_order="attack",
        ),
    }


def test_evaluate_step_condition(sample_units):
    initial = {"UNIT-A": 1500, "UNIT-B": 2000}
    assert evaluate_condition("step == 3", 3, sample_units, initial) is True
    assert evaluate_condition("step == 2", 3, sample_units, initial) is False
    assert evaluate_condition("step >= 2", 3, sample_units, initial) is True


def test_evaluate_attribute_condition(sample_units):
    initial = {"UNIT-A": 1500, "UNIT-B": 2000}
    assert evaluate_condition("UNIT-B.morale < 0.7", 1, sample_units, initial) is True
    assert evaluate_condition("UNIT-B.supply_level == 0.5", 1, sample_units, initial) is True
    assert evaluate_condition("UNIT-A.morale < 0.5", 1, sample_units, initial) is False


def test_evaluate_casualty_condition(sample_units):
    initial = {"UNIT-A": 1500, "UNIT-B": 2000}
    # Simulate casualty on UNIT-B: 2000 -> 1200 (40% lost)
    sample_units["UNIT-B"].personnel_scenario = 1200
    assert evaluate_condition("loss_rate(UNIT-B) >= 0.3", 1, sample_units, initial) is True
    assert evaluate_condition("loss_rate(UNIT-B) >= 0.5", 1, sample_units, initial) is False


def test_apply_rule_actions(sample_units):
    rule = SimulationRule(
        rule_id="RULE-01",
        name="Retreat on low morale",
        condition_expr="UNIT-B.morale < 0.5",
        actions=[
            RuleAction(action_type="retreat", target_unit_id="UNIT-B"),
            RuleAction(action_type="set_supply", target_unit_id="UNIT-B", value=0.0),
        ],
    )
    logs = apply_rule_actions(rule, sample_units, step=2)
    assert len(logs) == 2
    assert sample_units["UNIT-B"].current_order == "retreat"
    assert sample_units["UNIT-B"].supply_level == 0.0


def test_parse_cli_if_rule():
    r1 = parse_cli_if_rule("step=3:UNIT-JAPAN.order=retreat")
    assert r1.condition_expr == "step == 3"
    assert r1.actions[0].target_unit_id == "UNIT-JAPAN"
    assert r1.actions[0].value == "retreat"

    r2 = parse_cli_if_rule("UNIT-JAPAN.supply<0.2:UNIT-JAPAN.morale=-0.3")
    assert "UNIT-JAPAN.supply<0.2" in r2.condition_expr
    assert r2.actions[0].action_type == "modify_morale"