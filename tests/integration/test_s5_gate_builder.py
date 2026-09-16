"""S5 exact Guju reconstruction-vs-IF evidence builder gate."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="ffmpeg/ffprobe not installed")
def test_s5_gate_builder_uses_persisted_guju_lineage_and_seals_video(tmp_path: Path):
    out = tmp_path / "s5"
    env = dict(os.environ)
    env["GITHUB_SHA"] = "TEST-S5-HEAD"
    subprocess.run(
        [sys.executable, str(REPO / "scripts" / "build_s5_gate_evidence.py"), "--repo-root", str(REPO), "--out", str(out)],
        cwd=REPO,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )

    receipt = json.loads((out / "gate_receipt.json").read_text(encoding="utf-8"))
    assert receipt["stage"] == "S5"
    assert receipt["head_sha"] == "TEST-S5-HEAD"
    assert receipt["self_approval"] is False
    assert receipt["s6_started"] is False
    assert receipt["baseline_verified"] is True
    assert receipt["if_verified"] is True
    assert receipt["if_parent_is_baseline"] is True
    assert receipt["if_fork_at_step"] == 3
    assert receipt["frames_match_saved_states"] is True
    assert receipt["missing_assets"] == []
    assert receipt["epistemic_labels_present"] is True
    assert receipt["source_attribution_count"] >= 3
    assert receipt["network_asset_dependencies"] == []
    assert receipt["video"]["codec"] == "h264"
    assert receipt["video"]["width"] == 1280
    assert receipt["video"]["height"] == 720
    assert receipt["video"]["frame_count"] > 0
    assert len(receipt["video"]["sha256"]) == 64

    baseline = receipt["baseline_run_id"]
    branch = receipt["if_run_id"]
    baseline_manifest = json.loads((out / "input_runs" / baseline / "manifest.json").read_text(encoding="utf-8"))
    branch_manifest = json.loads((out / "input_runs" / branch / "manifest.json").read_text(encoding="utf-8"))
    assert branch_manifest["parent_run_id"] == baseline
    assert branch_manifest["fork_at_step"] == 3
    assert baseline_manifest["parent_run_id"] is None

    assert (out / "render" / "comparison.mp4").stat().st_size > 0
    assert (out / "render" / "frame_first.png").stat().st_size > 0
    assert (out / "render" / "frame_final.png").stat().st_size > 0
