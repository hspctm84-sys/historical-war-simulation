"""T9 tests: on-demand war-records query adapters.

Covers: fixture adapter search/fetch, sillok adapter missing-key error
surfacing (exact human action, no silent fallback), mocked successful API
parse, and the no-local-persistence principle.
"""

from __future__ import annotations

import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from war_sim.provenance_registry import collect_resolvable_provenance_ids
from war_sim.sources import (
    LocalFixtureAdapter,
    QueryResult,
    SillokAdapter,
    SourceRef,
    get_adapter,
)

REPO = Path(__file__).parent.parent.parent
FIXTURE = REPO / "data" / "source_cache" / "guju_citations.json"


class TestLocalFixtureAdapter:
    def test_search_finds_guju_citations(self):
        ad = LocalFixtureAdapter(FIXTURE)
        res = ad.search("龜州")
        assert res.total >= 2
        ids = {r.source_id for r in res.refs}
        assert "SRC-GORYEOSA-GANGGAMCHAN-01" in ids

    def test_fetch_returns_excerpt_and_stamps_time(self):
        ad = LocalFixtureAdapter(FIXTURE)
        ref = ad.search("閑山島").refs[0]
        text = ad.fetch(ref)
        assert "亂中日記" in text or "한산도" in text or "Hansando" in text
        assert ref.retrieved_at is not None

    def test_refs_carry_locators(self):
        ad = LocalFixtureAdapter(FIXTURE)
        for ref in ad.search("高麗史").refs:
            assert ref.locator and ref.corpus


class TestSillokAdapter:
    def test_missing_key_surfaces_exact_human_action(self, monkeypatch):
        monkeypatch.delenv("HISTORI_API_KEY", raising=False)
        ad = SillokAdapter()
        res = ad.search("龜州")
        assert res.refs == []
        assert res.error and "HISTORI_API_KEY" in res.error
        assert "register" in res.error.lower()

    def test_network_error_surfaced_not_swallowed(self, monkeypatch):
        ad = SillokAdapter(api_key="TESTKEY")

        def boom(*a, **k):
            raise urllib.error.URLError("dns fail")

        monkeypatch.setattr("war_sim.sources.urllib.request.urlopen", boom)
        res = ad.search("龜州")
        assert res.error and "dns fail" in res.error

    def test_parse_items_maps_payload(self):
        payload = {
            "body": {
                "items": [
                    {
                        "Id": "123",
                        "SillokTitle": "顯宗 10年 2月 甲午",
                        "JournalTitle": "高麗史 顯宗",
                        "SillokURL": "https://example/123",
                    }
                ]
            }
        }
        refs = SillokAdapter._parse_items(payload, "龜州")
        assert len(refs) == 1
        assert refs[0].source_id == "123"
        assert refs[0].url.endswith("/123")

    def test_fetch_requires_key(self, monkeypatch):
        monkeypatch.delenv("HISTORI_API_KEY", raising=False)
        ad = SillokAdapter()
        with pytest.raises(RuntimeError):
            ad.fetch(SourceRef(source_id="x", corpus="sillok", title="t", locator="l", url="https://e/1"))


class TestNoPersistence:
    def test_fetch_does_not_write_files(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        ad = LocalFixtureAdapter(FIXTURE)
        ref = ad.search("龜州").refs[0]
        ad.fetch(ref)
        assert list(tmp_path.iterdir()) == []  # nothing written


class TestRegistry:
    def test_get_adapter_known_and_unknown(self):
        assert isinstance(get_adapter("fixture", fixture_path=str(FIXTURE)), LocalFixtureAdapter)
        assert isinstance(get_adapter("sillok"), SillokAdapter)
        with pytest.raises(ValueError):
            get_adapter("nope")

    def test_governed_registry_is_fail_closed(self, tmp_path):
        evidence = tmp_path / "evidence"
        evidence.mkdir()
        (evidence / "packet.json").write_text(json.dumps({
            "source_versions": [
                {"version_id": "SV-OK", "verification_state": "reviewed", "locator": "Book 1"},
                {"version_id": "SV-NO", "verification_state": "unverified", "locator": "Book 2"},
            ],
            "claims": [
                {"claim_id": "CLM-OK", "status": "reviewed_claim", "source_version_id": "SV-OK", "locator": "1.1"},
                {"claim_id": "CLM-UNREVIEWED", "status": "text_verified", "source_version_id": "SV-OK", "locator": "1.2"},
                {"claim_id": "CLM-BAD-VERSION", "status": "reviewed_claim", "source_version_id": "SV-NO", "locator": "2.1"},
                {"claim_id": "CLM-MISSING", "status": "reviewed_claim", "source_version_id": "SV-MISSING", "locator": "3.1"},
            ],
        }), encoding="utf-8")
        known = collect_resolvable_provenance_ids(tmp_path)
        assert known == {"CLM-OK"}

    def test_scenario_provenance_ids_resolve(self):
        """Every provenance_id used by any scenario must resolve in governed evidence."""
        known = collect_resolvable_provenance_ids(REPO, legacy_fixture=FIXTURE)
        missing = []
        for sf in (REPO / "scenarios").rglob("*.json"):
            data = json.loads(sf.read_text(encoding="utf-8"))
            for u in data.get("units", []):
                for pid in u.get("provenance_ids", []):
                    if pid not in known:
                        missing.append(f"{sf.name}:{pid}")
        assert not missing, f"unresolvable provenance ids: {missing}"
