"""T14: battle_summary.json emission — the charter §5 clean-boundary interface.

Per NOVEL_WAR_ISOLATION_CHARTER.md §5, the war simulation publishes a
standardized battle summary that Novel-Universe-OS may consume as a P1
historical-background reference (one-directional, file-level, no DB coupling).

Evidence discipline (charter §4): the summary carries provenance_ids and
assumption_ids verbatim from the scenario and marks every assumption as
NON-HISTORICAL so the consuming side can never promote a SIMULATION_ASSUMPTION
into narrative fact by accident.
"""

from __future__ import annotations

from typing import Any, Dict, List

from war_sim.engine import SimulationRunResult, SimulationScenario


def _unit_summary(u0, u1) -> Dict[str, Any]:
    losses = max(0, u0.personnel_scenario - u1.personnel_scenario)
    return {
        "unit_id": u1.unit_id,
        "location": u1.location_name,
        "mobility_class": u1.mobility_class.value,
        "personnel_initial": u0.personnel_scenario,
        "personnel_range": [u1.personnel_min, u1.personnel_max],
        "personnel_final": u1.personnel_scenario,
        "losses": losses,
        "loss_rate": round(losses / max(1, u0.personnel_scenario), 4),
        "killed": getattr(u1, "casualties_killed", 0),
        "wounded": getattr(u1, "casualties_wounded", 0),
        "captured": getattr(u1, "casualties_captured", 0),
        "routed_personnel": getattr(u1, "casualties_routed", 0),
        "surrendered": getattr(u1, "surrendered", False),
        "final_morale": u1.morale,
        "final_order": u1.current_order,
        "routed": u1.current_order == "retreat",
        "provenance_ids": list(u1.provenance_ids),
        "assumption_ids": list(u1.assumption_ids),
    }


def build_battle_summary(scenario: SimulationScenario,
                         run: SimulationRunResult,
                         source_note: str = "") -> Dict[str, Any]:
    """Build the charter §5 battle_summary document from a scenario + its run.

    source_note: raw scenario "notes" text (pydantic drops unknown keys, so
    the CLI passes it from the source JSON).
    """
    initial = {u.unit_id: u for u in scenario.units}
    sides: Dict[str, Dict[str, Any]] = {}
    for u1 in run.final_units:
        u0 = initial[u1.unit_id]
        us = _unit_summary(u0, u1)
        side = sides.setdefault(u1.side, {
            "units": [], "personnel_initial": 0, "personnel_final": 0,
            "losses": 0, "routed": False,
        })
        side["units"].append(us)
        side["personnel_initial"] += us["personnel_initial"]
        side["personnel_final"] += us["personnel_final"]
        side["losses"] += us["losses"]
        side["routed"] = side["routed"] or us["routed"]
    for side in sides.values():
        side["loss_rate"] = round(
            side["losses"] / max(1, side["personnel_initial"]), 4)

    # Outcome: a side loses if routed; if exactly one side routed, the other wins.
    routed_sides = [name for name, s in sides.items() if s["routed"]]
    survivors = [name for name in sides if name not in routed_sides]
    if len(routed_sides) == 1 and survivors:
        winner, loser = survivors[0], routed_sides[0]
        outcome = {"winner": winner, "loser": loser, "decisive": True}
    elif not routed_sides:
        outcome = {"winner": None, "loser": None, "decisive": False}
    else:
        outcome = {"winner": None, "loser": None, "decisive": False}

    key_events: List[Dict[str, Any]] = []
    for e in run.events:
        if e.event_type == "rule_triggered":
            key_events.append({"step": e.step, "kind": "tactical_rule",
                               "description": e.description})
        elif e.event_type == "combat_engagement":
            p = e.payload
            key_events.append({
                "step": e.step, "kind": "combat",
                "location": p.get("location"),
                "winner_side": p.get("winner_side"),
                "attacker_losses": p.get("attacker_loss", {}).get("personnel_lost"),
                "defender_losses": p.get("defender_loss", {}).get("personnel_lost"),
            })

    grid = scenario.grid or {}
    return {
        "schema": "battle_summary.v1",
        "charter_ref": "NOVEL_WAR_ISOLATION_CHARTER.md §5 (one-directional P1 reference)",
        "battle_id": scenario.scenario_id,
        "name": scenario.name,
        "run_id": run.run_id,
        "run_hash": run.run_hash,
        "steps": run.completed_steps,
        "outcome": outcome,
        "outcome_method": "retreat-order heuristic; objectives, orderly withdrawal and historical victory are not validated",
        "sides": sides,
        "key_events": key_events,
        "terrain": {
            "georeferenced": bool(grid.get("geo")),
            "geo": grid.get("geo"),
            "cell_km": grid.get("cell_km"),
            "source_note": source_note[:600],
        },
        "evidence_policy": {
            "provenance_ids": "Candidate source locators; ID resolution alone does not verify text, attribution, dates, or figures",
            "historical_validation": "NOT_PERFORMED — simulation output is not evidence that events occurred this way",
            "assumption_ids": "SIMULATION_ASSUMPTION — modeling choices, MUST NOT be presented as history",
            "personnel_range": "source-claimed bounds; personnel_final is a simulation outcome, not a record",
        },
    }
