"""Integration tests for Task E10: Dynamic If Rules in Simulation Execution."""

from __future__ import annotations

import tempfile
from pathlib import Path
import pytest

from war_sim.cli import cmd_run, cmd_compare
from war_sim.domain import UnitState, MobilityClass
from war_sim.engine import SimulationScenario, run_scenario
from war_sim.rules import RuleAction, SimulationRule


def test_engine_dynamic_rule_execution():
    scenario = SimulationScenario(
        scenario_id="SCN-RULE-TEST",
        name="Rule Trigger Integration Test",
        max_steps=5,
        seed=42,
        units=[
            UnitState(
                unit_id="UNIT-ATK",
                side="joseon",
                mobility_class=MobilityClass.WARSHIP,
                personnel_min=1000,
                personnel_max=2000,
                personnel_scenario=1500,
                position_x=5.0,
                position_y=5.0,
                current_order="attack",
            ),
            UnitState(
                unit_id="UNIT-DEF",
                side="japan",
                mobility_class=MobilityClass.WARSHIP,
                personnel_min=1000,
                personnel_max=2000,
                personnel_scenario=1500,
                position_x=5.0,
                position_y=5.0,
                current_order="attack",
            ),
        ],
        if_rules=[
            SimulationRule(
                rule_id="RULE-STEP-3-RETREAT",
                name="Japanese Retreat on Step 3",
                condition_expr="step == 3",
                actions=[RuleAction(action_type="set_order", target_unit_id="UNIT-DEF", value="retreat")],
            )
        ],
    )

    result = run_scenario(scenario)
    assert result.completed_steps == 5

    # Verify rule_triggered event exists
    rule_events = [e for e in result.events if e.event_type == "rule_triggered"]
    assert len(rule_events) == 1
    assert rule_events[0].step == 3
    assert "Japanese Retreat on Step 3" in rule_events[0].description