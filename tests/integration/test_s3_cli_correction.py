"""S3-R2 CLI evidence: IF branches require a persisted, verified parent."""

from __future__ import annotations

import json
from pathlib import Path

from war_sim.cli import main
from war_sim.domain import MobilityClass, UnitState
from war_sim.engine import SimulationScenario, run_scenario
from war_sim.store import RunManifestStore


def _scenario() -> SimulationScenario:
    return SimulationScenario(
        scenario_id="SCN-S3-CLI-PARENT",
        name="S3 CLI immutable parent gate",
        units=[
            UnitState(
                unit_id="BLUE",
                side="blue",
                mobility_class=MobilityClass.INFANTRY,
                personnel_min=1000,
                personnel_max=1000,
                personnel_scenario=1000,
                position_x=2.0,
                position_y=5.0,
                current_order="attack",
                order_target="RED",
            ),
            UnitState(
                unit_id="RED",
                side="red",
                mobility_class=MobilityClass.INFANTRY,
                personnel_min=1000,
                personnel_max=1000,
                personnel_scenario=1000,
                position_x=12.0,
                position_y=5.0,
                current_order="hold",
            ),
        ],
        max_steps=5,
        seed=77,
        grid={
            "width": 20,
            "height": 10,
            "cell_km": 1.0,
            "rows": [["plains"] * 20 for _ in range(10)],
        },
    )


def _write_scenario(path: Path, scenario: SimulationScenario) -> None:
    path.write_text(
        json.dumps(scenario.model_dump(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _persist_parent(store: RunManifestStore, scenario: SimulationScenario):
    parent = run_scenario(scenario)
    grid = scenario.grid or {}
    store.save_run(
        run_id=parent.run_id,
        scenario_data=scenario.model_dump(),
        events_data=[e.model_dump() for e in parent.events],
        final_units_data=[u.model_dump() for u in parent.final_units],
        snapshots_data=[s.model_dump() for s in parent.unit_snapshots],
        map_version=grid.get("map_version", "synthetic-grid-v1"),
        model_version="test-s3-cli",
        stochastic_policy=f"seeded:{scenario.seed}",
    )
    return parent


def _argv(scenario_path: Path, contracts_dir: Path) -> list[str]:
    return [
        "if-branch",
        str(scenario_path),
        "--fork-step",
        "3",
        "--unit",
        "RED",
        "--action",
        "retreat",
        "--contracts-dir",
        str(contracts_dir),
        "--json",
    ]


def test_cli_if_branch_fails_closed_when_parent_is_not_persisted(tmp_path, capsys):
    scenario = _scenario()
    scenario_path = tmp_path / "scenario.json"
    _write_scenario(scenario_path, scenario)
    contracts = tmp_path / "contracts"

    rc = main(_argv(scenario_path, contracts))
    captured = capsys.readouterr()
    assert rc == 1
    assert "parent" in captured.err.lower() and "persist" in captured.err.lower()


def test_cli_if_branch_succeeds_only_after_parent_digest_verification(tmp_path, capsys):
    scenario = _scenario()
    scenario_path = tmp_path / "scenario.json"
    _write_scenario(scenario_path, scenario)
    contracts = tmp_path / "contracts"
    store = RunManifestStore(contracts)
    parent = _persist_parent(store, scenario)
    assert store.verify_run(parent.run_id)["all_ok"] is True

    rc = main(_argv(scenario_path, contracts))
    captured = capsys.readouterr()
    assert rc == 0, captured.err
    output = json.loads(captured.out)
    assert output["parent_run_id"] == parent.run_id
    child_manifest = store.get(output["child_run_id"])
    assert child_manifest is not None
    assert child_manifest.parent_run_id == parent.run_id
    assert store.verify_run(parent.run_id)["all_ok"] is True
    assert store.verify_run(output["child_run_id"])["all_ok"] is True


def test_cli_if_branch_rejects_tampered_persisted_parent(tmp_path, capsys):
    scenario = _scenario()
    scenario_path = tmp_path / "scenario.json"
    _write_scenario(scenario_path, scenario)
    contracts = tmp_path / "contracts"
    store = RunManifestStore(contracts)
    parent = _persist_parent(store, scenario)

    events = contracts / parent.run_id / "events.json"
    events.write_bytes(events.read_bytes() + b"\n")

    rc = main(_argv(scenario_path, contracts))
    captured = capsys.readouterr()
    assert rc == 1
    assert "tamper" in captured.err.lower()
