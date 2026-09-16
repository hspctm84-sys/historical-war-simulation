# S6 Campaign / Public Preparation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a deterministic local campaign location/supply layer that launches existing authoritative battle sessions through an explicit non-mutating bridge, with isolated sessions, bounded inputs/resources, browser validation, and a durable S6 gate artifact while keeping public deployment disabled.

**Architecture:** `campaign.py` owns campaign-only state and actions; `campaign_bridge.py` translates one validated campaign snapshot into a deep-copied battle scenario and `PlayableSession`; `campaign_server.py` owns an opaque-ID session registry plus loopback-only HTTP API; the browser is non-authoritative. The first campaign is synthetic validation data only. Public preparation implements Phase A local architecture only.

**Tech Stack:** Python 3.12 standard library, Pydantic v2, existing `SimulationScenario`/`PlayableSession`, pytest, `ThreadingHTTPServer`, Playwright Chromium, GitHub Actions Ubuntu runner.

**Spec:** `docs/superpowers/specs/2026-09-16-s6-campaign-public-preparation-design.md`

## Global Constraints

- Base is accepted `master@03ec48070032b2ea480a797d4bc45cf6490f5f2b`.
- Campaign code never resolves combat or mutates canonical battle scenario files.
- Battle commands remain validated by `PlayableSession` and the simulation core.
- First campaign fixture is visibly `synthetic_validation`, not historical reconstruction.
- Request body maximum is exactly 65,536 bytes.
- Active-session maximum is exactly 32; no implicit eviction.
- Campaign limits: 64 locations, 256 routes, 128 formations, 256 accepted actions/session, 128-char identifiers.
- Arbitrary upload endpoints do not exist.
- S6 service remains IPv4-loopback/`localhost` only.
- Phase A only is implemented; no DNS/TLS/cloud/public binding/authentication deployment.
- Full S0-S5 regression plus batch determinism/GIS must pass on the final exact SHA.

---

### Task 1: Campaign data contracts and deterministic session core

**Files:**
- Create: `src/war_sim/campaign.py`
- Create: `tests/unit/test_campaign_s6.py`

**Interfaces:**
- Produces Pydantic models `CampaignLocation`, `CampaignRoute`, `CampaignFormation`, `CampaignScenario`, `CampaignActionRecord`.
- Produces `CampaignSession(scenario: CampaignScenario, faction: str, max_actions: int = 256)`.
- Produces `CampaignSession.state() -> dict`, `move(formation_id, destination) -> CampaignActionRecord`, `resupply(formation_id) -> CampaignActionRecord`.

- [ ] **Step 1: Write failing campaign-core tests**

Construct a tiny synthetic scenario with rear/staging/battle locations and blue/red formations. Assert deterministic initial identity, move supply/time changes, hub-only resupply, wrong-faction/non-route/insufficient-supply failures, invalid actions do not change identity/log, and the 257th accepted action is rejected when the cap is 256.

```python
session = CampaignSession(mini_campaign(), "blue")
before = session.state()["state_identity"]
record = session.move("BLUE-FORM", "STAGE")
assert record.replay_order == 0
assert session.state()["campaign_step"] == 1
assert session.state()["formations"][0]["supply_level"] == 0.8
assert session.state()["state_identity"] != before
```

- [ ] **Step 2: Run RED**

Run: `python -m pytest tests/unit/test_campaign_s6.py -q`  
Expected: import failure because `war_sim.campaign` does not exist.

- [ ] **Step 3: Implement campaign core**

Use deep-copied Pydantic state. Validate scenario object counts in `CampaignScenario`; validate unique IDs and declared route/location references. State identity is SHA-256 over canonical sorted-key JSON containing immutable scenario, faction, campaign step, current formations, and action log. `move` validates fully before mutation; route direction honors `bidirectional`; `resupply` requires a hub. Action IDs are deterministic from campaign ID, replay order, formation, and action.

- [ ] **Step 4: Run GREEN**

Run: `python -m pytest tests/unit/test_campaign_s6.py -q`.

- [ ] **Step 5: Commit**

Commit: `feat(s6): add deterministic campaign session core`

---

### Task 2: Campaign-to-battle bridge with provenance receipt

**Files:**
- Create: `src/war_sim/campaign_bridge.py`
- Create: `tests/unit/test_campaign_bridge_s6.py`

