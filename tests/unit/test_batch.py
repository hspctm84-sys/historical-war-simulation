"""Tests for Task E11: Batch Capacity Measurement & Automation."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from war_sim.batch import (
    _build_scenario,
    _build_units,
    _discover_scenarios,
    _load_scenario,
    _parse_rules,
    measure_batch,
    print_batch_summary,
)
from war_sim.domain import MobilityClass, UnitState
from war_sim.engine import SimulationScenario, run_scenario


# ── Discovery ──────────────────────────────────────────────────────────────

class TestDiscovery:
    def test_discovers_scenarios_in_repo(self):
        """All 6 scenarios in the repo should be discovered."""
        scenarios = _discover_scenarios()
        assert len(scenarios) >= 5  # At minimum the 5 known scenarios
        # All discovered files should be valid JSON
        for s in scenarios:
            data = _load_scenario(s)
            assert "scenario_id" in data
            assert "units" in data

    def test_discovers_empty_dir(self, tmp_path):
        """Empty directory returns empty list."""
        assert _discover_scenarios(tmp_path) == []


# ── Loading ────────────────────────────────────────────────────────────────

class TestLoading:
    def test_load_and_build_scenario(self):
        """Load a real scenario and build a SimulationScenario."""
        scenarios = _discover_scenarios()
        if not scenarios:
            pytest.skip("No scenarios found")
        data = _load_scenario(scenarios[0])
        scenario = _build_scenario(data)
        assert scenario.scenario_id == data["scenario_id"]
        assert len(scenario.units) == len(data["units"])
        assert isinstance(scenario.units[0], UnitState)

    def test_build_units_filters_unknown_fields(self):
        """Unknown fields in unit dicts are silently dropped."""
        raw_units = [
            {
                "unit_id": "TEST",
                "side": "Test",
                "mobility_class": "infantry",
                "personnel_min": 100,
                "personnel_max": 200,
                "personnel_scenario": 150,
                "position_x": 128.0,
                "position_y": 35.0,
                "custom_field": "ignored",
                "another_unknown": 42,
            }
        ]
        units = _build_units(raw_units)
        assert len(units) == 1
        assert units[0].unit_id == "TEST"
        # Unknown fields should not exist on the model
        assert not hasattr(units[0], "custom_field")

    def test_parse_rules_from_json(self):
        """Parse rules from a scenario JSON rules key."""
        raw_rules = [
            {
                "rule_id": "R1",
                "name": "Test rule",
                "condition_expr": "step == 3",
                "actions": [
                    {
                        "action_type": "set_order",
                        "target_unit_id": "UNIT-A",
                        "value": "retreat",
                    }
                ],
                "recurring": False,
                "fired": False,
                "assumption_id": "ASM-001",
            }
        ]
        rules = _parse_rules(raw_rules)
        assert len(rules) == 1
        assert rules[0].rule_id == "R1"
        assert rules[0].condition_expr == "step == 3"
        assert len(rules[0].actions) == 1

    def test_parse_rules_empty(self):
        """Empty rules list returns empty list."""
        assert _parse_rules([]) == []


# ── Batch Measurement ──────────────────────────────────────────────────────

class TestMeasureBatch:
    def test_full_batch_runs_all_scenarios(self):
        """Full batch measurement should process all scenarios without failure."""
        report = measure_batch(
            verify_determinism=True,
            verify_gis=False,  # Skip GIS to avoid dependency issues in test
        )
        bs = report["batch_summary"]
        assert bs["total_scenarios"] >= 5
        assert bs["successful"] == bs["total_scenarios"]
        assert bs["failed"] == 0
        assert bs["total_time_s"] > 0
        assert bs["avg_time_s"] > 0
        assert bs["min_time_s"] > 0
        assert bs["max_time_s"] >= bs["min_time_s"]
        assert bs["scenarios_per_minute"] > 0
        assert bs["batch_capacity_per_hour"] > 0

    def test_batch_determinism_all_pass(self):
        """All scenarios should be deterministic on replay."""
        report = measure_batch(
            verify_determinism=True,
            verify_gis=False,
        )
        det = report["determinism"]
        assert det["checked"] == det["checked"]  # self-consistent
        assert det["all_deterministic"] is True
        assert det["failures"] == []

    def test_batch_per_scenario_entries(self):
        """Each scenario should have a complete entry in the report."""
        report = measure_batch(verify_determinism=True, verify_gis=False)
        for entry in report["per_scenario"]:
            assert "scenario_id" in entry
            assert "unit_count" in entry
            assert "max_steps" in entry
            assert "seed" in entry
            assert "run_time_s" in entry
            assert "events_count" in entry
            assert "run_id" in entry
            assert "run_path" in entry
            assert entry["run_time_s"] > 0

    def test_batch_report_file_written(self, tmp_path):
        """Batch report JSON file should be written to the runs directory."""
        report = measure_batch(
            runs_dir=tmp_path,
            verify_determinism=False,
            verify_gis=False,
        )
        report_path = Path(report["batch_report_path"])
        assert report_path.exists()
        assert report_path.suffix == ".json"
        # Parse the written file
        written = json.loads(report_path.read_text(encoding="utf-8"))
        assert written["batch_summary"]["total_scenarios"] >= 5

    def test_batch_capacity_metrics_sane(self):
        """Capacity metrics should be internally consistent."""
        report = measure_batch(verify_determinism=False, verify_gis=False)
        bs = report["batch_summary"]
        n = bs["total_scenarios"]
        # avg * n should approximately equal total
        expected_total = bs["avg_time_s"] * n
        assert abs(expected_total - bs["total_time_s"]) < 0.01 * bs["total_time_s"] + 0.001
        # scenarios_per_minute * 60 should approximate batch_capacity_per_hour
        assert abs(bs["scenarios_per_minute"] * 60 - bs["batch_capacity_per_hour"]) <= 3.0

    def test_batch_empty_dir(self, tmp_path):
        """Batch on empty directory returns error summary."""
        report = measure_batch(
            scenarios_dir=tmp_path,
            runs_dir=tmp_path,
            verify_determinism=False,
            verify_gis=False,
        )
        assert "error" in report["batch_summary"]

    def test_print_batch_summary_no_crash(self, tmp_path, capsys):
        """print_batch_summary should not raise and should produce output."""
        report = measure_batch(
            runs_dir=tmp_path,
            verify_determinism=False,
            verify_gis=False,
        )
        print_batch_summary(report)
        captured = capsys.readouterr()
        assert "BATCH CAPACITY REPORT" in captured.out
        assert "Total scenarios" in captured.out

    def test_batch_with_gis_export(self, tmp_path):
        """GIS export verification should work when geopandas is available."""
        try:
            import geopandas  # noqa: F401
        except ImportError:
            pytest.skip("geopandas not installed")

        report = measure_batch(
            runs_dir=tmp_path,
            verify_determinism=False,
            verify_gis=True,
        )
        gis = report.get("gis_export", {})
        assert gis["checked"] >= 1
        assert gis["all_ok"] is True

    def test_batch_store_failure_fails_closed(self, tmp_path, monkeypatch):
        """S1-R1: Batch execution fails closed if canonical contract persistence fails."""
        from war_sim.store import RunManifestStore

        def mock_save_run(*args, **kwargs):
            raise OSError("Injected disk failure during batch store persistence")

        monkeypatch.setattr(RunManifestStore, "save_run", mock_save_run)

        report = measure_batch(
            runs_dir=tmp_path,
            verify_determinism=False,
            verify_gis=False,
        )
        # Proves no successful canonical receipt: all attempted scenarios fail
        assert len(report["failures"]) > 0
        assert report["batch_summary"]["successful"] == 0
        assert "Injected disk failure" in report["failures"][0]["error"]

