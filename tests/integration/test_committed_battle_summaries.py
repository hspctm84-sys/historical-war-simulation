"""Committed battle summaries must match the current canonical engine output."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from war_sim.batch import _build_scenario, _load_scenario
from war_sim.engine import run_scenario
from war_sim.summary import build_battle_summary

REPO = Path(__file__).parent.parent.parent

CASES = [
    (
        REPO / "scenarios" / "goryeo_khitan_1019" / "guju_dem_validation.json",
        REPO / "battle_summaries" / "SCN-GUJU-1019-DEM-VALIDATION.json",
    ),
    (
        REPO / "scenarios" / "imjin_hansan_1592" / "hansan_dem_naval.json",
        REPO / "battle_summaries" / "SCN-HANSAN-1592-DEM-NAVAL.json",
    ),
]


@pytest.mark.parametrize(("scenario_path", "summary_path"), CASES)
def test_committed_battle_summary_matches_current_engine(scenario_path: Path, summary_path: Path):
    raw = _load_scenario(scenario_path)
    scenario = _build_scenario(raw)
    run = run_scenario(scenario)
    expected = build_battle_summary(
        scenario,
        run,
        source_note=str(raw.get("notes", "")),
    )
    committed = json.loads(summary_path.read_text(encoding="utf-8"))

    assert committed == expected, (
        f"stale battle summary: {summary_path.name}; "
        f"committed run_id={committed.get('run_id')} current run_id={expected['run_id']}"
    )
