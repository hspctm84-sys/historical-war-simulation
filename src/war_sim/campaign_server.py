"""S6 loopback-only campaign/public-preparation HTTP adapter.

Campaign state, battle state, and browser state remain separated. The browser
never owns authoritative state; all scoped operations resolve an opaque server
session and delegate to CampaignSession, CampaignBattleBridge, or PlayableSession.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import mimetypes
import secrets
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Type
from urllib.parse import urlparse

from war_sim.batch import _build_scenario, _load_scenario
from war_sim.campaign import CampaignScenario, CampaignSession, MAX_IDENTIFIER_LENGTH
from war_sim.campaign_bridge import CampaignBattleBridge
from war_sim.playable import PlayableSession


MAX_REQUEST_BODY = 65_536
MAX_ACTIVE_SESSIONS = 32
DEFAULT_CAMPAIGN_PATHS = {
    "synthetic-s6": Path("campaigns/synthetic_s6_validation/campaign.json"),
}
DEFAULT_BATTLE_PATHS = {
    "guju": Path("scenarios/goryeo_khitan_1019/guju_dem_validation.json"),
    "hansan": Path("scenarios/imjin_hansan_1592/hansan_dem_naval.json"),
}


@dataclass
class SessionBundle:
    campaign: CampaignSession
    battle: Optional[PlayableSession] = None
    bridge_receipt: Optional[Dict[str, Any]] = None


class SessionRegistry:
    """Bounded in-memory registry with no implicit eviction or object sharing."""

    def __init__(self, max_sessions: int = MAX_ACTIVE_SESSIONS) -> None:
        if not isinstance(max_sessions, int) or max_sessions < 1:
            raise ValueError("max_sessions must be a positive integer")
        self.max_sessions = max_sessions
        self._sessions: Dict[str, SessionBundle] = {}

    def __len__(self) -> int:
        return len(self._sessions)

    def create(self, scenario: CampaignScenario, faction: str) -> tuple[str, SessionBundle]:
        # Construct and validate before capacity mutation.
        campaign = CampaignSession(scenario.model_copy(deep=True), faction=faction)
        if len(self._sessions) >= self.max_sessions:
            raise ValueError(f"session registry capacity reached ({self.max_sessions})")
        while True:
            session_id = secrets.token_urlsafe(24)
            if session_id not in self._sessions:
                break
        bundle = SessionBundle(campaign=campaign)
        self._sessions[session_id] = bundle
        return session_id, bundle

    def require(self, session_id: str) -> SessionBundle:
        if not session_id:
            raise ValueError("missing session identifier")
        bundle = self._sessions.get(str(session_id))
        if bundle is None:
            raise ValueError("unknown session identifier")
        return bundle


class CampaignApplication:
    def __init__(
        self,
        repo_root: str | Path,
        *,
        campaign_paths: Optional[Mapping[str, Path]] = None,
        battle_paths: Optional[Mapping[str, Path]] = None,
        max_sessions: int = MAX_ACTIVE_SESSIONS,
    ) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.campaign_paths = dict(campaign_paths or DEFAULT_CAMPAIGN_PATHS)
        self.battle_paths = dict(battle_paths or DEFAULT_BATTLE_PATHS)
        self.registry = SessionRegistry(max_sessions=max_sessions)
        self.bridge = CampaignBattleBridge()

    def _safe_path(self, relative: Path) -> Path:
        path = (self.repo_root / relative).resolve()
        try:
            path.relative_to(self.repo_root)
        except ValueError as exc:
            raise ValueError("allowlisted path escapes repository root") from exc
        return path

    def _load_campaign(self, campaign_id: str) -> CampaignScenario:
        relative = self.campaign_paths.get(str(campaign_id))
        if relative is None:
            raise ValueError(f"campaign {campaign_id!r} is not allowlisted")
        path = self._safe_path(Path(relative))
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("campaign JSON must be an object")
        return CampaignScenario(**data)

    def _load_battle(self, battle_id: str):
        relative = self.battle_paths.get(str(battle_id))
        if relative is None:
            raise ValueError(f"battle {battle_id!r} is not allowlisted")
        return _build_scenario(_load_scenario(self._safe_path(Path(relative))))

    def list_campaigns(self) -> Dict[str, Any]:
        items = []
        for public_id in sorted(self.campaign_paths):
            campaign = self._load_campaign(public_id)
            items.append(
                {
                    "campaign_id": public_id,
                    "record_id": campaign.campaign_id,
                    "campaign_version": campaign.campaign_version,
                    "label": campaign.label,
                    "evidence_class": campaign.evidence_class,
                    "factions": sorted({item.side for item in campaign.formations}),
                }
            )
        return {"campaigns": items}

    def create_session(self, campaign_id: str, faction: str) -> Dict[str, Any]:
        scenario = self._load_campaign(campaign_id)
        session_id, bundle = self.registry.create(scenario, faction)
        return {"session_id": session_id, "campaign_id": campaign_id, "state": bundle.campaign.state()}

    def campaign_state(self, session_id: str) -> Dict[str, Any]:
        return self.registry.require(session_id).campaign.state()

    def campaign_action(
        self,
        session_id: str,
        action: str,
        formation_id: str,
        *,
        destination: Optional[str] = None,
    ) -> Dict[str, Any]:
        campaign = self.registry.require(session_id).campaign
        action = str(action).lower().strip()
        if action == "move":
            if destination is None:
                raise ValueError("move requires destination")
            record = campaign.move(formation_id, destination)
        elif action == "resupply":
            record = campaign.resupply(formation_id)
        else:
            raise ValueError(f"unsupported campaign action {action!r}")
        return {"action": record.model_dump(), "state": campaign.state()}

    def launch_battle(self, session_id: str, formation_id: str, battle_id: str) -> Dict[str, Any]:
        bundle = self.registry.require(session_id)
        # Load and bridge into candidates before replacing existing battle state.
        canonical = self._load_battle(battle_id)
        candidate, receipt = self.bridge.launch(bundle.campaign, formation_id, battle_id, canonical)
        bundle.battle = candidate
        bundle.bridge_receipt = receipt
        return {"bridge_receipt": dict(receipt), "state": candidate.state()}

    def _battle(self, session_id: str) -> PlayableSession:
        bundle = self.registry.require(session_id)
        if bundle.battle is None:
            raise ValueError("session has no active battle")
        return bundle.battle

    def battle_state(self, session_id: str) -> Dict[str, Any]:
        return self._battle(session_id).state()

    def battle_command(
        self,
        session_id: str,
        unit_id: str,
        action: str,
        *,
        target: Optional[str] = None,
    ) -> Dict[str, Any]:
        battle = self._battle(session_id)
        command = battle.issue_command(unit_id, action, target=target)
        return {"command": command.model_dump(), "state": battle.state()}

    def battle_advance(self, session_id: str, steps: int = 1) -> Dict[str, Any]:
        return self._battle(session_id).advance(steps)

    def battle_compare(self, session_id: str) -> Dict[str, Any]:
        return self._battle(session_id).compare_baseline()


def _bounded_identifier(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field_name} must be a non-empty string")
    if len(value) > MAX_IDENTIFIER_LENGTH:
        raise ValueError(f"{field_name} exceeds {MAX_IDENTIFIER_LENGTH} characters")
    return value


def _handler_class(app: CampaignApplication, static_root: Path) -> Type[BaseHTTPRequestHandler]:
    root = static_root.resolve()

    class Handler(BaseHTTPRequestHandler):
        server_version = "WarSimCampaign/1.0"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
            return

        def _session_id(self) -> str:
            session_id = self.headers.get("X-WarSim-Session", "")
            _bounded_identifier(session_id, "session identifier")
            app.registry.require(session_id)
            return session_id

        def _json_body(self) -> Dict[str, Any]:
            try:
                length = int(self.headers.get("Content-Length", "0") or "0")
            except ValueError as exc:
                raise ValueError("invalid Content-Length") from exc
            if length < 0:
                raise ValueError("invalid Content-Length")
            if length > MAX_REQUEST_BODY:
                raise ValueError(f"request body too large; maximum is {MAX_REQUEST_BODY} bytes")
            if length == 0:
                return {}
            try:
                value = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("invalid JSON request body") from exc
            if not isinstance(value, dict):
                raise ValueError("JSON request body must be an object")
            return value

        def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
            encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(encoded)

        def _serve_static(self, request_path: str) -> None:
            rel = "index.html" if request_path in ("", "/") else request_path.lstrip("/")
            candidate = (root / rel).resolve()
            try:
                candidate.relative_to(root)
            except ValueError:
                self._send_json(404, {"error": "not found"})
                return
            if not candidate.is_file():
                self._send_json(404, {"error": "not found"})
                return
            data = candidate.read_bytes()
            content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            try:
                if path == "/api/campaigns":
                    result = app.list_campaigns()
                elif path == "/api/campaign/state":
                    result = app.campaign_state(self._session_id())
                elif path == "/api/battle/state":
                    result = app.battle_state(self._session_id())
                elif path == "/api/battle/compare":
                    result = app.battle_compare(self._session_id())
                elif path.startswith("/api/"):
                    self._send_json(404, {"error": "unknown API endpoint"})
                    return
                else:
                    self._serve_static(path)
                    return
                self._send_json(200, result)
            except (ValueError, KeyError, FileNotFoundError, TypeError) as exc:
                self._send_json(400, {"error": str(exc)})

        def do_POST(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            try:
                if path not in {
                    "/api/sessions",
                    "/api/campaign/action",
                    "/api/battle/launch",
                    "/api/battle/command",
                    "/api/battle/advance",
                }:
                    self._send_json(404, {"error": "unknown API endpoint"})
                    return
                body = self._json_body()
                if path == "/api/sessions":
                    result = app.create_session(
                        _bounded_identifier(body.get("campaign_id"), "campaign_id"),
                        _bounded_identifier(body.get("faction"), "faction"),
                    )
                else:
                    sid = self._session_id()
                    if path == "/api/campaign/action":
                        action = _bounded_identifier(body.get("action"), "action")
                        formation_id = _bounded_identifier(body.get("formation_id"), "formation_id")
                        destination = body.get("destination")
                        if destination is not None:
                            destination = _bounded_identifier(destination, "destination")
                        result = app.campaign_action(
                            sid, action, formation_id, destination=destination
                        )
                    elif path == "/api/battle/launch":
                        result = app.launch_battle(
                            sid,
                            _bounded_identifier(body.get("formation_id"), "formation_id"),
                            _bounded_identifier(body.get("battle_id"), "battle_id"),
                        )
                    elif path == "/api/battle/command":
                        target = body.get("target")
                        if target is not None:
                            target = _bounded_identifier(target, "target")
                        result = app.battle_command(
                            sid,
                            _bounded_identifier(body.get("unit_id"), "unit_id"),
                            _bounded_identifier(body.get("action"), "action"),
                            target=target,
                        )
                    else:
                        result = app.battle_advance(sid, int(body.get("steps", 1)))
                self._send_json(200, result)
            except (ValueError, KeyError, FileNotFoundError, TypeError) as exc:
                self._send_json(400, {"error": str(exc)})

    return Handler


def _validate_loopback_host(host: str) -> None:
    if host.lower() == "localhost":
        return
    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise ValueError("S6 campaign server requires an IPv4 loopback host") from exc
    if address.version != 4 or not address.is_loopback:
        raise ValueError("S6 campaign server requires an IPv4 loopback host")


def build_server(
    app: CampaignApplication,
    *,
    host: str = "127.0.0.1",
    port: int = 8766,
    static_root: str | Path,
) -> ThreadingHTTPServer:
    _validate_loopback_host(host)
    return ThreadingHTTPServer((host, port), _handler_class(app, Path(static_root)))


def main() -> int:
    parser = argparse.ArgumentParser(description="S6 local campaign public-preparation server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    repo_root = args.repo_root.resolve()
    app = CampaignApplication(repo_root)
    server = build_server(
        app,
        host=args.host,
        port=args.port,
        static_root=repo_root / "viewer" / "campaign",
    )
    print(f"S6 campaign server: http://{args.host}:{server.server_address[1]}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
