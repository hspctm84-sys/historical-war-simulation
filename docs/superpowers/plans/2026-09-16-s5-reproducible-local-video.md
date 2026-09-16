# S5 Reproducible Local Video Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Render a verified saved Guju reconstruction and controlled IF branch into a deterministic local baseline-versus-IF MP4 with exact frame/state receipts and a sealed RenderManifest.

**Architecture:** `RunManifestStore` is the only input authority. `war_sim.video` verifies persisted runs, schedules stored snapshots at fixed time, draws deterministic PPM frames without external graphics assets, invokes local FFmpeg only to assemble/video-probe/extract representative PNGs, and writes digests/RenderManifest evidence. The simulation engine is never called during rendering.

**Tech Stack:** Python 3.12 standard library, existing Pydantic contracts/store, local FFmpeg/ffprobe, pytest, GitHub Actions Ubuntu runner.

**Spec:** `docs/superpowers/specs/2026-09-16-s5-reproducible-local-video-design.md`

## Global Constraints

- Renderer consumes only persisted, digest-verified runs and stored snapshots.
- Canvas is 1280×720; baseline/reference left, IF branch right.
- Persistent banner says `MODEL RECONSTRUCTION — NOT HISTORICAL TRUTH`.
- No network/CDN assets and no browser authority.
- No state interpolation; repeated frames only hold the same snapshot for presentation.
- RenderManifest records camera track, annotations/evidence classes, timing/profile and final output SHA-256.
- S6 remains blocked.

---

### Task 1: Deterministic saved-state frame renderer

**Files:**
- Create: `src/war_sim/video.py`
- Create: `tests/unit/test_s5_video.py`

**Interfaces:**
- Consumes: `RunManifestStore.verify_run`, `RunManifestStore.export_package`, `RenderManifest`.
- Produces: `VideoRenderConfig`, `FrameRecord`, `load_verified_render_run(...)`, `build_frame_schedule(...)`, `render_comparison_frame_ppm(...)`, `sha256_bytes(...)`.

- [ ] **Step 1: Write failing unit tests**

Tests must construct small persisted runs with snapshots and assert:

```python
config = VideoRenderConfig(width=1280, height=720, fps=2, seconds_per_step=1)
baseline = load_verified_render_run(store, "RUN-BASE")
branch = load_verified_render_run(store, "RUN-IF")
schedule = build_frame_schedule(baseline, branch, config)
assert [f.simulation_step for f in schedule] == [1, 1, 2, 2]
```

Also assert tampering fails closed, a missing requested snapshot raises `ValueError`, provenance IDs and assumption IDs are separate in frame metadata, and two calls with identical inputs/config return byte-identical PPM bytes.

- [ ] **Step 2: Run Task 1 tests and confirm RED**

Run: `python -m pytest tests/unit/test_s5_video.py -q`  
Expected: collection fails because `war_sim.video` does not exist.

- [ ] **Step 3: Implement the minimal renderer**

`VideoRenderConfig` validates positive dimensions/fps/seconds-per-step and fixes panel layout. `load_verified_render_run` calls `store.verify_run(run_id, fail_closed=True)` before `export_package` and requires snapshots. Canonical snapshot SHA is:

```python
hashlib.sha256((json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")).hexdigest()
```

`build_frame_schedule` uses the sorted intersection of snapshot steps and repeats each step exactly `fps * seconds_per_step` times. `render_comparison_frame_ppm` draws only from the supplied snapshot dictionaries. Implement a tiny built-in 5×7 uppercase ASCII bitmap font plus rectangle/line/circle primitives into a `bytearray`; output P6 PPM bytes with a deterministic header.

- [ ] **Step 4: Run Task 1 tests and confirm GREEN**

Run: `python -m pytest tests/unit/test_s5_video.py -q`  
Expected: all Task 1 tests pass.

- [ ] **Step 5: Commit Task 1**

Commit message: `feat(s5): render deterministic frames from saved snapshots`

---

### Task 2: FFmpeg assembly and RenderManifest sealing

**Files:**
- Modify: `src/war_sim/video.py`
- Create: `tests/integration/test_s5_video_ffmpeg.py`

**Interfaces:**
- Consumes Task 1 renderer.
- Produces: `render_comparison_video(store, baseline_run_id, if_run_id, output_dir, config, *, ffmpeg="ffmpeg", ffprobe="ffprobe") -> dict`.

- [ ] **Step 1: Write failing integration test**

Persist a two-step baseline and IF run, call `render_comparison_video`, then assert:

```python
assert receipt["render_manifest"]["mode"] == "if_branch"
assert receipt["frame_count"] == 4
assert Path(receipt["video_path"]).is_file()
assert receipt["video_sha256"] == hashlib.sha256(Path(receipt["video_path"]).read_bytes()).hexdigest()
assert receipt["ffprobe"]["streams"][0]["codec_name"] == "h264"
assert receipt["ffprobe"]["streams"][0]["width"] == 1280
assert receipt["ffprobe"]["streams"][0]["height"] == 720
```

Monkeypatch `war_sim.engine.run_scenario` to raise if called; rendering must still pass.

- [ ] **Step 2: Run integration test and confirm RED**

Run: `python -m pytest tests/integration/test_s5_video_ffmpeg.py -q`  
Expected: missing orchestration function.

- [ ] **Step 3: Implement FFmpeg orchestration**

Write `frame_%05d.ppm` files, a `frame_receipt.json`, then run:

