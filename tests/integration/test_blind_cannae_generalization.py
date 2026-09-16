from __future__ import annotations

import json
from pathlib import Path

from war_sim.contracts import SourceClaim, SourceVersion
from war_sim.engine import SimulationScenario, run_scenario
from war_sim.evaluation import HistoricalObservationSet, evaluate_run_against_observations
from war_sim.store import SourceClaimStore, SourceVersionStore


ROOT = Path(__file__).resolve().parents[2]
SOURCES = ROOT / "evidence" / "blind_generalization" / "cannae_reviewed_sources.json"
OBSERVATIONS = ROOT / "evidence" / "blind_generalization" / "cannae_observation_set_v1.json"
SCENARIO = ROOT / "scenarios" / "external_cannae_216" / "cannae_blind_v1.json"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_blind_cannae_packet_is_zero_tuning_traceable_and_replayable(tmp_path: Path) -> None:
    source_artifact = _load(SOURCES)
    observations = HistoricalObservationSet(**_load(OBSERVATIONS))
    scenario_raw = _load(SCENARIO)
    scenario = SimulationScenario(**scenario_raw)

    assert observations.calibration_steps == []
    assert observations.holdout_steps == [12]
    assert scenario.scenario_id == "SCN-CANNAE-216-BLIND-V1"
    assert scenario.max_steps == 12
    assert scenario.dt_days == 0.04
    assert scenario.if_rules == []
    assert len(scenario.units) == 4

    totals = {(u.side, u.mobility_class.value): u.personnel_scenario for u in scenario.units}
    assert totals == {
        ("Rome", "heavy_infantry"): 80000,
        ("Rome", "heavy_cavalry"): 6000,
        ("Carthage", "heavy_infantry"): 40000,
        ("Carthage", "heavy_cavalry"): 10000,
    }

    neutral_fields = ("morale", "cohesion", "readiness", "supply_level", "fatigue")
    for field in neutral_fields:
        assert len({getattr(u, field) for u in scenario.units}) == 1

    version_store = SourceVersionStore(tmp_path / "evidence_store")
    claim_store = SourceClaimStore(tmp_path / "evidence_store")
    for raw_version in source_artifact["source_versions"]:
        version = SourceVersion(**raw_version)
        assert version.verification_state == "reviewed"
        assert version.rights_status.startswith("licensed:")
        version_store.put(version)
    for raw_claim in source_artifact["claims"]:
        claim_store.append(SourceClaim(**raw_claim))

    first = run_scenario(scenario)
    second = run_scenario(SimulationScenario(**scenario_raw))
    assert first.run_hash == second.run_hash
    assert first.model_dump() == second.model_dump()

    evaluation = evaluate_run_against_observations(
        first,
        observations,
        run_manifest_ref=first.run_id,
        evaluation_id="EVAL-CANNAE-BLIND-FIRST",
        in_sample=False,
        claim_store=claim_store,
        version_store=version_store,
    )
    assert evaluation.source_coverage == 1.0
    assert evaluation.in_sample is False
    assert evaluation.component_residuals["evaluated_observations_count"] == 4.0
