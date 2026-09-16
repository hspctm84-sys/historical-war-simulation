"""Durable source-trace checks for the reviewed S3 Guju evidence registry."""

from __future__ import annotations

import json
from pathlib import Path

from war_sim.contracts import ClaimStatus, SourceClaim, SourceVersion
from war_sim.store import SourceClaimStore, SourceVersionStore, trace_scenario_sources


REPO = Path(__file__).resolve().parent.parent.parent
REGISTRY = REPO / "evidence" / "s3" / "guju_reviewed_sources.json"


def _load_registry():
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def test_guju_reviewed_registry_parses_under_s0_contracts():
    raw = _load_registry()
    versions = [SourceVersion(**item) for item in raw["source_versions"]]
    claims = [SourceClaim(**item) for item in raw["claims"]]

    assert len(versions) >= 3
    assert len(claims) >= 3
    assert all(v.verification_state == "reviewed" for v in versions)
    assert all(v.rights_status == "unknown" for v in versions), (
        "public accessibility must not be promoted into a redistribution-rights claim"
    )
    assert all(c.status == ClaimStatus.REVIEWED_CLAIM for c in claims)
    assert all(c.locator and c.locator != "UNKNOWN" for c in claims)


def test_guju_reviewed_claims_resolve_to_exact_source_versions(tmp_path):
    raw = _load_registry()
    version_store = SourceVersionStore(tmp_path / "registry")
    claim_store = SourceClaimStore(tmp_path / "registry")

    for item in raw["source_versions"]:
        version_store.put(SourceVersion(**item))
    for item in raw["claims"]:
        claim_store.append(SourceClaim(**item), note="S3 reviewed evidence registry import")

    claim_ids = [item["claim_id"] for item in raw["claims"]]
    traces = trace_scenario_sources(claim_ids, claim_store, version_store)
    assert len(traces) == len(claim_ids)
    assert all(trace["resolved"] is True for trace in traces)
    assert all(trace["status"] == "reviewed_claim" for trace in traces)
    assert all(trace["locator"] != "UNKNOWN" for trace in traces)
    assert all(trace["source_version_id"] != "UNKNOWN" for trace in traces)


def test_guju_survivor_claim_preserves_source_expression_without_model_fitting():
    raw = _load_registry()
    survivor = next(
        item for item in raw["claims"]
        if item["claim_id"] == "CLAIM-GUJU-1019-KHITAN-SURVIVORS-KJ-001"
    )
    assert "僅數千人" in survivor["original_passage"]
    quantity = survivor["quantities"][0]
    assert quantity["numeric_interpretation"] == "UNKNOWN_POINT_VALUE"
    assert "20,000–70,000" in quantity["note"]