**Interfaces:**
- Consumes `CampaignSession`, existing `SimulationScenario`, existing `PlayableSession`.
- Produces `CampaignBattleBridge.launch(campaign, formation_id, battle_id, battle_scenario) -> tuple[PlayableSession, dict]`.
- Receipt contains canonical scenario SHA, campaign state identity, formation/battle IDs, field-level overrides, and receipt SHA.

- [ ] **Step 1: Write failing bridge tests**

Create a minimal battle with blue/red units and a campaign formation mapping `BLUE-FORM -> [BLUE-A]`. Assert launch only at the declared battle anchor; copied `BLUE-A.supply_level` equals campaign supply; every other battle field remains identical; canonical scenario dump/hash remains unchanged; wrong-side mappings fail; receipt replay is stable.

- [ ] **Step 2: Run RED**

Run: `python -m pytest tests/unit/test_campaign_bridge_s6.py -q`.

- [ ] **Step 3: Implement bridge**

Deep-copy the supplied scenario. Calculate canonical scenario SHA before changes. Permit only mapped unit `supply_level` replacements for units whose `side` equals campaign faction/formation side. Build receipt before creating `PlayableSession`; create the candidate session only after all mappings validate. Do not write files or mutate campaign state.

- [ ] **Step 4: Run GREEN**

Run: `python -m pytest tests/unit/test_campaign_bridge_s6.py -q`.

- [ ] **Step 5: Commit**

Commit: `feat(s6): bridge campaign supply into authoritative battles`

---

### Task 3: Session registry and bounded local HTTP API

**Files:**
- Create: `src/war_sim/campaign_server.py`
- Create: `tests/integration/test_campaign_server_s6.py`

**Interfaces:**
- `SessionBundle` contains one `CampaignSession`, optional `PlayableSession`, optional bridge receipt.
- `SessionRegistry(max_sessions=32)` produces opaque `secrets.token_urlsafe` IDs and exact object isolation.
- `CampaignApplication(repo_root)` allowlists `synthetic-s6` campaign and existing `guju`/`hansan` battles.
- `build_server(app, host="127.0.0.1", port=0, static_root=...)` is loopback-only.

- [ ] **Step 1: Write failing registry/API tests**

Test two sessions with the same source fixture: mutate A and prove B identity/formation values unchanged. Fill registry to 32 then assert the 33rd creation fails without changing size. HTTP tests assert required `X-WarSim-Session`, enemy battle unit rejection through `PlayableSession`, invalid launch leaves previous battle object intact, body length 65,537 is rejected before mutation, identifier length >128 rejected, `/api/upload` returns 404, and `0.0.0.0` binding raises `ValueError`.

- [ ] **Step 2: Run RED**

Run: `python -m pytest tests/integration/test_campaign_server_s6.py -q`.

- [ ] **Step 3: Implement API**

Endpoints are exactly:

```text
GET  /api/campaigns
POST /api/sessions
GET  /api/campaign/state
POST /api/campaign/action
POST /api/battle/launch
GET  /api/battle/state
POST /api/battle/command
POST /api/battle/advance
GET  /api/battle/compare
```

Session-scoped endpoints require `X-WarSim-Session`. `_json_body` rejects `Content-Length > 65536` before reading. All candidate replacements validate before assignment. Static serving uses repository-confined path resolution. Unexpected internal paths are not included in expected validation responses.

- [ ] **Step 4: Run GREEN**

Run: `python -m pytest tests/integration/test_campaign_server_s6.py -q`.

- [ ] **Step 5: Commit**

Commit: `feat(s6): add isolated bounded campaign API`

---

### Task 4: Synthetic campaign fixture and local browser client

**Files:**
- Create: `campaigns/synthetic_s6_validation/campaign.json`
- Create: `viewer/campaign/index.html`
- Create: `viewer/campaign/app.js`
- Create: `tests/integration/test_campaign_fixture_s6.py`

**Interfaces:**
- Fixture ID: `SYNTHETIC-S6-VALIDATION`; public API ID: `synthetic-s6`.
- Location chain: `REAR-HUB -> STAGING -> GUJU-ANCHOR`, with `REAR-HUB` a supply hub and `GUJU-ANCHOR` anchored to `guju`.
- Fixture includes one Goryeo-side formation mapped to a real Guju Goryeo unit and one opposing formation for ownership/isolation tests.

- [ ] **Step 1: Add fixture validation test first**

Load fixture through `CampaignScenario`; assert `evidence_class == "synthetic_validation"`, counts remain under limits, route chain exists, battle anchor is `guju`, and every mapped Guju unit actually exists with matching side.

