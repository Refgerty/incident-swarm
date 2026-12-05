"""A small client for the Fly Machines API, scoped to one app (stdlib only).

The token is read from ``FLY_API_TOKEN`` or ``~/.config/incident-swarm/fly-token`` and is never
printed, logged or put in an exception message. Use an app-scoped deploy token: then even a buggy
caller cannot touch any other app of the organization.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

API_BASE = "https://api.machines.dev/v1"
CONFIG_DIR = Path.home() / ".config" / "incident-swarm"
TOKEN_ENV = "FLY_API_TOKEN"
APP_ENV = "FLY_LAB_APP"
RETRY_STATUSES = frozenset({408, 429, 500, 502, 503, 504})
RETRIES = 6
MAX_PAUSE_S = 8.0
LOGS_TIMEOUT_S = 60.0


class FlyError(Exception):
    """A Fly API call failed; the message never contains the token."""


@dataclass(frozen=True)
class FlyAPI:
    app: str
    token: str = field(repr=False)
    base_url: str = API_BASE
    timeout_s: float = 30.0
    flyctl: str = str(Path.home() / ".fly" / "bin" / "flyctl")

    # -- reading -------------------------------------------------------------------------------
    def list_machines(self) -> list[dict]:
        return list(self._call("GET", f"/apps/{self.app}/machines") or [])

    def get_machine(self, machine_id: str) -> dict:
        return dict(self._call("GET", f"/apps/{self.app}/machines/{machine_id}") or {})

    def logs(self, machine_id: str | None = None) -> list[dict]:
        """Recent log entries (oldest first) through flyctl, with the token in its environment."""
        command = [self.flyctl, "logs", "-a", self.app, "--no-tail", "--json"]
        if machine_id is not None:
            command += ["--machine", machine_id]
        env = {**os.environ, TOKEN_ENV: self.token}
        done = subprocess.run(command, capture_output=True, text=True, env=env, timeout=LOGS_TIMEOUT_S)
        if done.returncode != 0:
            raise FlyError(f"fly logs failed (exit {done.returncode}): {done.stderr.strip()[:200]}")
        return [entry for entry in _json_lines(done.stdout) if isinstance(entry, dict)]

    # -- changing ------------------------------------------------------------------------------
    def create_machine(self, config: Mapping[str, object], region: str, name: str,
                       skip_launch: bool = False) -> dict:
        body = {"config": config, "region": region, "name": name, "skip_launch": skip_launch}
        return dict(self._call("POST", f"/apps/{self.app}/machines", body) or {})

    def update_machine(self, machine_id: str, config: Mapping[str, object]) -> dict:
        body = {"config": config}
        return dict(self._call("POST", f"/apps/{self.app}/machines/{machine_id}", body) or {})

    def start(self, machine_id: str) -> None:
        self._call("POST", f"/apps/{self.app}/machines/{machine_id}/start")

    def stop(self, machine_id: str) -> None:
        self._call("POST", f"/apps/{self.app}/machines/{machine_id}/stop")

    def restart(self, machine_id: str) -> None:
        self._call("POST", f"/apps/{self.app}/machines/{machine_id}/restart")

    def destroy(self, machine_id: str) -> None:
        self._call("DELETE", f"/apps/{self.app}/machines/{machine_id}?force=true")

    def wait(self, machine_id: str, state: str, timeout_s: int = 60, instance_id: str | None = None) -> bool:
        """True when the machine reached ``state`` within ``timeout_s`` (1 to 60 seconds)."""
        query = {"state": state, "timeout": str(max(1, min(60, timeout_s)))}
        if instance_id:
            query["instance_id"] = instance_id
        try:
            self._call("GET", f"/apps/{self.app}/machines/{machine_id}/wait?{urllib.parse.urlencode(query)}")
        except FlyError:
            return False
        return True

    def exec(self, machine_id: str, command: Sequence[str], timeout_s: int = 10) -> dict:
        """Run a command inside the machine. Used by the lab's fault injector, never by agents."""
        body = {"command": list(command), "timeout": timeout_s}
        return dict(self._call("POST", f"/apps/{self.app}/machines/{machine_id}/exec", body) or {})

    # -- transport -----------------------------------------------------------------------------
    def _call(self, method: str, path: str, body: object | None = None) -> object:
        for attempt in range(RETRIES + 1):
            try:
                return self._once(method, path, body)
            except _Retryable as exc:
                if attempt == RETRIES:
                    raise FlyError(f"{method} {path}: {exc} (after {attempt + 1} attempts)") from None
                time.sleep(min(2.0**attempt * 0.5, MAX_PAUSE_S))
        raise FlyError("unreachable")

    def _once(self, method: str, path: str, body: object | None) -> object:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(self.base_url + path, data=data, method=method)
        request.add_header("Authorization", _auth_header(self.token))
        request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            detail = _error_detail(exc)
            if exc.code in RETRY_STATUSES:
                raise _Retryable(f"HTTP {exc.code} {detail}") from None
            raise FlyError(f"{method} {path}: HTTP {exc.code} {detail}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise _Retryable(str(getattr(exc, "reason", exc))) from None
        return json.loads(raw) if raw.strip() else None


class _Retryable(Exception):
    pass


def _auth_header(token: str) -> str:
    return token if token.startswith("FlyV1 ") else f"Bearer {token}"


def _error_detail(exc: urllib.error.HTTPError) -> str:
    try:
        payload = json.loads(exc.read() or b"{}")
    except (json.JSONDecodeError, OSError):
        return exc.reason or ""
    message = payload.get("error") if isinstance(payload, dict) else None
    return str(message or exc.reason or "")[:200]


def _json_lines(text: str) -> list[object]:
    """Every JSON object in ``text``: flyctl prints a stream of pretty-printed objects."""
    decoder = json.JSONDecoder()
    entries: list[object] = []
    index = 0
    while (start := text.find("{", index)) != -1:
        try:
            entry, index = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            index = start + 1
            continue
        entries.append(entry)
    return entries


def from_environment() -> FlyAPI:
    """The lab app and its token from the environment or ~/.config/incident-swarm."""
    app = os.environ.get(APP_ENV) or _read(CONFIG_DIR / "fly-app")
    token = os.environ.get(TOKEN_ENV) or _read(CONFIG_DIR / "fly-token")
    if not app or not token:
        raise FlyError(f"set {APP_ENV} and {TOKEN_ENV}, or create {CONFIG_DIR}/fly-app and fly-token")
    return FlyAPI(app=app, token=token)


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
