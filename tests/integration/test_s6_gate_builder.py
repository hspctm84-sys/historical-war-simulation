"""S6 durable campaign/public-preparation gate evidence builder."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def test_s6_gate_builder_seals_local_campaign_public_boundary(tmp_path: Path):
    out = tmp_path / "s6"
    browser_receipt = tmp_path / "browser_review.json"
    browser_receipt.write_text(
        json.dumps(
            {
                "stage": "S6",
                "head_sha": "TEST-S6-HEAD",
                "passed": True,
                "session_ids_distinct": True,
                "second_session_identity_unchanged": True,
                "synthetic_label_visible": True,
                "battle_epistemic_label_visible": True,
                "bridge_supply_visible": True,
                "authoritative_battle_command": "hold",
                "battle_step": 1,
            },
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    env = dict(os.environ)
    env["GITHUB_SHA"] = "TEST-S6-HEAD"
    subprocess.run(
        [
            sys.executable,
            str(REPO / "scripts" / "build_s6_gate_evidence.py"),
            "--repo-root",
            str(REPO),
            "--out",
            str(out),
            "--browser-receipt",
            str(browser_receipt),
        ],
        cwd=REPO,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )

    receipt = json.loads((out / "gate_receipt.json").read_text(encoding="utf-8"))
    assert receipt["stage"] == "S6"
    assert receipt["head_sha"] == "TEST-S6-HEAD"
    assert len(receipt["tree_sha"]) == 40
    assert all(char in "0123456789abcdef" for char in receipt["tree_sha"])
    assert receipt["campaign_battle_responsibilities_separate"] is True
    assert receipt["authoritative_battle_validation"] is True
    assert receipt["canonical_battle_unchanged"] is True
    assert receipt["session_isolation"] is True
    assert receipt["invalid_action_preserves_state"] is True
    assert receipt["evidence_class"] == "synthetic_validation"
    assert receipt["synthetic_campaign_not_historical"] is True

    assert receipt["limits"]["request_body_max_bytes"] == 65_536
    assert receipt["limits"]["max_active_sessions"] == 32
    assert receipt["limits"]["max_locations"] == 64
    assert receipt["limits"]["max_routes"] == 256
    assert receipt["limits"]["max_formations"] == 128
    assert receipt["limits"]["max_campaign_actions"] == 256
    assert receipt["limits"]["max_identifier_length"] == 128
    assert receipt["limits"]["upload_endpoint_enabled"] is False
    assert receipt["limits"]["loopback_only"] is True

    assert receipt["public_deployment_started"] is False
    assert receipt["public_release_approved"] is False
    assert receipt["public_phase"] == "A-local-preparation-only"

    assert len(receipt["fixture_sha256"]) == 64
    assert len(receipt["initial_campaign_identity"]) == 64
    assert len(receipt["final_campaign_identity"]) == 64
    assert receipt["initial_campaign_identity"] != receipt["final_campaign_identity"]
    assert len(receipt["isolated_session_identity_before"]) == 64
    assert receipt["isolated_session_identity_before"] == receipt["isolated_session_identity_after"]

    bridge = receipt["bridge_receipt"]
    assert len(bridge["receipt_sha256"]) == 64
    assert bridge["battle_id"] == "guju"
    assert bridge["overrides"]
    assert {item["field"] for item in bridge["overrides"]} == {"supply_level"}
    assert receipt["canonical_battle_sha256_before"] == receipt["canonical_battle_sha256_after"]

    browser = receipt["browser_review"]
    assert browser["passed"] is True
    assert browser["head_sha"] == "TEST-S6-HEAD"
    assert len(browser["sha256"]) == 64
    assert browser["session_ids_distinct"] is True
    assert browser["second_session_identity_unchanged"] is True

    assert len(receipt["gate_receipt_sha256"]) == 64
