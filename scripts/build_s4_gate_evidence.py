#!/usr/bin/env python3
"""Build durable S4 gate evidence from the authoritative playable adapter.

This script intentionally avoids the browser implementation.  It proves the
state-machine properties behind the S4 UI: validated commands reach the real
engine, save/resume is deterministic, baseline comparison is available, and a
second battle replaces all session-local state.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from war_sim.playable_server import PlayableApplication


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--out", type=Path, default=Path("build/s4_gate_evidence"))
    args = parser.parse_args()

    repo_root = args.repo_root.resolve()
    out = args.out.resolve()
    save_root = out / "saves"
    app = PlayableApplication(repo_root=repo_root, save_root=save_root)

    catalog = app.list_battles()["battles"]
    by_id = {item["battle_id"]: item for item in catalog}
    if not {"guju", "hansan"}.issubset(by_id):
        raise AssertionError("S4 evidence requires both guju and hansan allowlisted battles")

    guju_faction = by_id["guju"]["factions"][0]
    initial = app.create_session("guju", guju_faction)
    own = [unit for unit in initial["units"] if unit["side"] == guju_faction]
    enemy = [unit for unit in initial["units"] if unit["side"] != guju_faction]
    if not own or not enemy:
        raise AssertionError("Guju playable slice must expose owned and enemy units")
    unit_id = own[0]["unit_id"]
    target_id = enemy[0]["unit_id"]

    accepted = []
    for action in ("move", "attack", "hold", "retreat"):
        result = app.issue_command(unit_id, action, target=target_id if action in {"move", "attack"} else None)
        accepted.append(result["command"])
    if [item["action"] for item in accepted] != ["move", "attack", "hold", "retreat"]:
        raise AssertionError("not all four S4 command types were accepted in order")

    step1 = app.advance(1)
    if step1["current_step"] != 1:
        raise AssertionError("advance did not move the authoritative session to step 1")
    saved = app.save("s4-evidence")
    saved_identity = saved["state_identity"]

    uninterrupted_step2 = app.advance(1)
    resumed_step1 = app.resume("s4-evidence")
    resume_matches_saved = resumed_step1["state_identity"] == saved_identity and resumed_step1["current_step"] == 1
    resumed_step2 = app.advance(1)
    continuation_match = resumed_step2["state_identity"] == uninterrupted_step2["state_identity"]
    if not resume_matches_saved or not continuation_match:
        raise AssertionError("save/resume replay diverged from uninterrupted execution")

    comparison = app.compare()
    own_delta = comparison["unit_deltas"][unit_id]
    authoritative_effect = (
        own_delta["playable_order"] != own_delta["baseline_order"]
        or own_delta["personnel_delta"] != 0
        or own_delta["position_delta"] != [0.0, 0.0]
    )
    if not authoritative_effect:
        raise AssertionError("accepted commands did not alter authoritative engine state relative to baseline")

    guju_unit_ids = {unit["unit_id"] for unit in resumed_step2["units"]}
    hansan_faction = by_id["hansan"]["factions"][0]
    hansan = app.create_session("hansan", hansan_faction)
    hansan_unit_ids = {unit["unit_id"] for unit in hansan["units"]}
    stale_ids = sorted(guju_unit_ids.intersection(hansan_unit_ids))
    second_battle_reset = hansan["current_step"] == 0 and hansan["command_log"] == [] and not stale_ids
    if not second_battle_reset:
        raise AssertionError(f"second-battle reset retained stale state: {stale_ids}")

    receipt = {
        "stage": "S4",
        "gate": "local_playable_slice",
        "head_sha": os.environ.get("GITHUB_SHA", "UNKNOWN"),
        "self_approval": False,
        "s5_started": False,
        "authority_boundary": "browser is non-authoritative; PlayableSession replays the simulation engine",
        "battle_catalog": [
            {
                "battle_id": item["battle_id"],
                "scenario_id": item["scenario_id"],
                "factions": item["factions"],
                "unit_count": item["unit_count"],
                "max_steps": item["max_steps"],
            }
            for item in catalog
        ],
        "guju": {
            "scenario_id": initial["scenario_id"],
            "faction": guju_faction,
            "selected_unit": unit_id,
            "target_unit": target_id,
            "accepted_actions": [item["action"] for item in accepted],
            "command_count": len(accepted),
            "step1_identity": step1["state_identity"],
            "saved_identity": saved_identity,
            "uninterrupted_step2_identity": uninterrupted_step2["state_identity"],
            "resumed_step1_identity": resumed_step1["state_identity"],
            "resumed_step2_identity": resumed_step2["state_identity"],
            "resume_matches_saved": resume_matches_saved,
            "continuation_matches_uninterrupted": continuation_match,
            "baseline_identity": comparison["baseline_identity"],
            "playable_identity": comparison["playable_identity"],
            "selected_unit_delta": own_delta,
            "commands_affect_authoritative_engine": authoritative_effect,
        },
        "hansan": {
            "scenario_id": hansan["scenario_id"],
            "faction": hansan_faction,
            "current_step": hansan["current_step"],
            "command_count": len(hansan["command_log"]),
            "state_identity": hansan["state_identity"],
            "stale_guju_unit_ids": stale_ids,
            "second_battle_reset": second_battle_reset,
        },
    }
    _write_json(out / "gate_receipt.json", receipt)
    print(json.dumps(receipt, indent=2, sort_keys=True, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
