"""S5 deterministic saved-state rendering tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from war_sim.store import RunManifestStore
from war_sim.video import (
    VideoRenderConfig,
    _unit_label_layout,
    build_frame_schedule,
    load_verified_render_run,
    render_comparison_frame_ppm,
)


def _unit(unit_id: str, side: str, x: float, y: float, *, source: str, assumption: str) -> dict:
    return {
        "unit_id": unit_id,
        "side": side,
        "mobility_class": "infantry",
        "personnel_min": 800,
        "personnel_max": 1200,
        "personnel_scenario": 1000,
        "position_x": x,
        "position_y": y,
        "supply_level": 0.9,
        "fatigue": 0.1,
        "morale": 0.85,
        "cohesion": 0.9,
        "readiness": 0.9,
        "current_order": "hold",
        "provenance_ids": [source],
        "assumption_ids": [assumption],
    }


def _persist_run(store: RunManifestStore, run_id: str, *, dx: float = 0.0, steps=(1, 2)) -> None:
    snapshots = []
    for step in steps:
        snapshots.append(
            {
                "step": step,
                "units": [
                    _unit("UNIT-A", "blue", 10.0 + step + dx, 20.0, source="SRC-REVIEWED-A", assumption="ASSUMP-POS-A"),
                    _unit("UNIT-B", "red", 30.0 - step + dx, 25.0, source="SRC-REVIEWED-B", assumption="ASSUMP-POS-B"),
                ],
            }
        )
    store.save_run(
        run_id=run_id,
        scenario_data={"scenario_id": "SCN-TEST", "name": "test", "units": snapshots[0]["units"], "max_steps": max(steps)},
        events_data=[{"step": step, "event_type": "test", "description": f"step {step}", "payload": {}} for step in steps],
        final_units_data=snapshots[-1]["units"],
        snapshots_data=snapshots,
        map_version="test-map-v1",
        model_version="test-model-v1",
        stochastic_policy="deterministic",
    )


def test_verified_runs_produce_fixed_deterministic_schedule(tmp_path: Path):
    store = RunManifestStore(tmp_path / "runs")
    _persist_run(store, "RUN-BASE")
    _persist_run(store, "RUN-IF", dx=1.0)

    baseline = load_verified_render_run(store, "RUN-BASE")
    branch = load_verified_render_run(store, "RUN-IF")
    config = VideoRenderConfig(width=1280, height=720, fps=2, seconds_per_step=1)
    schedule = build_frame_schedule(baseline, branch, config)

    assert [entry.frame_index for entry in schedule] == [0, 1, 2, 3]
    assert [entry.simulation_step for entry in schedule] == [1, 1, 2, 2]
    assert [entry.hold_index for entry in schedule] == [0, 1, 0, 1]


def test_frame_bytes_are_repeatable_and_metadata_separates_evidence_classes(tmp_path: Path):
    store = RunManifestStore(tmp_path / "runs")
    _persist_run(store, "RUN-BASE")
    _persist_run(store, "RUN-IF", dx=2.0)
    baseline = load_verified_render_run(store, "RUN-BASE")
    branch = load_verified_render_run(store, "RUN-IF")
    config = VideoRenderConfig()

    first_bytes, first_meta = render_comparison_frame_ppm(baseline, branch, 1, config)
    second_bytes, second_meta = render_comparison_frame_ppm(baseline, branch, 1, config)

    assert first_bytes == second_bytes
    assert first_meta == second_meta
    assert first_bytes.startswith(b"P6\n1280 720\n255\n")
    assert first_meta["simulation_step"] == 1
    assert first_meta["baseline_snapshot_sha256"] == baseline.snapshot_sha256[1]
    assert first_meta["if_snapshot_sha256"] == branch.snapshot_sha256[1]
    assert set(first_meta["provenance_references"]) == {"SRC-REVIEWED-A", "SRC-REVIEWED-B"}
    assert set(first_meta["simulation_assumptions"]) == {"ASSUMP-POS-A", "ASSUMP-POS-B"}
    assert not set(first_meta["provenance_references"]) & set(first_meta["simulation_assumptions"])
    assert first_meta["epistemic_label"] == "MODEL RECONSTRUCTION - NOT HISTORICAL TRUTH"


def test_unit_label_layout_keeps_full_text_inside_panel():
    panel = (32, 112, 630, 570)
    labels = [
        "UNIT-LIAO-KHITAN-MAIN KHITAN P100000 ATTACK",
        "UNIT-LIAO-KHITAN-MAIN KHITAN P50016 RETREAT",
    ]
    for label in labels:
        tx, max_chars = _unit_label_layout(label, px=620, panel=panel)
        visible_chars = min(len(label), max_chars)
        assert max_chars >= len(label), "ordinary S5 unit labels must not be truncated"
        assert tx >= panel[0] + 10
        assert tx + visible_chars * 6 <= panel[2] - 10


def test_missing_common_snapshot_fails_closed(tmp_path: Path):
    store = RunManifestStore(tmp_path / "runs")
    _persist_run(store, "RUN-BASE", steps=(1, 2))
    _persist_run(store, "RUN-IF", steps=(1,))
    baseline = load_verified_render_run(store, "RUN-BASE")
    branch = load_verified_render_run(store, "RUN-IF")

    with pytest.raises(ValueError, match="snapshot step 2"):
        render_comparison_frame_ppm(baseline, branch, 2, VideoRenderConfig())


def test_tampered_saved_snapshot_is_rejected_before_render(tmp_path: Path):
    store = RunManifestStore(tmp_path / "runs")
    _persist_run(store, "RUN-BASE")
    snapshot_path = tmp_path / "runs" / "RUN-BASE" / "snapshots.json"
    snapshot_path.write_text(snapshot_path.read_text(encoding="utf-8") + " ", encoding="utf-8")

    with pytest.raises(ValueError, match="tamper"):
        load_verified_render_run(store, "RUN-BASE")


def test_render_config_rejects_invalid_timing_or_canvas():
    with pytest.raises(ValueError):
        VideoRenderConfig(width=0)
    with pytest.raises(ValueError):
        VideoRenderConfig(fps=0)
    with pytest.raises(ValueError):
        VideoRenderConfig(seconds_per_step=0)
