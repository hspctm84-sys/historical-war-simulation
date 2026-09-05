"""T14 tests: battle_summary.json emission (charter §5 interface)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from war_sim.batch import _build_scenario, _load_scenario
from war_sim.cli import main as cli_main
from war_sim.engine import run_scenario
from war_sim.summary import build_battle_summary

REPO = Path(__file__).parent.parent.parent
GUJU = REPO / "scenarios" / "goryeo_khitan_1019" / "guju_dem_validation.json"


@pytest.fixture(scope="module")
def guju_summary():
    sc = _build_scenario(_load_scenario(GUJU))
    run = run_scenario(sc)
    return build_battle_summary(sc, run, source_note="test note")


class TestBattleSummary:
    def test_schema_and_identity(self, guju_summary):
        assert guju_summary["schema"] == "battle_summary.v1"
        assert guju_summary["battle_id"] == "SCN-GUJU-1019-DEM-VALIDATION"
        assert guju_summary["run_id"].startswith("RUN-")
        assert "§5" in guju_summary["charter_ref"]

    def test_outcome_decisive_goryeo(self, guju_summary):
        o = guju_summary["outcome"]
        assert o == {"winner": "goryeo", "loser": "khitan", "decisive": True}

    def test_side_math(self, guju_summary):
        sides = guju_summary["sides"]
        for name, side in sides.items():
            assert side["personnel_initial"] == sum(u["personnel_initial"] for u in side["units"])
            assert side["losses"] == sum(u["losses"] for u in side["units"])
            assert side["personnel_final"] == side["personnel_initial"] - side["losses"]
            assert abs(side["loss_rate"] - side["losses"] / side["personnel_initial"]) < 1e-3
        assert sides["khitan"]["routed"] is True
        assert sides["goryeo"]["routed"] is False

    def test_provenance_passthrough_and_flags(self, guju_summary):
        units = {u["unit_id"]: u for s in guju_summary["sides"].values() for u in s["units"]}
        gang = units["UNIT-GORYEO-MAIN-GANG"]
        assert "SRC-GORYEOSA-GANGGAMCHAN-01" in gang["provenance_ids"]
        assert any(a.startswith("ASSUMP-") for a in gang["assumption_ids"])
        # evidence policy explicitly quarantines assumptions from history
        assert "MUST NOT" in guju_summary["evidence_policy"]["assumption_ids"]

    def test_key_events_present(self, guju_summary):
        kinds = {e["kind"] for e in guju_summary["key_events"]}
        assert {"tactical_rule", "combat"} <= kinds
        combat = [e for e in guju_summary["key_events"] if e["kind"] == "combat"][0]
        assert combat["winner_side"] == "goryeo"
        assert combat["defender_losses"] > 0

    def test_terrain_georeferenced_flag(self, guju_summary):
        assert guju_summary["terrain"]["georeferenced"] is True
        assert guju_summary["terrain"]["geo"]["crs"] == "EPSG:4326"
        assert guju_summary["terrain"]["source_note"] == "test note"

    def test_deterministic_serialization(self, guju_summary):
        sc = _build_scenario(_load_scenario(GUJU))
        other = build_battle_summary(sc, run_scenario(sc), source_note="test note")
        assert json.dumps(guju_summary, sort_keys=True) == json.dumps(other, sort_keys=True)


class TestSummaryCLI:
    def test_cli_writes_file(self, tmp_path, capsys):
        out = tmp_path / "summary.json"
        rc = cli_main(["summary", str(GUJU), "-o", str(out)])
        assert rc == 0
        doc = json.loads(out.read_text(encoding="utf-8"))
        assert doc["outcome"]["winner"] == "goryeo"
        captured = capsys.readouterr()
        assert "BATTLE SUMMARY" in captured.out
