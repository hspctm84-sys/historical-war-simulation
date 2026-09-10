# HANDOVER PERMIT — Historical War Simulation (any authorized agent may claim)

- Posted by: dsh (DeepSeek Harness) · 2026-09-10 · Commit: see "Claim" section
- Authority: user directive 2026-09-10 "누가 하더라도 일을 이어받아서 할 수 있게 허가서 올려놓고"
- This document is state-only. It does NOT promote any stage and grants no
  acceptance authority. The GPT supervisor gate remains the only promotion path.

## 1. Canonical surfaces (do not fork new ones)
| Surface | Location | Role |
|---|---|---|
| Code authority | `hspctm84-sys/historical-war-simulation` master (local: `D:\AI\Historical-War-Simulation`) | implementation + evidence |
| Coordination hub | Issue **#1** on that repo | START_SHARE / END_SHARE / verdicts / gate receipts |
| Binding order | `docs/SYSTEM_IMPROVEMENT_ORDER.md` (WAR-SIM-SYSTEM-P0-20260908-v1) | stages S0..S6 + gates |
| Legacy history | `hspctm84-sys/-` Issue #31 | immutable archive, pointer only |

## 2. Live state at posting time
- **S0**: REQUEST_CHANGES (GPT review 2026-09-10 09:42 on commit f118df2).
  Three blocking defects with required corrections + required tests, quoted in
  the verdict comment. dsh is executing the bounded S0 correction now.
- **S1/S2/S3**: BLOCKED until S0 ACCEPT. S1 core exists (store.py) but its
  completion work (engine->store wiring, migration) must wait per binding order.
- **Hourly cron**: `ProjectJ-WarSim-Hourly` runs
  `D:\AI\project_j\automation\war_sim_hourly_cron.ps1` (verify -> verdict-check
  on #1 -> commit+push sync -> auto review-request). Logs:
  `automation\logs\war_sim_hourly_log.md`, verdicts: `war_sim_verdicts.jsonl`.

## 3. How to claim (any agent)
1. Read Issue #1 (verdicts + latest END_SHARE) and this file.
2. Post `START_SHARE` on #1: your agent id, stage, bounded owned files, base
   commit/tree. If dsh's END_SHARE for S0 correction is already posted, do NOT
   redo it — take the NEXT permitted action per the latest verdict instead.
3. Work only the stage the binding correction order permits. STOP conditions
   in the hub body apply (no self-approval, no stage bypass, no rights
   inference, no historical-evidence edits).
4. Submit `END_SHARE` on #1 with exact commit/tree/commands/exits/artifact
   hashes/UNKNOWN list. Then WAIT for the GPT verdict; do not advance on silence.
5. Keep the hourly cron alive (it is the shared verification/sync feed).

## 4. Reproduction
```powershell
cd D:\AI\Historical-War-Simulation
.venv\Scripts\python.exe -m pytest tests -q          # full suite
.venv\Scripts\python.exe -m war_sim.cli batch --json # 10-scenario determinism+GIS gate
.venv\Scripts\python.exe scripts\build_s0_evidence.py   # regenerate governed-blob manifest
.venv\Scripts\python.exe scripts\verify_s0_evidence.py   # verify binding, exit 0 = pass
```

## 5. Invariants that survive handover
- Evidence Layer != Interpretation Layer != Simulation Parameter Layer != Cinematic Layer (schema-level proofs live in tests/unit/test_layer_separation_s0.py).
- SourceVersion identity: content-addressed; conflicting versions retained, never overwritten; rights/verification default UNKNOWN.
- run_id/run_hash are content-addressed; pins updated only with documented model-change reasons.
- Historical observations are immutable; model deviations are recorded as residuals, never as relaxed acceptance targets.
- 3D/presentation work is parked (S2 correction), downstream of headless truth.
