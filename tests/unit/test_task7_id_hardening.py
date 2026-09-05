"""Task 7 (Issue #30 -> #31): ID collision hardening tests.

- Engine run_id: content-addressed suffix widened 8 -> 12 hex chars
  (2^32 -> 2^48 collision margin) while staying fully deterministic
  for replay verification.
- Batch report filenames: microsecond-resolution timestamp eliminates the
  observed same-second overwrite (two rapid invocations of measure_batch).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from war_sim.engine import SimulationScenario, run_scenario
from war_sim.batch import measure_batch


class TestRunIdHardening:
    def test_run_id_is_12_hex_chars(self):
        scenario = SimulationScenario(
            scenario_id="SCN-ID-LEN",
            name="id length",
            units=[{
                "unit_id": "A", "side": "g", "mobility_class": "infantry",
                "personnel_min": 1, "personnel_max": 1, "personnel_scenario": 1,
                "position_x": 0.0, "position_y": 0.0, "current_order": "hold",
            }],
            max_steps=1, seed=1,
        )
        run = run_scenario(scenario)
        suffix = run.run_id.rsplit("-", 1)[-1]
        assert len(suffix) == 12
        int(suffix, 16)  # must be hex

    def test_run_id_stays_deterministic_for_replay(self):
        scenario = SimulationScenario(
            scenario_id="SCN-ID-DET",
            name="id determinism",
            units=[{
                "unit_id": "A", "side": "g", "mobility_class": "infantry",
                "personnel_min": 1, "personnel_max": 1, "personnel_scenario": 1,
                "position_x": 0.0, "position_y": 0.0, "current_order": "hold",
            }],
            max_steps=1, seed=1,
        )
        assert run_scenario(scenario).run_id == run_scenario(scenario).run_id


class TestBatchReportNameUniqueness:
    def test_report_filename_has_microseconds(self, tmp_path):
        report = measure_batch(runs_dir=tmp_path, verify_determinism=False, verify_gis=False)
        stem = Path(report["batch_report_path"]).stem  # BATCH_REPORT_<ts>
        parts = stem.replace("BATCH_REPORT_", "").split("_")
        # Format: <Ymd>_<HMS>_<micros>  (3 underscore-separated components)
        assert len(parts) == 3, f"expected Ymd_HMS_micros timestamp, got {stem}"
        assert len(parts[2]) == 6  # microseconds component

    def test_rapid_reports_do_not_overwrite(self, tmp_path):
        r1 = measure_batch(runs_dir=tmp_path, verify_determinism=False, verify_gis=False)
        r2 = measure_batch(runs_dir=tmp_path, verify_determinism=False, verify_gis=False)
        assert Path(r1["batch_report_path"]).exists()
        assert Path(r2["batch_report_path"]).exists()
        assert r1["batch_report_path"] != r2["batch_report_path"]
