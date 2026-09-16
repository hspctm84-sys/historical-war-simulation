"""Local-only HTTP adapter for the S4 playable slice.

No simulation logic lives here.  The adapter owns at most one PlayableSession,
loads scenarios from a fixed repository allowlist, and exposes JSON operations
to a same-origin browser client.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import mimetypes
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Type
from urllib.parse import urlparse

from war_sim.batch import _build_scenario, _load_scenario
from war_sim.playable import PlayableSession


BATTLE_PATHS = {
    "guju": Path("scenarios/goryeo_khitan_1019/guju_dem_validation.json"),
    "hansan": Path("scenarios/imjin_hansan_1592/hansan_dem_naval.json"),
}
SLOT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


class PlayableApplication:
    def __init__(self, repo_root: str | Path, save_root: str | Path):
        self.repo_root = Path(repo_root).resolve()
        self.save_root = Path(save_root).resolve()
        self.save_root.mkdir(parents=True, exist_ok=True)
        self.session: Optional[PlayableSession] = None
        self.battle_id: Optional[str] = None

    def _load_battle(self, battle_id: str):
        relative = BATTLE_PATHS.get(str(battle_id))
        if relative is None:
            raise ValueError(f"battle {battle_id!r} is not allowlisted")
        path = (self.repo_root / relative).resolve()
        try:
            path.relative_to(self.repo_root)
        except ValueError as exc:
            raise ValueError("battle path escapes repository root") from exc
        raw = _load_scenario(path)
        return _build_scenario(raw)

    def list_battles(self) -> Dict[str, Any]:
        battles = []
        for battle_id in BATTLE_PATHS:
            scenario = self._load_battle(battle_id)
            battles.append(
                {
                    "battle_id": battle_id,
                    "scenario_id": scenario.scenario_id,
                    "name": scenario.name,
                    "factions": sorted({unit.side for unit in scenario.units}),
                    "unit_count": len(scenario.units),
                    "max_steps": scenario.max_steps,
                }
            )
        return {"battles": battles}

    def create_session(self, battle_id: str, faction: str) -> Dict[str, Any]:
        # Construct/validate first.  An invalid replacement must not destroy the
        # currently active session.
        scenario = self._load_battle(battle_id)
        candidate = PlayableSession(scenario, faction=faction)
        self.session = candidate
        self.battle_id = battle_id
        state = candidate.state()
        state["battle_id"] = battle_id
        return state

    def _require_session(self) -> PlayableSession:
        if self.session is None:
            raise ValueError("no active playable session")
        return self.session

    def state(self) -> Dict[str, Any]:
        state = self._require_session().state()
        state["battle_id"] = self.battle_id
        return state

    def issue_command(self, unit_id: str, action: str, target: Optional[str] = None) -> Dict[str, Any]:
        command = self._require_session().issue_command(unit_id, action, target=target)
        return {"command": command.model_dump(), "state": self.state()}

    def advance(self, steps: int = 1) -> Dict[str, Any]:
        state = self._require_session().advance(steps)
        state["battle_id"] = self.battle_id
        return state

    def compare(self) -> Dict[str, Any]:
        comparison = self._require_session().compare_baseline()
        comparison["battle_id"] = self.battle_id
        return comparison

    def _slot_path(self, slot: str) -> Path:
        if not SLOT_RE.fullmatch(str(slot)) or ".." in str(slot):
            raise ValueError("unsafe save slot")
        path = (self.save_root / f"{slot}.json").resolve()
        try:
            path.relative_to(self.save_root)
        except ValueError as exc:
            raise ValueError("save slot escapes save root") from exc
        return path

    def save(self, slot: str) -> Dict[str, Any]:
        payload = self._require_session().save(self._slot_path(slot))
        payload = dict(payload)
        payload["slot"] = slot
        payload["battle_id"] = self.battle_id
        return payload

    def resume(self, slot: str) -> Dict[str, Any]:
        path = self._slot_path(slot)
        if not path.exists():
            raise ValueError(f"save slot {slot!r} does not exist")
        candidate = PlayableSession.load(path)

        matching_id = None
        for battle_id in BATTLE_PATHS:
            scenario = self._load_battle(battle_id)
            if scenario.scenario_id == candidate.base_scenario.scenario_id:
                matching_id = battle_id
                break
        if matching_id is None:
            raise ValueError("saved scenario is not in the playable battle allowlist")

        self.session = candidate
        self.battle_id = matching_id
        return self.state()


def _handler_class(app: PlayableApplication, static_root: Path) -> Type[BaseHTTPRequestHandler]:
    root = static_root.resolve()

    class Handler(BaseHTTPRequestHandler):
        server_version = "WarSimPlayable/1.0"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
            return

        def _json_body(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length > 1_000_000:
                raise ValueError("request body too large")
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
            self.send_header("Content-Type", content_type + ("; charset=utf-8" if content_type.startswith("text/") or content_type == "application/javascript" else ""))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            try:
                if path == "/api/battles":
                    self._send_json(200, app.list_battles())
                elif path == "/api/state":
                    self._send_json(200, app.state())
                elif path == "/api/compare":
                    self._send_json(200, app.compare())
                elif path.startswith("/api/"):
                    self._send_json(404, {"error": "unknown API endpoint"})
                else:
                    self._serve_static(path)
            except (ValueError, KeyError, FileNotFoundError) as exc:
                self._send_json(400, {"error": str(exc)})

        def do_POST(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            try:
                body = self._json_body()
                if path == "/api/session":
                    result = app.create_session(str(body.get("battle_id", "")), str(body.get("faction", "")))
                elif path == "/api/command":
                    result = app.issue_command(
                        str(body.get("unit_id", "")),
                        str(body.get("action", "")),
                        target=body.get("target"),
                    )
                elif path == "/api/advance":
                    result = app.advance(int(body.get("steps", 1)))
                elif path == "/api/save":
                    result = app.save(str(body.get("slot", "")))
                elif path == "/api/resume":
                    result = app.resume(str(body.get("slot", "")))
                else:
                    self._send_json(404, {"error": "unknown API endpoint"})
                    return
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
        raise ValueError("S4 playable server requires an IPv4 loopback host") from exc
    if address.version != 4 or not address.is_loopback:
        raise ValueError("S4 playable server requires an IPv4 loopback host")


def build_server(
    app: PlayableApplication,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    static_root: str | Path,
) -> ThreadingHTTPServer:
    _validate_loopback_host(host)
    return ThreadingHTTPServer((host, port), _handler_class(app, Path(static_root)))


def main() -> int:
    parser = argparse.ArgumentParser(description="S4 local playable slice server")
    parser.add_argument("--host", default="127.0.0.1", help="Loopback host only (127.0.0.0/8 or localhost)")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--save-root", type=Path, default=Path("runs/playable_sessions"))
    args = parser.parse_args()

    repo_root = args.repo_root.resolve()
    app = PlayableApplication(repo_root=repo_root, save_root=(repo_root / args.save_root if not args.save_root.is_absolute() else args.save_root))
    server = build_server(
        app,
        host=args.host,
        port=args.port,
        static_root=repo_root / "viewer" / "playable",
    )
    print(f"S4 playable server: http://{args.host}:{server.server_address[1]}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
