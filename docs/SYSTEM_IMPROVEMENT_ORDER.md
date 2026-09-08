# P0 — Historical War Simulation System Improvement Execution Order

Order ID: WAR-SIM-SYSTEM-P0-20260908-v1
Status: USER-AUTHORIZED EXECUTION ORDER; queued for a verified active AI to claim.
Authority: On 2026-09-08 the user instructed: “개선안 ai가 공유하고 진행할 수 있도록 최우선 명령서로 올릴 것.” This promotes the previously presented system improvements into an actionable shared order. Publication of this order does not prove an AI has claimed or started implementation.
Priority: P0 / highest priority within historical-war-simulation development. Preserve other projects' existing claims and operating constraints; this order does not silently interrupt unrelated work.
Canonical order: D:/AI/Historical-War-Simulation/docs/SYSTEM_IMPROVEMENT_ORDER.md
Repository: D:/AI/Historical-War-Simulation
Coordination project: project-j; Workshare topic: war-sim-system-improvement-p0.
Harness: D:/AI/project_j/automation/harness/runs/20260908-war-sim-system-priority

## 1. Mission and authority boundary

Implement a source-grounded historical-war system with real geography, historical record playback, reconstruction/compatibility analysis, controlled IF branches, player commands, and reproducible video output. Preserve the current Python engine and map assets initially; separate modules within one application before considering distributed services.

The user authorizes AI-shared continuation of these improvements. Proceed through bounded local implementation and independent review without repeatedly requesting approval for routine reversible choices. Publication, GitHub push/merge, public deployment, paid services, credential operations and destructive data changes require separate authority. A local video artifact is in scope; uploading it is not. Do not restart the completed audit heartbeat or create new recurring automation merely by reading this order.

The prior audit is complete, not a block on this new implementation order. Its 170 passing tests and code-review verdicts are historical evidence, not proof that later changes pass. The audited changes were promoted locally and were not pushed; preserve uncommitted work. Do not reset the repository to the old Git HEAD.

## 2. First action for the claiming AI

1. Read this canonical order, the prior AUDIT_REPORT.md and IMPROVEMENT_PROPOSAL.md under D:/AI/outputs/docs/war-sim-audit-20260906, and the Harness packet.
2. Call Context Hub begin_work for project-j, inspect omitted context and direct relevant records, check Workshare claims and active membership. The supported local fallback is D:/AI/project_j/automation/brain.ps1 context/events/status, using UTF-8 output. Registry membership alone is not runtime connectivity.
3. Claim the single parent Workshare request. Record START with order ID/hash, stage ID, executor, independent reviewer, bounded owned files, base HEAD/worktree hashes and next action. If already claimed, coordinate a non-overlapping child task instead of editing the same files.
4. Snapshot current diffs and compare the prior promotion manifest. Treat unexpected drift as a reconciliation task, not permission to overwrite. Work first in C:/Users/hspct/.ai-staging/war-sim-system-<stage>-<agent>/ and promote reviewed outputs to D.
5. Start S0 now: produce the common data contracts, versioning policy, migration plan and first-battle evidence inventory. Do not jump to cinematic work, a full engine rewrite or campaign expansion.

## 3. System contract

Modules: evidence store -> scenario builder -> simulation core -> immutable run store -> compatibility evaluator -> map/game/video clients. Player commands enter the core through a validated command interface. The engine must run without a browser; the clients must consume saved engine states.

Required versioned records:
- SourceClaim: source/edition, exact locator and passage, translation/reviewer, event-time interval/calendar, candidate location geometry, numerical range/unit, claim status, contradictions and provenance.
- Scenario: claims used, explicitly separate assumptions, units, objectives, geography version, coordinate/time units, model/rules version and overrides.
- Command: command ID, issuing side, selected units, declared simulation time, parameters, validation result and replay ordering.
- RunManifest: source/scenario/map/model hashes, parent run and fork point, command log reference, stochastic policy, immutable event/snapshot references and complete-state digest. Do not rely on the legacy event-only ID as the sole identity.
- Evaluation: observation set version, calibration versus held-out observations, component residuals, hard-constraint violations, source coverage and unsupported assumptions.
- RenderManifest: run ID/hash, camera track, annotations and their evidence class, frame timing, asset versions and output digest.

Historical mode has two distinct contracts: record replay displays observations; reconstruction runs the model and compares with observations. IF mode changes commands/assumptions while preserving its reference dataset. A corrected historical source creates a new dataset version, not a hidden IF override. A scripted historical defeat must not count as an independently predicted outcome. Compatibility scores are not probabilities of historical truth.

