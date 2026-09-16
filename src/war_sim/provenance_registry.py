"""Repository-wide provenance resolution for scenario validation.

This module bridges the legacy curated citation fixture and the governed
SourceClaim -> SourceVersion evidence layer.  It is intentionally fail-closed:
only reviewed claims backed by a reviewed SourceVersion are considered
resolvable.  No battle-specific IDs or fallback promotion rules live here.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Set


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def _legacy_source_ids(fixture_path: Path | None) -> Set[str]:
    if fixture_path is None or not fixture_path.exists():
        return set()
    payload = _load_json(fixture_path)
    if not isinstance(payload, list):
        return set()
    return {
        str(item["source_id"])
        for item in payload
        if isinstance(item, dict) and item.get("source_id")
    }


def _governed_claim_ids(payload: Any) -> Set[str]:
    """Return only fully resolvable reviewed claim IDs from one JSON artifact."""
    if not isinstance(payload, dict):
        return set()
    versions = payload.get("source_versions")
    claims = payload.get("claims")
    if not isinstance(versions, list) or not isinstance(claims, list):
        return set()

    reviewed_versions = {
        str(v["version_id"])
        for v in versions
        if isinstance(v, dict)
        and v.get("version_id")
        and v.get("verification_state") == "reviewed"
        and str(v.get("locator", "")).strip()
    }
    resolved: Set[str] = set()
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        claim_id = claim.get("claim_id")
        source_version_id = claim.get("source_version_id")
        if (
            claim_id
            and claim.get("status") == "reviewed_claim"
            and source_version_id in reviewed_versions
            and str(claim.get("locator", "")).strip()
        ):
            resolved.add(str(claim_id))
    return resolved


def collect_resolvable_provenance_ids(
    repo_root: str | Path,
    *,
    legacy_fixture: str | Path | None = None,
    evidence_glob: str = "evidence/**/*.json",
) -> Set[str]:
    """Collect scenario provenance IDs that resolve under repository governance.

    Legacy ``source_id`` entries stay supported for existing scenarios.  New
    evidence resolves through reviewed SourceClaim -> reviewed SourceVersion
    relationships found in governed JSON artifacts.  Invalid/unreviewed files
    are ignored rather than promoted.
    """
    root = Path(repo_root)
    fixture_path = Path(legacy_fixture) if legacy_fixture is not None else None
    known = _legacy_source_ids(fixture_path)
    for path in sorted(root.glob(evidence_glob)):
        known.update(_governed_claim_ids(_load_json(path)))
    return known
