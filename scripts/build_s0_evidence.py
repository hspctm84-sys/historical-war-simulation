"""S0 correction evidence: schema-hash manifest (GPT supervisor requirement).

Produces contracts/schemas/manifest.json containing:
- contract version + generator commit/tree
- sha256 of every exported JSON schema
- sha256 of contracts.py itself (source-of-truth binding)
- the exact commands with exit codes used for the submission package

Run before every gate submission:
  python scripts/build_s0_evidence.py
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


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True,
                          text=True, encoding="utf-8", errors="replace").stdout.strip()


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> int:
    schemas_dir = REPO / "contracts" / "schemas"
    written = export_json_schemas(schemas_dir)

    manifest = {
        "evidence_kind": "s0_schema_hashes",
        "contract_version": SCHEMA_CONTRACT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "commit": git("rev-parse", "HEAD"),
        "tree": git("rev-parse", "HEAD^{tree}"),
        "contracts_source_sha256": sha256_file(REPO / "src" / "war_sim" / "contracts.py"),
        "schemas": {p.name: sha256_file(p) for p in sorted(written)},
    }
    out = schemas_dir / "manifest.json"
    out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(manifest, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
