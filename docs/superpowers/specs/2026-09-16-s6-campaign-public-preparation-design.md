# S6 Campaign / Public Preparation — Design

Date: 2026-09-16  
Stage: S6 — campaign/public preparation  
Base: `master@03ec48070032b2ea480a797d4bc45cf6490f5f2b` (S5 ACCEPT)  
Status: approved direction; implementation not yet started

## 1. Goal and gate

S6 adds a bounded campaign layer around the accepted battle/playable system without changing the battle engine's authority model. The required gate is:

- campaign location/supply interface exists locally;
- campaign and battle responsibilities are separate;
- battle commands remain authoritatively validated by the existing battle session/core;
- multiple sessions are isolated;
- request/upload/resource limits are explicit and tested;
- local browser/API validation is repeatable;
- a phased public architecture is documented;
- public release/deployment remains blocked until explicit user approval.

This is **public preparation**, not public deployment.

## 2. Non-goals

S6 will not:

- deploy a public server, open a firewall port, configure DNS/TLS, or create cloud infrastructure;
- add authentication/identity-provider integrations or paid services;
- accept arbitrary uploaded files or scenarios;
- rewrite the simulation engine;
- create a historically asserted campaign reconstruction from unreviewed data;
- feed battle outcomes back into long-running campaign history;
- add campaign AI, economy, recruitment, diplomacy, weather, or fog-of-war;
- make the browser authoritative.

The first campaign fixture is explicitly **synthetic validation data** and must be labeled as such in data, API responses, and UI.

## 3. Architecture

S6 introduces three bounded components and one browser client:

1. `CampaignSession`
   - owns campaign-only state: location, supply, campaign clock, validated campaign action log;
   - validates `move` and `resupply` actions;
   - never resolves combat and never applies battle commands.

2. `CampaignBattleBridge`
   - reads a campaign snapshot and an allowlisted battle scenario;
   - creates a deep-copied battle scenario;
   - applies only explicit, recorded campaign-to-battle overrides;
   - creates a normal `PlayableSession` for the selected faction;
   - never mutates the campaign fixture or canonical battle scenario.

3. `SessionRegistry`
   - stores isolated session bundles keyed by opaque session IDs;
   - each bundle owns exactly one `CampaignSession` and at most one active `PlayableSession`;
   - enforces a bounded active-session count;
   - never shares command logs or mutable campaign/battle objects between IDs.

4. Local browser/API adapter
   - same-origin, loopback-only;
   - browser renders server state and sends requests only;
   - all campaign and battle validation is server-side.

The accepted S4/S5 engine and playable contracts remain unchanged unless a narrow compatibility change is proven necessary by tests.

## 4. Campaign data model

### 4.1 Campaign scenario

A versioned local `CampaignScenario` contains:

- `campaign_id`
- `campaign_version`
- `label`
- `evidence_class` (`synthetic_validation` for the S6 fixture)
- `notes`
- `locations`
- `routes`
- `formations`
- `battle_anchors`

### 4.2 Location

Each location has:

- `location_id`
- display `name`
- synthetic coordinates used only for the campaign UI layout;
- `supply_hub: bool`
- optional `battle_id` anchor from the fixed battle allowlist.

Coordinates in the synthetic campaign fixture are not geographic evidence.

### 4.3 Route

Each directed or bidirectional route has:

- `route_id`
- `from_location`
- `to_location`
- `supply_cost` in `[0, 1]`
- `travel_steps >= 1`

S6 does not infer routes from GIS. Only declared routes are traversable.

### 4.4 Formation

Each campaign formation has:

- `formation_id`
- `side`
- `current_location`
- `supply_level` in `[0, 1]`
- `battle_unit_ids`: explicit mapping to zero or more unit IDs in a permitted battle scenario.

The campaign formation is an interface object, not a second battle-unit simulation.

## 5. Campaign actions

Only two campaign actions exist in S6.

### Move

A move is valid only when:

- the formation exists;
- the selected session faction owns it;
- a declared route connects the current location to the requested destination;
- the resulting supply level would not be negative.

On success, the formation changes location, campaign time advances by the route's `travel_steps`, and supply decreases by exactly the declared `supply_cost`.

### Resupply

A resupply is valid only when:

- the formation exists;
- the session faction owns it;
- its current location is a declared supply hub.

On success, supply becomes `1.0`. S6 does not simulate depot depletion.

Every accepted action receives a deterministic replay order and is appended to the campaign action log. Invalid actions do not mutate state.

## 6. Campaign-to-battle bridge

The bridge is intentionally one-way in S6.

To launch a battle:

