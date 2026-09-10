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
        path.write_text(content, encoding="utf-8")
        return path

    def get(self, run_id: str) -> Optional[RunManifest]:
        path = self._path(run_id)
        if not path.exists():
            return None
        return RunManifest(**json.loads(path.read_text(encoding="utf-8")))

    def verify_digests(self, run_id: str, event_stream_bytes: bytes,
                       final_state_bytes: bytes) -> Dict[str, bool]:
        m = self.get(run_id)
        if m is None:
            raise KeyError(run_id)
        return {
            "event_stream_ok": sha256_bytes(event_stream_bytes) == m.event_stream_sha256,
            "final_state_ok": sha256_bytes(final_state_bytes) == m.final_state_sha256,
        }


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
