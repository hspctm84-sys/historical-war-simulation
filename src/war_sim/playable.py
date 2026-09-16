"""S4 local playable-session adapter over the authoritative simulation core.

The browser is never authoritative.  A session records validated CommandRecord
objects and deterministically replays the existing engine from the immutable
base scenario through ``current_step``.  This makes save/resume a replayable
contract rather than serialization of opaque mutable UI state.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from war_sim.contracts import CommandRecord
from war_sim.engine import SimulationRunResult, SimulationScenario, run_scenario
from war_sim.rules import RuleAction, SimulationRule


SESSION_VERSION = "s4.playable_session.v1"
ALLOWED_ACTIONS = {"move", "hold", "attack", "retreat"}


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _sha256(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _state_identity(
    *,
    base_scenario: SimulationScenario,
    current_step: int,
    units: List[Dict[str, Any]],
    events: List[Dict[str, Any]],
    snapshots: List[Dict[str, Any]],
    command_log: List[Dict[str, Any]],
) -> str:
    return _sha256(
        {
            "scenario": base_scenario.model_dump(),
            "current_step": current_step,
            "units": units,
            "events": events,
            "snapshots": snapshots,
            "command_log": command_log,
        }
    )


class PlayableSession:
    """Validated deterministic command session for one local battle/faction."""

    def __init__(self, base_scenario: SimulationScenario, faction: str):
        self.base_scenario = base_scenario.model_copy(deep=True)
        self.faction = str(faction)
        sides = {unit.side for unit in self.base_scenario.units}
        if self.faction not in sides:
            raise ValueError(f"unknown faction {self.faction!r}; available={sorted(sides)}")
        self.current_step = 0
        self.command_log: List[CommandRecord] = []
        self._result: Optional[SimulationRunResult] = None

    @property
    def max_steps(self) -> int:
        return self.base_scenario.max_steps

    def _unit_map_initial(self) -> Dict[str, Any]:
        return {unit.unit_id: unit for unit in self.base_scenario.units}

    def issue_command(self, unit_id: str, action: str, target: Optional[str] = None) -> CommandRecord:
        """Validate a command for the next simulation step without advancing time."""
        action = str(action).lower().strip()
        if action not in ALLOWED_ACTIONS:
            raise ValueError(f"unsupported action {action!r}")
        if self.current_step >= self.max_steps:
            raise ValueError("simulation is already at max_steps")

        units = self._unit_map_initial()
        unit = units.get(unit_id)
        if unit is None:
            raise ValueError(f"unknown unit {unit_id!r}")
        if unit.side != self.faction:
            raise ValueError(f"unit {unit_id} is not owned by selected faction {self.faction}")

        if action in {"move", "attack"}:
            if not target or target not in units:
                raise ValueError(f"{action} requires an existing target unit")
            if target == unit_id:
                raise ValueError(f"{action} target cannot be the issuing unit")
            if action == "attack" and units[target].side == self.faction:
                raise ValueError("attack requires an enemy target")
        else:
            target = None

        replay_order = len(self.command_log)
        record = CommandRecord(
            command_id=(
                f"S4-{self.base_scenario.scenario_id}-{self.current_step + 1:03d}-"
                f"{replay_order:04d}-{unit_id}-{action}"
            ),
            issuing_side=self.faction,
            selected_units=[unit_id],
            declared_time_step=self.current_step + 1,
            action=action,
            parameters={"target": target} if target else {},
            validation_result="valid",
            replay_order=replay_order,
        )
        self.command_log.append(record)
        return record.model_copy(deep=True)

    @staticmethod
    def _command_rule(command: CommandRecord) -> SimulationRule:
        unit_id = command.selected_units[0]
        if command.action == "move":
            target = command.parameters.get("target")
            action = RuleAction(action_type="set_order", target_unit_id=unit_id, value=f"march:{target}")
        elif command.action == "attack":
            target = command.parameters.get("target")
            action = RuleAction(action_type="set_order", target_unit_id=unit_id, value=f"attack:{target}")
        elif command.action == "hold":
            action = RuleAction(action_type="set_order", target_unit_id=unit_id, value="hold")
        elif command.action == "retreat":
            # A player-issued retreat is an order, not an automatic morale-collapse
            # penalty, so use set_order rather than the physical-model `retreat`
            # rule action which also reduces morale.
            action = RuleAction(action_type="set_order", target_unit_id=unit_id, value="retreat")
        else:  # CommandRecord schema plus issue_command make this unreachable.
            raise ValueError(f"unsupported command action {command.action!r}")
        return SimulationRule(
            rule_id=f"RULE-{command.command_id}",
            name=f"Playable command {command.command_id}",
            condition_expr=f"step == {command.declared_time_step}",
            actions=[action],
            recurring=False,
            assumption_id="ASSUMP-S4-PLAYABLE-COMMAND",
        )

    def _scenario_through(self, step: int, commands: Optional[Iterable[CommandRecord]] = None) -> SimulationScenario:
        if step < 1 or step > self.max_steps:
            raise ValueError(f"step must be within [1, {self.max_steps}]")
        data = self.base_scenario.model_dump()
        data["max_steps"] = step
        rules = [rule.model_copy(deep=True) for rule in self.base_scenario.if_rules]
        for command in commands if commands is not None else self.command_log:
            if command.validation_result != "valid":
                raise ValueError(f"command {command.command_id} is not valid")
            if command.declared_time_step <= step:
                rules.append(self._command_rule(command))
        data["if_rules"] = [rule.model_dump() for rule in rules]
        return SimulationScenario(**data)

    def _replay_current(self) -> None:
        if self.current_step == 0:
            self._result = None
            return
        self._result = run_scenario(self._scenario_through(self.current_step))

    def advance(self, steps: int = 1) -> Dict[str, Any]:
        if not isinstance(steps, int) or steps < 1:
            raise ValueError("steps must be a positive integer")
        self.current_step = min(self.max_steps, self.current_step + steps)
        self._replay_current()
        return self.state()

    def _state_components(self) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
        if self._result is None:
            return (
                [unit.model_dump() for unit in self.base_scenario.units],
                [],
                [],
            )
        return (
            [unit.model_dump() for unit in self._result.final_units],
            [event.model_dump() for event in self._result.events],
            [snapshot.model_dump() for snapshot in self._result.unit_snapshots],
        )

    def state(self) -> Dict[str, Any]:
        units, events, snapshots = self._state_components()
        commands = [command.model_dump() for command in self.command_log]
        identity = _state_identity(
            base_scenario=self.base_scenario,
            current_step=self.current_step,
            units=units,
            events=events,
            snapshots=snapshots,
            command_log=commands,
        )
        return {
            "session_version": SESSION_VERSION,
            "scenario_id": self.base_scenario.scenario_id,
            "scenario_name": self.base_scenario.name,
            "faction": self.faction,
            "sides": sorted({unit.side for unit in self.base_scenario.units}),
            "current_step": self.current_step,
            "max_steps": self.max_steps,
            "units": units,
            "events": events,
            "command_log": commands,
            "state_identity": identity,
        }

    def save(self, path: str | Path) -> Dict[str, Any]:
        state = self.state()
        payload = {
            "session_version": SESSION_VERSION,
            "base_scenario": self.base_scenario.model_dump(),
            "base_scenario_sha256": _sha256(self.base_scenario.model_dump()),
            "faction": self.faction,
            "current_step": self.current_step,
            "command_log": [command.model_dump() for command in self.command_log],
            "state_identity": state["state_identity"],
        }
        payload["save_sha256"] = _sha256(payload)
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
        return payload

    @classmethod
    def load(cls, path: str | Path) -> "PlayableSession":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if raw.get("session_version") != SESSION_VERSION:
            raise ValueError("unsupported playable-session version")
        save_hash = raw.get("save_sha256")
        unhashed = {key: value for key, value in raw.items() if key != "save_sha256"}
        if not save_hash or _sha256(unhashed) != save_hash:
            raise ValueError("playable save tamper/digest mismatch")
        scenario = SimulationScenario(**raw["base_scenario"])
        if _sha256(scenario.model_dump()) != raw.get("base_scenario_sha256"):
            raise ValueError("base scenario identity mismatch")
        session = cls(scenario, raw["faction"])
        session.command_log = [CommandRecord(**item) for item in raw.get("command_log", [])]
        orders = [command.replay_order for command in session.command_log]
        if orders != list(range(len(orders))):
            raise ValueError("command replay ordering mismatch")
        for command in session.command_log:
            if command.validation_result != "valid":
                raise ValueError("saved command log contains non-valid command")
            if command.declared_time_step < 1 or command.declared_time_step > scenario.max_steps:
                raise ValueError("saved command step outside scenario")
        current_step = raw.get("current_step")
        if not isinstance(current_step, int) or current_step < 0 or current_step > scenario.max_steps:
            raise ValueError("saved current_step outside scenario")
        session.current_step = current_step
        session._replay_current()
        if session.state()["state_identity"] != raw.get("state_identity"):
            raise ValueError("playable save state identity mismatch")
        return session

    def compare_baseline(self) -> Dict[str, Any]:
        playable = self.state()
        if self.current_step == 0:
            baseline_units = [unit.model_dump() for unit in self.base_scenario.units]
            baseline_events: List[Dict[str, Any]] = []
            baseline_snapshots: List[Dict[str, Any]] = []
        else:
            baseline = run_scenario(self._scenario_through(self.current_step, commands=[]))
            baseline_units = [unit.model_dump() for unit in baseline.final_units]
            baseline_events = [event.model_dump() for event in baseline.events]
            baseline_snapshots = [snapshot.model_dump() for snapshot in baseline.unit_snapshots]
        baseline_identity = _state_identity(
            base_scenario=self.base_scenario,
            current_step=self.current_step,
            units=baseline_units,
            events=baseline_events,
            snapshots=baseline_snapshots,
            command_log=[],
        )
        baseline_map = {unit["unit_id"]: unit for unit in baseline_units}
        playable_map = {unit["unit_id"]: unit for unit in playable["units"]}
        deltas: Dict[str, Any] = {}
        for unit_id in sorted(playable_map):
            pu = playable_map[unit_id]
            bu = baseline_map[unit_id]
            deltas[unit_id] = {
                "personnel_delta": pu["personnel_scenario"] - bu["personnel_scenario"],
                "position_delta": [
                    round(pu["position_x"] - bu["position_x"], 6),
                    round(pu["position_y"] - bu["position_y"], 6),
                ],
                "playable_order": pu["current_order"],
                "baseline_order": bu["current_order"],
            }
        return {
            "scenario_id": self.base_scenario.scenario_id,
            "current_step": self.current_step,
            "playable_identity": playable["state_identity"],
            "baseline_identity": baseline_identity,
            "unit_deltas": deltas,
        }
