"""S5 deterministic rendering from verified saved run snapshots.

The rendering path is deliberately independent of the simulation engine.  A
render consumes only persisted RunManifestStore packages after fail-closed
digest verification.  Frames are binary PPM so the raster path has no font,
browser, image-library, network, or platform asset dependency.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple

from war_sim.contracts import RunManifest
from war_sim.store import RunManifestStore


EPISTEMIC_LABEL = "MODEL RECONSTRUCTION - NOT HISTORICAL TRUTH"


@dataclass(frozen=True)
class VideoRenderConfig:
    width: int = 1280
    height: int = 720
    fps: int = 2
    seconds_per_step: int = 1

    def __post_init__(self) -> None:
        if self.width < 640 or self.height < 360:
            raise ValueError("S5 comparison canvas must be at least 640x360")
        if self.fps <= 0:
            raise ValueError("fps must be positive")
        if self.seconds_per_step <= 0:
            raise ValueError("seconds_per_step must be positive")
        if self.fps * self.seconds_per_step > 120:
            raise ValueError("frames per simulation step is unreasonably large")

    @property
    def frames_per_step(self) -> int:
        return self.fps * self.seconds_per_step


@dataclass(frozen=True)
class VerifiedRenderRun:
    run_id: str
    scenario_id: str
    manifest: RunManifest
    scenario: Mapping[str, Any]
    snapshots_by_step: Mapping[int, Mapping[str, Any]]
    snapshot_sha256: Mapping[int, str]


@dataclass(frozen=True)
class FrameScheduleEntry:
    frame_index: int
    simulation_step: int
    hold_index: int


def _canonical_bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_verified_render_run(store: RunManifestStore, run_id: str) -> VerifiedRenderRun:
    """Load a render input only after complete persisted-run verification."""
    checks = store.verify_run(run_id, fail_closed=True)
    if not checks.get("all_ok"):
        raise ValueError(f"Run {run_id}: persisted run verification failed")
    manifest = store.get(run_id)
    if manifest is None:
        raise ValueError(f"Run {run_id}: manifest unavailable after verification")
    package = store.export_package(run_id)
    raw_snapshots = package.get("snapshots")
    if not isinstance(raw_snapshots, list) or not raw_snapshots:
        raise ValueError(f"Run {run_id}: rendering requires persisted snapshots")

    snapshots: Dict[int, Mapping[str, Any]] = {}
    snapshot_hashes: Dict[int, str] = {}
    for raw in raw_snapshots:
        if not isinstance(raw, dict) or "step" not in raw or "units" not in raw:
            raise ValueError(f"Run {run_id}: invalid snapshot record")
        step = int(raw["step"])
        if step in snapshots:
            raise ValueError(f"Run {run_id}: duplicate snapshot step {step}")
        snapshots[step] = raw
        snapshot_hashes[step] = sha256_bytes(_canonical_bytes(raw))

    scenario = package.get("scenario", {})
    scenario_id = str(scenario.get("scenario_id") or "UNKNOWN")
    return VerifiedRenderRun(
        run_id=run_id,
        scenario_id=scenario_id,
        manifest=manifest,
        scenario=scenario,
        snapshots_by_step=snapshots,
        snapshot_sha256=snapshot_hashes,
    )


def build_frame_schedule(
    baseline: VerifiedRenderRun,
    branch: VerifiedRenderRun,
    config: VideoRenderConfig,
) -> List[FrameScheduleEntry]:
    """Build a fixed schedule over snapshot steps present in both saved runs."""
    common = sorted(set(baseline.snapshots_by_step).intersection(branch.snapshots_by_step))
    if not common:
        raise ValueError("baseline and IF run share no saved snapshot steps")
    schedule: List[FrameScheduleEntry] = []
    frame_index = 0
    for step in common:
        for hold_index in range(config.frames_per_step):
            schedule.append(FrameScheduleEntry(frame_index, step, hold_index))
            frame_index += 1
    return schedule


def _evidence_ids(snapshot: Mapping[str, Any], key: str) -> List[str]:
    values = set()
    for unit in snapshot.get("units", []):
        for value in unit.get(key, []) or []:
            if value:
                values.add(str(value))
    return sorted(values)


# 5x7 deterministic ASCII bitmap font. Unknown glyphs become '?'.
_GLYPHS: Dict[str, Tuple[str, ...]] = {
    " ": ("00000",) * 7,
    "?": ("01110", "10001", "00001", "00010", "00100", "00000", "00100"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "00110", "00110"),
    ":": ("00000", "00110", "00110", "00000", "00110", "00110", "00000"),
    "/": ("00001", "00010", "00100", "01000", "10000", "00000", "00000"),
    "_": ("00000", "00000", "00000", "00000", "00000", "00000", "11111"),
    "|": ("00100", "00100", "00100", "00100", "00100", "00100", "00100"),
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "10000", "11110", "00001", "00001", "11110"),
    "6": ("01110", "10000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00001", "01110"),
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01111", "10000", "10000", "10000", "10000", "10000", "01111"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01111", "10000", "10000", "10111", "10001", "10001", "01111"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "J": ("00001", "00001", "00001", "00001", "10001", "10001", "01110"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "10101", "01010"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
}


class _Canvas:
    def __init__(self, width: int, height: int, rgb: Tuple[int, int, int] = (15, 20, 27)):
        self.width = width
        self.height = height
        self.data = bytearray(rgb * (width * height))

    def pixel(self, x: int, y: int, rgb: Tuple[int, int, int]) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            idx = (y * self.width + x) * 3
            self.data[idx : idx + 3] = bytes(rgb)

    def rect(self, x0: int, y0: int, x1: int, y1: int, rgb: Tuple[int, int, int], *, fill: bool = True) -> None:
        xa, xb = sorted((max(0, x0), min(self.width - 1, x1)))
        ya, yb = sorted((max(0, y0), min(self.height - 1, y1)))
        if fill:
            row = bytes(rgb) * (xb - xa + 1)
            for y in range(ya, yb + 1):
                start = (y * self.width + xa) * 3
                self.data[start : start + len(row)] = row
        else:
            for x in range(xa, xb + 1):
                self.pixel(x, ya, rgb)
                self.pixel(x, yb, rgb)
            for y in range(ya, yb + 1):
                self.pixel(xa, y, rgb)
                self.pixel(xb, y, rgb)

    def line(self, x0: int, y0: int, x1: int, y1: int, rgb: Tuple[int, int, int]) -> None:
        dx = abs(x1 - x0)
        sx = 1 if x0 < x1 else -1
        dy = -abs(y1 - y0)
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        while True:
            self.pixel(x0, y0, rgb)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def circle(self, cx: int, cy: int, radius: int, rgb: Tuple[int, int, int]) -> None:
        r2 = radius * radius
        for y in range(cy - radius, cy + radius + 1):
            for x in range(cx - radius, cx + radius + 1):
                if (x - cx) ** 2 + (y - cy) ** 2 <= r2:
                    self.pixel(x, y, rgb)

    def text(self, x: int, y: int, text: str, rgb: Tuple[int, int, int], *, scale: int = 1, max_chars: int | None = None) -> None:
        value = str(text).upper()
        if max_chars is not None:
            value = value[:max_chars]
        cursor = x
        for ch in value:
            glyph = _GLYPHS.get(ch, _GLYPHS["?"])
            for gy, row in enumerate(glyph):
                for gx, bit in enumerate(row):
                    if bit == "1":
                        self.rect(
                            cursor + gx * scale,
                            y + gy * scale,
                            cursor + gx * scale + scale - 1,
                            y + gy * scale + scale - 1,
                            rgb,
                        )
            cursor += 6 * scale

    def ppm(self) -> bytes:
        return f"P6\n{self.width} {self.height}\n255\n".encode("ascii") + bytes(self.data)


def _panel_bounds(config: VideoRenderConfig, side: str) -> Tuple[int, int, int, int]:
    margin = 32
    gap = 20
    usable = config.width - margin * 2 - gap
    panel_width = usable // 2
    x0 = margin if side == "left" else margin + panel_width + gap
    x1 = x0 + panel_width
    return x0, 112, x1, config.height - 150


def _world_bounds(*snapshots: Mapping[str, Any]) -> Tuple[float, float, float, float]:
    xs: List[float] = []
    ys: List[float] = []
    for snapshot in snapshots:
        for unit in snapshot.get("units", []):
            xs.append(float(unit.get("position_x", 0.0)))
            ys.append(float(unit.get("position_y", 0.0)))
    if not xs:
        return 0.0, 1.0, 0.0, 1.0
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    if abs(xmax - xmin) < 1e-9:
        xmin -= 0.5
        xmax += 0.5
    if abs(ymax - ymin) < 1e-9:
        ymin -= 0.5
        ymax += 0.5
    pad_x = max(1.0, (xmax - xmin) * 0.1)
    pad_y = max(1.0, (ymax - ymin) * 0.1)
    return xmin - pad_x, xmax + pad_x, ymin - pad_y, ymax + pad_y


def _map_position(
    x: float,
    y: float,
    world: Tuple[float, float, float, float],
    panel: Tuple[int, int, int, int],
) -> Tuple[int, int]:
    xmin, xmax, ymin, ymax = world
    x0, y0, x1, y1 = panel
    pad = 24
    px = x0 + pad + int((float(x) - xmin) / (xmax - xmin) * max(1, x1 - x0 - 2 * pad))
    # screen y grows downward
    py = y1 - pad - int((float(y) - ymin) / (ymax - ymin) * max(1, y1 - y0 - 2 * pad))
    return px, py


def _side_color(side: str) -> Tuple[int, int, int]:
    palette = (
        (91, 164, 255),
        (255, 116, 116),
        (118, 214, 150),
        (233, 190, 92),
        (190, 139, 255),
        (94, 211, 214),
    )
    digest = hashlib.sha256(str(side).encode("utf-8")).digest()
    return palette[digest[0] % len(palette)]


def _unit_label_layout(
    label: str,
    *,
    px: int,
    panel: Tuple[int, int, int, int],
) -> Tuple[int, int]:
    """Place deterministic scale-1 unit text wholly inside its comparison panel."""
    x0, _, x1, _ = panel
    left = x0 + 10
    right = x1 - 10
    advance = 6  # _Canvas.text scale=1 cursor advance per glyph
    capacity = max(1, (right - left) // advance)
    max_chars = min(len(label), capacity)
    text_width = max_chars * advance

    preferred_right = px + 10
    if preferred_right + text_width <= right:
        tx = preferred_right
    else:
        tx = px - 10 - text_width
    tx = max(left, min(tx, right - text_width))
    return tx, max_chars


def _draw_panel(
    canvas: _Canvas,
    run: VerifiedRenderRun,
    snapshot: Mapping[str, Any],
    step: int,
    panel: Tuple[int, int, int, int],
    title: str,
    world: Tuple[float, float, float, float],
) -> None:
    x0, y0, x1, y1 = panel
    border = (90, 104, 124)
    muted = (174, 187, 204)
    bright = (238, 243, 249)
    canvas.rect(x0, y0, x1, y1, (19, 26, 35), fill=True)
    canvas.rect(x0, y0, x1, y1, border, fill=False)
    canvas.text(x0 + 12, y0 + 10, title, bright, scale=2, max_chars=44)
    canvas.text(x0 + 12, y0 + 34, f"RUN {run.run_id}", muted, max_chars=82)
    canvas.text(x0 + 12, y0 + 47, f"SCENARIO {run.scenario_id}", muted, max_chars=82)
    canvas.text(x0 + 12, y0 + 60, f"SIMULATION STEP {step}", muted, max_chars=82)
    map_top = y0 + 80
    canvas.line(x0 + 8, map_top, x1 - 8, map_top, border)

    unit_panel = (x0 + 8, map_top + 5, x1 - 8, y1 - 8)
    for unit in sorted(snapshot.get("units", []), key=lambda item: str(item.get("unit_id", ""))):
        px, py = _map_position(
            float(unit.get("position_x", 0.0)),
            float(unit.get("position_y", 0.0)),
            world,
            unit_panel,
        )
        color = _side_color(str(unit.get("side", "unknown")))
        canvas.circle(px, py, 7, color)
        label = (
            f"{unit.get('unit_id','?')} {unit.get('side','?')} "
            f"P{int(unit.get('personnel_scenario',0))} {unit.get('current_order','?')}"
        )
        tx, max_chars = _unit_label_layout(label, px=px, panel=panel)
        ty = max(map_top + 6, min(py - 4, y1 - 12))
        canvas.text(tx, ty, label, bright, max_chars=max_chars)


def render_comparison_frame_ppm(
    baseline: VerifiedRenderRun,
    branch: VerifiedRenderRun,
    simulation_step: int,
    config: VideoRenderConfig,
) -> Tuple[bytes, Dict[str, Any]]:
    """Rasterize one exact saved-state comparison frame as deterministic PPM."""
    if simulation_step not in baseline.snapshots_by_step:
        raise ValueError(f"baseline missing snapshot step {simulation_step}")
    if simulation_step not in branch.snapshots_by_step:
        raise ValueError(f"IF run missing snapshot step {simulation_step}")

    base_snapshot = baseline.snapshots_by_step[simulation_step]
    if_snapshot = branch.snapshots_by_step[simulation_step]
    provenance = sorted(
        set(_evidence_ids(base_snapshot, "provenance_ids"))
        | set(_evidence_ids(if_snapshot, "provenance_ids"))
    )
    assumptions = sorted(
        set(_evidence_ids(base_snapshot, "assumption_ids"))
        | set(_evidence_ids(if_snapshot, "assumption_ids"))
    )
    world = _world_bounds(base_snapshot, if_snapshot)
    canvas = _Canvas(config.width, config.height)
    canvas.rect(20, 18, config.width - 20, 78, (28, 37, 49), fill=True)
    canvas.rect(20, 18, config.width - 20, 78, (105, 119, 139), fill=False)
    canvas.text(38, 34, EPISTEMIC_LABEL, (255, 229, 156), scale=2, max_chars=70)

    _draw_panel(
        canvas,
        baseline,
        base_snapshot,
        simulation_step,
        _panel_bounds(config, "left"),
        "RECONSTRUCTION / REFERENCE",
        world,
    )
    _draw_panel(
        canvas,
        branch,
        if_snapshot,
        simulation_step,
        _panel_bounds(config, "right"),
        "IF BRANCH",
        world,
    )

    strip_y = config.height - 126
    canvas.rect(20, strip_y, config.width - 20, config.height - 20, (11, 16, 22), fill=True)
    canvas.rect(20, strip_y, config.width - 20, config.height - 20, (76, 88, 105), fill=False)
    canvas.text(34, strip_y + 12, "PROVENANCE REFERENCES: " + (" | ".join(provenance) or "NONE"), (197, 220, 242), max_chars=190)
    canvas.text(34, strip_y + 28, "SIMULATION ASSUMPTIONS: " + (" | ".join(assumptions) or "NONE"), (237, 190, 137), max_chars=190)
    canvas.text(34, strip_y + 48, "PROVENANCE REFERENCES ARE NOT AUTOMATICALLY HISTORICAL-TRUTH OVERLAYS", (165, 176, 191), max_chars=190)

    metadata: Dict[str, Any] = {
        "simulation_step": simulation_step,
        "baseline_run_id": baseline.run_id,
        "if_run_id": branch.run_id,
        "baseline_snapshot_sha256": baseline.snapshot_sha256[simulation_step],
        "if_snapshot_sha256": branch.snapshot_sha256[simulation_step],
        "provenance_references": provenance,
        "simulation_assumptions": assumptions,
        "epistemic_label": EPISTEMIC_LABEL,
        "camera": {
            "type": "fixed_full_field",
            "world_bounds": [round(value, 6) for value in world],
            "baseline_panel": list(_panel_bounds(config, "left")),
            "if_panel": list(_panel_bounds(config, "right")),
        },
    }
    return canvas.ppm(), metadata
