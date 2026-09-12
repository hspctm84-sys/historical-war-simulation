"""S1 tests: evidence + run store (append-only gates, tamper evidence, identity)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from war_sim.contracts import ClaimStatus, SourceClaim, SourceVersion
from war_sim.store import (
    RunManifestStore,
    SourceClaimStore,
    SourceVersionStore,
    manifest_from_run,
    sha256_bytes,
    trace_scenario_sources,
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

    def test_save_run_and_verify_run_tamper_detection(self, tmp_path):
        st = RunManifestStore(tmp_path)
        sc = {"scenario_id": "SCN-TEST", "max_steps": 2, "seed": 42}
        ev = [{"step": 1, "event_type": "move"}, {"step": 2, "event_type": "combat"}]
        fu = [{"unit_id": "U1", "personnel_scenario": 100}]
        sn = [{"step": 1, "units": fu}]

        manifest, path = st.save_run(
            run_id="RUN-TEST-001",
            scenario_data=sc,
            events_data=ev,
            final_units_data=fu,
            snapshots_data=sn,
            map_version="synthetic-grid-v1",
        )
        assert path.exists()
        assert st.verify_run("RUN-TEST-001")["all_ok"] is True

        # Tamper 1: modify events.json
        run_dir = tmp_path / "RUN-TEST-001"
        ev_file = run_dir / "events.json"
        ev_file.write_bytes(b"[{\"tampered\": true}]\n")
        with pytest.raises(ValueError, match="tamper detected"):
            st.verify_run("RUN-TEST-001", fail_closed=True)
        res = st.verify_run("RUN-TEST-001", fail_closed=False)
        assert res["event_stream_ok"] is False
        assert res["all_ok"] is False

    def test_migrate_legacy_run_additive(self, tmp_path):
        legacy_file = Path("runs/verified/RUN-SCN-GUJU-1019-BASE-a102422c98e9.json")
        assert legacy_file.exists()
        legacy_orig_bytes = legacy_file.read_bytes()

        st = RunManifestStore(tmp_path)
        manifest, path = st.migrate_legacy_run(legacy_file)

        # 1. Additive check: original legacy file MUST NOT be touched
        assert legacy_file.read_bytes() == legacy_orig_bytes

        # 2. Manifest check
        assert manifest.run_id == "RUN-SCN-GUJU-1019-BASE-a102422c98e9"
        assert path.exists()
        assert st.verify_run(manifest.run_id)["all_ok"] is True

    def test_export_import_package_roundtrip(self, tmp_path):
        st = RunManifestStore(tmp_path)
        sc = {"scenario_id": "SCN-PKG", "max_steps": 1, "seed": 7}
        ev = [{"step": 1, "event_type": "march"}]
        fu = [{"unit_id": "U1", "personnel_scenario": 500}]
        st.save_run(
            run_id="RUN-PKG-001",
            scenario_data=sc,
            events_data=ev,
            final_units_data=fu,
            map_version="synthetic-v1",
        )

        pkg = st.export_package("RUN-PKG-001")
        assert pkg["package_version"] == "s1.run_package.v1"
        assert pkg["manifest"]["run_id"] == "RUN-PKG-001"

        # Import into fresh store
        target_store = RunManifestStore(tmp_path / "imported_contracts")
        m2, p2 = target_store.import_package(pkg)
        assert m2.run_id == "RUN-PKG-001"
        assert target_store.verify_run("RUN-PKG-001")["all_ok"] is True

        # Tampered package import MUST fail closed
        tampered_pkg = dict(pkg)
        tampered_pkg["events"] = [{"tampered": True}]
        with pytest.raises(ValueError, match="mismatch.*tamper detected"):
            target_store.import_package(tampered_pkg)

    def test_migrated_legacy_run_export_import_and_tamper_detection(self, tmp_path):
        """S1-R2: migrated legacy run full lifecycle (migration -> export -> import -> tamper detection)."""
        import hashlib
        legacy_file = Path("runs/verified/RUN-SCN-GUJU-1019-BASE-a102422c98e9.json")
        assert legacy_file.exists()
        pre_legacy_bytes = legacy_file.read_bytes()
        pre_legacy_sha256 = hashlib.sha256(pre_legacy_bytes).hexdigest()

        # 1. Migrate in initial store
        source_store = RunManifestStore(tmp_path / "source_store")
        manifest, path = source_store.migrate_legacy_run(legacy_file)
        run_id = manifest.run_id
        assert run_id == "RUN-SCN-GUJU-1019-BASE-a102422c98e9"
        assert source_store.verify_run(run_id)["all_ok"] is True

        # 2. Export package from migrated run
        pkg = source_store.export_package(run_id)
        assert pkg["package_version"] == "s1.run_package.v1"
        assert pkg["manifest"]["run_id"] == run_id

        # 3. Import package into a completely fresh destination store
        dest_store = RunManifestStore(tmp_path / "dest_store")
        imported_manifest, imported_path = dest_store.import_package(pkg)
        assert imported_manifest.run_id == run_id
        assert imported_path.exists()
        assert dest_store.verify_run(run_id)["all_ok"] is True

        # 4. Equality / identity checks between source and imported manifest
        assert imported_manifest.event_stream_sha256 == manifest.event_stream_sha256
        assert imported_manifest.final_state_sha256 == manifest.final_state_sha256
        assert imported_manifest.scenario_hash == manifest.scenario_hash

        # 5. Mutate one persisted component by one byte -> fail-closed verification
        imported_run_dir = tmp_path / "dest_store" / run_id
        events_file = imported_run_dir / "events.json"
        orig_event_bytes = events_file.read_bytes()
        # Mutate single byte: flip the last character before newline
        mutated_bytes = orig_event_bytes[:-2] + b"X\n"
        events_file.write_bytes(mutated_bytes)

        with pytest.raises(ValueError, match="tamper detected"):
            dest_store.verify_run(run_id, fail_closed=True)
        res = dest_store.verify_run(run_id, fail_closed=False)
        assert res["event_stream_ok"] is False
        assert res["all_ok"] is False

        # 6. Prove original legacy source file remains 100% untouched throughout
        post_legacy_bytes = legacy_file.read_bytes()
        post_legacy_sha256 = hashlib.sha256(post_legacy_bytes).hexdigest()
        assert pre_legacy_sha256 == post_legacy_sha256
        assert pre_legacy_bytes == post_legacy_bytes

    def test_save_run_fail_before_mutation_on_conflict(self, tmp_path):
        """S1-R4: conflicting save_run must fail before mutating any existing component files."""
        st = RunManifestStore(tmp_path)
        sc = {"scenario_id": "SCN-R4", "max_steps": 2, "seed": 42}
        ev = [{"step": 1, "event_type": "move"}]
        fu = [{"unit_id": "U1", "personnel_scenario": 100}]

        manifest, path = st.save_run(
            run_id="RUN-R4-001",
            scenario_data=sc,
            events_data=ev,
            final_units_data=fu,
        )
        assert path.exists()

        # Capture original hashes of all files in run directory
        run_dir = tmp_path / "RUN-R4-001"
        pre_hashes = {f.name: sha256_bytes(f.read_bytes()) for f in run_dir.iterdir() if f.is_file()}

        # Attempt 1: identical save_run -> strict no-op with byte identity preserved
        m_ident, p_ident = st.save_run(
            run_id="RUN-R4-001",
            scenario_data=sc,
            events_data=ev,
            final_units_data=fu,
        )
        assert m_ident.model_dump() == manifest.model_dump()
        post_ident_hashes = {f.name: sha256_bytes(f.read_bytes()) for f in run_dir.iterdir() if f.is_file()}
        assert pre_hashes == post_ident_hashes

        # Attempt 2: conflicting save_run with mutated events -> MUST fail before mutation
        ev_conflict = [{"step": 1, "event_type": "CONFLICTING_ACTION"}]
        with pytest.raises(ValueError, match="manifest identity collision"):
            st.save_run(
                run_id="RUN-R4-001",
                scenario_data=sc,
                events_data=ev_conflict,
                final_units_data=fu,
            )

        # Assert every pre-existing component + manifest remains 100% byte-identical
        post_conflict_hashes = {f.name: sha256_bytes(f.read_bytes()) for f in run_dir.iterdir() if f.is_file()}
        assert pre_hashes == post_conflict_hashes
        assert st.verify_run("RUN-R4-001")["all_ok"] is True

    def test_import_package_fail_before_mutation_on_conflict(self, tmp_path):
        """S1-R4: conflicting import_package must fail before mutating an existing run."""
        st = RunManifestStore(tmp_path)
        sc = {"scenario_id": "SCN-IMP-R4", "max_steps": 1, "seed": 1}
        ev = [{"step": 1, "event_type": "stand"}]
        fu = [{"unit_id": "U1", "personnel_scenario": 200}]
        st.save_run(run_id="RUN-IMP-001", scenario_data=sc, events_data=ev, final_units_data=fu)

        run_dir = tmp_path / "RUN-IMP-001"
        pre_hashes = {f.name: sha256_bytes(f.read_bytes()) for f in run_dir.iterdir() if f.is_file()}

        # Build a valid package for a DIFFERENT run content under the SAME run_id
        pkg_conflict_store = RunManifestStore(tmp_path / "scratch_store")
        ev_conflict = [{"step": 1, "event_type": "CONFLICT_IMPORT"}]
        pkg_conflict_store.save_run(run_id="RUN-IMP-001", scenario_data=sc, events_data=ev_conflict, final_units_data=fu)
        conflict_pkg = pkg_conflict_store.export_package("RUN-IMP-001")

        # Import into original store: MUST fail before mutation
        with pytest.raises(ValueError, match="manifest identity collision"):
            st.import_package(conflict_pkg)

        post_hashes = {f.name: sha256_bytes(f.read_bytes()) for f in run_dir.iterdir() if f.is_file()}
        assert pre_hashes == post_hashes
        assert st.verify_run("RUN-IMP-001")["all_ok"] is True

    def test_migrate_legacy_run_fail_before_mutation_on_conflict(self, tmp_path):
        """S1-R4: conflicting legacy migration must fail before mutating pre-existing run."""
        legacy_file = Path("runs/verified/RUN-SCN-GUJU-1019-BASE-a102422c98e9.json")
        st = RunManifestStore(tmp_path)
        run_id = "RUN-SCN-GUJU-1019-BASE-a102422c98e9"

        # Pre-seed run_id with conflicting data
        sc_conflict = {"scenario_id": "SCN-FAKE", "max_steps": 1}
        st.save_run(run_id=run_id, scenario_data=sc_conflict, events_data=[], final_units_data=[])

        run_dir = tmp_path / run_id
        pre_dest_hashes = {f.name: sha256_bytes(f.read_bytes()) for f in run_dir.iterdir() if f.is_file()}
        pre_legacy_bytes = legacy_file.read_bytes()

        # Migrate legacy run with colliding run_id
        with pytest.raises(ValueError, match="manifest identity collision"):
            st.migrate_legacy_run(legacy_file)

        # Check destination run directory and source legacy file remain completely untouched
        post_dest_hashes = {f.name: sha256_bytes(f.read_bytes()) for f in run_dir.iterdir() if f.is_file()}
        assert pre_dest_hashes == post_dest_hashes
        assert legacy_file.read_bytes() == pre_legacy_bytes

    def test_injected_mid_write_failure_leaves_no_partial_run(self, tmp_path, monkeypatch):
        """S1-R4: failure during staging leaves no accepted partial canonical run."""
        st = RunManifestStore(tmp_path)
        run_id = "RUN-FAIL-STAGING"
        run_dir = tmp_path / run_id

        # Injected failure on writing scenario.json inside staging
        orig_write_bytes = Path.write_bytes
        def mock_write_bytes(self, data):
            if "scenario.json" in str(self):
                raise OSError("Injected disk failure during scenario write")
            return orig_write_bytes(self, data)

        monkeypatch.setattr(Path, "write_bytes", mock_write_bytes)

        sc = {"scenario_id": "SCN-FAIL"}
        with pytest.raises(OSError, match="Injected disk failure"):
            st.save_run(run_id=run_id, scenario_data=sc, events_data=[], final_units_data=[])

        # Assert no partial run directory or manifest was published
        assert not run_dir.exists()
        assert st.get(run_id) is None
        # Assert no staging directories leaked
        staging_dirs = list(tmp_path.glob(".staging_*"))
        assert len(staging_dirs) == 0



class TestSourceVersionStoreAndTrace:
    def test_source_version_identity_and_coexistence(self, tmp_path):
        st = SourceVersionStore(tmp_path)
        sv1 = SourceVersion(
            version_id="SV-GORYEOSA-GWANGJONG-1",
            source_title="고려사",
            edition="1451 정인지 본",
            rights_status="project_owned",
            rights_basis="synthetic benchmark data authored for project",
        )
        vid1 = st.put(sv1)
        assert vid1 == "SV-GORYEOSA-GWANGJONG-1"

        # Identical put is a no-op
        assert st.put(sv1) == "SV-GORYEOSA-GWANGJONG-1"

        # Conflicting content under SAME version_id is rejected (immutable)
        sv1_changed = SourceVersion(
            version_id="SV-GORYEOSA-GWANGJONG-1",
            source_title="고려사",
            edition="1909 조선고서간행회 본",
            rights_status="project_owned",
            rights_basis="synthetic benchmark data authored for project",
        )
        with pytest.raises(ValueError, match="identity conflict - immutable"):
            st.put(sv1_changed)

        # Conflicting editions coexist cleanly under DISTINCT version_ids
        sv2 = SourceVersion(
            version_id="SV-GORYEOSA-GWANGJONG-2",
            source_title="고려사",
            edition="1909 조선고서간행회 본",
            rights_status="project_owned",
            rights_basis="synthetic benchmark data authored for project",
        )
        vid2 = st.put(sv2)
        assert vid2 == "SV-GORYEOSA-GWANGJONG-2"
        all_editions = st.all_for_title("고려사")
        assert len(all_editions) == 2

    def test_trace_scenario_sources_preserves_unknown(self, tmp_path):
        v_store = SourceVersionStore(tmp_path)
        c_store = SourceClaimStore(tmp_path)

        sv = SourceVersion(
            version_id="SV-GORYEOSA-001",
            source_title="고려사절요",
            edition="UNKNOWN",
            rights_status="unknown",
        )
        v_store.put(sv)

        claim1 = SourceClaim(
            claim_id="C-GUJU-01",
            status="reviewed_claim",
            source_version_id="SV-GORYEOSA-001",
            locator="권12 현종 10년 2월",
            original_passage="강감찬 등 거란군 대파",
        )
        c_store.append(claim1)

        traces = trace_scenario_sources(["C-GUJU-01", "C-UNREGISTERED"], c_store, v_store)
        assert len(traces) == 2

        t1 = traces[0]
        assert t1["claim_id"] == "C-GUJU-01"
        assert t1["rights_status"] == "unknown"
        assert t1["resolved"] is True

        t2 = traces[1]
        assert t2["claim_id"] == "C-UNREGISTERED"
        assert t2["status"] == "unregistered"
        assert t2["source_version_id"] == "UNKNOWN"
        assert t2["resolved"] is False

