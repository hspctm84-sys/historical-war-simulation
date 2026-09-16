#!/usr/bin/env python3
"""Build durable S6 campaign/public-preparation gate evidence.

This script executes the real synthetic campaign fixture, launches the allowlisted
Guju battle through the one-way bridge, proves a normal PlayableSession command,
and records bounded local-service probes. It never starts public deployment.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from war_sim.campaign import (
    DEFAULT_MAX_ACTIONS,
    MAX_FORMATIONS,
    MAX_IDENTIFIER_LENGTH,
    MAX_LOCATIONS,
    MAX_ROUTES,
    CampaignSession,
)
from war_sim.campaign_server import (
    MAX_ACTIVE_SESSIONS,
    MAX_REQUEST_BODY,
    CampaignApplication,
    SessionRegistry,
    _bounded_identifier,
    build_server,
)
from war_sim.playable import PlayableSession


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _sha256_value(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_tree_sha(repo_root: Path) -> str:
    tree_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD^{tree}"],
        cwd=repo_root,
        text=True,
    ).strip()
    if len(tree_sha) != 40 or any(char not in "0123456789abcdef" for char in tree_sha):
        raise ValueError("invalid git tree SHA")
    return tree_sha


def _http_status(request: urllib.request.Request) -> tuple[int, dict[str, Any]]:
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            payload = json.loads(response.read().decode("utf-8"))
            return int(response.status), payload
    except urllib.error.HTTPError as exc:
        payload = json.loads(exc.read().decode("utf-8"))
        return int(exc.code), payload


def _probe_http_limits(repo_root: Path) -> dict[str, Any]:
    app = CampaignApplication(repo_root=repo_root)
    static_root = repo_root / "viewer" / "campaign"
    server = build_server(app, host="127.0.0.1", port=0, static_root=static_root)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        size_before = len(app.registry)
        oversized = b"x" * (MAX_REQUEST_BODY + 1)
        oversize_request = urllib.request.Request(
            base + "/api/sessions",
            data=oversized,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        oversize_status, oversize_payload = _http_status(oversize_request)
        oversize_preserved = len(app.registry) == size_before

        upload_request = urllib.request.Request(
            base + "/api/upload",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        upload_status, upload_payload = _http_status(upload_request)
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()

    non_loopback_rejected = False
    try:
        build_server(app, host="0.0.0.0", port=0, static_root=static_root)
    except ValueError:
        non_loopback_rejected = True

    return {
        "oversized_request_status": oversize_status,
        "oversized_request_rejected_before_mutation": (
            oversize_status == 400
            and "too large" in str(oversize_payload.get("error", "")).lower()
            and oversize_preserved
        ),
        "upload_endpoint_status": upload_status,
        "upload_endpoint_absent": upload_status == 404 and "unknown api endpoint" in str(upload_payload.get("error", "")).lower(),
        "non_loopback_binding_rejected": non_loopback_rejected,
    }


def _probe_registry_limit(scenario) -> bool:
    registry = SessionRegistry(max_sessions=2)
    registry.create(scenario, "goryeo")
    registry.create(scenario, "goryeo")
    try:
        registry.create(scenario, "goryeo")
    except ValueError:
        return len(registry) == 2
    return False


def _probe_action_limit(scenario) -> bool:
    session = CampaignSession(scenario, "goryeo", max_actions=DEFAULT_MAX_ACTIONS)
    for _ in range(DEFAULT_MAX_ACTIONS):
        session.resupply("S6-GORYEO-FORMATION")
    identity_at_limit = session.state()["state_identity"]
    try:
        session.resupply("S6-GORYEO-FORMATION")
    except ValueError:
        return (
            len(session.action_log) == DEFAULT_MAX_ACTIONS
            and session.state()["state_identity"] == identity_at_limit
        )
    return False


def _probe_identifier_limit() -> bool:
    try:
        _bounded_identifier("x" * (MAX_IDENTIFIER_LENGTH + 1), "probe")
    except ValueError:
        return True
    return False


def _load_browser_review(path: Path, *, head_sha: str, out: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("stage") != "S6" or raw.get("passed") is not True:
        raise ValueError("browser review is not a passing S6 receipt")
    if raw.get("head_sha") != head_sha:
        raise ValueError("browser review HEAD does not match gate HEAD")
    if raw.get("session_ids_distinct") is not True or raw.get("second_session_identity_unchanged") is not True:
        raise ValueError("browser review does not prove session isolation")
    if raw.get("synthetic_label_visible") is not True or raw.get("battle_epistemic_label_visible") is not True:
        raise ValueError("browser review is missing epistemic labels")

    digest = _sha256_file(path)
    destination = out / "browser_review.json"
    try:
        same_file = path.resolve() == destination.resolve()
    except FileNotFoundError:
        same_file = False
    if not same_file:
        shutil.copy2(path, destination)

    copied_screenshots: list[str] = []
    for name in raw.get("screenshots", []):
        source = path.parent / str(name)
        if source.is_file():
            target = out / source.name
            try:
                same_screen = source.resolve() == target.resolve()
            except FileNotFoundError:
                same_screen = False
            if not same_screen:
                shutil.copy2(source, target)
            copied_screenshots.append(source.name)

    return {
        "path": destination.name,
        "sha256": digest,
        "passed": True,
        "head_sha": raw["head_sha"],
        "session_ids_distinct": True,
        "second_session_identity_unchanged": True,
        "synthetic_label_visible": raw.get("synthetic_label_visible") is True,
        "battle_epistemic_label_visible": raw.get("battle_epistemic_label_visible") is True,
        "bridge_supply_visible": raw.get("bridge_supply_visible") is True,
        "authoritative_battle_command": raw.get("authoritative_battle_command"),
        "battle_step": raw.get("battle_step"),
        "screenshots": copied_screenshots,
    }


def build(repo_root: Path, out: Path, browser_receipt_path: Path) -> dict[str, Any]:
    repo_root = repo_root.resolve()
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    head_sha = os.environ.get("GITHUB_SHA", "UNKNOWN")
    tree_sha = _git_tree_sha(repo_root)

    fixture_path = repo_root / "campaigns" / "synthetic_s6_validation" / "campaign.json"
    if not fixture_path.is_file():
        raise FileNotFoundError(f"missing S6 fixture: {fixture_path}")

    app = CampaignApplication(repo_root=repo_root)
    scenario = app._load_campaign("synthetic-s6")
    if scenario.evidence_class != "synthetic_validation":
        raise ValueError("S6 fixture must remain synthetic_validation")
    if not all(
        (
            len(scenario.locations) <= MAX_LOCATIONS,
            len(scenario.routes) <= MAX_ROUTES,
            len(scenario.formations) <= MAX_FORMATIONS,
        )
    ):
        raise ValueError("S6 fixture exceeds campaign object limits")

    created_a = app.create_session("synthetic-s6", "goryeo")
    created_b = app.create_session("synthetic-s6", "goryeo")
    sid_a = created_a["session_id"]
    sid_b = created_b["session_id"]
    if sid_a == sid_b:
        raise ValueError("session IDs are not isolated")

    initial_a = app.campaign_state(sid_a)
    initial_b = app.campaign_state(sid_b)
    initial_a_identity = initial_a["state_identity"]
    initial_b_identity = initial_b["state_identity"]

    invalid_preserved = False
    try:
        app.campaign_action(
            sid_a,
            "move",
            "S6-GORYEO-FORMATION",
            destination="GUJU-ANCHOR",
        )
    except ValueError:
        invalid_preserved = app.campaign_state(sid_a)["state_identity"] == initial_a_identity

    app.campaign_action(sid_a, "resupply", "S6-GORYEO-FORMATION")
    app.campaign_action(
        sid_a,
        "move",
        "S6-GORYEO-FORMATION",
        destination="STAGING",
    )
    app.campaign_action(
        sid_a,
        "move",
        "S6-GORYEO-FORMATION",
        destination="GUJU-ANCHOR",
    )
    final_campaign = app.campaign_state(sid_a)
    final_a_identity = final_campaign["state_identity"]

    canonical_before = app._load_battle("guju")
    canonical_before_sha = _sha256_value(canonical_before.model_dump())
    launch = app.launch_battle(sid_a, "S6-GORYEO-FORMATION", "guju")
    bridge_receipt = launch["bridge_receipt"]

    canonical_after = app._load_battle("guju")
    canonical_after_sha = _sha256_value(canonical_after.model_dump())
    canonical_unchanged = canonical_before_sha == canonical_after_sha

    command = app.battle_command(sid_a, "UNIT-GORYEO-CAV-KIM", "hold")
    advanced = app.battle_advance(sid_a, 1)
    authoritative_battle_validation = (
        command["command"]["validation_result"] == "valid"
        and advanced["current_step"] == 1
        and len(advanced["state_identity"]) == 64
    )

    final_b = app.campaign_state(sid_b)
    bundle_b = app.registry.require(sid_b)
    session_isolation = (
        final_b["state_identity"] == initial_b_identity
        and bundle_b.battle is None
        and bundle_b.bridge_receipt is None
    )

    http_probes = _probe_http_limits(repo_root)
    registry_limit_rejected = _probe_registry_limit(scenario)
    action_limit_rejected = _probe_action_limit(scenario)
    identifier_limit_rejected = _probe_identifier_limit()

    browser_review = _load_browser_review(browser_receipt_path.resolve(), head_sha=head_sha, out=out)

    campaign_battle_responsibilities_separate = (
        not hasattr(CampaignSession, "issue_command")
        and isinstance(app.registry.require(sid_a).battle, PlayableSession)
    )

    limits = {
        "request_body_max_bytes": MAX_REQUEST_BODY,
        "max_active_sessions": MAX_ACTIVE_SESSIONS,
        "max_locations": MAX_LOCATIONS,
        "max_routes": MAX_ROUTES,
        "max_formations": MAX_FORMATIONS,
        "max_campaign_actions": DEFAULT_MAX_ACTIONS,
        "max_identifier_length": MAX_IDENTIFIER_LENGTH,
        "upload_endpoint_enabled": False,
        "loopback_only": True,
    }
    resource_limit_checks = {
        **http_probes,
        "registry_capacity_rejected_without_eviction": registry_limit_rejected,
        "campaign_action_cap_rejected_without_mutation": action_limit_rejected,
        "identifier_overflow_rejected": identifier_limit_rejected,
    }
    if not all(
        (
            http_probes["oversized_request_rejected_before_mutation"],
            http_probes["upload_endpoint_absent"],
            http_probes["non_loopback_binding_rejected"],
            registry_limit_rejected,
            action_limit_rejected,
            identifier_limit_rejected,
        )
    ):
        raise ValueError("one or more S6 resource-limit probes failed")

    receipt: dict[str, Any] = {
        "stage": "S6",
        "head_sha": head_sha,
        "tree_sha": tree_sha,
        "campaign_id": scenario.campaign_id,
        "campaign_version": scenario.campaign_version,
        "evidence_class": scenario.evidence_class,
        "fixture_sha256": _sha256_file(fixture_path),
        "synthetic_campaign_not_historical": "not historical" in scenario.notes.lower(),
        "campaign_battle_responsibilities_separate": campaign_battle_responsibilities_separate,
        "authoritative_battle_validation": authoritative_battle_validation,
        "invalid_action_preserves_state": invalid_preserved,
        "initial_campaign_identity": initial_a_identity,
        "final_campaign_identity": final_a_identity,
        "isolated_session_identity_before": initial_b_identity,
        "isolated_session_identity_after": final_b["state_identity"],
        "session_isolation": session_isolation,
        "canonical_battle_sha256_before": canonical_before_sha,
        "canonical_battle_sha256_after": canonical_after_sha,
        "canonical_battle_unchanged": canonical_unchanged,
        "bridge_receipt": bridge_receipt,
        "battle_state_identity_after_step_1": advanced["state_identity"],
        "limits": limits,
        "resource_limit_checks": resource_limit_checks,
        "browser_review": browser_review,
        "public_phase": "A-local-preparation-only",
        "public_deployment_started": False,
        "public_release_approved": False,
    }

    if not all(
        (
            campaign_battle_responsibilities_separate,
            authoritative_battle_validation,
            invalid_preserved,
            session_isolation,
            canonical_unchanged,
            receipt["synthetic_campaign_not_historical"],
        )
    ):
        raise ValueError("S6 core gate conditions are not all satisfied")

    (out / "bridge_receipt.json").write_text(
        json.dumps(bridge_receipt, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (out / "resource_limit_checks.json").write_text(
        json.dumps(resource_limit_checks, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    receipt["gate_receipt_sha256"] = _sha256_value(receipt)
    (out / "gate_receipt.json").write_text(
        json.dumps(receipt, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description="Build S6 gate evidence")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--browser-receipt", type=Path, required=True)
    args = parser.parse_args()
    receipt = build(args.repo_root, args.out, args.browser_receipt)
    print(json.dumps(receipt, indent=2, sort_keys=True, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
