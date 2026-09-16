# S4 Local Playable Slice Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and verify a local browser playable slice for Guju and Hansando whose commands affect the authoritative engine and whose save/resume replay is identical to uninterrupted execution.

**Architecture:** A deterministic `PlayableSession` converts validated `CommandRecord`s into one-shot engine rules and replays the existing core through the current step. A standard-library local HTTP adapter exposes the session to a small browser client; the browser never computes authoritative battle state.

**Tech Stack:** Python 3.12, Pydantic, existing `war_sim` engine/rules/contracts, stdlib `ThreadingHTTPServer`, vanilla HTML/JS, pytest, Playwright/Chromium only for browser-gate CI.

**Spec:** `docs/superpowers/specs/2026-09-16-s4-local-playable-slice-design.md`

## Global Constraints
- S4 only; S5+ remains blocked until S4 acceptance.
- Browser state is non-authoritative; commands must enter the existing engine path.
- Only `move`, `hold`, `attack`, `retreat`; coordinate free-move is out of scope.
- Save/resume must fail closed on tamper and replay to identical complete state.
- Battle switch must clear previous battle commands, unit IDs, and selectors.
- Historical evidence/S3 residuals are immutable inputs; UI cannot rewrite them.

---

### Task 1: Authoritative `PlayableSession`

**Files:**
- Create: `src/war_sim/playable.py`
- Test: `tests/unit/test_playable_s4.py`

**Interfaces:**
- `PlayableSession(base_scenario: SimulationScenario, faction: str)`
- `issue_command(unit_id: str, action: str, target: str | None = None) -> CommandRecord`
- `advance(steps: int = 1) -> dict`
- `state() -> dict`
- `save(path: Path) -> dict`
- `load(path: Path) -> PlayableSession`
- `compare_baseline() -> dict`

- [ ] Write tests that each action is validated and modifies engine-derived order/state at the next step; enemy-unit ownership and invalid targets fail without mutation.
- [ ] Run focused tests and confirm RED because `war_sim.playable` does not exist.
- [ ] Implement minimal command-to-rule translation, deterministic replay-to-current-step, state identity, baseline comparison, and versioned save/load replay verification.
- [ ] Run focused tests; preserve current engine semantics rather than adding new movement mechanics.
- [ ] Commit Task 1.

### Task 2: Two-battle local API and session reset

**Files:**
- Create: `src/war_sim/playable_server.py`
- Test: `tests/integration/test_playable_server_s4.py`

**Interfaces:**
- `PlayableApplication(repo_root: Path, save_root: Path)` owns one current session.
- `create_session(battle_id: str, faction: str) -> dict`
- request handler endpoints defined in the design spec.

- [ ] Write integration tests using an ephemeral HTTP server for `guju` and `hansan`, including safe slot rejection and battle-switch reset.
- [ ] Verify RED.
- [ ] Implement allowlisted scenario loading, JSON request/response handling, session creation, command/advance/save/resume/compare endpoints, and static-file confinement.
- [ ] Verify API tests GREEN and test Guju -> Hansan -> Guju switching for stale state.
- [ ] Commit Task 2.

### Task 3: Browser operational UI

**Files:**
- Create: `viewer/playable/index.html`
- Create: `viewer/playable/app.js`
- Test: `tests/browser/test_s4_playable_browser.py`

**Interfaces:**
- Browser consumes only S4 local API JSON.
- Stable test IDs: `battle-select`, `faction-select`, `unit-select`, `target-select`, `cmd-move`, `cmd-hold`, `cmd-attack`, `cmd-retreat`, `advance`, `save-slot`, `save`, `resume`, `compare`, `step`, `unit-table`, `status`.

- [ ] Write Playwright test that drives the full S4 exit flow against a live ephemeral server and checks browser-visible state.
- [ ] Verify RED because UI files are absent.
- [ ] Implement minimal accessible browser client with full selector refresh on battle switch and explicit reconstruction/IF labeling.
- [ ] Verify browser test GREEN in headless Chromium.
- [ ] Commit Task 3.

### Task 4: S4 CI gate and evidence bundle

**Files:**
- Create: `.github/workflows/s4-playable-ci.yml`
- Create: `scripts/build_s4_gate_evidence.py`

**Interfaces:**
- Evidence receipt binds exact git SHA, core test results, save/resume identity, two-battle stale-state test, browser review, and batch result.

- [ ] Add branch-scoped CI installing `.[dev,gis]`, Playwright and Chromium.
- [ ] Run Task 1/2 tests, browser functional review, full pytest, deterministic batch.
- [ ] Build/upload `s4-gate-evidence-${GITHUB_SHA}` with a JSON gate receipt; `self_approval=false`, `s5_started=false`.
- [ ] Confirm all commands exit 0 and artifact hashes are reported.
- [ ] Commit Task 4 and submit `END_SHARE / S4 GATE REQUEST` on Issue #1.
