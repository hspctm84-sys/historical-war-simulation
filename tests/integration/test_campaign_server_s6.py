"""S6 session registry and local HTTP boundary tests."""

from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import pytest

from war_sim.campaign_server import CampaignApplication, SessionRegistry, build_server


def _write_test_repo(root: Path) -> tuple[dict[str, Path], dict[str, Path]]:
    campaign_rel = Path("campaigns/test/campaign.json")
    battle_rel = Path("scenarios/test/battle.json")
    (root / campaign_rel).parent.mkdir(parents=True, exist_ok=True)
    (root / battle_rel).parent.mkdir(parents=True, exist_ok=True)
    campaign = {
        "campaign_id": "S6-API-TEST",
        "campaign_version": "s6.v1",
        "label": "synthetic API test",
        "evidence_class": "synthetic_validation",
        "notes": "test only",
        "locations": [
            {"location_id": "HUB", "name": "Hub", "x": 0, "y": 0, "supply_hub": True},
            {"location_id": "BATTLE", "name": "Battle", "x": 1, "y": 0, "battle_id": "test-battle"},
        ],
        "routes": [
            {"route_id": "R1", "from_location": "HUB", "to_location": "BATTLE", "supply_cost": 0.2, "travel_steps": 1, "bidirectional": True}
        ],
        "formations": [
            {"formation_id": "BLUE-FORM", "side": "blue", "current_location": "HUB", "supply_level": 0.6, "battle_unit_ids": ["BLUE-A"]},
            {"formation_id": "RED-FORM", "side": "red", "current_location": "BATTLE", "supply_level": 0.9, "battle_unit_ids": ["RED-A"]},
        ],
    }
    battle = {
        "scenario_id": "SCN-S6-API-TEST",
        "name": "S6 API battle",
        "max_steps": 4,
        "seed": 77,
        "units": [
            {
                "unit_id": "BLUE-A", "side": "blue", "mobility_class": "infantry",
                "personnel_min": 1000, "personnel_max": 1000, "personnel_scenario": 1000,
                "position_x": 2.0, "position_y": 5.0, "supply_level": 0.9, "current_order": "hold"
            },
            {
                "unit_id": "RED-A", "side": "red", "mobility_class": "infantry",
                "personnel_min": 900, "personnel_max": 900, "personnel_scenario": 900,
                "position_x": 12.0, "position_y": 5.0, "supply_level": 0.8, "current_order": "hold"
            },
        ],
        "grid": {"width": 16, "height": 10, "rows": [["plains"] * 16 for _ in range(10)]},
    }
    (root / campaign_rel).write_text(json.dumps(campaign), encoding="utf-8")
    (root / battle_rel).write_text(json.dumps(battle), encoding="utf-8")
    return {"test-campaign": campaign_rel}, {"test-battle": battle_rel}


def _app(tmp_path: Path, *, max_sessions: int = 32) -> CampaignApplication:
    campaigns, battles = _write_test_repo(tmp_path)
    return CampaignApplication(
        repo_root=tmp_path,
        campaign_paths=campaigns,
        battle_paths=battles,
        max_sessions=max_sessions,
    )


def test_registry_capacity_and_campaign_sessions_are_isolated(tmp_path):
    app = _app(tmp_path, max_sessions=2)
    a = app.create_session("test-campaign", "blue")
    b = app.create_session("test-campaign", "blue")
    assert a["session_id"] != b["session_id"]
    b_before = app.campaign_state(b["session_id"])

    app.campaign_action(a["session_id"], "move", "BLUE-FORM", destination="BATTLE")

    a_after = app.campaign_state(a["session_id"])
    b_after = app.campaign_state(b["session_id"])
    assert a_after["state_identity"] != b_after["state_identity"]
    assert b_after["state_identity"] == b_before["state_identity"]
    assert len(app.registry) == 2
    with pytest.raises(ValueError, match="capacity"):
        app.create_session("test-campaign", "blue")
    assert len(app.registry) == 2


def test_invalid_battle_replacement_preserves_prior_valid_battle(tmp_path):
    app = _app(tmp_path)
    created = app.create_session("test-campaign", "blue")
    sid = created["session_id"]
    app.campaign_action(sid, "move", "BLUE-FORM", destination="BATTLE")
    launched = app.launch_battle(sid, "BLUE-FORM", "test-battle")
    before = launched["state"]["state_identity"]

    with pytest.raises(ValueError):
        app.launch_battle(sid, "BLUE-FORM", "missing")
    assert app.battle_state(sid)["state_identity"] == before


def test_enemy_battle_command_is_rejected_by_playable_layer(tmp_path):
    app = _app(tmp_path)
    sid = app.create_session("test-campaign", "blue")["session_id"]
    app.campaign_action(sid, "move", "BLUE-FORM", destination="BATTLE")
    app.launch_battle(sid, "BLUE-FORM", "test-battle")
    before = app.battle_state(sid)["state_identity"]
    with pytest.raises(ValueError, match="faction"):
        app.battle_command(sid, "RED-A", "hold")
    assert app.battle_state(sid)["state_identity"] == before


def _request(port: int, method: str, path: str, body: dict | bytes | None = None, sid: str | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {}
    if sid is not None:
        headers["X-WarSim-Session"] = sid
    if isinstance(body, dict):
        raw = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    else:
        raw = body
    conn.request(method, path, body=raw, headers=headers)
    response = conn.getresponse()
    data = response.read()
    conn.close()
    payload = json.loads(data.decode("utf-8")) if data else {}
    return response.status, payload


def test_http_session_header_body_limit_no_upload_and_identifier_limit(tmp_path):
    app = _app(tmp_path)
    server = build_server(app, host="127.0.0.1", port=0, static_root=tmp_path)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    try:
        status, created = _request(port, "POST", "/api/sessions", {"campaign_id": "test-campaign", "faction": "blue"})
        assert status == 200
        sid = created["session_id"]

        status, payload = _request(port, "GET", "/api/campaign/state")
        assert status == 400
        assert "session" in payload["error"].lower()

        oversized = b"{" + (b" " * 65536)
        before = app.campaign_state(sid)["state_identity"]
        status, payload = _request(port, "POST", "/api/campaign/action", oversized, sid=sid)
        assert status == 400
        assert "too large" in payload["error"].lower()
        assert app.campaign_state(sid)["state_identity"] == before

        status, payload = _request(
            port,
            "POST",
            "/api/campaign/action",
            {"action": "resupply", "formation_id": "X" * 129},
            sid=sid,
        )
        assert status == 400
        assert "128" in payload["error"]

        status, _ = _request(port, "POST", "/api/upload", {})
        assert status == 404
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def test_non_loopback_binding_is_rejected(tmp_path):
    app = _app(tmp_path)
    with pytest.raises(ValueError, match="loopback"):
        build_server(app, host="0.0.0.0", port=0, static_root=tmp_path)
