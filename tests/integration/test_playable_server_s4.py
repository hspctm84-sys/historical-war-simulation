"""S4 local HTTP/API integration tests."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from war_sim.playable_server import PlayableApplication, build_server


REPO = Path(__file__).resolve().parent.parent.parent


def _json_request(base: str, path: str, payload=None, method=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        base + path,
        data=data,
        method=method or ("POST" if payload is not None else "GET"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


@pytest.fixture
def api(tmp_path):
    app = PlayableApplication(repo_root=REPO, save_root=tmp_path / "slots")
    server = build_server(app, host="127.0.0.1", port=0, static_root=REPO / "viewer" / "playable")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield app, base
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def test_build_server_rejects_non_loopback_host(tmp_path):
    app = PlayableApplication(repo_root=REPO, save_root=tmp_path / "slots")
    with pytest.raises(ValueError, match="loopback"):
        build_server(app, host="0.0.0.0", port=0, static_root=REPO / "viewer" / "playable")


def test_battle_list_contains_guju_and_hansan(api):
    _app, base = api
    status, body = _json_request(base, "/api/battles")
    assert status == 200
    ids = {battle["battle_id"] for battle in body["battles"]}
    assert {"guju", "hansan"}.issubset(ids)
    assert all(len(battle["factions"]) == 2 for battle in body["battles"])


def test_command_advance_save_resume_and_compare_through_http(api):
    _app, base = api
    _, battles = _json_request(base, "/api/battles")
    guju = next(b for b in battles["battles"] if b["battle_id"] == "guju")
    faction = guju["factions"][0]

    _, state = _json_request(base, "/api/session", {"battle_id": "guju", "faction": faction})
    own = next(unit for unit in state["units"] if unit["side"] == faction)

    _, command = _json_request(base, "/api/command", {"unit_id": own["unit_id"], "action": "hold"})
    assert command["command"]["validation_result"] == "valid"
    _, advanced = _json_request(base, "/api/advance", {"steps": 1})
    assert advanced["current_step"] == 1
    saved_identity = advanced["state_identity"]

    _, saved = _json_request(base, "/api/save", {"slot": "gate-slot"})
    assert saved["state_identity"] == saved_identity
    _json_request(base, "/api/advance", {"steps": 1})
    _, resumed = _json_request(base, "/api/resume", {"slot": "gate-slot"})
    assert resumed["current_step"] == 1
    assert resumed["state_identity"] == saved_identity

    _, comparison = _json_request(base, "/api/compare")
    assert comparison["playable_identity"] == saved_identity
    assert comparison["baseline_identity"]


def test_switching_battle_clears_unit_ids_commands_and_step(api):
    _app, base = api
    _, battles = _json_request(base, "/api/battles")
    guju = next(b for b in battles["battles"] if b["battle_id"] == "guju")
    hansan = next(b for b in battles["battles"] if b["battle_id"] == "hansan")

    _, guju_state = _json_request(base, "/api/session", {"battle_id": "guju", "faction": guju["factions"][0]})
    guju_ids = {unit["unit_id"] for unit in guju_state["units"]}
    own = next(unit for unit in guju_state["units"] if unit["side"] == guju["factions"][0])
    _json_request(base, "/api/command", {"unit_id": own["unit_id"], "action": "hold"})
    _json_request(base, "/api/advance", {"steps": 1})

    _, hansan_state = _json_request(base, "/api/session", {"battle_id": "hansan", "faction": hansan["factions"][0]})
    hansan_ids = {unit["unit_id"] for unit in hansan_state["units"]}
    assert hansan_state["scenario_id"] != guju_state["scenario_id"]
    assert hansan_state["current_step"] == 0
    assert hansan_state["command_log"] == []
    assert guju_ids.isdisjoint(hansan_ids)


def test_api_rejects_unsafe_slot_and_invalid_battle_without_mutating_current(api):
    _app, base = api
    _, battles = _json_request(base, "/api/battles")
    guju = next(b for b in battles["battles"] if b["battle_id"] == "guju")
    _, initial = _json_request(base, "/api/session", {"battle_id": "guju", "faction": guju["factions"][0]})

    for path, payload in [
        ("/api/save", {"slot": "../escape"}),
        ("/api/session", {"battle_id": "not-allowed", "faction": guju["factions"][0]}),
    ]:
        with pytest.raises(urllib.error.HTTPError) as exc:
            _json_request(base, path, payload)
        assert exc.value.code == 400

    _, after = _json_request(base, "/api/state")
    assert after["state_identity"] == initial["state_identity"]
