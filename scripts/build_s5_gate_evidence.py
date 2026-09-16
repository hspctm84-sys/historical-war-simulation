#!/usr/bin/env python3
"""Build exact S5 Guju reconstruction-vs-IF video gate evidence."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from war_sim.batch import _build_scenario, _load_scenario
from war_sim.contracts import CommandRecord
from war_sim.engine import run_scenario
from war_sim.evaluation import fork_counterfactual_run, load_persisted_run_result
from war_sim.store import RunManifestStore
from war_sim.video import EPISTEMIC_LABEL, VideoRenderConfig, load_verified_render_run
from war_sim.video_encode import render_comparison_video


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _reviewed_source_attribution(repo_root: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    registry_path = repo_root / "evidence" / "s3" / "guju_reviewed_sources.json"
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    sources: list[dict[str, Any]] = []
    for source in registry.get("source_versions", []):
        if source.get("verification_state") != "reviewed":
            continue
        sources.append({
            "source_version_id": source["version_id"],
            "source_title": source["source_title"],
            "locator": source["locator"],
            "stable_url": source.get("stable_url"),
            "evidence_class": "reviewed_source_attribution",
        })
    if not sources:
        raise ValueError("S5 Guju render requires reviewed S3 source attribution")
    return sources, registry


def build_s5_gate_evidence(repo_root: Path, out: Path) -> dict[str, Any]:
    repo_root = repo_root.resolve()
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    store = RunManifestStore(out / "input_runs")

    scenario_path = repo_root / "scenarios" / "goryeo_khitan_1019" / "guju_dem_validation.json"
    scenario = _build_scenario(_load_scenario(scenario_path))
    baseline_raw = run_scenario(scenario)
    grid = scenario.grid or {}
    map_version = str(grid.get("map_version") or grid.get("dem_version") or "guju-dem-validation-grid")
    baseline_manifest, _ = store.save_run(
        run_id=baseline_raw.run_id,
        scenario_data=scenario.model_dump(),
        events_data=[event.model_dump() for event in baseline_raw.events],
        final_units_data=[unit.model_dump() for unit in baseline_raw.final_units],
        snapshots_data=[snapshot.model_dump() for snapshot in baseline_raw.unit_snapshots],
        map_version=map_version,
        model_version="0.3.0",
        stochastic_policy=f"seeded:{scenario.seed}",
    )
    baseline = load_persisted_run_result(store, baseline_manifest.run_id)

    fork_step = 3
    fork_snapshot = next((snap for snap in baseline.unit_snapshots if snap.step == fork_step), None)
    if fork_snapshot is None or not fork_snapshot.units:
        raise ValueError("Guju baseline lacks a usable persisted fork snapshot at step 3")
    preferred = [unit for unit in fork_snapshot.units if "goryeo" in unit.side.lower()]
    selected = preferred[0] if preferred else fork_snapshot.units[0]
    action = "hold" if selected.current_order != "hold" else "retreat"
    command = CommandRecord(
        command_id="CMD-S5-GUJU-CONTROLLED-IF-STEP3",
        issuing_side=selected.side,
        selected_units=[selected.unit_id],
        declared_time_step=fork_step,
        action=action,
        parameters={},
        validation_result="pending",
        replay_order=0,
    )
    branch, branch_manifest = fork_counterfactual_run(
        scenario,
        baseline,
        fork_step,
        [command],
        store,
    )
    if not branch_manifest.command_log or branch_manifest.command_log[0].validation_result != "valid":
        raise ValueError("controlled S5 IF command was not accepted")

    baseline_checks = store.verify_run(baseline_manifest.run_id, fail_closed=True)
    branch_checks = store.verify_run(branch_manifest.run_id, fail_closed=True)
    sources, registry = _reviewed_source_attribution(repo_root)
    _write_json(out / "source_attribution.json", {
        "artifact_version": "s5.source_attribution.v1",
        "source_registry_sha256": _sha(repo_root / "evidence" / "s3" / "guju_reviewed_sources.json"),
        "source_registry_policy": registry.get("policy"),
        "sources": sources,
        "rights_note": "Source registry rights remain as recorded in S3; public accessibility is not treated as redistribution permission.",
    })

    render = render_comparison_video(
        store,
        baseline_manifest.run_id,
        branch_manifest.run_id,
        out / "render",
        VideoRenderConfig(width=1280, height=720, fps=2, seconds_per_step=1),
        source_attribution=sources,
    )

    baseline_render = load_verified_render_run(store, baseline_manifest.run_id)
    branch_render = load_verified_render_run(store, branch_manifest.run_id)
    frame_receipt_path = out / "render" / "frame_receipt.json"
    frame_receipt = json.loads(frame_receipt_path.read_text(encoding="utf-8"))
    frames_match = all(
        row["baseline_snapshot_sha256"] == baseline_render.snapshot_sha256[row["simulation_step"]]
        and row["if_snapshot_sha256"] == branch_render.snapshot_sha256[row["simulation_step"]]
        for row in frame_receipt["frames"]
    )
    labels_present = bool(frame_receipt["frames"]) and all(
        row.get("epistemic_label") == EPISTEMIC_LABEL for row in frame_receipt["frames"]
    ) and any(
        annotation.get("evidence_class") == "epistemic_boundary"
        and annotation.get("text") == EPISTEMIC_LABEL
        for annotation in render["render_manifest"]["annotations"]
    )

    expected_assets = [
        out / "source_attribution.json",
        out / "render" / "comparison.mp4",
        out / "render" / "frame_receipt.json",
        out / "render" / "render_manifest.json",
        out / "render" / "ffprobe.json",
        out / "render" / "render_environment.json",
        out / "render" / "frame_first.png",
        out / "render" / "frame_final.png",
        out / "input_runs" / baseline_manifest.run_id / "manifest.json",
        out / "input_runs" / branch_manifest.run_id / "manifest.json",
    ]
    missing_assets = [str(path.relative_to(out)) for path in expected_assets if not path.is_file() or path.stat().st_size == 0]
    stream = next(stream for stream in render["ffprobe"]["streams"] if stream.get("codec_type") == "video")

    gate = {
        "stage": "S5",
        "gate": "reproducible_local_video",
        "head_sha": os.environ.get("GITHUB_SHA", "UNKNOWN"),
        "self_approval": False,
        "s6_started": False,
        "baseline_run_id": baseline_manifest.run_id,
        "if_run_id": branch_manifest.run_id,
        "baseline_verified": bool(baseline_checks.get("all_ok")),
        "if_verified": bool(branch_checks.get("all_ok")),
        "if_parent_is_baseline": branch_manifest.parent_run_id == baseline_manifest.run_id,
        "if_fork_at_step": branch_manifest.fork_at_step,
        "if_command": branch_manifest.command_log[0].model_dump(),
        "frames_match_saved_states": frames_match,
        "epistemic_labels_present": labels_present,
        "source_attribution_count": len(sources),
        "network_asset_dependencies": frame_receipt.get("network_asset_dependencies", []),
        "missing_assets": missing_assets,
        "render_manifest_sha256": _sha(out / "render" / "render_manifest.json"),
        "frame_receipt_sha256": _sha(frame_receipt_path),
        "source_attribution_sha256": _sha(out / "source_attribution.json"),
        "video": {
            "path": "render/comparison.mp4",
            "sha256": render["video_sha256"],
            "codec": stream.get("codec_name"),
            "width": int(stream.get("width", 0)),
            "height": int(stream.get("height", 0)),
            "frame_count": render["frame_count"],
            "duration_seconds": float(render["ffprobe"]["format"].get("duration", 0.0)),
            "fps": 2,
        },
        "representative_frames": {
            "first_sha256": _sha(out / "render" / "frame_first.png"),
            "final_sha256": _sha(out / "render" / "frame_final.png"),
        },
        "ffmpeg_environment": render["environment"],
    }
    if not all([
        gate["baseline_verified"], gate["if_verified"], gate["if_parent_is_baseline"],
        gate["frames_match_saved_states"], gate["epistemic_labels_present"], not missing_assets,
        not gate["network_asset_dependencies"], gate["video"]["codec"] == "h264",
        gate["video"]["width"] == 1280, gate["video"]["height"] == 720,
    ]):
        raise AssertionError(f"S5 gate evidence failed: {gate}")
    gate["gate_receipt_sha256"] = hashlib.sha256(
        json.dumps(gate, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    _write_json(out / "gate_receipt.json", gate)
    return gate


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--out", type=Path, default=Path("build/s5_gate_evidence"))
    args = parser.parse_args()
    receipt = build_s5_gate_evidence(args.repo_root, args.out)
    print(json.dumps(receipt, indent=2, sort_keys=True, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