1. the requested `battle_id` must be allowlisted;
2. the selected faction must be present in the battle scenario;
3. the campaign formation must be at a location anchored to that battle;
4. the bridge loads the canonical battle scenario and deep-copies it;
5. for each explicitly mapped `battle_unit_id` owned by the same side, the copied unit's `supply_level` is replaced by the campaign formation's current supply;
6. all overrides are recorded in a `campaign_bridge_receipt` containing:
   - campaign ID/version;
   - campaign state identity;
   - source formation ID;
   - battle ID/scenario ID;
   - canonical battle scenario SHA-256;
   - field-level override list with previous and new values;
7. the copied scenario is passed to a normal `PlayableSession`.

The receipt is serialized with canonical sorted-key JSON before SHA-256 hashing so its identity is stable across replay.

No morale, personnel, readiness, position, order, or hidden combat factor is changed by the bridge in S6.

The canonical scenario file and campaign state remain unchanged by battle launch.

## 7. Authority boundaries

### Campaign authority

`CampaignSession` is authoritative only for:

- declared campaign routes;
- campaign formation location;
- campaign formation supply;
- campaign action ordering and campaign time.

### Battle authority

`PlayableSession` and the existing simulation core remain authoritative for:

- unit ownership in battle;
- move/hold/attack/retreat validation;
- battle time advancement;
- battle state, events, snapshots, save/resume, comparison;
- battle state identity.

### Browser authority

None. The browser cannot write canonical state directly.

## 8. Session isolation

`SessionRegistry` generates opaque random session IDs server-side. API clients must present the session ID on every state-changing or session-scoped request.

Invariants:

- no mutable `CampaignSession`, `PlayableSession`, command log, or bridge receipt object is shared between session IDs;
- creating, moving, resupplying, launching, commanding, advancing, or saving in session A cannot alter session B;
- invalid session IDs fail closed;
- deleting/evicting one session cannot mutate another;
- battle replacement inside one session validates completely before replacing that session's previous battle object.

The browser keeps its session ID in process memory only for S6. Persistent browser credentials/cookies are out of scope.

## 9. Local API

A new S6 adapter may reuse the existing static-serving and error-response patterns but should not put campaign responsibility inside `PlayableApplication`.

Proposed endpoints:

- `GET /api/campaigns`
- `POST /api/sessions`
- `GET /api/campaign/state`
- `POST /api/campaign/action`
- `POST /api/battle/launch`
- `GET /api/battle/state`
- `POST /api/battle/command`
- `POST /api/battle/advance`
- `GET /api/battle/compare`

All session-scoped calls require `X-WarSim-Session`.

The S6 server remains bound only to IPv4 loopback or `localhost`, using the same fail-closed host validation principle as S4.

## 10. Resource and input limits

S6 defines limits now so a later public phase has explicit boundaries to replace rather than accidental unlimited behavior.

Local limits:

- maximum request body: **65,536 bytes**;
- arbitrary file upload endpoints: **disabled / none**;
- maximum active sessions: **32**;
- maximum campaign locations per loaded fixture: **64**;
- maximum routes: **256**;
- maximum formations: **128**;
- maximum accepted campaign actions per session: **256**;
- maximum string identifier length accepted from API input: **128 characters**;
- only campaign and battle IDs from fixed repository allowlists may be loaded.

When a limit is exceeded, the request fails before mutation. No implicit eviction is performed in S6; a full registry returns a bounded error.

## 11. Phased public architecture

The public architecture is deliberately staged so local correctness is not confused with production readiness.

### Phase A — S6 local preparation (implemented in this stage)

- one local Python process;
- loopback-only HTTP service;
- server-side session registry with fixed capacity;
- allowlisted repository campaign/battle assets only;
- no arbitrary upload endpoint;
- strict request/body and object-count limits;
- same-origin static browser client;
- deterministic evidence receipts and local CI/browser review.

### Phase B — private authenticated service (design only, not implemented)

Before any non-loopback use:

- authentication and per-user authorization;
- CSRF/origin policy appropriate to the chosen deployment model;
- per-user/session quotas and rate limits;
- persistent session/run store with explicit tenancy boundaries;
- structured audit logging without leaking sensitive filesystem details;
- deployment secrets managed outside repository content.

### Phase C — controlled public beta (design only, separate approval required)

Requires all Phase B controls plus:

- TLS termination and hardened reverse proxy/application gateway;
- abuse detection and request throttling;
- operational metrics, health checks, alerting and incident rollback;
- content/security policy for any future import or upload capability;
- backup/retention policy for persistent artifacts;
- concurrency/load testing against defined service-level targets.

### Phase D — scale-out/public service (future design, not implied by S6)

Only if measured demand requires it:

- stateless API workers behind a load balancer;
- shared durable session/run storage;
- asynchronous render/video workers separated from request handling;
- queue depth and worker resource quotas;
- versioned migration/rollback procedures across deployed components.

S6 implements **Phase A only**. Progression to Phase B or beyond requires a new reviewed plan, and any actual public release/deployment requires explicit user approval.

## 12. Synthetic validation fixture

