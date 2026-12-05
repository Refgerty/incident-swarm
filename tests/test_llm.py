"""Tests for incident_swarm.llm (SPEC "llm.py")."""

from __future__ import annotations

import contextlib
import dataclasses
import http.server
import json
import socket
import threading
from collections.abc import Iterator
from typing import Any

import pytest

from incident_swarm.llm import (
    LLMError,
    LLMReply,
    OpenAICompatLLM,
    ScriptedLLM,
    estimate_tokens,
    make_llm,
    parse_json_reply,
)


@contextlib.contextmanager
def _stub_server(
    status: int = 200,
    payload: dict[str, Any] | None = None,
    first_statuses: tuple[int, ...] = (),
    truncate_first: int = 0,
    raw_body: bytes | None = None,
) -> Iterator[tuple[int, list[dict[str, Any]]]]:
    """Run a one-endpoint chat-completions stub and yield (port, received requests).

    The first requests get ``first_statuses`` in order; every later request gets ``status``.
    The first ``truncate_first`` responses promise more bytes than they send (a dropped
    connection), and ``raw_body`` replaces the JSON payload.
    """
    received: list[dict[str, Any]] = []
    body = raw_body if raw_body is not None else json.dumps(payload or {}).encode("utf-8")

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            index = len(received)
            received.append(
                {
                    "path": self.path,
                    "authorization": self.headers.get("Authorization"),
                    "body": json.loads(raw.decode("utf-8")),
                }
            )
            self.send_response(first_statuses[index] if index < len(first_statuses) else status)
            self.send_header("Content-Type", "application/json")
            missing = 10 if index < truncate_first else 0
            self.send_header("Content-Length", str(len(body) + missing))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield int(server.server_address[1]), received
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _llm(port: int, **overrides: object) -> OpenAICompatLLM:
    settings: dict[str, object] = {
        "base_url": f"http://127.0.0.1:{port}",
        "model": "stub-model",
        "api_key_env": None,
        "retry_backoff_s": 0.0,  # keep retry tests instant
    }
    settings.update(overrides)
    return OpenAICompatLLM(**settings)  # type: ignore[arg-type]


def _completion(content: str) -> dict[str, Any]:
    return {"choices": [{"message": {"content": content}}]}


def test_estimate_tokens() -> None:
    assert estimate_tokens("") == 1
    assert estimate_tokens("abc") == 1
    assert estimate_tokens("abcdefgh") == 2
    assert estimate_tokens("a" * 100) == 25


def test_parse_plain_json() -> None:
    assert parse_json_reply('{"action": "final", "findings": []}') == {
        "action": "final",
        "findings": [],
    }


def test_parse_json_in_fences() -> None:
    text = '```json\n{"action": "tool", "tool": "read_logs", "args": {}}\n```'
    assert parse_json_reply(text) == {"action": "tool", "tool": "read_logs", "args": {}}


def test_parse_json_inside_prose() -> None:
    text = 'Sure. Here is my reply: {"nested": {"x": 1}, "ok": true} — done.'
    assert parse_json_reply(text) == {"nested": {"x": 1}, "ok": True}


def test_parse_json_with_braces_inside_strings() -> None:
    text = '{"text": "use { and } and \\"quotes\\" freely", "n": 1}'
    assert parse_json_reply(text) == {"text": 'use { and } and "quotes" freely', "n": 1}


def test_parse_json_returns_the_first_object() -> None:
    assert parse_json_reply('{"first": 1} then {"second": 2}') == {"first": 1}


def test_parse_json_skips_non_json_braces_in_prose() -> None:
    assert parse_json_reply('remember {this} then {"real": 1}') == {"real": 1}


@pytest.mark.parametrize(
    "text",
    ["", "no json here", '{"unbalanced": 1', "[1, 2]", '{"a": }'],
)
def test_parse_json_rejects_missing_or_broken_json(text: str) -> None:
    with pytest.raises(ValueError):
        parse_json_reply(text)


