"""One JSON call over HTTP, for Grafana and Loki (stdlib only).

A busy server is asked again, anything else is an error with the server's own words, cut short. The
Authorization header is sent to the address it was meant for and never follows a redirect; it is
never part of an error message.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping

from .flyapi import RETRY_STATUSES, FlyError

ATTEMPTS = 3
PAUSE_S = 1.0
TIMEOUT_S = 15.0
MAX_BYTES = 8_000_000
DETAIL_CHARS = 200


class HttpError(FlyError):
    """The call failed. A ``FlyError``, because the swarm treats every backend's failure the same way."""


def base_url(text: str) -> str:
    """``text`` as the address of a server, without a slash at its end; ValueError if it is not one."""
    parts = urllib.parse.urlsplit(text.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname or "@" in parts.netloc or parts.query or parts.fragment:
        raise ValueError(f"not the address of a server: {text!r} (like http://127.0.0.1:3000; credentials go into the "
                         "environment)")
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", ""))


def call(method: str, url: str, headers: Mapping[str, str] | None = None, auth: str = "", body: object = None) -> object:
    """The JSON answer of ``method url``."""
    where = f"{method} {url.split('?', 1)[0]}"
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return _once(method, url, headers or {}, auth, body)
        except _Busy as exc:
            if attempt == ATTEMPTS:
                raise HttpError(f"{where}: {exc} (after {ATTEMPTS} attempts)") from None
            time.sleep(PAUSE_S * attempt)
        except HttpError as exc:
            raise HttpError(f"{where}: {exc}") from None
    raise HttpError("unreachable")


class _Busy(Exception):
    pass


def _once(method: str, url: str, headers: Mapping[str, str], auth: str, body: object) -> object:
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method, headers=dict(headers))
    request.add_header("Accept", "application/json")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if auth:
        request.add_unredirected_header("Authorization", auth)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            raw = response.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        said = f"HTTP {exc.code} {exc.read(DETAIL_CHARS).decode('utf-8', 'replace')}".strip()
        raise (_Busy(said) if exc.code in RETRY_STATUSES else HttpError(said)) from None
    except OSError as exc:  # refused, timed out, no such host
        raise _Busy(str(getattr(exc, "reason", exc))) from None
    if len(raw) > MAX_BYTES:
        raise HttpError(f"the answer is longer than {MAX_BYTES:,} bytes")
    try:
        return json.loads(raw)
    except ValueError:
        raise HttpError("the answer is not JSON (a sign-in page?)") from None