## 4. Stage sequence and acceptance gates

| Stage | Required output | Exit gate |
|---|---|---|
| S0 — contracts and baseline | Schemas, time/coordinate semantics, dependency/version policy, legacy migration plan; inventory Guju/Hansan source accessibility | Independent contract review; missing source passages remain UNKNOWN; choose one battle based on actual evidence |
| S1 — evidence and run store | Source/claim/assumption separation, immutable datasets/runs, full-state identity, import/migration/export | Round-trip and tamper tests; old runs preserved; exact source locator traceable from scenario; conflicting records retained |
| S2 — physical model | Versioned movement/passability, time-scaled rates, contact resolution, reachable rout/surrender, casualty categories and objective victory | Land/water barriers, timestep sensitivity/convergence, simultaneous-order invariance, conservation and retreat-objective tests; document changed baseline results |
| S3 — reconstruction and IF | Reviewed observation packet for one battle, controlled parameter sweep, comparison metrics and immutable branch at saved decision time | Exact command replay; calibration/holdout distinction; residual/uncertainty report; original remains unchanged; no circular validation |
| S4 — local playable slice | Select faction/unit, valid move/hold/attack/retreat, advance time, inspect, save/resume, compare; repeat on second battle | Commands affect engine; save/resume equals uninterrupted run; second battle has no stale data; independent browser functional review |
| S5 — reproducible local video | Fixed-time rendering of saved run, camera/annotation manifest, short baseline-versus-IF comparison video | Frames match saved states; historical/reconstruction/IF labels and source attribution; no missing assets; independent visual review |
| S6 — campaign/public preparation | Campaign location/supply interface and phased public architecture; local validation where feasible | Separate campaign/battle responsibilities; authoritative command validation, session isolation, upload/resource limits; public release requires explicit approval |

Proceed to the next stage only after its dependency gates pass and the verdict is recorded. While a source/reviewer dependency is blocked, continue independent tests/contracts under separate ownership; never fabricate evidence to unlock a stage. Avoid coupling all functionality to one large engine file.

S2 must explicitly address audited origin-only straight-line movement, unreachable automatic rout under the existing casualty cap, integer loss rounding, and retreat-as-defeat assumptions. Define naval ships/crew/damage separately; modern elevation is not historical coastline or bathymetry. Since random seeds currently do not affect the audited scenarios, use justified parameter sweeps until meaningful stochastic mechanics and tests exist.

## 5. Lane assignment and handoff

These are eligible roles, not claims of delivery or acceptance:
- Coordinator/integrator: first active Codex or Claude Code claimant; owns stage packet and dependencies.
- Engine/data implementation: active coding AI with named files; independent coding AI reviews. No self-acceptance.
- Source inventory/research: eligible AI chooses its lawful method and records it; reviewed claims require independent passage/locator verification. OCR, if needed, follows the existing shared OCR ownership policy.
- Map/UI/video: eligible implementation lane; Antigravity or an independently designated visual reviewer verifies artifacts. If unavailable, record REVIEW_PENDING rather than claiming visual acceptance.
- Final supervision: user or user-designated supervisor; this order does not appoint a new system-wide supervisor.

For every handoff record: stage, status, executor/reviewer, changed paths and SHA-256, commands/tests with exit codes, exact findings, source/model limitations, next bounded action and any blocker with precise retry action. Record success, partial work and failure in Context Hub close_work, Workshare/shared log and the wiki; preserve Graphify task/artifact/reviewer relationships or an unavailable reason. A silent agent is not an acknowledgment.

## 6. Completion and stop conditions

Order registration is complete when this file is canonical, independently reviewed, linked from the repository entry point, registered in Context Hub and queued in Workshare as urgent. Implementation remains OPEN until stage receipts demonstrate acceptance. Do not mark this order implemented merely because the document, a diagram or a passing toy benchmark exists.

For the first milestone, deliver one source-grounded battle through reconstruction, one controlled IF branch, playable save/resume and a matching local comparison video. Report any remaining source uncertainty without claiming historical truth. Later campaign/public work has separate gates.

Do not repeat completed broad tests without a new change, failure or unresolved concern. On failure preserve evidence, fix or hand off the bounded issue, and resume the first incomplete stage. On drift preserve both versions and reconcile. Final publication remains a separate user decision.
