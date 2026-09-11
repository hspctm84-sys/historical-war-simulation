"""S0-R1B verifier: governed-blob evidence bound to an exact Git commit.

Two modes:
  filesystem (default)  — hash governed files from the working tree; detects
                          tamper/stale/missing/extra against the sealed manifest.
  --commit <sha>        — read governed bytes from that exact commit's Git
                          object store (git show). A dirty working tree has NO
                          effect: the evidence binds the committed bytes.

Manifest invariant (S0-R1B): the manifest binds sha256 of governed blobs and a
governed_content_tree_sha256 (canonical digest of the blob map itself); it never
records its own commit. The gate receipt on the hub records the final commit,
and --commit verification proves governed bytes are identical there.

Exit 0 = bound; exit 1 = FAIL (tamper / stale / missing / extra / wrong commit).
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts.build_s0_evidence import GOVERNED_FILES, SCHEMA_DIR  # noqa: E402


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def governed_content_tree_sha256(blobs: dict) -> str:
    canonical = json.dumps(blobs, sort_keys=True, ensure_ascii=False)
    return sha256_bytes(canonical.encode("utf-8"))


def _git_bytes(repo: Path, commit: str, rel: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(repo), "show", f"{commit}:{rel}"],
        capture_output=True, check=True).stdout


def verify(manifest_path: Path | None = None, repo_root: Path = REPO,
           commit: str | None = None) -> list[str]:
    """Return list of failures (empty = bound)."""
    if commit and manifest_path is None:
        proc = subprocess.run(["git", "-C", str(repo_root), "show", f"{commit}:{SCHEMA_DIR}/manifest.json"],
                              capture_output=True)
        if proc.returncode != 0:
            return [f"manifest missing @ commit {commit}"]
        manifest = json.loads(proc.stdout.decode("utf-8"))
    else:
        mp = manifest_path or (repo_root / SCHEMA_DIR / "manifest.json")
        if not mp.exists():
            return [f"manifest missing: {mp}"]
        manifest = json.loads(mp.read_text(encoding="utf-8"))
    blobs = manifest.get("blobs", {})
    failures: list[str] = []

    # manifest self-integrity: blob map matches its sealed content-tree digest
    sealed_tree = manifest.get("governed_content_tree_sha256")
    if not sealed_tree or sealed_tree != governed_content_tree_sha256(blobs):
        failures.append("manifest governed_content_tree_sha256 mismatch (blob list tampered)")

    # resolve governed bytes: from git object store (--commit) or working tree
    def read_bytes(rel: str) -> bytes | None:
        if commit:
            proc = subprocess.run(["git", "-C", str(repo_root), "show", f"{commit}:{rel}"],
                                  capture_output=True)
            return proc.stdout if proc.returncode == 0 else None
        p = repo_root / rel
        return p.read_bytes() if p.exists() else None

    for rel, want in blobs.items():
        data = read_bytes(rel)
        if data is None:
            failures.append(f"missing governed file: {rel}"
                            + (f" @ commit {commit}" if commit else ""))
            continue
        if sha256_bytes(data) != want:
            failures.append(f"blob mismatch (tamper/stale): {rel}"
                            + (f" @ commit {commit}" if commit else ""))

    # extra governed files not covered by the manifest
    if not commit:
        on_disk = {rel for rel in GOVERNED_FILES if (repo_root / rel).exists()}
        on_disk |= {f"{SCHEMA_DIR}/{p.name}" for p in (repo_root / SCHEMA_DIR).glob("*.schema.json")}
        for rel in sorted(on_disk - set(blobs)):
            failures.append(f"untracked governed file (extra): {rel}")
    else:
        proc = subprocess.run(["git", "-C", str(repo_root), "ls-tree", "-r", "--name-only", commit],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode == 0:
            in_commit = set(proc.stdout.splitlines())
            gov_in_commit = {rel for rel in GOVERNED_FILES if rel in in_commit}
            gov_in_commit |= {rel for rel in in_commit if rel.startswith(f"{SCHEMA_DIR}/") and rel.endswith(".schema.json")}
            for rel in sorted(gov_in_commit - set(blobs)):
                failures.append(f"untracked governed file (extra) @ commit {commit}: {rel}")
    return failures


def main() -> int:
    commit = None
    args = sys.argv[1:]
    if "--commit" in args:
        commit = args[args.index("--commit") + 1]
    failures = verify(commit=commit)
    if failures:
        for f in failures:
            print(f"FAIL: {f}", file=sys.stderr)
        return 1
    mode = f"commit {commit}" if commit else "working tree"
    print(f"OK: governed blobs verified against sealed manifest ({mode})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
