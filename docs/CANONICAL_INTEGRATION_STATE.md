# Canonical Integration State — Historical War Simulation

Updated: 2026-09-10 KST
User directive: if War Simulation work is split across repositories, consolidate on the latest implementation and continue; put the latest supervision/review/feedback on the consolidated surface.

## 1. Canonical authority

Effective immediately:

- **Authoritative code and implementation state:** `hspctm84-sys/historical-war-simulation`, branch `master`.
- **Canonical execution order:** `docs/SYSTEM_IMPROVEMENT_ORDER.md`, Order ID `WAR-SIM-SYSTEM-P0-20260908-v1`.
- **Canonical live coordination/review hub:** `hspctm84-sys/historical-war-simulation` Issue #1.
- **Legacy/history-only surfaces:** the earlier private monorepo, Issue #31 and PR #8. Preserve them for provenance and historical audit only; they are no longer the live implementation authority.
- Novel is paused in this lane.

This is a state consolidation, not a destructive history rewrite. Existing commits and audit comments remain intact.

## 2. Integrated implementation baseline

Latest pre-consolidation master observed by supervisor:
`dce476113fcdd5b1b0777a2e67098fca1d0a3608`

Stage commits carried forward:

- S0 contracts: `4df2f55873bfcc87a46d83e77d160801e098e0c2`
- S1 evidence/run stores: `b0362c71037eeaf6c7fe6ad9dd40b69eb1ad2db0`
- S2 terrain-aware routing + recalibration + premature 3D groundwork: `dce476113fcdd5b1b0777a2e67098fca1d0a3608`

Historical implementation evidence such as E12-E20, DEM integration, viewer work, and older PR #8 governance is preserved as background evidence but does not override the current P0 stage order or gate requirements.

## 3. Latest supervisor review carried forward

Overall verdict: **REQUEST_CHANGES**

- Peer impact: `MODIFIES`
- Implementation state: `PARTIAL_OR_UNPROVEN`
- Instruction compliance: `PARTIAL_DEVIATION`
- S3 and later stages: **BLOCKED**

### S0
Direction is acceptable but not gate-complete. Before ACCEPT require:

- independent contract review;
- SourceVersion-level rights/provenance evidence;
- schema hashes and exact version binding;
- explicit UNKNOWN preservation;
- evidence/interpretation/simulation/cinematic separation;
- exact commit/tree, commands/exits and artifact hashes in the review receipt.

### S1
Not accepted yet. Required:

- real engine -> store wiring;
- additive legacy migration preserving old runs;
- round-trip import/export tests;
- tamper detection for new and migrated runs;
- scenario -> exact source-locator traceability;
- conflicting-source retention rather than silent overwrite;
- independent review receipt with exact commit/tree, commands, exits and artifact hashes.

### S2
Technically useful terrain-aware routing should be preserved. Do **not** restore teleport-like pursuit merely to recover the old casualty total.

S2 remains NOT ACCEPTED because:

1. S2 was advanced while S1 was not yet independently accepted, violating stage dependency order.
2. 3D/orbit-camera/presentation work was mixed into S2; park or split it as later-stage evidence. Headless simulation remains truth authority.
3. Existing casualty cap makes automatic rout/surrender unreachable; this must be corrected before S2 PASS.
4. The historical near-annihilation observation must remain immutable. The current ~50% model loss result is a residual/mismatch, not a replacement historical-fidelity threshold.
5. Required S2 gates still include timestep sensitivity/convergence, simultaneous-order invariance, conservation, land/water barriers, reachable rout/surrender, casualty categories and retreat-objective victory semantics.

Required sequence:
`S0 fix/review -> S0 ACCEPT -> finish S1 -> independent S1 review -> S1 ACCEPT -> isolate S2 physical-model work from 3D -> fix rout/cap + required gates -> independent S2 review -> S2 ACCEPT -> only then S3`.

## 4. Permanent invariants

- Headless simulation owns authoritative truth; UI/3D/video are downstream views.
- `Evidence Layer != Interpretation Layer != Simulation Parameter Layer != Cinematic Layer`.
- Modern GIS is not historical reconstruction.
- UNKNOWN stays UNKNOWN.
- Public availability is not proof of redistribution rights.
- Historical facts/evidence must never be edited to make the engine pass.
- Rendering counts/states must never mutate canonical simulation truth.
- Executor tests, self-review, Antigravity/DSH internal cross-checks or passing counts alone do not equal independent acceptance.
- No self-approval.
- Stage promotion requires durable evidence and recorded dependency-gate verdict.
- Production/readiness/Design Acceptance must not be promoted from test count alone.

## 5. Handoff and review protocol from this point

All new START_SHARE, END_SHARE, correction packets, gate requests and review receipts go to dedicated-repo Issue #1 first.

Every submission must include:

- stage and exact requirement mapping;
- base and end commit SHA plus tree SHA;
- exact changed paths;
- commands/tests and every exit code;
- raw/sanitized evidence artifact hashes/locators;
- unresolved UNKNOWNs and rights status;
- executor identity and independent reviewer identity;
- peer-impact verdict and compliance verdict;
- exact next permitted action.

The earlier private monorepo's Issue #31 receives only a continuity pointer when useful. PR #8 remains historical governance evidence.

## 6. Current first action

Re-open S0 as the first incomplete gate. Correct and re-submit S0 to Issue #1 with independent evidence. Do not begin or promote S3+ until the ordered dependencies are accepted.
