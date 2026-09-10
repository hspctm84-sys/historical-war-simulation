"""Assemble a self-contained GPT review packet (user relays it to GPT).

Collects the files under review for Gates 1-3 of order
WAR-SIM-SYSTEM-P0-20260908-v1 into one markdown file with:
- context and review questions per gate
- full inline source of the changed/added engine files
- verdict format instructions

Regenerate as code evolves:  python scripts/build_gpt_review_packet.py
Output: D:/AI/outputs/war-sim-review/GPT_REVIEW_PACKET_<date>.md
"""

from __future__ import annotations

import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT = Path(r"D:\AI\outputs\war-sim-review")

FILES = [
    ("S0", "src/war_sim/contracts.py"),
    ("S1", "src/war_sim/store.py"),
    ("S2", "src/war_sim/engine.py"),
    ("S2", "src/war_sim/terrain.py"),
    ("S2", "src/war_sim/summary.py"),
    ("tests", "tests/unit/test_contracts_s0.py"),
    ("tests", "tests/unit/test_store_s1.py"),
    ("tests", "tests/unit/test_snapshots_t12.py"),
    ("tests", "tests/integration/test_dem_guju_scenario.py"),
    ("tests", "tests/integration/test_hansan_naval_dem.py"),
    ("tests", "tests/unit/test_battle_summary.py"),
    ("docs", "docs/S0_CONTRACTS_BASELINE.md"),
]


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True,
                          text=True, encoding="utf-8", errors="replace").stdout.strip()


def main() -> int:
    head = git("rev-parse", "HEAD")
    parts: list[str] = []
    parts.append(f"""# GPT Review Packet — Historical War Simulation (Gates 1-3)
Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')} KST · Repo HEAD: {head[:12]} (origin master, private repo hspctm84-sys/historical-war-simulation)

## Your role
You are the independent reviewer (GPT lane) for the P0 execution order
WAR-SIM-SYSTEM-P0-20260908-v1. The executing agent (dsh) built the code below.
Review for correctness, design soundness, and evidence discipline. You have no
obligation to trust the executing agent's claims — everything needed is inline.

## Order context (abbreviated)
Stage gates: S0 contracts -> S1 evidence/run store -> S2 physical model ->
S3 reconstruction/IF -> S4 playable slice -> S5 video. Next stage may not start
until the previous gate passes. Evidence discipline: source locators vs
SIMULATION_ASSUMPTION are strictly separated; compatibility scores are NOT
probabilities of historical truth; simulation output must not be presented as a
historical record.

## Verdict format (per gate, copy into your reply)
```
GATE 1 (S0 contracts): ACCEPT | REQUEST_CHANGES
  findings: <numbered list, each with severity and concrete fix>
GATE 2 (S1 stores): ACCEPT | REQUEST_CHANGES
  findings: ...
GATE 3 (S2 routing + recalibration): ACCEPT | REQUEST_CHANGES
  findings: ...
  recalibration-judgment: <is the 92.8%->50.0% loss-change treatment correct, or must the combat model (60% cap vs unreachable rout threshold) be redesigned first?>
```
""")

    # S2: include the engine diff vs the last reviewed baseline (e8e0ff1) instead
    # of the full 500-line file, to focus the review.
    diff = git("diff", "e8e0ff1", "HEAD", "--", "src/war_sim/engine.py", "src/war_sim/rules.py")
    for gate, rel in FILES:
        body = (REPO / rel).read_text(encoding="utf-8")
        parts.append(f"\n---\n## [{gate.upper()}] `{rel}` ({len(body.splitlines())} lines)\n"
                     f"```{rel.rsplit('.',1)[-1]}\n{body}\n```")
    parts.append(f"\n---\n## [S2] engine+rules diff since last reviewed commit e8e0ff1\n```diff\n{diff}\n```")

    test_out = Path(r"D:\AI\project_j\automation\logs\war_sim_hourly_log.md")
    if test_out.exists():
        tail = "\n".join(test_out.read_text(encoding="utf-8").splitlines()[-6:])
        parts.append(f"\n---\n## Verification feed (hourly gate, last 6 lines)\n```\n{tail}\n```")

    parts.append("""
---
## Known limitations the executing agent already disclosed (challenge these too)
1. Guju DEM: single decisive engagement (step 2) then pursuit; combat model's
   60% casualty cap makes automatic rout unreachable (audit item); morale-rule
   injection currently drives the rout. Executing agent recalibrated Guju test
   thresholds 92.8%->50% after routing removed teleport-pursuit.
2. Hansan: Gadeokdo north bay is landlocked at 0.5 km DEM resolution; fleets
   were repositioned into the connected basin (assumption noted).
3. Seeds have no effect on audited scenarios (deterministic placeholder RNG);
   parameter sweeps planned for S3 instead of Monte Carlo claims.
4. Source fixtures are metadata_only (no verified passages); HISTORI_API_KEY
   (human registration) blocks live passage fetches.
""")

    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f"GPT_REVIEW_PACKET_{datetime.now().strftime('%Y%m%d')}.md"
    out.write_text("\n".join(parts), encoding="utf-8")
    print(f"packet written: {out} ({out.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
