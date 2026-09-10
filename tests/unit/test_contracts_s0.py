"""S0 tests: versioned contract models (order WAR-SIM-SYSTEM-P0-20260908-v1 §3)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from war_sim.contracts import (
    SCHEMA_CONTRACT_VERSION,
    ALL_CONTRACT_MODELS,
    ClaimStatus,
    CommandRecord,
    EvaluationRecord,
    export_json_schemas,
    RunManifest,
    RenderManifest,
    ScenarioRecord,
    SourceClaim,
)


class TestSourceClaimGate:
    def test_status_gate_ordering(self):
        claim = SourceClaim(claim_id="C1", source_title="고려사", locator="94권")
        assert claim.status == ClaimStatus.METADATA_ONLY
        assert claim.enters_historical_overlay() is False
        claim2 = claim.model_copy(update={"status": "text_verified"})
        assert claim2.enters_historical_overlay() is False
        claim3 = claim.model_copy(update={"status": "reviewed_claim"})
        assert claim3.enters_historical_overlay() is True  # only reviewed gate

    def test_source_version_and_rights_default_unknown(self):
        """S0 correction (GPT verdict): no inference — version/rights start UNKNOWN."""
        claim = SourceClaim(claim_id="C1", source_title="고려사", locator="94권")
        assert claim.source_version == "UNKNOWN"
        assert claim.rights == "unknown"

    def test_source_version_and_rights_are_explicit_fields(self):
        claim = SourceClaim(claim_id="C1", source_title="고려사", locator="94권",
                            source_version="KoreaEdition1957", rights="public_domain")
        assert claim.source_version == "KoreaEdition1957"
        assert claim.rights == "public_domain"

    def test_no_promotion_path_from_assumption(self):
        """The schema has no field that turns an assumption into a claim."""
        fields = set(SourceClaim.model_fields)
        assert "assumption" not in fields and "promoted_from" not in fields

    def test_invalid_claim_id_rejected(self):
        with pytest.raises(ValidationError):
            SourceClaim(claim_id="__bad id!", source_title="x", locator="y")


class TestScenarioModeContract:
    def test_modes_are_distinct(self):
        base = dict(scenario_id="S1", geography_version="guju-dem-1",
                    model_version="m1", rules_version="r1")
        for mode in ("record_replay", "reconstruction", "if_branch"):
            assert ScenarioRecord(mode=mode, **base).mode == mode
        with pytest.raises(ValidationError):
            ScenarioRecord(mode="cinematic", **base)


class TestCommandRecord:
    def test_action_enum_and_validation_state(self):
        c = CommandRecord(command_id="CMD1", issuing_side="goryeo",
                          selected_units=["A"], declared_time_step=3,
                          action="move", validation_result="valid", replay_order=0)
        assert c.action == "move"
        with pytest.raises(ValidationError):
            CommandRecord(command_id="C", issuing_side="x", selected_units=["A"],
                          declared_time_step=0, action="teleport")


class TestRunManifest:
    def test_full_state_identity_required(self):
        m = RunManifest(run_id="RUN-x", scenario_hash="h1", map_version="guju-dem-1",
                        model_version="m1", rules_version="r1",
                        event_stream_sha256="a" * 64, final_state_sha256="b" * 64)
        assert m.event_stream_sha256 and m.final_state_sha256
        # fork bookkeeping present for IF branches
        child = m.model_copy(update={"parent_run_id": "RUN-x", "fork_at_step": 3})
        assert child.parent_run_id == "RUN-x" and child.fork_at_step == 3


class TestEvaluationHonesty:
    def test_not_a_truth_probability(self):
        e = EvaluationRecord(evaluation_id="E1", observation_set_version="obs-1",
                             run_manifest_ref="RUN-x")
        assert "NOT" in e.interpretation_note
        assert e.in_sample is True  # must be flipped explicitly, never silently


class TestRenderManifest:
    def test_mode_constrained(self):
        r = RenderManifest(render_id="R1", run_manifest_ref="RUN-x", mode="if_branch",
                           frame_step_time="1 step == 1 frame @ 2s")
        assert r.mode == "if_branch"
        with pytest.raises(ValidationError):
            RenderManifest(render_id="R2", run_manifest_ref="RUN-x", mode="movie")


class TestSchemaExport:
    def test_export_all_six(self, tmp_path):
        paths = export_json_schemas(tmp_path)
        assert len(paths) == len(ALL_CONTRACT_MODELS) == 6
        for p in paths:
            doc = json.loads(p.read_text(encoding="utf-8"))
            assert "properties" in doc
        version = (tmp_path / "contract_version.txt").read_text(encoding="utf-8").strip()
        assert version == SCHEMA_CONTRACT_VERSION
