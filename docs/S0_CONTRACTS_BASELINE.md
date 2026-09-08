# S0 — Contracts, Semantics, Versioning & Migration Baseline
Order: WAR-SIM-SYSTEM-P0-20260908-v1 (stage S0) · Executor: dsh · Reviewer: Codex (requested)
Baseline HEAD: e8e0ff1 (Codex hardening round, 170/170)

## 1. Versioned record contracts (delivered: `src/war_sim/contracts.py`)

Six contract models, JSON-Schema exportable (`export_json_schemas` → `contracts/schemas/`):

| Record | Purpose | Key gates |
|---|---|---|
| `SourceClaim` | historical statement with exact traceability | status ∈ {metadata_only, text_verified, reviewed_claim}; only `reviewed_claim` enters historical overlays; no promotion path from assumption exists in the schema |
| `ScenarioRecord` | versioned scenario | mode ∈ {record_replay, reconstruction, if_branch}; claims_used vs assumptions kept as disjoint lists |
| `CommandRecord` | player/IF command | action ∈ {move, hold, attack, retreat}; validation_result + replay_order |
| `RunManifest` | immutable run identity | scenario/map/model/rules hashes + event-stream & final-state digests; parent_run_id + fork_at_step for IF; event-only ID never sole identity |
| `EvaluationRecord` | reconstruction-vs-observation compatibility | `in_sample` defaults True (must be flipped explicitly); fixed interpretation_note: compatibility ≠ truth probability |
| `RenderManifest` | reproducible render | mode constrained to the three contracts; annotations carry evidence_class |

Time semantics: `TimeContext` (calendar + interval + verbatim source expression).
Geo semantics: `GeoLocation` (lon/lat + uncertainty radius + provenance class).
Casualty semantics: `CasualtyClass` enum (soldiers killed/captured/dispersed, ships sunk/captured/damaged — never conflated; order §4-6).

## 2. Time & coordinate semantics policy (baseline for S2)

- **Two clocks, never mixed**: campaign days (logistics/movement steps) vs battle
  phases (minutes/hours). Current engine steps = campaign days. A battle-phase
  contract MUST be introduced before any intra-battle time-scaled rates (S2).
- Coordinates are **grid cells** (unitless), converted to WGS84 ONLY through
  `grid.geo` cell-center contract (Codex round gis.py). No direct lon/lat in engine.
- **Timestep policy**: all rates must be expressed per declared `time_unit`
  (ScenarioRecord.time_unit); timestep-sensitivity tests required in S2 before
  any rate is trusted.
- Historical timelines shown to users distinguish: verified observation /
  labelled interpolation / computed reconstruction (order §1: half-step
  smoothing is presentation, not events).

## 3. Dependency & version policy

- Python 3.12 venv (existing); viewer tests need Node.js (existing).
- Core deps unchanged: pydantic<3, numpy, pandas, networkx; GIS extra:
  geopandas/shapely/pyproj; terrain extra (Codex): rasterio, Pillow.
- **No new runtime dependency** without a stage-gate rationale; analysis tools
  (e.g. SALib) belong to S3 sweeps, imported only there if used.
- Model/rules/geography versions are semantic strings recorded in every
  ScenarioRecord and RunManifest; bumping any of them invalidates dependent
  EvaluationRecords explicitly (new dataset version, never a silent override).
- Lockfile: deferred until S1 promotion (Codex noted deps not yet locked).

## 4. Legacy migration plan (current repo → contract-backed store)

| Legacy artifact | Migration |
|---|---|
| Scenario JSON | → ScenarioRecord: `provenance_ids` → claims_used (status stays metadata_only until passage-verified), `assumption_ids` → assumptions; grid+geo → geography_version hash |
| runs/*.json (event-only id) | → RunManifest: compute event-stream/final-state digests; legacy files remain readable; `--runs-dir` + collision guard (Codex) prevents overwrite during migration |
| battle_summaries/*.json | → stays as published §5 artifacts; regeneration only after S2 model version bump |
| viewer embedded data | regeneration via `war-sim run` after any engine bump (E18 guard) |

Migration is additive: no legacy file is deleted or rewritten in place; the
contract store lands in `data/contracts/` (S1) with its own digests.

## 5. Guju / Hansan source-accessibility inventory (first evidence step)

Method note: inventory is adapter-level accessibility only (T9), not passage
verification. All entries start at `metadata_only`.

| Target | Corpus/Route | Accessibility | Next lawful step |
|---|---|---|---|
| 高麗史 강감찬전 (Guju 1019) | histori.go.kr open API (SillokAdapter corpus goryeosa) | API key free-registration required → HISTORI_API_KEY missing | human: register key → dsh: fetch & passage-locate |
| 遼史 蕭排押 (Khitan side) | same API / ICHB | same as above; ICHB has no public API | human-run session, per delegated-agent policy |
| 亂中日記 한산도 entries | sillok.history.go.kr web (no key, browsable) | public web, JS-rendered | browser session fetch → text_verified candidate |
| 宣祖實錄 한산 보고 | sillok API | key required | same as 高麗史 |
| 脇坂家 文書 (Japanese side) | institutional archives, no public API | restricted | record as DISPUTED counterpart, do not guess |
| 한국고전종합DB (성호사설 등) | db.itkc.or.kr, no public API | login-based | human-run session only |

Immediate no-key actions (S1 input): draft SourceClaim skeletons with locators
for 高麗史 94권/거란 항전 and 亂中日記 1592-07-08 from existing secondary
metadata; certainty stays UNKNOWN/metadata_only until stable URL + passage
captured by a lawful fetch (human action where required).

## 6. S0 exit-gate self-check (for independent review)

- [x] Six contracts implemented + 9 schema tests green (full suite: 179 passing incl. these)
- [x] Time/coordinate semantics written (§2) — battle-phase clock deferred to S2 by design
- [x] Versioning policy (§3) — no silent dataset overrides
- [x] Migration plan additive-only (§4)
- [x] Guju/Hansan inventory with lawful next steps, nothing fabricated (§5)
- [ ] Independent review (requested: Codex) — pending
