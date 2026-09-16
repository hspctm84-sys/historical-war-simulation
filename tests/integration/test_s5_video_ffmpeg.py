"""S5 FFmpeg assembly + RenderManifest integration gate."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from war_sim.store import RunManifestStore
from war_sim.video import VideoRenderConfig
from war_sim.video_encode import render_comparison_video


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


def _persist(store: RunManifestStore, run_id: str, *, delta: float, parent: str | None = None) -> None:
    snapshots = [
        {
            "step": step,
            "units": [
                _unit("UNIT-A", "blue", 10.0 + step + delta, 20.0, source="SRC-A", assumption="ASSUMP-A"),
                _unit("UNIT-B", "red", 30.0 - step + delta, 25.0, source="SRC-B", assumption="ASSUMP-B"),
            ],
        }
        for step in (1, 2)
    ]
    store.save_run(
        run_id=run_id,
        scenario_data={"scenario_id": "SCN-VIDEO", "name": "video test", "units": snapshots[0]["units"], "max_steps": 2},
        events_data=[{"step": s, "event_type": "test", "description": str(s), "payload": {}} for s in (1, 2)],
        final_units_data=snapshots[-1]["units"],
        snapshots_data=snapshots,
        map_version="test-map",
        model_version="test-model",
        parent_run_id=parent,
        fork_at_step=1 if parent else None,
        stochastic_policy="deterministic",
    )


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="ffmpeg/ffprobe not installed")
def test_render_comparison_video_seals_mp4_and_manifest_without_engine_replay(tmp_path: Path, monkeypatch):
    store = RunManifestStore(tmp_path / "runs")
    _persist(store, "RUN-BASE", delta=0.0)
    _persist(store, "RUN-IF", delta=1.0, parent="RUN-BASE")

    # Rendering must not be able to recompute state from the simulation engine.
    import war_sim.engine as engine

    def forbidden(*_args, **_kwargs):
        raise AssertionError("S5 renderer must never call run_scenario")

    monkeypatch.setattr(engine, "run_scenario", forbidden)

    source_attribution = [
        {
            "source_version_id": "SV-TEST-A",
            "source_title": "Reviewed Source A",
            "locator": "VOL 1 / ENTRY 2",
            "evidence_class": "reviewed_source_attribution",
        }
    ]
    receipt = render_comparison_video(
        store,
        "RUN-BASE",
        "RUN-IF",
        tmp_path / "render",
        VideoRenderConfig(width=1280, height=720, fps=2, seconds_per_step=1),
        source_attribution=source_attribution,
    )

    video = Path(receipt["video_path"])
    assert video.is_file() and video.stat().st_size > 0
    assert receipt["frame_count"] == 4
    assert receipt["video_sha256"] == hashlib.sha256(video.read_bytes()).hexdigest()
    assert receipt["render_manifest"]["mode"] == "if_branch"
    assert receipt["render_manifest"]["output_sha256"] == receipt["video_sha256"]
    assert receipt["render_manifest"]["run_manifest_ref"] == "RUN-BASE|RUN-IF"
    assert any(item["evidence_class"] == "reviewed_source_attribution" for item in receipt["render_manifest"]["annotations"])

    probe = receipt["ffprobe"]
    video_stream = next(stream for stream in probe["streams"] if stream.get("codec_type") == "video")
    assert video_stream["codec_name"] == "h264"
    assert int(video_stream["width"]) == 1280
    assert int(video_stream["height"]) == 720
    assert float(probe["format"]["duration"]) > 0

    frame_receipt = json.loads((tmp_path / "render" / "frame_receipt.json").read_text(encoding="utf-8"))
    assert [f["simulation_step"] for f in frame_receipt["frames"]] == [1, 1, 2, 2]
    assert all(len(f["frame_sha256"]) == 64 for f in frame_receipt["frames"])
    assert frame_receipt["source_attribution"] == source_attribution
    assert (tmp_path / "render" / "frame_first.png").stat().st_size > 0
    assert (tmp_path / "render" / "frame_final.png").stat().st_size > 0
    assert not list((tmp_path / "render").glob("frame_*.ppm")), "transient PPM frames must be removed after sealing"
