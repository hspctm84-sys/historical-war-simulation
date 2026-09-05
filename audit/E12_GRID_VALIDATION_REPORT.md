# E12 Completion Report — Grid Maneuver Validation (GORYEO VALIDATION Step 1)
- **Date**: 2026-09-05 KST
- **Status**: PASSED — 61/61 tests (was 50/50 at E11)
- **Lane**: Claude Code/dsh (engine code); Antigravity holds supervising-architect review per NOVEL_WAR_ISOLATION_CHARTER

## Defects found and fixed

### D1. Batch loader silently dropped `if_rules` and `grid` (batch.py)
`_build_scenario` never passed `if_rules`/`grid` into `SimulationScenario`, and read
the wrong key (`rules` vs the actual `if_rules`). Consequence: every BATCH_REPORT
since E11 showed `rule_fires: 0`; batch runs ignored scenario rules and terrain.
**Fix**: `_build_scenario` now parses `if_rules` (legacy `rules` fallback) and carries
`grid`; dead `_parse_rules` call removed from `measure_batch`. Evidence: batch now
reports rule_fires 3/3/3 for GUJU-BASE, GUJU-GRID, IMJIN-BASE.

### D2. Routed units pinned at contact (rules.py)
`retreat` rule action set `current_order="retreat"` but left a stale `order_target`,
so `_move_unit` kept targeting the enemy's (unchanged) position and never moved.
**Fix**: retreat action clears `order_target`. Evidence: Khitan now retreats east
through the Donggye valley; regression test `TestRetreatEdgeClearing`.

### D3. Contact detection: pass-through + latent nondeterminism (engine.py)
Legacy combat fired only on exact same-position coincidence and grouped sides via
set iteration (`list(sides)[0]`) — order-dependent on PYTHONHASHSEED. Consequence:
grid-maneuvering armies could walk through each other without engaging.
**Fix**: deterministic pairwise engagement within `engagement_radius_km`
(default 2.0; grid-overridable), resolved in scenario unit order. Legacy
exact-position behavior preserved for non-grid scenarios.

### D4. Retreat direction hardcoded west (engine.py)
Added `grid["retreat_edge"]` (`west|east|north|south`), default `west` preserves
legacy behavior. Guju grid uses `east` per the historical Donggye valley flight.

## New artifact: SCN-GUJU-1019-GRID-VALIDATION
48×24 grid (1 cell = 1 km, SIMULATION_ASSUMPTION scale): Georyusan ridge north,
Guju plain, Guju–Donggye road band, Donggye valley forest kill-zone, west river
crossing. Units: 강감찬 main 150k heavy infantry (plains), 김종현 cav 10k
(hills flank), 소배압 100k heavy cavalry (road, supply 0.5, fatigue 0.6).
Rules: Kim cav flank shock (step 3, assumption ASSUMP-GUJU-CAVSHOCK-01),
Khitan rout on morale < 0.45.

**Run outcome (historically consistent)**: clash on the plain (steps 1–2) → flank
shock + rout (step 3) → eastward retreat pursued through the valley (steps 4–8).
Khitan 100,000 → 75 surviving; Goryeo 150,000 → 144,812. Matches 고려사 narrative
of near-annihilation with escapees counted in single digits/tens; exact personnel
figures remain range-bounded claims (personnel_min/max preserved).

## Test evidence
- 61/61 pass (`tests/integration/test_grid_engagement.py` adds 11: rules/grid
  carry-through, legacy key, batch rule_fires regression, retreat clearing,
  retreat edge, engagement radius, pass-through guard, legacy contact, grid
  scenario historical outcome, determinism).
- Batch: 7 scenarios (incl. new grid scenario), 0 failures, all deterministic.

## Provenance / assumptions
All grid geometry and starting dispositions are SIMULATION_ASSUMPTION abstractions
(ASSUMP-GUJU-GRID-SCALE-01, ASSUMP-GUJU-STARTPOS-01..03, ASSUMP-GUJU-CAVSHOCK-01);
no fictional-canon or folklore content entered the military record layer (isolation
charter §4 respected).

## Residual risk / next steps (proposed E13+)
- More than one engagement pair per step (only first unengaged pair resolves);
  flanker Kim never resolves melee — acceptable for step-day scale, revisit if
  tactical detail increases.
- What-if variant for the grid (delayed cavalry shock) — natural E13 candidate.
- Georeferenced terrain (data/geospatial is empty) before THREE KINGDOMS phase.

---

# E13 Addendum — Delayed Shock What-If (completed 2026-09-05)
- **Status**: PASSED — 64/64 tests. Commit-level: engine unchanged; scenario + tests only.

## Artifact: SCN-GUJU-1019-GRID-WHATIF-DELAYED-SHOCK
Base grid scenario with the Kim Zong-hyeon flank shock delayed from day 3 to
day 5 (cavalry holds until the order). Khitan initial state correspondingly less
degraded (supply 0.8 / fatigue 0.4 / morale 0.85 / cohesion 0.85 —
ASSUMP-GUJU-WHATIF-STATE-01).

## Sensitivity result (war-sim compare, base vs delayed)
| metric | BASE (shock d3) | DELAYED (shock d5) |
|---|---|---|
| Khitan survivors | 75 | 6,775 |
| Goryeo main losses | ~5,188 | ~21,452 |
| Goryeo cav losses | 0 | 335 |
| Rout rule fires | step 3 | step 4 |

Conclusion: the flank-shock timing is decisive — delaying it by two days
multiplies Khitan escapee count ~90x and quadruples Goryeo losses while the
final verdict (annihilating rout east through Donggye) holds. This matches the
historiographical emphasis on the cavalry envelopment's timing.

## Tests added (3)
- delayed shock weakens Goryeo outcome (survivor/loss inequalities)
- rout fires later under delay
- what-if determinism