The first fixture will be stored separately from historical battle scenarios, for example under `campaigns/synthetic_s6_validation/`.

It will contain at least:

- one rear supply hub;
- one staging location;
- one battle-anchored location linked to the allowlisted Guju battle;
- at least one formation for each side needed to prove ownership rejection and session isolation;
- explicit formation-to-battle-unit mappings for the bridge test.

Every serialized fixture/API/UI representation must expose `evidence_class: synthetic_validation` or an equivalent visible label.

The fixture exists only to test the campaign/public architecture and must not be presented as a reconstruction of the 1019 campaign.

## 13. Browser client

The S6 local browser flow is deliberately small:

1. choose the synthetic validation campaign and faction;
2. create a session;
3. inspect campaign location/supply;
4. perform a valid resupply while at a declared supply hub;
5. move through the declared route network to the battle anchor;
6. launch an allowlisted battle;
7. inspect the bridge receipt and transferred supply value;
8. issue an existing battle command;
9. advance battle time and inspect state.

The UI must visibly state that the campaign fixture is synthetic validation data and that the launched battle is reconstruction/IF tooling, not historical truth.

No S6 visual styling work may change simulation semantics.

## 14. Error handling

All validation is fail-closed and mutation occurs only after validation completes.

Expected 4xx-class errors include:

- unknown campaign, battle, session, location, route, formation, or unit;
- wrong faction ownership;
- impossible/non-adjacent campaign movement;
- insufficient supply for movement;
- resupply outside a supply hub;
- battle launch from the wrong campaign location;
- invalid battle command;
- oversized JSON body;
- malformed/non-object JSON;
- resource-cap exhaustion.

Unexpected exceptions remain server errors and must not return internal filesystem paths in normal JSON responses.

## 15. Testing and evidence plan

Implementation follows TDD. The S6 gate evidence must come from one exact SHA and include:

### Unit tests

- campaign move validation and deterministic state identity;
- supply cost and resupply behavior;
- wrong-faction rejection;
- invalid action leaves state unchanged;
- action-log limit;
- bridge changes only copied `supply_level` fields;
- canonical battle scenario remains byte/semantic-identical;
- bridge receipt records scenario/state provenance;
- session registry capacity and object isolation.

### Integration/API tests

- session A and B diverge independently;
- battle command for an enemy unit is rejected by the existing authoritative layer;
- invalid campaign/battle replacement does not destroy the prior valid state;
- missing/invalid session header fails closed;
- >65,536-byte request is rejected before JSON mutation;
- no upload endpoint exists;
- loopback binding restriction remains enforced.

### Browser functional review

Headless Chromium performs the full synthetic campaign flow through battle launch and one authoritative battle command. A second browser/session is used to prove visible isolation from the first.

### Regression

- full repository test suite;
- existing batch determinism/GIS regression;
- no S0-S5 canonical behavior is silently weakened.

### S6 durable gate receipt

The artifact records:

- exact HEAD/tree;
- test and batch results;
- synthetic fixture hash;
- campaign initial/final state identities;
- bridge receipt hash and battle scenario hash before/after copy;
- session-isolation identities;
- resource-limit checks;
- browser review result;
- `public_deployment_started: false`;
- `public_release_approved: false`.

## 16. Planned file boundaries

Expected new files:

- `src/war_sim/campaign.py` — campaign data/session logic only;
- `src/war_sim/campaign_bridge.py` — campaign-to-battle adapter only;
- `src/war_sim/campaign_server.py` — registry + local HTTP adapter;
- `campaigns/synthetic_s6_validation/...json` — synthetic fixture;
- `viewer/campaign/index.html`
- `viewer/campaign/app.js`
- S6 unit/integration/browser tests;
- `.github/workflows/s6-campaign-ci.yml`;
- `scripts/build_s6_gate_evidence.py`.

Existing `src/war_sim/playable.py` and simulation-core files should remain unchanged unless a test demonstrates an unavoidable compatibility need; any such change requires a separately documented reason.

## 17. Acceptance criteria

S6 may be submitted for independent acceptance only when all of the following are true:

1. campaign location/supply operations are deterministic and server-validated;
2. campaign code does not resolve battle combat;
3. battle commands still pass through `PlayableSession`/core validation;
4. campaign-to-battle supply transfer is explicit, hashed, and non-mutating to canonical inputs;
5. two simultaneous sessions prove independent mutable state;
6. request/resource limits fail before mutation;
7. arbitrary upload remains unavailable;
8. loopback-only local service is preserved;
9. phased public architecture is documented while only Phase A is implemented;
10. Chromium proves the complete local flow;
11. full regression and batch determinism/GIS pass on the same SHA;
12. the synthetic fixture is visibly labeled non-historical;
13. no public deployment/release action has occurred.

Only after these are independently reviewed and S6 is ACCEPT may public release be considered. Actual public release still requires a separate explicit user decision.