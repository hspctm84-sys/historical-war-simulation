"""S0-R1 tests: evidence manifest binding + verifier failure modes."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from scripts.build_s0_evidence import build_manifest, governed_blob_map
from scripts.verify_s0_evidence import verify


def _write_manifest(tmp_path: Path, manifest: dict) -> Path:
    p = tmp_path / "manifest.json"
    p.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return p


class TestEvidenceVerifier:
    def test_clean_blobs_pass(self, tmp_path):
        mp = _write_manifest(tmp_path, build_manifest())
        assert verify(mp) == []

    def test_tampered_blob_fails(self, tmp_path):
        m = build_manifest()
        first = sorted(m["blobs"])[0]
        m["blobs"][first] = "0" * 64  # bytes changed after sealing
        failures = verify(_write_manifest(tmp_path, m))
        assert any("blob mismatch" in f for f in failures)

    def test_stale_manifest_from_predecessor_fails(self, tmp_path):
        """A manifest measured on an older tree fails once governed bytes change.

        Simulated exactly as the predecessor case: recorded hash != current bytes.
        """
        m = build_manifest()
        target = "src/war_sim/contracts.py"
        m["blobs"][target] = "f" * 64  # predecessor-era hash
        failures = verify(_write_manifest(tmp_path, m))
        assert any(target in f and "blob mismatch" in f for f in failures)

    def test_missing_governed_file_fails(self, tmp_path):
        m = build_manifest()
        m["blobs"]["src/war_sim/does_not_exist.py"] = "a" * 64
        failures = verify(_write_manifest(tmp_path, m))
        assert any("missing governed file" in f for f in failures)

    def test_extra_untracked_governed_schema_fails(self, tmp_path):
        m = build_manifest()
        m["blobs"].pop("src/war_sim/store.py")  # sealed manifest omits a governed file on disk
        failures = verify(_write_manifest(tmp_path, m))
        assert any("untracked governed file" in f for f in failures)

    def test_no_self_reference_in_binding(self):
        """The manifest binds blobs + measured tree; it never claims its own commit."""
        m = build_manifest()
        assert "commit" not in m, "self-referential commit binding is forbidden"
        assert "measured_tree" in m and "invariant" in m
        assert all(p != "contracts/schemas/manifest.json" for p in m["blobs"]), \
            "manifest must not govern itself"

    def test_manifest_seals_current_repo_state(self):
        m = build_manifest()
        assert m["blobs"] == governed_blob_map()

    def test_tampered_content_tree_sha256_fails(self, tmp_path):
        m = build_manifest()
        m["governed_content_tree_sha256"] = "0" * 64
        failures = verify(_write_manifest(tmp_path, m))
        assert any("governed_content_tree_sha256 mismatch" in f for f in failures)

    def test_missing_content_tree_sha256_fails(self, tmp_path):
        m = build_manifest()
        m.pop("governed_content_tree_sha256", None)
        failures = verify(_write_manifest(tmp_path, m))
        assert any("governed_content_tree_sha256 mismatch" in f for f in failures)

    def test_commit_mode_fails_on_predecessor_commit(self):
        # Predecessor commit f118df2 had different governed files/hashes
        failures = verify(commit="f118df2")
        assert len(failures) > 0

    def test_commit_mode_fails_on_invalid_commit(self):
        failures = verify(commit="0000000000000000000000000000000000000000")
        assert any("manifest missing" in f or "missing governed file" in f for f in failures)
