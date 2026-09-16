# S5 Reproducible Local Video — Design

Date: 2026-09-16  
Order: `WAR-SIM-SYSTEM-P0-20260908-v1`  
Accepted base: `3c897981285f272f362eab80f27d3fb07bd87c32` (S0–S4 ACCEPT)

## 1. Scope

S5 converts already-saved, verified authoritative runs into a reproducible local comparison video. It does not rerun history during rendering and does not promote a reconstruction or IF branch to historical truth.

Gate target:

- fixed-time rendering of saved states;
- baseline/reconstruction versus controlled IF comparison;
- camera and annotation data sealed in a `RenderManifest`;
- visible reconstruction/IF labels and source/evidence attribution;
- no external/network assets;
- output/frame digests;
- independent visual review;
- no S6 campaign/public work.

## 2. Chosen approach

Use a deterministic software rasterizer implemented in Python plus FFmpeg only for video assembly.

The renderer writes binary PPM frames directly from verified snapshot data. PPM is deliberately simple and has no image-library/font dependency. A small built-in bitmap glyph set renders ASCII labels deterministically. FFmpeg consumes the PPM sequence and emits H.264 MP4. The exact FFmpeg version/profile is recorded in evidence.

This is preferred over browser screenshots because browser/font/platform differences would weaken repeatability and introduce a non-authoritative UI dependency into the rendering path. It is preferred over Pillow/matplotlib because S5 does not need another Python graphics dependency.

## 3. Authority and data flow

`RunManifestStore` remains authoritative for render input.

1. Load a baseline/reference run and an IF run from `runs/contracts` (or an explicitly supplied store).
2. `verify_run(..., fail_closed=True)` both inputs before reading components.
3. Require snapshots in both runs.
4. For each scheduled simulation step, read exactly the stored snapshot for each run. No engine call is allowed in the renderer.
5. Render the two stored states side-by-side to one frame.
6. Hash every frame and write a frame receipt linking `frame_index -> simulation_step -> baseline snapshot digest -> IF snapshot digest -> frame digest`.
7. Assemble frames with a fixed frame rate/profile through local FFmpeg.
8. Hash the MP4 and write `RenderManifest` with camera track, annotations/evidence classes, frame timing, profile, and output digest.

The renderer must fail closed if a run digest is invalid, snapshots are missing, a requested step is absent, FFmpeg is absent, or a declared local asset is missing.

## 4. Time model

Default gate schedule: one simulation snapshot per rendered segment, with each snapshot held for one second at 2 fps. For Guju baseline/IF this yields a short reviewable comparison while preserving an explicit mapping from video time to simulation step.

The frame schedule is deterministic and stored. Rendering does not interpolate authoritative unit state between simulation snapshots. Repeated visual frames may hold the same authoritative snapshot for presentation only; the manifest identifies the simulation step they represent.

## 5. Visual grammar

Canvas: 1280×720, split vertically.

- Left: `RECONSTRUCTION / REFERENCE`.
- Right: `IF BRANCH`.
- Persistent top banner: `MODEL RECONSTRUCTION — NOT HISTORICAL TRUTH`.
- Each panel shows run ID, scenario ID, simulation step, and unit markers scaled from the union of stored positions.
- Unit marker radius is presentation-only and does not encode force size.
- Adjacent text lists unit ID, side, personnel, order, morale and supply.
- Bottom evidence strip lists source/provenance IDs visible in the underlying stored unit states and labels assumption IDs separately.
- No claim is labeled `historical observation` unless it comes from a reviewed SourceClaim path. For this S5 gate, scenario provenance IDs are shown as provenance references, not independently promoted historical overlays.

Camera is fixed for the first S5 gate; `camera_track` therefore records a fixed full-field bounding box and panel layout. No cinematic pan/zoom is added in S5.

## 6. Baseline versus IF input generation for gate evidence

The S5 evidence builder may create its input runs before invoking the renderer, but the renderer receives only persisted runs. Gate evidence will:

- create/persist the accepted Guju DEM reconstruction run;
- fork a controlled IF branch from a persisted decision step using the S3 branch mechanism;
- verify both persisted manifests;
- then invoke the S5 renderer by run ID only.

This separation proves that rendering consumes sealed states rather than recomputing simulation behavior.

## 7. Render manifest and receipts

The existing `RenderManifest` contract is used. The S5 evidence directory additionally contains:

- `frame_receipt.json`: exact frame schedule, input run hashes, per-snapshot canonical SHA-256, per-frame SHA-256;
- `render_manifest.json`: serialized `RenderManifest`, including final MP4 SHA-256;
- `ffprobe.json`: machine-readable stream/codec/duration evidence;
- `visual_review.json`: independent extraction/review result;
- representative PNG frame(s) generated by FFmpeg from the deterministic PPM source for artifact inspection;
- `SHA256SUMS` covering durable evidence.

## 8. Tests

Unit tests:

- renderer refuses tampered/unverified runs;
- frame schedule is deterministic;
- frame receipt maps every visual frame to the exact stored snapshot step;
- annotations separate provenance IDs from assumption IDs;
- identical saved inputs/config produce byte-identical PPM frames;
- missing snapshot fails closed.

Integration tests:

- persisted Guju reconstruction + persisted IF render to MP4;
- `ffprobe` reports expected dimensions, H.264 codec, frame rate and nonzero duration;
- manifest output digest equals the MP4 bytes;
- renderer does not call the simulation engine (verified by constructing rendering from an isolated prebuilt run store and/or monkeypatching engine execution to fail);
- no external asset URL exists in the render configuration/manifest.

Visual gate:

- extract representative frames from MP4;
- verify via image evidence that both panels, epistemic labels, run/step identity and provenance/assumption strip are visible;
- record review at exact HEAD.

## 9. Non-goals

- no 3D/cinematic engine;
- no public upload;
- no narration/music;
- no campaign UI;
- no historical-truth probability claims;
- no hidden smoothing/interpolation of authoritative state;
- no network retrieval during render.
