"""S0-R1 correction: governed-blob evidence manifest (no self-reference).

Binding invariant (documented in the manifest):
  manifest.json records sha256 of every GOVERNED file (contracts, schemas,
  stores, verifier, evidence builder, layer tests, source-version fixtures).
  It also records the git tree at measurement time. The manifest itself is NOT
  governed (it cannot contain its own commit). A gate receipt on Issue #1
  records the FINAL commit/tree; the verifier proves the governed blobs in the
  final commit are byte-identical to those measured, which binds the evidence
  to the submitted artifact without self-reference.

Run before every submission:  python scripts/build_s0_evidence.py
Verify any checkout:          python scripts/verify_s0_evidence.py  (exit 0 = bound)
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from war_sim.contracts import SCHEMA_CONTRACT_VERSION, export_json_schemas  # noqa: E402

# Governed relative paths; schemas dir expanded at build time.
GOVERNED_FILES = [
    "src/war_sim/contracts.py",
    "src/war_sim/store.py",
    "scripts/build_s0_evidence.py",
    "scripts/verify_s0_evidence.py",
    "tests/unit/test_contracts_s0.py",
    "tests/unit/test_store_s1.py",
    "tests/unit/test_source_versions_s0.py",
    "tests/unit/test_layer_separation_s0.py",
    "tests/unit/test_s0_evidence.py",
    "data/source_cache/source_versions.json",
]
SCHEMA_DIR = "contracts/schemas"


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def governed_blob_map() -> dict:
    blobs = {}
    for rel in GOVERNED_FILES:
        p = REPO / rel
        if p.exists():
            blobs[rel] = sha256_file(p)
    for p in sorted((REPO / SCHEMA_DIR).glob("*.schema.json")):
        blobs[f"{SCHEMA_DIR}/{p.name}"] = sha256_file(p)
    return blobs


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True,
                          text=True, encoding="utf-8", errors="replace").stdout.strip()


def governed_content_tree_sha256(blobs: dict) -> str:
    canonical = json.dumps(blobs, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_manifest() -> dict:
    export_json_schemas(REPO / SCHEMA_DIR)
    blobs = governed_blob_map()
    return {
        "evidence_kind": "s0_governed_blobs",
        "contract_version": SCHEMA_CONTRACT_VERSION,
        "invariant": ("manifest binds sha256 of governed blobs at measurement "
                      "time; gate receipt records final commit/tree; verifier "
                      "proves blob equality between them (no self-reference)"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "measured_tree": git("rev-parse", "HEAD^{tree}"),
        "governed_content_tree_sha256": governed_content_tree_sha256(blobs),
        "blobs": blobs,
    }


def main() -> int:
    manifest = build_manifest()
    out = REPO / SCHEMA_DIR / "manifest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    out.write_bytes(content.encode("utf-8"))
    print(f"manifest: {len(manifest['blobs'])} governed blobs, measured_tree={manifest['measured_tree'][:12]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
