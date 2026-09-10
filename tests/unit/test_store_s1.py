"""S1 tests: evidence + run store (append-only gates, tamper evidence, identity)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from war_sim.contracts import ClaimStatus, SourceClaim
from war_sim.store import (
    RunManifestStore,
    SourceClaimStore,
    manifest_from_run,
)


def _claim(status: str = "metadata_only", cid: str = "C-001") -> SourceClaim:
    return SourceClaim(claim_id=cid, status=status,
                       source_version_id="SV-GORYEOSA-GWANGJONG-UNKNOWN",
                       locator="94권 강감찬전")


class TestSourceClaimStore:
    def test_append_and_latest(self, tmp_path):
        st = SourceClaimStore(tmp_path)
        st.append(_claim())
        st.append(_claim("text_verified"))
        latest = st.latest("C-001")
        assert latest is not None and latest.status == ClaimStatus.TEXT_VERIFIED

    def test_gate_ladder_forward_free(self, tmp_path):
        st = SourceClaimStore(tmp_path)
        st.append(_claim())
        st.append(_claim("text_verified"))
        st.append(_claim("reviewed_claim"))  # forward moves need no note
        assert st.latest("C-001").status == ClaimStatus.REVIEWED_CLAIM

    def test_downgrade_requires_explicit_note(self, tmp_path):
        st = SourceClaimStore(tmp_path)
        st.append(_claim("reviewed_claim"))
        with pytest.raises(ValueError, match="explicit note"):
            st.append(_claim("metadata_only"))
        st.append(_claim("metadata_only"), note="audit 2026-09-06: passage unverified")
        assert st.latest("C-001").status == ClaimStatus.METADATA_ONLY
        hist = st.history("C-001")
        assert len(hist) == 2 and hist[-1]["note"]  # downgrade visible in history

    def test_identical_append_is_noop(self, tmp_path):
        st = SourceClaimStore(tmp_path)
        st.append(_claim())
        rev = st.append(_claim())
        assert rev == 1 and len(st.history("C-001")) == 1

    def test_overlay_only_reviewed(self, tmp_path):
        st = SourceClaimStore(tmp_path)
        st.append(_claim("metadata_only", "C-1"))
        st.append(_claim("reviewed_claim", "C-2"))
        ids = {c.claim_id for c in st.claims_for_overlay()}
        assert ids == {"C-2"}

    def test_store_is_append_only_jsonl(self, tmp_path):
        st = SourceClaimStore(tmp_path)
        st.append(_claim())
        st.append(_claim("text_verified"))
        lines = st.file.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 2  # never rewritten in place


class TestRunManifestStore:
    def _manifest(self, run_id="RUN-t1", event=b"events", final=b"final"):
        return manifest_from_run(run_id, scenario_hash="s1", map_version="guju-dem-1",
                                 model_version="m1", rules_version="r1",
                                 event_stream_bytes=event, final_state_bytes=final)

    def test_put_get_roundtrip(self, tmp_path):
        st = RunManifestStore(tmp_path)
        m = self._manifest()
        path = st.put(m)
        assert path.exists()
        assert st.get("RUN-t1").event_stream_sha256 == m.event_stream_sha256

    def test_identical_put_is_noop(self, tmp_path):
        st = RunManifestStore(tmp_path)
        p1 = st.put(self._manifest())
        p2 = st.put(self._manifest())
        assert p1 == p2

    def test_colliding_content_rejected(self, tmp_path):
        st = RunManifestStore(tmp_path)
        st.put(self._manifest())
        with pytest.raises(ValueError, match="identity collision"):
            st.put(self._manifest(event=b"different events"))

    def test_verify_digests_tamper_detection(self, tmp_path):
        st = RunManifestStore(tmp_path)
        st.put(self._manifest(event=b"original events", final=b"final"))
        ok = st.verify_digests("RUN-t1", b"original events", b"final")
        assert ok == {"event_stream_ok": True, "final_state_ok": True}
        tampered = st.verify_digests("RUN-t1", b"TAMPERED", b"final")
        assert tampered["event_stream_ok"] is False and tampered["final_state_ok"] is True
