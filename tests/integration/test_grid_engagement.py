"""E12 regression tests: batch loader carries if_rules/grid; grid maneuver features.

Covers three defects found during GORYEO VALIDATION:
1. `_build_scenario` silently dropped `if_rules` and `grid` (batch rule_fires=0).
2. Routed units pinned in place: `retreat` rule action left a stale order_target,
   blocking the retreat movement path (pass-through / stuck-at-contact bug).
3. Legacy exact-position contact relied on set iteration order (latent
   PYTHONHASHSEED nondeterminism); engagement is now deterministic pairwise.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from war_sim.batch import _build_scenario, _discover_scenarios, _load_scenario, measure_batch
from war_sim.engine import SimulationScenario, run_scenario
from war_sim.domain import UnitState


def _unit(unit_id: str, side: str, x: float, y: float, order: str = "hold",
          target: str | None = None) -> UnitState:
    return UnitState(
        unit_id=unit_id,
        side=side,
        mobility_class="infantry",
        personnel_min=1000,
        personnel_max=1000,
        personnel_scenario=1000,
        position_x=x,
        position_y=y,
        current_order=order,
        order_target=target,
        supply_level=1.0,
    )


PLAIN_GRID = {
    "width": 12,
    "height": 4,
    "rows": [["plains"] * 12 for _ in range(4)],
}


class TestBuildScenarioCarriesRulesAndGrid:
    """Regression: batch loader must not drop if_rules or grid."""

    def test_build_scenario_carries_if_rules(self):
        raw = {
            "scenario_id": "SCN-TEST-RULES",
            "name": "rules carry test",
            "units": [_unit("A", "goryeo", 0, 0, "attack", "B").model_dump(),
                      _unit("B", "khitan", 0, 0, "attack").model_dump()],
            "max_steps": 4,
            "seed": 7,
            "if_rules": [
                {
                    "rule_id": "R1",
                    "name": "step trigger",
                    "condition_expr": "step == 2",
                    "actions": [
                        {"action_type": "modify_morale", "target_unit_id": "B", "value": -0.1},
                    ],
                }
            ],
        }
        scenario = _build_scenario(raw)
        assert len(scenario.if_rules) == 1
        result = run_scenario(scenario)
        assert any(e.event_type == "rule_triggered" for e in result.events)

    def test_build_scenario_accepts_legacy_rules_key(self):
        raw = {
            "scenario_id": "SCN-TEST-RULES-LEGACY",
            "name": "legacy rules key",
            "units": [_unit("A", "goryeo", 0, 0).model_dump()],
            "max_steps": 2,
            "seed": 7,
            "rules": [
                {
                    "rule_id": "R2",
                    "name": "legacy key rule",
                    "condition_expr": "step == 1",
                    "actions": [],
                }
            ],
        }
        scenario = _build_scenario(raw)
        assert len(scenario.if_rules) == 1
        assert scenario.if_rules[0].rule_id == "R2"

    def test_build_scenario_carries_grid(self):
        raw = {
            "scenario_id": "SCN-TEST-GRID",
            "name": "grid carry test",
            "units": [_unit("A", "goryeo", 0, 0).model_dump()],
            "max_steps": 2,
            "seed": 7,
            "grid": PLAIN_GRID,
        }
        scenario = _build_scenario(raw)
        assert scenario.grid is not None
        assert scenario.grid["width"] == 12

    def test_batch_rule_fires_nonzero_for_repo_scenarios(self):
        """Repo scenarios with non-empty if_rules must produce rule_fires > 0
        in batch runs. Before the E12 fix, every BATCH_REPORT showed
        rule_fires: 0 because the loader dropped rules.
        """
        report = measure_batch(verify_determinism=True, verify_gis=False)
        per_id = {e["scenario_id"]: e for e in report["per_scenario"]}
        for sf in _discover_scenarios():
            data = _load_scenario(sf)
            if not data.get("if_rules"):
                continue  # scenarios with no rules legitimately fire none
            entry = per_id.get(data["scenario_id"])
            assert entry is not None, f"{data['scenario_id']} missing from batch"
            assert entry["rule_fires"] > 0, f"{data['scenario_id']} fired no rules"


class TestRetreatEdgeClearing:
    """Regression: routed unit must actually move away (stale order_target bug)."""

    def test_retreat_action_clears_order_target(self):
        from war_sim.rules import SimulationRule, RuleAction, apply_rule_actions

        unit = _unit("R1", "khitan", 5, 5, "attack", "G1")
        rules = [SimulationRule(
            rule_id="R", name="rout", condition_expr="step == 1",
            actions=[RuleAction(action_type="retreat", target_unit_id="R1")],
        )]
        units = {"R1": unit}
        apply_rule_actions(rules[0], units, 1)
        assert units["R1"].current_order == "retreat"
        assert units["R1"].order_target is None

    def test_routed_unit_moves_toward_configured_edge(self):
        east_grid = dict(PLAIN_GRID)
        east_grid["retreat_edge"] = "east"
        scenario = SimulationScenario(
            scenario_id="SCN-ROUT-EDGE",
            name="rout edge test",
            units=[
                _unit("G1", "goryeo", 6, 2, "attack", "K1"),
                _unit("K1", "khitan", 6, 2, "retreat"),
            ],
            max_steps=2,
            seed=3,
            grid=east_grid,
        )
        result = run_scenario(scenario)
        khitan = next(u for u in result.final_units if u.unit_id == "K1")
        assert khitan.position_x > 6.0  # moved east, not pinned at contact point


class TestEngagementRadius:
    """Maneuver contact: units closing within the radius engage without
    occupying the exact same cell (pass-through guard)."""

    def test_pincer_concentrated_fire(self):
        """E17: two attackers may hit the same defender in one step;
        each unordered pair resolves at most once."""
        grid = dict(PLAIN_GRID)
        grid["engagement_radius_km"] = 6.0
        scenario = SimulationScenario(
            scenario_id="SCN-PINCER",
            name="pincer test",
            units=[
                _unit("G1", "goryeo", 4, 2, "attack"),
                _unit("G2", "goryeo", 8, 2, "attack"),
                _unit("K1", "khitan", 6, 2, "attack"),
            ],
            max_steps=1,
            seed=11,
            grid=grid,
        )
        result = run_scenario(scenario)
        combats = [e for e in result.events if e.event_type == "combat_engagement"]
        # Both Goryeo units attack K1 in the same step (2 engagements)
        assert len(combats) == 2
        attackers = {e.payload["attacker_loss"]["unit_id"] for e in combats}
        assert attackers == {"G1", "G2"}
        # K1 cannot re-attack an already-resolved pair
        defenders = {e.payload["defender_loss"]["unit_id"] for e in combats}
        assert defenders == {"K1"}
        # K1 took losses from both attackers
        k1 = next(u for u in result.final_units if u.unit_id == "K1")
        assert k1.personnel_scenario < 1000

    def test_each_unit_attacks_once_per_step(self):
        grid = dict(PLAIN_GRID)
        grid["engagement_radius_km"] = 6.0
        scenario = SimulationScenario(
            scenario_id="SCN-ONCE",
            name="one attack per step",
            units=[
                _unit("G1", "goryeo", 5, 2, "attack"),
                _unit("K1", "khitan", 6, 2, "attack"),
                _unit("K2", "khitan", 7, 2, "attack"),
            ],
            max_steps=1,
            seed=11,
            grid=grid,
        )
        result = run_scenario(scenario)
        combats = [e for e in result.events if e.event_type == "combat_engagement"]
        g_attacks = [e for e in combats if e.payload["attacker_loss"]["unit_id"] == "G1"]
        assert len(g_attacks) == 1  # G1 attacks nearest (K1), not both

    def test_converging_units_engage_within_radius(self):
        grid = dict(PLAIN_GRID)
        grid["engagement_radius_km"] = 8.0
        scenario = SimulationScenario(
            scenario_id="SCN-ENGAGE",
            name="radius engagement",
            units=[
                _unit("W", "goryeo", 2, 2, "attack", "E"),
                _unit("E", "khitan", 10, 2, "attack", "W"),
            ],
            max_steps=2,
            seed=5,
            grid=grid,
        )
        r1 = run_scenario(scenario)
        assert any(e.event_type == "combat_engagement" for e in r1.events)
        # Deterministic across runs
        r2 = run_scenario(scenario)
        assert r1.run_hash == r2.run_hash

    def test_legacy_exact_position_contact_still_works_without_grid(self):
        scenario = SimulationScenario(
            scenario_id="SCN-LEGACY-CONTACT",
            name="legacy contact",
            units=[
                _unit("A", "goryeo", 3, 3, "attack"),
                _unit("B", "khitan", 3, 3, "attack"),
            ],
            max_steps=2,
            seed=5,
        )
        result = run_scenario(scenario)
        assert any(e.event_type == "combat_engagement" for e in result.events)


class TestGujuGridValidationScenario:
    """End-to-end historical validation: 귀주대첩 (Battle of Guju, 1019)."""

    SCENARIO_REL = Path("scenarios") / "goryeo_khitan_1019" / "guju_grid_validation.json"

    def _load(self):
        repo_root = Path(__file__).parent.parent.parent
        path = repo_root / self.SCENARIO_REL
        if not path.exists():
            pytest.skip("grid validation scenario not present")
        raw = _load_scenario(path)
        return _build_scenario(raw)

    def test_scenario_in_batch_discovery(self):
        scenarios = _discover_scenarios()
        assert any(p.name == "guju_grid_validation.json" for p in scenarios)

    def test_historical_outcome_khitan_routed(self):
        """고려사/요사: near-total Khitan annihilation; Kim cav shock triggers rout;
        Khitan retreats east through the Donggye valley while pursued."""
        scenario = self._load()
        result = run_scenario(scenario)
        khitan = next(u for u in result.final_units if u.unit_id == "UNIT-LIAO-KHITAN-MAIN")
        goryeo = next(u for u in result.final_units if u.unit_id == "UNIT-GORYEO-MAIN-GANG")
        events = {e.event_type for e in result.events}

        assert "movement" in events, "grid maneuver produced no movement"
        assert "combat_engagement" in events, "no engagement resolved"
        assert khitan.current_order == "retreat", "Khitan did not rout"
        assert khitan.personnel_scenario < 0.05 * 100000, "Khitan not annihilated"
        assert khitan.position_x > 30.0, "Khitan retreat did not progress east (Donggye valley)"
        assert goryeo.personnel_scenario > 0.9 * 150000, "Goryeo losses exceed historical scale"

    def test_full_run_deterministic(self):
        scenario = self._load()
        r1 = run_scenario(scenario)
        r2 = run_scenario(scenario)
        assert r1.run_hash == r2.run_hash


class TestGujuGridDelayedShockWhatIf:
    """E13 sensitivity: delaying the Kim Zong-hyeon flank shock from day 3 to
    day 5 must materially change the outcome (later Khitan surrender, higher
    Goryeo losses) — the timing of the cavalry strike was decisive."""

    def _load(self, filename: str):
        repo_root = Path(__file__).parent.parent.parent
        path = repo_root / "scenarios" / "goryeo_khitan_1019" / filename
        if not path.exists():
            pytest.skip(f"{filename} not present")
        return _build_scenario(_load_scenario(path))

    @staticmethod
    def _by_id(run):
        return {u.unit_id: u for u in run.final_units}

    def test_delayed_shock_weakens_goryeo_outcome(self):
        base = run_scenario(self._load("guju_grid_validation.json"))
        delayed = run_scenario(self._load("guju_grid_whatif_delayed_shock.json"))
        b, d = self._by_id(base), self._by_id(delayed)

        # Both forces eventually surrender. Compare active strength at the
        # same time, when the baseline first leaves combat.
        def khitan_at(snapshot):
            return next(u for u in snapshot.units if u.unit_id == "UNIT-LIAO-KHITAN-MAIN")

        index = next(i for i, snap in enumerate(base.unit_snapshots) if khitan_at(snap).surrendered)
        delayed_unit = khitan_at(delayed.unit_snapshots[index])
        assert not delayed_unit.surrendered
        assert delayed_unit.personnel_scenario > khitan_at(base.unit_snapshots[index]).personnel_scenario
        assert d["UNIT-LIAO-KHITAN-MAIN"].surrendered
        # Goryeo main takes materially heavier losses
        assert d["UNIT-GORYEO-MAIN-GANG"].personnel_scenario < b["UNIT-GORYEO-MAIN-GANG"].personnel_scenario

    def test_delayed_shock_rout_fires_later(self):
        base = run_scenario(self._load("guju_grid_validation.json"))
        delayed = run_scenario(self._load("guju_grid_whatif_delayed_shock.json"))

        def rout_step(run):
            for e in run.events:
                if e.event_type == "rule_triggered" and "Rout" in e.description:
                    return e.step
            return None

        assert rout_step(delayed) > rout_step(base)

    def test_whatif_deterministic(self):
        scenario = self._load("guju_grid_whatif_delayed_shock.json")
        r1 = run_scenario(scenario)
        r2 = run_scenario(scenario)
        assert r1.run_hash == r2.run_hash
