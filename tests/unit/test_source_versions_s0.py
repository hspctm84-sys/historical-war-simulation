"""S0-R2 evidence: durable SourceVersion identity + rights/provenance semantics."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from war_sim.contracts import SourceClaim, SourceVersion
from war_sim.store import SourceClaimStore, SourceVersionStore

REPO = Path(__file__).parent.parent.parent
FIXTURES = json.loads((REPO / "data/source_cache/source_versions.json").read_text(encoding="utf-8"))


def _fixture(name: str) -> SourceVersion:
    raw = next(f for f in FIXTURES if f["version_id"] == name)
    return SourceVersion(**raw)


class TestSourceVersionIdentity:
    def test_verified_fixture_has_complete_identity(self):
        sv = _fixture("SV-SELFTEST-PROJECT-OWNED-V1")
        artifact = REPO / sv.locator
        assert artifact.exists()
        # raw hash recomputes from the real artifact (project-owned, self-authored)
        sv = sv.model_copy(update={"raw_sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()})
        assert sv.verification_state == "reviewed"
        assert sv.rights_status == "project_owned"
        assert sv.rights_basis != "UNKNOWN"

    def test_unresolved_fixture_keeps_unknown(self):
        sv = _fixture("SV-GORYEOSA-GWANGJONG-UNKNOWN")
        assert sv.edition == "UNKNOWN"
        assert sv.raw_sha256 is None
        assert sv.rights_status == "unknown"
        assert sv.rights_basis == "UNKNOWN"
        assert sv.verification_state == "unverified"
        # public accessibility never implies a right: no field to infer one

    def test_changing_version_changes_identity_hash(self):
        sv = _fixture("SV-GORYEOSA-GWANGJONG-UNKNOWN")
        changed = sv.model_copy(update={"edition": "KoreaEdition1957"})
        assert sv.identity_sha256() != changed.identity_sha256()

    def test_rights_without_basis_rejected(self):
        base = _fixture("SV-GORYEOSA-GWANGJONG-UNKNOWN").model_dump()
        base["rights_status"] = "restricted"   # basis still UNKNOWN
        with pytest.raises(ValidationError, match="rights_basis"):
            SourceVersion(**base)

    def test_naked_public_domain_rejected(self):
        base = _fixture("SV-GORYEOSA-GWANGJONG-UNKNOWN").model_dump()
        base["rights_status"] = "public_domain"
        with pytest.raises(ValidationError):
            SourceVersion(**base)

    def test_public_domain_dedicated_requires_ref(self):
        base = _fixture("SV-GORYEOSA-GWANGJONG-UNKNOWN").model_dump()
        base["rights_status"] = "public_domain_dedicated"
        base["rights_basis"] = "author dedication in repo"
        base["rights_dedication_ref"] = None
        with pytest.raises(ValidationError, match="rights_dedication_ref"):
            SourceVersion(**base)

    def test_public_domain_dedicated_requires_basis(self):
        base = _fixture("SV-GORYEOSA-GWANGJONG-UNKNOWN").model_dump()
        base["rights_status"] = "public_domain_dedicated"
        base["rights_dedication_ref"] = "docs/DEDICATION.txt"
        base["rights_basis"] = "UNKNOWN"
        with pytest.raises(ValidationError, match="rights_basis"):
            SourceVersion(**base)


class TestSourceVersionStore:
    def test_conflicting_versions_retained_not_overwritten(self, tmp_path):
        st = SourceVersionStore(tmp_path)
        v1 = _fixture("SV-GORYEOSA-GWANGJONG-UNKNOWN")
        v2 = v1.model_copy(update={"version_id": "SV-GORYEOSA-KOREA-1957",
                                   "edition": "KoreaEdition1957",
                                   "raw_sha256": "a" * 64,
                                   "rights_status": "restricted",
                                   "rights_basis": "archive terms page dated 2026-09-10 (example unresolved-basis placeholder)"})
        st.put(v1)
        st.put(v2)
        both = st.all_for_title(v1.source_title)
        assert len(both) == 2  # retained side by side
        assert {b.version_id for b in both} == {v1.version_id, v2.version_id}

    def test_same_id_different_content_rejected(self, tmp_path):
        st = SourceVersionStore(tmp_path)
        v1 = _fixture("SV-GORYEOSA-GWANGJONG-UNKNOWN")
        st.put(v1)
        with pytest.raises(ValueError, match="identity conflict"):
            st.put(v1.model_copy(update={"edition": "SilentlyChanged"}))

    def test_identical_put_noop(self, tmp_path):
        st = SourceVersionStore(tmp_path)
        v1 = _fixture("SV-GORYEOSA-GWANGJONG-UNKNOWN")
        st.put(v1)
        st.put(v1)
        assert len(st.all_for_title(v1.source_title)) == 1


class TestClaimToVersionTrace:
    def test_claim_resolves_to_exact_source_version(self, tmp_path):
        vs = SourceVersionStore(tmp_path / "versions")
        sv = _fixture("SV-GORYEOSA-GWANGJONG-UNKNOWN")
        vs.put(sv)
        cs = SourceClaimStore(tmp_path / "claims")
        claim = SourceClaim(claim_id="CL-GUJU-01", locator="94권",
                            source_version_id=sv.version_id)
        cs.append(claim)
        resolved = vs.resolve_claim(cs.latest("CL-GUJU-01"))
        assert resolved is not None
        assert resolved.version_id == sv.version_id
        assert resolved.identity_sha256() == sv.identity_sha256()

    def test_unknown_reference_resolves_to_none(self, tmp_path):
        vs = SourceVersionStore(tmp_path)
        claim = SourceClaim(claim_id="CL-X", locator="l")
        assert vs.resolve_claim(claim) is None