def test_openai_complete_posts_the_request_and_reads_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STUB_KEY", "secret-key-value")
    payload = {
        "choices": [{"message": {"content": '{"ok": true}'}}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 7},
    }
    with _stub_server(payload=payload) as (port, received):
        reply = _llm(port, api_key_env="STUB_KEY").complete(
            "SYSTEM PROMPT", [{"role": "user", "content": "investigate host-003"}]
        )

    assert reply == LLMReply(text='{"ok": true}', prompt_tokens=11, completion_tokens=7)
    assert len(received) == 1
    request = received[0]
    assert request["path"] == "/chat/completions"
    assert request["authorization"] == "Bearer secret-key-value"
    body = request["body"]
    assert body["model"] == "stub-model"
    assert body["messages"] == [
        {"role": "system", "content": "SYSTEM PROMPT"},
        {"role": "user", "content": "investigate host-003"},
    ]
    assert body["temperature"] == 0.2
    assert body["response_format"] == {"type": "json_object"}
    assert "thinking" not in body


def test_openai_missing_key_raises_without_a_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MISSING_KEY", raising=False)
    with _stub_server() as (port, received):
        with pytest.raises(LLMError):
            _llm(port, api_key_env="MISSING_KEY").complete("s", [])
    assert received == []


def test_openai_http_error_does_not_leak_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STUB_KEY", "super-secret-value")
    with _stub_server(status=500, payload={"error": "boom"}) as (port, _received):
        with pytest.raises(LLMError) as info:
            _llm(port, api_key_env="STUB_KEY").complete("s", [{"role": "user", "content": "x"}])

    assert "super-secret-value" not in str(info.value)
    assert "500" in str(info.value)


def test_openai_retries_rate_limits_and_server_errors_then_succeeds() -> None:
    with _stub_server(payload=_completion("ok"), first_statuses=(503, 429)) as (port, received):
        reply = _llm(port).complete("s", [{"role": "user", "content": "x"}])

    assert reply.text == "ok"
    assert len(received) == 3


def test_openai_gives_up_after_the_retries() -> None:
    with _stub_server(status=503, payload={"error": "busy"}) as (port, received):
        with pytest.raises(LLMError, match="503.*after 3 attempts"):
            _llm(port, retries=2).complete("s", [{"role": "user", "content": "x"}])

    assert len(received) == 3


def test_openai_does_not_retry_payment_or_auth_errors() -> None:
    for status in (401, 402):
        with _stub_server(status=status, payload={"error": "no"}) as (port, received):
            with pytest.raises(LLMError, match=str(status)):
                _llm(port).complete("s", [{"role": "user", "content": "x"}])

        assert len(received) == 1


