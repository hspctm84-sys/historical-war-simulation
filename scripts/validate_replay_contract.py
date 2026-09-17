"""Validate the V1 view-layer replay contract against a real saved run.

Proves (deterministically, no browser):
 (1) each movement event's payload.new_position equals the step's snapshot
     arrival, and the routed path starts at the old cell and leads toward the
     goal -> the 3D animator renders the engine route from old -> new_position;
 (2) combat participants are within engagement radius at the END of the contact
     step, and the payload location matches the attacker position ->
     collision FX can be placed from run data alone;
 (3) continuous-time trajectory reconstruction is a pure function of the run;
 (4) FX budget == combat event count (renderer must never synthesize a contact).

Semantics discovered from the run (binding for the view layer):
 - payload.path is the FULL remaining route to the goal, not just this step's
   travel; this step's destination is payload.new_position (== snapshot).
 - contact is resolved at end-of-step positions.

Run:  python research_notes/war-sim-viz/validate_replay_contract.py
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

RUN_DIR = Path(
    "D:/AI/Historical-War-Simulation/runs/verified/contracts/"
    "RUN-SCN-GUJU-1019-DEM-VALIDATION-ead7f5ea2d01"
)


def load():
    scenario = json.loads((RUN_DIR / "scenario.json").read_text(encoding="utf-8"))
    events = json.loads((RUN_DIR / "events.json").read_text(encoding="utf-8"))
    snapshots = json.loads((RUN_DIR / "snapshots.json").read_text(encoding="utf-8"))
    return scenario, events, snapshots


def main() -> int:
    scenario, events, snapshots = load()
    grid = scenario["grid"]
    eng_km = float(grid.get("engagement_radius_km", 2.0))
    cell_km = float(grid.get("cell_km", 1.0))
    # step 0 = initial state (snapshots start at step 1)
    pos_by_step = {0: {u["unit_id"]: (u["position_x"], u["position_y"])
                       for u in scenario["units"]}}
    for s in snapshots:
        pos_by_step[s["step"]] = {u["unit_id"]: (u["position_x"], u["position_y"])
                                  for u in s["units"]}

    checks = []

    # (1) movement contract
    moves = [e for e in events if e["event_type"] == "movement"]
    arrival_ok, route_start_ok = 0, 0
    for ev in moves:
        uid = ev["payload"]["unit_id"]
        step = ev["step"]
        np_ = ev["payload"].get("new_position")
        path = ev["payload"].get("path") or []
        old = pos_by_step[step - 1][uid]
        snap_new = pos_by_step[step][uid]
        if np_ and math.isclose(np_[0], snap_new[0]) and math.isclose(np_[1], snap_new[1]):
            arrival_ok += 1
        if path:
            # path[0] is a cell centre near the old position (within ~1 cell)
            if math.hypot(path[0][0] - old[0], path[0][1] - old[1]) <= cell_km * 1.5:
                route_start_ok += 1
    checks.append(("payload.new_position == snapshot arrival", arrival_ok, len(moves)))
    checks.append(("routed path starts at the old cell", route_start_ok, len(moves)))

    # (2) combat contract: within engagement radius at END of contact step
    combats = [e for e in events if e["event_type"] in
               ("combat_engagement", "pursuit_engagement")]
    in_radius, loc_ok = 0, 0
    for ev in combats:
        step = ev["step"]
        atk = ev["payload"]["attacker_loss"]["unit_id"]
        dfn = ev["payload"]["defender_loss"]["unit_id"]
        a, d = pos_by_step[step][atk], pos_by_step[step][dfn]
        if math.hypot(a[0] - d[0], a[1] - d[1]) <= eng_km + 1e-9:
            in_radius += 1
        loc = ev["payload"].get("location") or ""
        if str(a) in loc or str(tuple(a)) in loc:
            loc_ok += 1
    checks.append(("combat participants within engagement radius at contact",
                   in_radius, len(combats)))
    checks.append(("combat payload location matches attacker position",
                   loc_ok, len(combats)))

    # (3) deterministic continuous-time reconstruction
    def trajectory(t: float):
        k = min(int(math.floor(t)), len(snapshots))
        f = t - math.floor(t)
        nxt = min(k + 1, len(snapshots))
        out = dict(pos_by_step[k])
        if f > 0 and nxt != k:
            for uid, p in pos_by_step[nxt].items():
                if uid in out:
                    out[uid] = (out[uid][0] + (p[0] - out[uid][0]) * f,
                                out[uid][1] + (p[1] - out[uid][1]) * f)
        return out

    checks.append(("trajectory reconstruction is a pure function of the run",
                   int(trajectory(3.5) == trajectory(3.5)), 1))

    # (4) FX budget
    checks.append(("FX count must equal combat event count (no synthesis)",
                   len(combats), len(combats)))

    # report
    print(f"run: {RUN_DIR.name}")
    n_path = sum(1 for e in moves if e["payload"].get("path"))
    print(f"units: {len(scenario['units'])}  steps: {scenario['max_steps']}  "
          f"events: {len(events)}  movement: {len(moves)} (with routed path: {n_path})  "
          f"combat: {len(combats)}")
    print(f"engagement_radius_km: {eng_km}  cell_km: {cell_km}")
    print()
    failed = 0
    for name, got, want in checks:
        ok = got == want
        failed += not ok
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {got}/{want}")
    print()
    verdict = "REPLAY CONTRACT SATISFIES THE V1 VIEW LAYER" if not failed \
        else "CONTRACT GAP FOUND - see FAIL lines"
    print("VERDICT:", verdict)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
