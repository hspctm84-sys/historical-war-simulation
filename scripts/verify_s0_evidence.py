"""S0-R1 verifier: prove governed blobs match the sealed manifest.

Exit codes:
  0  all governed blobs byte-identical to manifest (evidence bound to this tree)
  1  verification FAILED (tampered / stale / missing / extra governed file)

Checks:
  - every manifest-listed blob exists and hashes equal (tamper + missing)
  - every governed file present on disk is listed in the manifest (extra/untracked)
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts.build_s0_evidence import GOVERNED_FILES, SCHEMA_DIR  # noqa: E402


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def verify(manifest_path: Path | None = None) -> list[str]:
    """Return list of failures (empty = pass)."""
    mp = manifest_path or (REPO / SCHEMA_DIR / "manifest.json")
    if not mp.exists():
        return [f"manifest missing: {mp}"]
    manifest = json.loads(mp.read_text(encoding="utf-8"))
    blobs = manifest.get("blobs", {})
    failures: list[str] = []

    # listed -> must exist and match
    for rel, want in blobs.items():
        p = REPO / rel
        if not p.exists():
            failures.append(f"missing governed file: {rel}")
            continue
        got = sha256_file(p)
        if got != want:
            failures.append(f"blob mismatch (tamper/stale): {rel}")

    # on-disk governed set -> must be listed (extra detection)
    on_disk = {rel for rel in GOVERNED_FILES if (REPO / rel).exists()}
    on_disk |= {f"{SCHEMA_DIR}/{p.name}" for p in (REPO / SCHEMA_DIR).glob("*.schema.json")}
    for rel in sorted(on_disk - set(blobs)):
        failures.append(f"untracked governed file (extra): {rel}")
    return failures


def main() -> int:
    failures = verify()
    if failures:
        for f in failures:
            print(f"FAIL: {f}", file=sys.stderr)
        return 1
    manifest = json.loads((REPO / SCHEMA_DIR / "manifest.json").read_text(encoding="utf-8"))
    print(f"OK: {len(manifest['blobs'])} governed blobs verified against sealed manifest")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