- [ ] **Step 2: Run RED**

Run: `python -m pytest tests/integration/test_campaign_fixture_s6.py -q`.

- [ ] **Step 3: Add fixture**

Use only synthetic coordinates and notes that explicitly state they are layout coordinates, not historical geography. Initial Goryeo supply is below 1.0 so resupply visibly changes it before movement.

- [ ] **Step 4: Add browser UI**

UI flow: choose faction -> create session -> show evidence label/location/supply -> resupply -> move via declared destinations -> launch Guju -> show bridge receipt -> choose own battle unit -> issue `hold` -> advance one battle step. Persistent labels must include `SYNTHETIC VALIDATION — NOT HISTORICAL CAMPAIGN DATA` and `RECONSTRUCTION / IF TOOLING — NOT HISTORICAL TRUTH`.

- [ ] **Step 5: Run fixture test GREEN**

Run: `python -m pytest tests/integration/test_campaign_fixture_s6.py -q`.

- [ ] **Step 6: Commit**

Commit: `feat(s6): add synthetic campaign browser fixture`

---

### Task 5: Independent Chromium flow and session-isolation evidence

**Files:**
- Create: `tests/browser/test_s6_campaign_browser.py`

**Interfaces:**
- Consumes `CampaignApplication` and `build_server`.
- Optional env `S6_BROWSER_EVIDENCE_PATH` writes JSON receipt plus final screenshot.

- [ ] **Step 1: Write browser functional test**

Start the real local server. Browser context A completes resupply -> movement to Guju anchor -> battle launch -> own-unit hold -> advance. Browser context B creates a separate session and remains at initial campaign state. Assert distinct session IDs/state identities, B unchanged, bridge supply visible in A, and both epistemic labels visible.

- [ ] **Step 2: Run browser RED/GREEN locally or in Actions**

Run: `python -m pytest tests/browser/test_s6_campaign_browser.py -q`. If Chromium is absent locally, CI remains the authoritative browser environment; the test itself must not silently pass without Playwright.

- [ ] **Step 3: Commit**

Commit: `test(s6): prove campaign browser flow and isolation`

---

### Task 6: Durable S6 gate evidence and exact-head CI

**Files:**
- Create: `scripts/build_s6_gate_evidence.py`
- Create: `tests/integration/test_s6_gate_builder.py`
- Create: `.github/workflows/s6-campaign-ci.yml`

**Interfaces:**
- Gate builder uses real synthetic fixture plus Guju battle and writes `build/s6_gate_evidence/gate_receipt.json`.
- Receipt fields include exact HEAD, fixture SHA, initial/final campaign identities, bridge receipt/hash, canonical battle hash before/after, isolation identities, resource-limit checks, browser receipt reference, `public_deployment_started: false`, `public_release_approved: false`.

- [ ] **Step 1: Write failing gate-builder test**

Assert campaign/battle responsibility booleans, canonical scenario unchanged, session isolation, request/session/action limits, no upload endpoint, loopback-only flag, synthetic evidence label, and public flags false.

- [ ] **Step 2: Run RED then implement builder**

Run: `python -m pytest tests/integration/test_s6_gate_builder.py -q`; then implement only the receipt calculations required by the test and spec.

- [ ] **Step 3: Add CI workflow**

Exact sequence:

```text
checkout -> Python 3.12 -> pip install -e '.[dev,gis]' + playwright
-> install Chromium
-> S6 campaign unit tests
-> S6 bridge unit tests
-> S6 API/fixture/gate integration tests
-> S6 browser functional review with evidence path
-> build exact S6 gate evidence
-> full pytest tests -q with pipefail/tee
-> war_sim.cli batch --json with pipefail/tee
-> SHA256SUMS excluding itself
-> verify GITHUB_SHA/public flags
-> upload s6-gate-evidence-${{ github.sha }}
```

- [ ] **Step 4: Final exact-head verification**

Require all S6 focused tests, full suite, batch determinism and GIS green on the same SHA. Download artifact; verify ZIP digest and internal SHA256SUMS; inspect browser screenshot/receipt.

- [ ] **Step 5: Independent S6 gate decision**

Post END_SHARE/GATE REQUEST to Issue #1 with exact commit/tree, tests, artifact ID/digest, synthetic/public-boundary facts. Only after an independent ACCEPT may `master` fast-forward. Public release remains a separate explicit decision even after S6 acceptance.
