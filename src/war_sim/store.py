"""S1: Evidence + run store — persistent, digest-addressed, tamper-evident.

Implements order WAR-SIM-SYSTEM-P0-20260908-v1 stage S1:
- SourceClaim store: additive-only JSONL keyed by claim_id; a claim's status can
  only move forward on the gate ladder (metadata_only -> text_verified ->
  reviewed_claim); downgrades are recorded as new revision entries, never
  rewritten silently (Codex's audit downgrades become visible history).
- Run manifest store: one JSON per run under runs/contracts/<run_id>/ with
  content digests; writing the same manifest twice with identical content is a
  no-op, with different content is a hard error (same spirit as Codex's
  _save_run_payload collision guard, applied to contracts).

No legacy file is rewritten or deleted (additive migration, S0 baseline §4).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from war_sim.contracts import (
    ClaimStatus,
    RunManifest,
    SourceClaim,
    SourceVersion,
    SCHEMA_CONTRACT_VERSION,
)

GATE_ORDER = {ClaimStatus.METADATA_ONLY: 0, ClaimStatus.TEXT_VERIFIED: 1, ClaimStatus.REVIEWED_CLAIM: 2}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class SourceVersionStore:
    """Content-addressed SourceVersion identities (S0-R2).

    - identity = version_id + identity_sha256 over all governed fields.
    - Re-putting identical content is a no-op.
    - Same version_id with DIFFERENT content is rejected (immutable identity).
    - Conflicting versions of a source coexist under distinct version_ids;
      nothing is ever overwritten (evidence retention per hub invariant).
    """

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.file = self.root / "source_versions.jsonl"

    def _read_all(self) -> List[Dict[str, Any]]:
        if not self.file.exists():
            return []
        out = []
        for line in self.file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                out.append(json.loads(line))
        return out

    def put(self, sv: SourceVersion) -> str:
        for entry in self._read_all():
            if entry["version"]["version_id"] == sv.version_id:
                if entry["identity_sha256"] == sv.identity_sha256():
                    return sv.version_id  # identical no-op
                raise ValueError(
                    f"{sv.version_id}: SourceVersion identity conflict - immutable; "
                    "register the changed source as a new version_id, retain both")
        entry = {
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "identity_sha256": sv.identity_sha256(),
            "version": sv.model_dump(),
        }
        with self.file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return sv.version_id

    def get(self, version_id: str) -> Optional[SourceVersion]:
        for entry in self._read_all():
            if entry["version"]["version_id"] == version_id:
                return SourceVersion(**entry["version"])
        return None

    def all_for_title(self, source_title: str) -> List[SourceVersion]:
        return [SourceVersion(**e["version"]) for e in self._read_all()
                if e["version"]["source_title"] == source_title]

    def resolve_claim(self, claim: SourceClaim) -> Optional[SourceVersion]:
        """Scenario/claim trace: resolve a claim to its exact SourceVersion."""
        if claim.source_version_id == "UNKNOWN":
            return None
        return self.get(claim.source_version_id)


class SourceClaimStore:
    """Append-only claim store. Each line: {revision, recorded_at, claim}."""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.file = self.root / "source_claims.jsonl"

    def _read_all(self) -> List[Dict[str, Any]]:
        if not self.file.exists():
            return []
        out = []
        for line in self.file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                out.append(json.loads(line))
        return out

    def latest(self, claim_id: str) -> Optional[SourceClaim]:
        found: Optional[SourceClaim] = None
        for entry in self._read_all():
            if entry["claim"]["claim_id"] == claim_id:
                found = SourceClaim(**entry["claim"])
        return found

    def history(self, claim_id: str) -> List[Dict[str, Any]]:
        return [e for e in self._read_all() if e["claim"]["claim_id"] == claim_id]

    def append(self, claim: SourceClaim, note: str = "") -> int:
        """Add a revision. Gate may only move FORWARD (downgrade = explicit
        revision with note, recorded, still visible in history)."""
        revisions = self.history(claim.claim_id)
        if revisions:
            prev = SourceClaim(**revisions[-1]["claim"])
            if prev.model_dump() == claim.model_dump() and not note:
                return revisions[-1]["revision"]  # identical no-op
            if (GATE_ORDER[claim.status] < GATE_ORDER[prev.status]) and not note:
                raise ValueError(
                    f"{claim.claim_id}: status downgrade {prev.status.value} -> "
                    f"{claim.status.value} requires an explicit note (auditable)")
        revision = (revisions[-1]["revision"] + 1) if revisions else 1
        entry = {
            "revision": revision,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "note": note,
            "claim": claim.model_dump(),
        }
        with self.file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return revision

    def claims_for_overlay(self) -> List[SourceClaim]:
        out = []
        for entry in self._read_all():
            c = SourceClaim(**entry["claim"])
            if c.enters_historical_overlay():
                out.append(c)
        return out


class RunManifestStore:
    """Content-addressed manifest store: runs/contracts/<run_id>/manifest.json."""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, run_id: str) -> Path:
        return self.root / run_id / "manifest.json"

    def put(self, manifest: RunManifest) -> Path:
        path = self._path(manifest.run_id)
        content = json.dumps(manifest.model_dump(), indent=2, ensure_ascii=False)
        if path.exists():
            existing = json.loads(path.read_text(encoding="utf-8"))
            if existing != manifest.model_dump():
                raise ValueError(
                    f"manifest identity collision at {path}: existing content differs; "
                    "use a new run_id or reconcile explicitly")
            return path  # identical no-op
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((content + "\n").encode("utf-8"))
        return path

    def get(self, run_id: str) -> Optional[RunManifest]:
        path = self._path(run_id)
        if not path.exists():
            return None
        return RunManifest(**json.loads(path.read_text(encoding="utf-8")))

    def verify_digests(self, run_id: str, event_stream_bytes: bytes,
                       final_state_bytes: bytes,
                       snapshots_bytes: Optional[bytes] = None,
                       scenario_bytes: Optional[bytes] = None) -> Dict[str, bool]:
        m = self.get(run_id)
        if m is None:
            raise KeyError(run_id)
        res = {
            "event_stream_ok": sha256_bytes(event_stream_bytes) == m.event_stream_sha256,
            "final_state_ok": sha256_bytes(final_state_bytes) == m.final_state_sha256,
        }
        if snapshots_bytes is not None and m.snapshots_sha256 is not None:
            res["snapshots_ok"] = sha256_bytes(snapshots_bytes) == m.snapshots_sha256
        if scenario_bytes is not None:
            res["scenario_ok"] = sha256_bytes(scenario_bytes) == m.scenario_hash
        return res

    def save_run(
        self,
        run_id: str,
        scenario_data: Dict[str, Any],
        events_data: List[Dict[str, Any]],
        final_units_data: List[Dict[str, Any]],
        snapshots_data: Optional[List[Dict[str, Any]]] = None,
        map_version: str = "synthetic-grid-v1",
        model_version: str = "0.2.0",
        rules_version: str = SCHEMA_CONTRACT_VERSION,
        command_log: Optional[List[Any]] = None,
        stochastic_policy: str = "deterministic",
        parent_run_id: Optional[str] = None,
        fork_at_step: Optional[int] = None,
    ) -> tuple[RunManifest, Path]:
        """Save a complete run state with atomic fail-before-mutation semantics (S1-R4)."""
        ev_bytes = json.dumps(events_data, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8") + b"\n"
        st_bytes = json.dumps(final_units_data, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8") + b"\n"
        sc_bytes = json.dumps(scenario_data, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8") + b"\n"
        sn_bytes = (json.dumps(snapshots_data, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8") + b"\n") if snapshots_data is not None else None

        candidate_manifest = RunManifest(
            run_id=run_id,
            scenario_hash=sha256_bytes(sc_bytes),
            map_version=map_version,
            model_version=model_version,
            rules_version=rules_version,
            parent_run_id=parent_run_id,
            fork_at_step=fork_at_step,
            command_log=command_log or [],
            stochastic_policy=stochastic_policy,
            event_stream_sha256=sha256_bytes(ev_bytes),
            final_state_sha256=sha256_bytes(st_bytes),
            snapshots_sha256=sha256_bytes(sn_bytes) if sn_bytes is not None else None,
        )

        run_dir = self.root / run_id
        manifest_path = self._path(run_id)

        # 1. Fail-before-mutation: validate collision against existing manifest before modifying any file
        if manifest_path.exists():
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
            if existing != candidate_manifest.model_dump():
                raise ValueError(
                    f"manifest identity collision at {manifest_path}: existing content differs; "
                    "use a new run_id or reconcile explicitly")
            # Identical candidate -> strict no-op, existing component + manifest bytes unchanged
            return candidate_manifest, manifest_path

        # 2. Stage complete component set in an ephemeral directory
        staging_dir = self.root / f".staging_{run_id}_{uuid.uuid4().hex[:8]}"
        staging_dir.mkdir(parents=True, exist_ok=True)
        try:
            (staging_dir / "events.json").write_bytes(ev_bytes)
            (staging_dir / "final_state.json").write_bytes(st_bytes)
            (staging_dir / "scenario.json").write_bytes(sc_bytes)
            if sn_bytes is not None:
                (staging_dir / "snapshots.json").write_bytes(sn_bytes)

            content = json.dumps(candidate_manifest.model_dump(), indent=2, ensure_ascii=False) + "\n"
            (staging_dir / "manifest.json").write_bytes(content.encode("utf-8"))

            # 3. Atomic publication
            if run_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)
                raise ValueError(f"Run directory {run_dir} already exists without valid manifest")
            staging_dir.rename(run_dir)
        except Exception:
            if staging_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)
            raise

        return candidate_manifest, manifest_path

    def migrate_legacy_run(self, legacy_file: str | Path) -> tuple[RunManifest, Path]:
        """Additive migration: preserve legacy files byte-for-byte; produce canonical RunManifest."""
        p = Path(legacy_file)
        if not p.exists():
            raise FileNotFoundError(f"Legacy run file not found: {p}")
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
        run_id = raw.get("run_id") or p.stem
        scenario = raw.get("scenario", {})
        events = raw.get("events", [])
        final_units = raw.get("final_units", [])
        snapshots = raw.get("unit_snapshots")

        grid = scenario.get("grid") if isinstance(scenario, dict) else None
        map_version = grid.get("map_version", "legacy-grid-v0") if isinstance(grid, dict) else "legacy-unversioned"
        seed = scenario.get("seed", 42) if isinstance(scenario, dict) else 42
        stochastic_policy = f"seeded:{seed}"

        return self.save_run(
            run_id=run_id,
            scenario_data=scenario,
            events_data=events,
            final_units_data=final_units,
            snapshots_data=snapshots,
            map_version=map_version,
            model_version="legacy-v0.1-migrated",
            rules_version=SCHEMA_CONTRACT_VERSION,
            stochastic_policy=stochastic_policy,
        )

    def verify_run(self, run_id: str, fail_closed: bool = True) -> Dict[str, bool]:
        """Tamper detection: verifies component files on disk against sealed manifest."""
        run_dir = self.root / run_id
        manifest_path = self._path(run_id)
        if not manifest_path.exists():
            if fail_closed:
                raise ValueError(f"Run {run_id}: manifest missing at {manifest_path}")
            return {"manifest_ok": False, "all_ok": False}
        m = self.get(run_id)
        if m is None:
            if fail_closed:
                raise ValueError(f"Run {run_id}: failed to parse manifest")
            return {"manifest_ok": False, "all_ok": False}

        ev_path = run_dir / "events.json"
        st_path = run_dir / "final_state.json"
        sc_path = run_dir / "scenario.json"
        sn_path = run_dir / "snapshots.json"

        if not (ev_path.exists() and st_path.exists() and sc_path.exists()):
            if fail_closed:
                raise ValueError(f"Run {run_id}: missing required component files")
            return {"components_exist": False, "all_ok": False}

        ev_ok = sha256_bytes(ev_path.read_bytes()) == m.event_stream_sha256
        st_ok = sha256_bytes(st_path.read_bytes()) == m.final_state_sha256
        sc_ok = sha256_bytes(sc_path.read_bytes()) == m.scenario_hash
        sn_ok = True
        if m.snapshots_sha256 is not None:
            if not sn_path.exists():
                sn_ok = False
            else:
                sn_ok = sha256_bytes(sn_path.read_bytes()) == m.snapshots_sha256

        all_ok = ev_ok and st_ok and sc_ok and sn_ok
        if fail_closed and not all_ok:
            raise ValueError(
                f"Run {run_id} tamper detected! ev={ev_ok}, st={st_ok}, sc={sc_ok}, sn={sn_ok}")
        return {
            "event_stream_ok": ev_ok,
            "final_state_ok": st_ok,
            "scenario_ok": sc_ok,
            "snapshots_ok": sn_ok,
            "all_ok": all_ok,
        }

    def export_package(self, run_id: str) -> Dict[str, Any]:
        """Lossless export of a run and its complete-state identity."""
        run_dir = self.root / run_id
        m = self.get(run_id)
        if m is None:
            raise KeyError(run_id)
        pkg = {
            "package_version": "s1.run_package.v1",
            "manifest": m.model_dump(),
            "scenario": json.loads((run_dir / "scenario.json").read_text(encoding="utf-8")),
            "events": json.loads((run_dir / "events.json").read_text(encoding="utf-8")),
            "final_state": json.loads((run_dir / "final_state.json").read_text(encoding="utf-8")),
        }
        sn_path = run_dir / "snapshots.json"
        if sn_path.exists():
            pkg["snapshots"] = json.loads(sn_path.read_text(encoding="utf-8"))
        return pkg

    def import_package(self, package: Dict[str, Any]) -> tuple[RunManifest, Path]:
        """Import a run package with fail-closed digest verification before saving."""
        manifest_raw = package.get("manifest")
        if not manifest_raw:
            raise ValueError("Import package missing manifest")
        manifest = RunManifest(**manifest_raw)

        sc_bytes = json.dumps(package["scenario"], indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8") + b"\n"
        ev_bytes = json.dumps(package["events"], indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8") + b"\n"
        st_bytes = json.dumps(package["final_state"], indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8") + b"\n"
        sn_bytes = (json.dumps(package["snapshots"], indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8") + b"\n") if package.get("snapshots") is not None else None

        if sha256_bytes(sc_bytes) != manifest.scenario_hash:
            raise ValueError("Package scenario digest mismatch (tamper detected)")
        if sha256_bytes(ev_bytes) != manifest.event_stream_sha256:
            raise ValueError("Package event stream digest mismatch (tamper detected)")
        if sha256_bytes(st_bytes) != manifest.final_state_sha256:
            raise ValueError("Package final state digest mismatch (tamper detected)")
        if manifest.snapshots_sha256 is not None:
            if sn_bytes is None or sha256_bytes(sn_bytes) != manifest.snapshots_sha256:
                raise ValueError("Package snapshots digest mismatch (tamper detected)")

        return self.save_run(
            run_id=manifest.run_id,
            scenario_data=package["scenario"],
            events_data=package["events"],
            final_units_data=package["final_state"],
            snapshots_data=package.get("snapshots"),
            map_version=manifest.map_version,
            model_version=manifest.model_version,
            rules_version=manifest.rules_version,
            command_log=manifest.command_log,
            stochastic_policy=manifest.stochastic_policy,
            parent_run_id=manifest.parent_run_id,
            fork_at_step=manifest.fork_at_step,
        )


def manifest_from_run(run_id: str, scenario_hash: str, map_version: str,
                      model_version: str, rules_version: str,
                      event_stream_bytes: bytes, final_state_bytes: bytes,
                      **extra: Any) -> RunManifest:
    """Convenience: digests computed from the actual bytes being stored."""
    return RunManifest(
        run_id=run_id,
        scenario_hash=scenario_hash,
        map_version=map_version,
        model_version=model_version,
        rules_version=rules_version,
        event_stream_sha256=sha256_bytes(event_stream_bytes),
        final_state_sha256=sha256_bytes(final_state_bytes),
        **extra,
    )


def trace_scenario_sources(
    scenario_claims_used: List[str],
    claim_store: SourceClaimStore,
    version_store: SourceVersionStore,
) -> List[Dict[str, Any]]:
    """Trace scenario claim IDs through exact SourceClaim -> SourceVersion -> locator.

    Preserves UNKNOWN when source data is unresolved; does not infer rights
    or editions from public accessibility.
    """
    traces = []
    for cid in scenario_claims_used:
        claim = claim_store.latest(cid)
        if claim is None:
            traces.append({
                "claim_id": cid,
                "status": "unregistered",
                "source_version_id": "UNKNOWN",
                "locator": "UNKNOWN",
                "rights_status": "unknown",
                "resolved": False,
            })
            continue
        sv = version_store.resolve_claim(claim)
        traces.append({
            "claim_id": cid,
            "status": claim.status.value,
            "source_version_id": claim.source_version_id,
            "locator": claim.locator,
            "original_passage": claim.original_passage or "UNKNOWN",
            "rights_status": sv.rights_status if sv else "unknown",
            "rights_basis": sv.rights_basis if sv else "UNKNOWN",
            "resolved": sv is not None,
        })
    return traces
