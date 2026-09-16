"""S5 FFmpeg assembly and RenderManifest sealing.

This module is intentionally separated from the software rasterizer in
``war_sim.video``.  It never invokes the simulation engine: inputs are verified
persisted runs, frames are deterministic PPM bytes, and FFmpeg is used only to
encode/probe/extract local files.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, Mapping, Sequence

from war_sim.contracts import RenderManifest
from war_sim.store import RunManifestStore
from war_sim.video import (
    EPISTEMIC_LABEL,
    VideoRenderConfig,
    build_frame_schedule,
    load_verified_render_run,
    render_comparison_frame_ppm,
    sha256_bytes,
)


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _run(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(command), check=True, capture_output=True, text=True)


def _binary_version(binary: str) -> str:
    result = _run([binary, "-version"])
    first = result.stdout.splitlines()[0].strip() if result.stdout else "UNKNOWN"
    return first or "UNKNOWN"


def _validate_source_attribution(items: Sequence[Mapping[str, Any]]) -> list[Dict[str, Any]]:
    normalized: list[Dict[str, Any]] = []
    for raw in items:
        source_id = str(raw.get("source_version_id", "")).strip()
        title = str(raw.get("source_title", "")).strip()
        locator = str(raw.get("locator", "")).strip()
        evidence_class = str(raw.get("evidence_class", "reviewed_source_attribution")).strip()
        if not source_id or not title or not locator:
            raise ValueError("source attribution requires source_version_id, source_title, and locator")
        if evidence_class != "reviewed_source_attribution":
            raise ValueError("S5 source attribution must use reviewed_source_attribution evidence class")
        item: Dict[str, Any] = {
            "source_version_id": source_id,
            "source_title": title,
            "locator": locator,
            "evidence_class": evidence_class,
        }
        # URLs are citation metadata only.  They are never fetched by the render
        # path and therefore do not become runtime/network asset dependencies.
        if raw.get("stable_url"):
            item["stable_url"] = str(raw["stable_url"])
        normalized.append(item)
    return normalized


def render_comparison_video(
    store: RunManifestStore,
    baseline_run_id: str,
    if_run_id: str,
    output_dir: str | Path,
    config: VideoRenderConfig,
    *,
    ffmpeg: str = "ffmpeg",
    ffprobe: str = "ffprobe",
    source_attribution: Sequence[Mapping[str, Any]] = (),
) -> Dict[str, Any]:
    """Encode a verified saved-state comparison and seal its evidence.

    The function fails closed on missing binaries, invalid persisted runs,
    absent snapshots, malformed attribution, or encoder/probe errors.
    """
    ffmpeg_path = shutil.which(ffmpeg) if Path(ffmpeg).name == ffmpeg else ffmpeg
    ffprobe_path = shutil.which(ffprobe) if Path(ffprobe).name == ffprobe else ffprobe
    if not ffmpeg_path:
        raise ValueError(f"FFmpeg executable not found: {ffmpeg}")
    if not ffprobe_path:
        raise ValueError(f"ffprobe executable not found: {ffprobe}")

    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    normalized_sources = _validate_source_attribution(source_attribution)

    baseline = load_verified_render_run(store, baseline_run_id)
    branch = load_verified_render_run(store, if_run_id)
    if baseline.scenario_id != branch.scenario_id:
        raise ValueError("baseline and IF run must reference the same scenario")

    schedule = build_frame_schedule(baseline, branch, config)
    frame_rows: list[Dict[str, Any]] = []
    ppm_paths: list[Path] = []
    annotations_seen: Dict[str, set[str]] = {
        "provenance_reference": set(),
        "simulation_assumption": set(),
    }
    camera_track: Dict[str, Any] | None = None

    try:
        for entry in schedule:
            ppm, metadata = render_comparison_frame_ppm(
                baseline,
                branch,
                entry.simulation_step,
                config,
            )
            path = out / f"frame_{entry.frame_index:05d}.ppm"
            path.write_bytes(ppm)
            ppm_paths.append(path)
            camera_track = camera_track or dict(metadata["camera"])
            annotations_seen["provenance_reference"].update(metadata["provenance_references"])
            annotations_seen["simulation_assumption"].update(metadata["simulation_assumptions"])
            frame_rows.append(
                {
                    "frame_index": entry.frame_index,
                    "simulation_step": entry.simulation_step,
                    "hold_index": entry.hold_index,
                    "baseline_snapshot_sha256": metadata["baseline_snapshot_sha256"],
                    "if_snapshot_sha256": metadata["if_snapshot_sha256"],
                    "frame_sha256": sha256_bytes(ppm),
                    "provenance_references": metadata["provenance_references"],
                    "simulation_assumptions": metadata["simulation_assumptions"],
                    "epistemic_label": metadata["epistemic_label"],
                }
            )

        if not ppm_paths:
            raise ValueError("render schedule produced no frames")

        frame_receipt: Dict[str, Any] = {
            "receipt_version": "s5.frame_receipt.v1",
            "baseline_run_id": baseline.run_id,
            "if_run_id": branch.run_id,
            "scenario_id": baseline.scenario_id,
            "baseline_manifest_sha256": hashlib.sha256(
                json.dumps(baseline.manifest.model_dump(), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            ).hexdigest(),
            "if_manifest_sha256": hashlib.sha256(
                json.dumps(branch.manifest.model_dump(), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            ).hexdigest(),
            "width": config.width,
            "height": config.height,
            "fps": config.fps,
            "seconds_per_step": config.seconds_per_step,
            "frames_per_step": config.frames_per_step,
            "state_interpolation": "none; repeated visual frames hold one exact saved snapshot",
            "network_asset_dependencies": [],
            "source_attribution": normalized_sources,
            "frames": frame_rows,
        }
        frame_receipt_path = out / "frame_receipt.json"
        _write_json(frame_receipt_path, frame_receipt)

        first_png = out / "frame_first.png"
        final_png = out / "frame_final.png"
        _run([str(ffmpeg_path), "-y", "-loglevel", "error", "-i", str(ppm_paths[0]), "-frames:v", "1", str(first_png)])
        _run([str(ffmpeg_path), "-y", "-loglevel", "error", "-i", str(ppm_paths[-1]), "-frames:v", "1", str(final_png)])

        video_path = out / "comparison.mp4"
        ffmpeg_command = [
            str(ffmpeg_path),
            "-y",
            "-loglevel",
            "error",
            "-framerate",
            str(config.fps),
            "-i",
            str(out / "frame_%05d.ppm"),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-threads",
            "1",
            "-map_metadata",
            "-1",
            "-movflags",
            "+faststart",
            str(video_path),
        ]
        _run(ffmpeg_command)
        video_sha = sha256_bytes(video_path.read_bytes())

        probe_result = _run(
            [str(ffprobe_path), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(video_path)]
        )
        probe = json.loads(probe_result.stdout)
        ffprobe_path_out = out / "ffprobe.json"
        _write_json(ffprobe_path_out, probe)

        annotations: list[Dict[str, Any]] = [
            {
                "evidence_class": "epistemic_boundary",
                "text": EPISTEMIC_LABEL,
                "persistent": True,
            }
        ]
        for value in sorted(annotations_seen["provenance_reference"]):
            annotations.append({"evidence_class": "provenance_reference", "id": value})
        for value in sorted(annotations_seen["simulation_assumption"]):
            annotations.append({"evidence_class": "simulation_assumption", "id": value})
        annotations.extend(normalized_sources)

        render_basis = {
            "baseline_run_id": baseline.run_id,
            "if_run_id": branch.run_id,
            "frame_receipt_sha256": sha256_bytes(frame_receipt_path.read_bytes()),
            "config": {
                "width": config.width,
                "height": config.height,
                "fps": config.fps,
                "seconds_per_step": config.seconds_per_step,
            },
        }
        render_id = "RENDER-S5-" + hashlib.sha256(
            json.dumps(render_basis, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).hexdigest()[:16]
        profile = "libx264;pix_fmt=yuv420p;preset=medium;crf=20;threads=1;metadata=none;faststart"
        render_manifest = RenderManifest(
            render_id=render_id,
            run_manifest_ref=f"{baseline.run_id}|{branch.run_id}",
            mode="if_branch",
            camera_track={
                **(camera_track or {}),
                "layout": "side_by_side",
                "left": "reconstruction_reference",
                "right": "if_branch",
                "movement": "fixed",
            },
            annotations=annotations,
            frame_step_time=(
                f"{config.frames_per_step} frames per saved simulation step at {config.fps} fps; "
                "no authoritative-state interpolation"
            ),
            ffmpeg_profile=profile,
            output_sha256=video_sha,
        ).model_dump()
        render_manifest_path = out / "render_manifest.json"
        _write_json(render_manifest_path, render_manifest)

        environment = {
            "ffmpeg_version": _binary_version(str(ffmpeg_path)),
            "ffprobe_version": _binary_version(str(ffprobe_path)),
            "ffmpeg_profile": profile,
            "network_asset_dependencies": [],
        }
        _write_json(out / "render_environment.json", environment)

        return {
            "render_manifest": render_manifest,
            "frame_count": len(frame_rows),
            "video_path": str(video_path),
            "video_sha256": video_sha,
            "frame_receipt_path": str(frame_receipt_path),
            "render_manifest_path": str(render_manifest_path),
            "ffprobe": probe,
            "ffprobe_path": str(ffprobe_path_out),
            "first_png": str(first_png),
            "final_png": str(final_png),
            "environment": environment,
        }
    finally:
        for path in ppm_paths:
            path.unlink(missing_ok=True)
