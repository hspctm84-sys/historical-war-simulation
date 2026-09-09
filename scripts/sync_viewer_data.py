"""Regenerate viewer/index.html embedded default data from the current engine.

The 2D viewer embeds a default scenario + run (data-only lines). After any
intentional engine/model change, run this to resync the embedded battle data
so the E18 provenance guard stays green:

  python scripts/sync_viewer_data.py [scenario_relpath]

Default scenario: scenarios/goryeo_khitan_1019/guju_dem_validation.json
Replaces exactly the two lines `let scenario = {...};` and `let run = {...};`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from war_sim.batch import _build_scenario, _load_scenario  # noqa: E402
from war_sim.engine import run_scenario  # noqa: E402


def main() -> int:
    rel = sys.argv[1] if len(sys.argv) > 1 else "scenarios/goryeo_khitan_1019/guju_dem_validation.json"
    scenario_path = REPO / rel
    raw_scenario = json.loads(scenario_path.read_text(encoding="utf-8-sig"))
    sc = _build_scenario(raw_scenario)
    run = run_scenario(sc)

    viewer = REPO / "viewer" / "index.html"
    lines = viewer.read_text(encoding="utf-8").splitlines(keepends=True)
    replaced = 0
    for i, line in enumerate(lines):
        stripped = line.lstrip()
        if stripped.startswith("let scenario ="):
            indent = line[: len(line) - len(stripped)]
            lines[i] = f"{indent}let scenario = {json.dumps(raw_scenario, ensure_ascii=False)};\n"
            replaced += 1
        elif stripped.startswith("let run ="):
            indent = line[: len(line) - len(stripped)]
            lines[i] = f"{indent}let run = {json.dumps(run.model_dump(), ensure_ascii=False)};\n"
            replaced += 1
    if replaced != 2:
        print(f"ERROR: expected 2 embedded lines, replaced {replaced}", file=sys.stderr)
        return 1
    viewer.write_text("".join(lines), encoding="utf-8")
    print(f"viewer data synced to {sc.scenario_id} run {run.run_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