def _closed_port() -> int:
    """Return a local port with nothing listening on it."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_openai_retries_a_refused_connection_then_gives_up() -> None:
    with pytest.raises(LLMError, match="failed.*after 2 attempts"):
        _llm(_closed_port(), retries=1).complete("s", [{"role": "user", "content": "x"}])


def test_retry_pauses_double_up_to_the_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    pauses: list[float] = []
    monkeypatch.setattr("incident_swarm.llm.time.sleep", pauses.append)
    llm = _llm(_closed_port(), retries=6, retry_backoff_s=1.0, max_backoff_s=4.0)

    with pytest.raises(LLMError, match="after 7 attempts"):
        llm.complete("s", [{"role": "user", "content": "x"}])

    assert pauses == [1.0, 2.0, 4.0, 4.0, 4.0, 4.0]


def test_remote_presets_ride_out_a_network_drop_of_a_minute() -> None:
    for spec in ("deepseek", "deepseek:deepseek-reasoner"):
        llm = make_llm(spec)
        assert isinstance(llm, OpenAICompatLLM)
        waits = [
            min(llm.retry_backoff_s * 2**attempt, llm.max_backoff_s)
            for attempt in range(llm.retries)
        ]
        assert sum(waits) >= 60.0
        assert max(waits) <= 30.0


def test_openai_rejects_negative_retries() -> None:
    with pytest.raises(LLMError, match="negative"):
        _llm(_closed_port(), retries=-1).complete("s", [])


def test_openai_retries_a_response_cut_off_mid_body() -> None:
    with _stub_server(payload=_completion("ok"), truncate_first=1) as (port, received):
        reply = _llm(port).complete("s", [{"role": "user", "content": "x"}])

    assert reply.text == "ok"
    assert len(received) == 2


def test_openai_rejects_a_body_that_is_not_utf8() -> None:
    with _stub_server(raw_body=b'\xff\xfe{"choices": []}') as (port, received):
        with pytest.raises(LLMError, match="UTF-8"):
            _llm(port).complete("s", [{"role": "user", "content": "x"}])

    assert len(received) == 1


def test_openai_without_usage_estimates_tokens() -> None:
    with _stub_server(payload=_completion("hello there")) as (port, _received):
        reply = _llm(port).complete("SYS", [{"role": "user", "content": "MSG"}])

    assert reply.text == "hello there"
    assert reply.prompt_tokens == estimate_tokens("SYS\nMSG")
    assert reply.completion_tokens == estimate_tokens("hello there")


def test_openai_rejects_a_malformed_response() -> None:
    with _stub_server(payload={"choices": []}) as (port, _received):
        with pytest.raises(LLMError):
            _llm(port).complete("s", [])


def test_openai_json_mode_and_thinking_flags() -> None:
    with _stub_server(payload=_completion("{}")) as (port, received):
        _llm(port, json_mode=False, thinking=True).complete("s", [])

    body = received[0]["body"]
    assert "response_format" not in body
    assert body["thinking"] == {"type": "enabled"}


def test_make_llm_scripted() -> None:
    llm = make_llm("scripted", seed=5, error_rate=0.3)

    assert isinstance(llm, ScriptedLLM)
    assert llm.seed == 5
    assert llm.error_rate == 0.3


def test_make_llm_deepseek_presets() -> None:
    llm = make_llm("deepseek")
    assert isinstance(llm, OpenAICompatLLM)
    assert llm.base_url == "https://api.deepseek.com"
    assert llm.model == "deepseek-flash"
    assert llm.api_key_env == "DEEPSEEK_API_KEY"
    assert llm.thinking is False

    custom = make_llm("deepseek:deepseek-reasoner")
    assert isinstance(custom, OpenAICompatLLM)
    assert custom.base_url == "https://api.deepseek.com"
    assert custom.model == "deepseek-reasoner"
    assert custom.api_key_env == "DEEPSEEK_API_KEY"
    assert custom.thinking is False


def test_deepseek_preset_sends_thinking_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "key-value")
    with _stub_server(payload=_completion("{}")) as (port, received):
        llm = dataclasses.replace(make_llm("deepseek"), base_url=f"http://127.0.0.1:{port}")
        llm.complete("s", [])

    assert received[0]["body"]["thinking"] == {"type": "disabled"}


def test_make_llm_ollama_preset() -> None:
    llm = make_llm("ollama:llama3.2")

    assert isinstance(llm, OpenAICompatLLM)
    assert llm.base_url == "http://localhost:11434/v1"
    assert llm.model == "llama3.2"
    assert llm.api_key_env is None
    assert llm.thinking is None


def test_ollama_preset_sends_no_thinking_field() -> None:
    with _stub_server(payload=_completion("{}")) as (port, received):
        llm = dataclasses.replace(
            make_llm("ollama:llama3.2"), base_url=f"http://127.0.0.1:{port}"
        )
        llm.complete("s", [])

    assert "thinking" not in received[0]["body"]


@pytest.mark.parametrize("spec", ["", "openai:gpt-4", "ollama", "deepseek:", "ollama:"])
def test_make_llm_rejects_unknown_specs(spec: str) -> None:
    with pytest.raises(ValueError):
        make_llm(spec)


def test_scripted_llm_is_reexported_from_both_modules() -> None:
    from incident_swarm.scripted import ScriptedLLM as Direct

    assert ScriptedLLM is Direct


def test_scripted_llm_rejects_an_unknown_role() -> None:
    with pytest.raises(LLMError):
        ScriptedLLM().complete("no role line", [])