```text
ffmpeg -y -loglevel error -framerate <fps> -i frame_%05d.ppm \
  -c:v libx264 -pix_fmt yuv420p -preset medium -crf 20 -movflags +faststart comparison.mp4
```

Run ffprobe JSON:

```text
ffprobe -v error -show_streams -show_format -of json comparison.mp4
```

Hash MP4 bytes. Build `RenderManifest` with:

- `run_manifest_ref`: `<baseline_run_id>|<if_run_id>`;
- `mode`: `if_branch`;
- fixed camera bounds/panel layout in `camera_track`;
- annotations containing the epistemic banner plus separate `provenance_reference` and `simulation_assumption` entries;
- `frame_step_time`: exact fps/seconds-per-step mapping;
- `ffmpeg_profile`: exact command/profile string;
- `output_sha256`: MP4 SHA.

Serialize it to `render_manifest.json`. Extract representative first and final PNGs with FFmpeg, then remove transient PPM frames only after all hashes/receipts are written.

- [ ] **Step 4: Run integration test and confirm GREEN**

Run: `python -m pytest tests/integration/test_s5_video_ffmpeg.py -q`  
Expected: pass when FFmpeg is present; use `pytest.skip` only if the local executable is genuinely absent outside CI.

- [ ] **Step 5: Commit Task 2**

Commit message: `feat(s5): assemble and seal reproducible comparison video`

---

### Task 3: Exact Guju reconstruction-versus-IF gate evidence

**Files:**
- Create: `scripts/build_s5_gate_evidence.py`
- Create: `tests/integration/test_s5_gate_builder.py`

**Interfaces:**
- Uses existing `run_scenario`, `RunManifestStore`, S3 `fork_counterfactual_run`, and Task 2 `render_comparison_video`.
- Produces `build/s5_gate_evidence/` with persisted input run package, video, manifest, frame receipt, ffprobe receipt, representative PNGs and gate receipt.

- [ ] **Step 1: Write failing gate-builder test**

Run the builder against a temporary output directory and assert:

```python
assert receipt["stage"] == "S5"
assert receipt["self_approval"] is False
assert receipt["s6_started"] is False
assert receipt["baseline_verified"] is True
assert receipt["if_verified"] is True
assert receipt["frames_match_saved_states"] is True
assert receipt["missing_assets"] == []
assert receipt["epistemic_labels_present"] is True
```

Also verify the IF manifest has the baseline as `parent_run_id` and a non-null fork step.

- [ ] **Step 2: Run gate-builder test and confirm RED**

Run: `python -m pytest tests/integration/test_s5_gate_builder.py -q`  
Expected: script/import target absent.

- [ ] **Step 3: Implement builder**

Load `scenarios/goryeo_khitan_1019/guju_dem_validation.json` via the existing batch helpers, run it once, persist it in a fresh contract store, load the verified persisted result, create a deterministic S3 IF command at step 3 (Goryeo main unit `hold`, replay order 0), fork/persist it, then call `render_comparison_video` using only the two persisted run IDs. Compute gate booleans from the receipts; never hard-code PASS without checking.

- [ ] **Step 4: Run builder test and confirm GREEN**

Run: `python -m pytest tests/integration/test_s5_gate_builder.py -q`.

- [ ] **Step 5: Commit Task 3**

Commit message: `test(s5): build exact Guju video gate evidence`

---

### Task 4: S5 CI and durable visual-review artifact

**Files:**
- Create: `.github/workflows/s5-video-ci.yml`
- Create: `tests/visual/test_s5_render_metadata.py`
- Modify only if necessary: `pyproject.toml` (no new Python graphics dependency is expected).

**Interfaces:**
- CI installs project `.[dev,gis]` and system `ffmpeg`.
- Produces artifact `s5-gate-evidence-${{ github.sha }}`.

- [ ] **Step 1: Add visual-metadata test**

Read the generated render/frame receipt and assert the banner, panel labels, run IDs, simulation steps, provenance-reference annotation class, assumption annotation class, dimensions and non-empty representative images are present. The final independent supervisor still visually inspects the extracted PNG artifact before acceptance.

- [ ] **Step 2: Add CI workflow**

Workflow sequence:

```text
checkout -> Python 3.12 -> apt-get ffmpeg -> pip install -e '.[dev,gis]'
-> S5 unit -> S5 integration -> build S5 evidence
-> visual metadata test against evidence
-> full pytest tests -q
-> war_sim.cli batch --json
-> SHA256SUMS -> upload artifact
```

Use `set -o pipefail` when teeing regression/batch output.

- [ ] **Step 3: Push RED/GREEN through exact-head CI**

First CI run must expose any missing binary/contract mismatch. Fix only bounded S5 defects and rerun until exact HEAD is green.

- [ ] **Step 4: Independently inspect artifact**

Download the exact-head artifact, verify the ZIP digest and `SHA256SUMS`, open representative PNGs, and compare visible labels/state to frame receipt.

- [ ] **Step 5: Post S5 END_SHARE/GATE REQUEST**

Record exact commit/tree, accepted base, test counts, ffprobe facts, MP4/render/frame hashes, artifact ID/digest, visual-review findings, `self_approval=false`, `s6_started=false`, and known non-S5 warnings.

- [ ] **Step 6: Independent S5 decision then integration**

Only after the supervisor records S5 ACCEPT may master be fast-forwarded. After exact ref/tree verification, record an integration receipt and only then unblock S6.
