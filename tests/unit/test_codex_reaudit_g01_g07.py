"""Set WAR_SIM_PIPELINE_PATH to a trusted external war_sim_master_pipeline.py.

Full-suite CI collects these checks. Without a configured file or the legacy
Windows installation they skip. An explicitly configured missing file fails.
"""
from __future__ import annotations
import ast
import importlib.util
import os
import sys
from pathlib import Path

import pytest

DEFAULT_PIPELINE = Path(r"D:\AI\outputs\war_sim_master_pipeline\war_sim_master_pipeline.py")


@pytest.fixture(scope="module")
def pipeline_path() -> Path:
    configured = os.environ.get("WAR_SIM_PIPELINE_PATH")
    if configured:
        path = Path(configured).expanduser()
        if not path.is_file():
            pytest.fail(f"WAR_SIM_PIPELINE_PATH is not a file: {path}")
        return path
    if os.name == "nt" and DEFAULT_PIPELINE.is_file():
        return DEFAULT_PIPELINE
    pytest.skip("External pipeline unavailable. Set WAR_SIM_PIPELINE_PATH to run re-audit.")


def _load_real_pipeline_module(pipeline_path):
    spec = importlib.util.spec_from_file_location("war_sim_master_pipeline", pipeline_path)
    mod = importlib.util.module_from_spec(spec)
    # Peer-review harness fix (2026-10-21): dataclasses + `from __future__ import annotations`
    # resolve string annotations via sys.modules[cls.__module__]; register before exec.
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod

def test_g01_real_ast_cross_project_isolation(pipeline_path):
    """G01: Parse actual war_sim_master_pipeline.py AST and verify zero education/novel contamination."""
    src = pipeline_path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    names = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    forbidden = {"education", "gaps", "novel_universe_os", "trust_waterfall"}
    assert forbidden.isdisjoint(names)
    assert "158.6" not in src and "하브루타" not in src

def test_g04_real_pipeline_zero_reserve_stock_conservation(tmp_path, pipeline_path):
    """G04: Import real FullWarSimulationMaster and verify 0 granary_reserve never increases supply_days."""
    mod = _load_real_pipeline_module(pipeline_path)
    state_file = tmp_path / "test_war_state.json"
    chron_file = tmp_path / "test_chron.md"
    eng = mod.FullWarSimulationMaster(state_file=str(state_file), chronicle_file=str(chron_file))
    eng.load_or_boot()

    # Force 0 reserve and low supply_days before running phase 4
    eng.nodes["JEONJU"].base_supply = 0.0
    eng.factions["ALLIED"].granary_reserve = 0.0
    before_days = {
        uid: u.supply_days
        for uid, u in eng.forces.items()
        if u.faction == "ALLIED"
    }

    eng._run_militia_and_reconstruction_phase()

    for uid, u in eng.forces.items():
        if u.faction == "ALLIED":
            assert u.supply_days <= before_days[uid], f"Phantom supply created for {uid} when reserve=0!"
    assert eng.factions["ALLIED"].granary_reserve == 0.0

def test_g05_g06_real_pipeline_combat_and_state_progression(tmp_path, pipeline_path):
    """G05 & G06: Execute real cycle on FullWarSimulationMaster and verify state transitions & per-capita grain metrics."""
    mod = _load_real_pipeline_module(pipeline_path)
    eng = mod.FullWarSimulationMaster(
        state_file=str(tmp_path / "s.json"),
        chronicle_file=str(tmp_path / "c.md"),
    )
    eng.load_or_boot()
    initial_invader = sum(u.total_combatants() for u in eng.forces.values() if u.faction == "INVADER")
    report = eng.execute_full_cron_cycle()
    assert report["turn"] >= 1
    assert report["invader_total_combatants"] < initial_invader
    # Track per-capita grain time-series metric (granary_reserve / allied_total_combatants)
    per_capita_grain = report["granary_reserve"] / max(1, report["allied_total_combatants"])
    assert per_capita_grain > 0.0
