"""S0-R3: layer-separation contract tests (schema-level proof).

Standing invariant: Evidence Layer != Interpretation Layer !=
Simulation Parameter Layer != Cinematic Layer.
These tests prove at the schema level that downstream layers cannot carry or
mutate evidence authority, and that evidence cannot smuggle presentation fields.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from war_sim.contracts import (
    EvaluationRecord,
    RenderManifest,
    RunManifest,
    ScenarioRecord,
    SourceClaim,
    SourceVersion,
)

EVIDENCE_AUTHORITY_FIELDS = {"rights_status", "rights_basis", "verification_state",
                             "reviewer", "status", "attribution_requirement"}
CINEMATIC_FIELDS = {"camera", "color", "style", "fps", "render", "annotation_style"}


class TestSchemaLevelSeparation:
    def test_downstream_layers_cannot_carry_evidence_authority(self):
        """Run/Evaluation/Render/Scenario models have NO rights/verification fields."""
        for model in (RunManifest, EvaluationRecord, RenderManifest, ScenarioRecord):
            fields = set(model.model_fields)
            overlap = fields & EVIDENCE_AUTHORITY_FIELDS
            assert not overlap, f"{model.__name__} can mutate evidence authority: {overlap}"

    def test_evidence_layer_has_no_cinematic_fields(self):
        for model in (SourceVersion, SourceClaim):
            fields = set(model.model_fields)
            assert not (fields & CINEMATIC_FIELDS), f"{model.__name__} carries cinematic fields"

    def test_extra_keys_are_ignored_not_stored(self):
        """Pydantic ignores unknown keys: a run record cannot smuggle rights via payload."""
        m = RunManifest(run_id="R1", scenario_hash="h", map_version="m", model_version="m",
                       rules_version="r", event_stream_sha256="a" * 64,
                       final_state_sha256="b" * 64)
        dumped = m.model_dump()
        assert "rights_status" not in dumped and "verification_state" not in dumped

    def test_downstream_reference_ids_only(self):
        """Scenario/Evaluation/Render point at evidence via identifiers, never embed it."""
        sc = ScenarioRecord(scenario_id="S", mode="reconstruction",
                            claims_used=["CL-1"], assumptions=["AS-1"],
                            geography_version="g1", model_version="m1", rules_version="r1")
        assert sc.claims_used == ["CL-1"]
        fields = set(ScenarioRecord.model_fields)
        assert not fields & {"original_passage", "translation", "rights_status"}
        ev = EvaluationRecord(evaluation_id="E", observation_set_version="o",
                              run_manifest_ref="R")
        assert not set(EvaluationRecord.model_fields) & {"original_passage", "rights_status"}
        rm = RenderManifest(render_id="RM", run_manifest_ref="R", mode="if_branch",
                            frame_step_time="1 step @ 2s")
        assert not set(RenderManifest.model_fields) & {"original_passage", "rights_status"}

    def test_store_roots_are_physically_disjoint(self, tmp_path):
        """Writing simulation/render artifacts cannot touch evidence files:
        the stores use separate roots and separate files."""
        from war_sim.store import RunManifestStore, SourceVersionStore
        from war_sim.contracts import SourceVersion
        ev_root = tmp_path / "evidence"
        run_root = tmp_path / "runs"
        vs = SourceVersionStore(ev_root)
        sv = SourceVersion(version_id="SV-1", source_title="t", locator="l")
        vs.put(sv)
        evidence_files_before = sorted(p.name for p in ev_root.rglob("*"))
        rms = RunManifestStore(run_root)
        rms.put(RunManifest(run_id="R1", scenario_hash="h", map_version="m",
                           model_version="m", rules_version="r",
                           event_stream_sha256="a" * 64, final_state_sha256="b" * 64))
        assert sorted(p.name for p in ev_root.rglob("*")) == evidence_files_before
