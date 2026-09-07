"""Dynamic Conditional Rules and What-If Event Trigger Engine (Task E10).

Allows users to inject programmatic "If" conditions (e.g. step triggers, casualty thresholds,
morale collapses, reinforcement spawns, retreat orders) into simulations.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field

from war_sim.domain import UnitState


class RuleAction(BaseModel):
    action_type: str  # "set_order", "set_supply", "modify_morale", "modify_fatigue", "reinforce_unit", "retreat"
    target_unit_id: Optional[str] = None
    value: Any = None
    extra_payload: Dict[str, Any] = Field(default_factory=dict)


class SimulationRule(BaseModel):
    rule_id: str
    name: str
    condition_expr: str  # e.g. "step == 3", "UNIT-JAPAN.morale < 0.4", "loss_rate(UNIT-JAPAN) >= 0.3"
    actions: List[RuleAction] = Field(default_factory=list)
    recurring: bool = False
    fired: bool = False
    assumption_id: Optional[str] = None


def evaluate_condition(
    condition_expr: str,
    step: int,
    units: Dict[str, UnitState],
    initial_personnel: Dict[str, int],
) -> bool:
    """Safely parse and evaluate a condition expression."""
    expr = condition_expr.strip()

    # 1. Step matching: step == N, step >= N, step <= N, step > N, step < N
    step_match = re.match(r"^step\s*(==|>=|<=|>|<)\s*(\d+)$", expr)
    if step_match:
        op, val_str = step_match.groups()
        val = int(val_str)
        if op == "==": return step == val
        if op == ">=": return step >= val
        if op == "<=": return step <= val
        if op == ">": return step > val
        if op == "<": return step < val

    # 2. Casualty rate: loss_rate(UNIT_ID) >= X.X
    loss_match = re.match(r"^loss_rate\(([\w-]+)\)\s*(>=|<=|>|<|==)\s*([0-9.]+)$", expr)
    if loss_match:
        uid, op, val_str = loss_match.groups()
        if uid in units and initial_personnel.get(uid, 0) > 0:
            lost = max(0, initial_personnel[uid] - units[uid].personnel_scenario)
            rate = lost / initial_personnel[uid]
            val = float(val_str)
            if op == ">=": return rate >= val
            if op == "<=": return rate <= val
            if op == ">": return rate > val
            if op == "<": return rate < val
            if op == "==": return abs(rate - val) < 1e-4

    # 3. Unit attribute: UNIT_ID.attribute (<|<=|>|>=|==) value
    attr_match = re.match(r"^([\w-]+)\.(\w+)\s*(>=|<=|>|<|==)\s*([0-9.]+|[\w]+)$", expr)
    if attr_match:
        uid, attr, op, val_str = attr_match.groups()
        if uid in units:
            unit = units[uid]
            if hasattr(unit, attr):
                curr_val = getattr(unit, attr)
                # Float/Int comparison
                try:
                    target_val = float(val_str)
                    curr_float = float(curr_val)
                    if op == ">=": return curr_float >= target_val
                    if op == "<=": return curr_float <= target_val
                    if op == ">": return curr_float > target_val
                    if op == "<": return curr_float < target_val
                    if op == "==": return abs(curr_float - target_val) < 1e-4
                except ValueError:
                    # String comparison
                    if op == "==": return str(curr_val).lower() == val_str.lower()

    return False


def apply_rule_actions(
    rule: SimulationRule,
    units: Dict[str, UnitState],
    step: int,
) -> List[Dict[str, Any]]:
    """Execute rule actions and return audit log entries."""
    logs: List[Dict[str, Any]] = []

    for act in rule.actions:
        uid = act.target_unit_id
        if uid and uid in units:
            unit = units[uid]

            if act.action_type == "set_order":
                unit.current_order = str(act.value)
                # Support order targets: value may be "march:UNIT-B" (attack/retreat same form)
                if ":" in str(act.value):
                    unit.current_order, tgt = str(act.value).split(":", 1)
                    unit.order_target = tgt or None
                elif act.extra_payload.get("target"):
                    unit.order_target = str(act.extra_payload["target"])
                elif unit.current_order in ("retreat", "hold"):
                    unit.order_target = None
            elif act.action_type == "set_supply":
                unit.supply_level = max(0.0, min(1.0, float(act.value)))
            elif act.action_type == "modify_morale":
                unit.morale = max(0.0, min(1.0, unit.morale + float(act.value)))
            elif act.action_type == "modify_fatigue":
                unit.fatigue = max(0.0, min(1.0, unit.fatigue + float(act.value)))
            elif act.action_type == "retreat":
                unit.current_order = "retreat"
                # E12 fix: clear any attack/march target so the retreat movement
                # path (toward the configured map edge) actually engages; a
                # stale order_target pinned the routed unit in place.
                unit.order_target = None
                unit.morale = max(0.0, unit.morale - 0.2)

            logs.append({
                "rule_id": rule.rule_id,
                "rule_name": rule.name,
                "action": act.action_type,
                "target_unit": uid,
                "value": act.value,
                "step": step,
            })

    return logs


def parse_cli_if_rule(rule_str: str, index: int = 1) -> SimulationRule:
    """Parse CLI shorthand string e.g. 'step=3:UNIT-JAPAN.order=retreat' into a SimulationRule."""
    parts = rule_str.split(":", 1)
    if len(parts) != 2:
        raise ValueError(f"Invalid --if rule format '{rule_str}'. Expected 'condition:target.action=value'")

    cond_part, action_part = parts[0].strip(), parts[1].strip()

    # Format condition e.g. 'step=3' -> 'step == 3'
    if "=" in cond_part and "==" not in cond_part and "<=" not in cond_part and ">=" not in cond_part:
        cond_part = cond_part.replace("=", " == ")

    # Format action e.g. 'UNIT-JAPAN.order=retreat' or 'UNIT-JAPAN.supply=0.0'
    act_match = re.match(r"^([\w-]+)\.(\w+)=(.*)$", action_part)
    if not act_match:
        raise ValueError(f"Invalid action format '{action_part}'. Expected 'UNIT_ID.attr=val'")

    uid, attr, val = act_match.groups()
    act_type = f"set_{attr}" if attr in ("order", "supply") else f"modify_{attr}"

    return SimulationRule(
        rule_id=f"CLI-RULE-{index:03d}",
        name=f"CLI Rule {index} ({rule_str})",
        condition_expr=cond_part,
        actions=[RuleAction(action_type=act_type, target_unit_id=uid, value=val)],
        assumption_id="ASSUMP-CLI-WHATIF",
    )
