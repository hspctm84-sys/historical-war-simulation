"""CLI integration tests for Task E7."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from war_sim.cli import main


@pytest.fixture
def scenario_file(tmp_path: Path) -> Path:
    scenario = {
        "scenario_id": "SCENARIO-CLI-TEST",
        "name": "CLI Test Scenario",
        "max_steps": 3,
        "seed": 99,
        "units": [
            {
                "unit_id": "UNIT-A",
                "side": "Alpha",
                "mobility_class": "infantry",
                "personnel_min": 1000,
                "personnel_max": 1000,
                "personnel_scenario": 1000,
                "position_x": 10.0,
                "position_y": 20.0,
                "current_order": "attack",
            },
            {
                "unit_id": "UNIT-B",
                "side": "Beta",
                "mobility_class": "infantry",
                "personnel_min": 800,
                "personnel_max": 800,
                "personnel_scenario": 800,
                "position_x": 10.0,
                "position_y": 20.0,
                "current_order": "attack",
            },
        ],
    }
    p = tmp_path / "scenario_test.json"
    p.write_text(json.dumps(scenario), encoding="utf-8")
    return p


class TestValidate:
    def test_valid_scenario(self, scenario_file: Path, capsys):
        rc = main(["validate", str(scenario_file)])
        assert rc == 0
        out = capsys.readouterr().out
        assert "OK" in out
        assert "SCENARIO-CLI-TEST" in out

    def test_missing_file(self, capsys):
        rc = main(["validate", "/nonexistent/scenario.json"])
        assert rc == 1
        err = capsys.readouterr().err
        assert "not found" in err

    def test_invalid_scenario(self, tmp_path: Path, capsys):
        bad = {"name": "missing scenario_id", "units": []}
        p = tmp_path / "bad.json"
        p.write_text(json.dumps(bad), encoding="utf-8")
        rc = main(["validate", str(p)])
        assert rc == 1


class TestRun:
    def test_run_produces_output(self, scenario_file: Path, tmp_path: Path, capsys):
        import os
        old_cwd = os.getcwd()
        os.chdir(tmp_path)
        try:
            rc = main(["run", str(scenario_file)])
        finally:
            os.chdir(old_cwd)
        assert rc == 0
        out = capsys.readouterr().out
        assert "RUN COMPLETE" in out
        assert "run_hash" in out
        # Verify run file was created
        runs_dir = tmp_path / "runs"
        run_files = list(runs_dir.glob("RUN-*.json"))
        assert len(run_files) == 1
        # Verify the run file contains scenario for replay
        run_data = json.loads(run_files[0].read_text(encoding="utf-8"))
        assert "scenario" in run_data
        assert run_data["scenario"]["scenario_id"] == "SCENARIO-CLI-TEST"

    def test_run_store_failure_fails_closed(self, scenario_file: Path, tmp_path: Path, capsys, monkeypatch):
        from war_sim.store import RunManifestStore

        def mock_save_run(*args, **kwargs):
            raise OSError("Injected disk failure during store persistence")

        monkeypatch.setattr(RunManifestStore, "save_run", mock_save_run)

        import os
        old_cwd = os.getcwd()
        os.chdir(tmp_path)
        try:
            rc = main(["run", str(scenario_file)])
        finally:
            os.chdir(old_cwd)

        # S1-R1 requirement: fail-closed (non-zero return code)
        assert rc != 0
        captured = capsys.readouterr()
        # Proves no successful canonical receipt is emitted
        assert "RUN COMPLETE" not in captured.out
        assert "fail-closed" in captured.err


class TestReplay:
    def test_replay_determinism(self, scenario_file: Path, tmp_path: Path, capsys):
        import os
        old_cwd = os.getcwd()
        os.chdir(tmp_path)
        try:
            # First run
            rc = main(["run", str(scenario_file)])
            assert rc == 0
            runs_dir = tmp_path / "runs"
            run_files = list(runs_dir.glob("RUN-*.json"))
            assert len(run_files) == 1
            run_file = run_files[0]

            # Replay
            capsys.readouterr()  # clear
            rc = main(["replay", str(run_file)])
            out = capsys.readouterr().out
            assert rc == 0
            assert "REPLAY OK" in out
        finally:
            os.chdir(old_cwd)


class TestInspect:
    def test_inspect_provenance(self, scenario_file: Path, tmp_path: Path, capsys):
        import os
        old_cwd = os.getcwd()
        os.chdir(tmp_path)
        try:
            rc = main(["run", str(scenario_file)])
            assert rc == 0
            runs_dir = tmp_path / "runs"
            run_files = list(runs_dir.glob("RUN-*.json"))
            run_file = run_files[0]

            capsys.readouterr()
            rc = main(["inspect", str(run_file)])
            out = capsys.readouterr().out
            assert rc == 0
            assert "PROVENANCE" in out
            assert "engine_version" in out
            assert "run_hash" in out
            assert "UNIT-A" in out
            assert "UNIT-B" in out
        finally:
            os.chdir(old_cwd)


class TestCompare:
    def test_compare_identical_runs(self, scenario_file: Path, tmp_path: Path, capsys):
        import os
        old_cwd = os.getcwd()
        os.chdir(tmp_path)
        try:
            rc = main(["run", str(scenario_file)])
            assert rc == 0
            runs_dir = tmp_path / "runs"
            run_files = list(runs_dir.glob("RUN-*.json"))
            run_file = run_files[0]

            capsys.readouterr()
            rc = main(["compare", str(run_file), str(run_file)])
            out = capsys.readouterr().out
            assert rc == 0
            assert "HASH: MATCH" in out
            assert "STEPS: MATCH" in out
        finally:
            os.chdir(old_cwd)

    def test_compare_different_runs(self, tmp_path: Path, capsys):
        import os
        old_cwd = os.getcwd()
        os.chdir(tmp_path)
        try:
            # Two different scenarios
            scen_a = {
                "scenario_id": "SC-A",
                "name": "A",
                "max_steps": 2,
                "seed": 1,
                "units": [
                    {
                        "unit_id": "A1",
                        "side": "X",
                        "mobility_class": "infantry",
                        "personnel_min": 500,
                        "personnel_max": 500,
                        "personnel_scenario": 500,
                        "position_x": 1.0,
                        "position_y": 1.0,
                        "current_order": "hold",
                    },
                ],
            }
            scen_b = dict(scen_a)
            scen_b["scenario_id"] = "SC-B"
            scen_b["seed"] = 2
            scen_b["units"] = [
                dict(scen_a["units"][0], unit_id="B1", personnel_min=600, personnel_max=600, personnel_scenario=600)
            ]

            pa = tmp_path / "a.json"
            pb = tmp_path / "b.json"
            pa.write_text(json.dumps(scen_a), encoding="utf-8")
            pb.write_text(json.dumps(scen_b), encoding="utf-8")

            main(["run", str(pa)])
            main(["run", str(pb)])

            runs_dir = tmp_path / "runs"
            run_files = sorted(runs_dir.glob("RUN-*.json"))
            assert len(run_files) == 2

            capsys.readouterr()
            rc = main(["compare", str(run_files[0]), str(run_files[1])])
            out = capsys.readouterr().out
            assert rc == 0
            assert "HASH: DIFFER" in out
        finally:
            os.chdir(old_cwd)
