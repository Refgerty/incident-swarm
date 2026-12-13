"""Tests for incident_swarm.claude: the Claude backend, offline (no network, no credentials)."""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from incident_swarm import claude
from incident_swarm import cli as offline_cli
from incident_swarm.claude import CLAUDE_FALLBACK_BETA, CLAUDE_MODEL, AnthropicLLM
from incident_swarm.live import cli as live_cli
from incident_swarm.llm import REMOTE_RETRIES, LLMError, LLMReply, make_llm

SYSTEM = "You are a scout. Reply with one JSON object."
MESSAGES = [{"role": "user", "content": "TICKET 1: api is down"}]
NO_CREDENTIALS = TypeError("Could not resolve authentication method. Expected one of api_key")


def _usage(prompt: int = 11, completion: int = 7, written: int = 0, read: int = 0,
           iterations: list[Any] | None = None) -> SimpleNamespace:
    return SimpleNamespace(input_tokens=prompt, output_tokens=completion, iterations=iterations,
                           cache_creation_input_tokens=written, cache_read_input_tokens=read)


def _response(*blocks: Any, stop_reason: str = "end_turn", usage: Any = None,
              stop_details: Any = None) -> SimpleNamespace:
    return SimpleNamespace(content=list(blocks), stop_reason=stop_reason, stop_details=stop_details,
                           usage=_usage() if usage is None else usage)


def _text(text: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=text)


class _FakeClient:
    """Records every request; answers with ``response`` or raises ``error``."""

    def __init__(self, response: Any = None, error: Exception | None = None,
                 list_error: Exception | None = None) -> None:
        self.requests: list[dict[str, Any]] = []
        self.listed = 0
        self._response = response if response is not None else _response(_text('{"ok": true}'))
        self._error = error
        self._list_error = list_error
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))
        self.models = SimpleNamespace(list=self._list)

    def _create(self, **request: Any) -> Any:
        self.requests.append(request)
        if self._error is not None:
            raise self._error
        return self._response

    def _list(self, **params: Any) -> Any:
        self.listed += 1
        if self._list_error is not None:
            raise self._list_error
        return SimpleNamespace(data=[])


# --- the request ---------------------------------------------------------------------------


def test_request_uses_adaptive_thinking_explicit_effort_caching_and_fallback() -> None:
    client = _FakeClient()

    AnthropicLLM(client=client).complete(SYSTEM, MESSAGES)

    (request,) = client.requests
    assert request["model"] == CLAUDE_MODEL == "claude-opus-5-5"
    assert request["system"] == SYSTEM
    assert request["messages"] == MESSAGES
    assert request["thinking"] == {"type": "adaptive"}
    assert request["output_config"] == {"effort": "medium"}
    assert request["cache_control"] == {"type": "ephemeral"}
    assert request["betas"] == [CLAUDE_FALLBACK_BETA]
    assert request["fallbacks"] == "default"
    assert request["max_tokens"] > 0


def test_request_sends_no_sampling_parameters() -> None:
    client = _FakeClient()

    AnthropicLLM(client=client).complete(SYSTEM, MESSAGES)

    assert not {"temperature", "top_p", "top_k"} & set(client.requests[0])


def test_model_without_server_side_fallback_is_called_without_it() -> None:
    client = _FakeClient()

    AnthropicLLM(model="claude-haiku-5-5", client=client).complete(SYSTEM, MESSAGES)

    assert "fallbacks" not in client.requests[0]
    assert "betas" not in client.requests[0]


def test_conversation_must_open_with_the_user() -> None:
    llm = AnthropicLLM(client=_FakeClient())

    with pytest.raises(LLMError, match="first message"):
        llm.complete(SYSTEM, [{"role": "assistant", "content": "{}"}])
    with pytest.raises(LLMError, match="no messages"):
        llm.complete(SYSTEM, [])


# --- the reply ---------------------------------------------------------------------------


def test_reply_joins_text_blocks_and_skips_thinking() -> None:
    thinking = SimpleNamespace(type="thinking", thinking="", signature="sig")
    client = _FakeClient(_response(thinking, _text('{"a": '), _text("1}")))

    reply = AnthropicLLM(client=client).complete(SYSTEM, MESSAGES)

    assert reply.text == '{"a": 1}'


def test_reply_keeps_only_the_text_after_the_last_fallback_switch() -> None:
    switch = SimpleNamespace(type="fallback", from_=SimpleNamespace(model="a"), to=SimpleNamespace(model="b"))
    client = _FakeClient(_response(_text('{"partial'), switch, _text('{"ok": true}')))

    reply = AnthropicLLM(client=client).complete(SYSTEM, MESSAGES)

    assert reply.text == '{"ok": true}'


def test_usage_counts_cache_writes_and_reads_as_prompt_tokens() -> None:
    client = _FakeClient(_response(_text("{}"), usage=_usage(prompt=11, completion=7, written=3, read=5)))

    reply = AnthropicLLM(client=client).complete(SYSTEM, MESSAGES)

    assert reply == LLMReply(text="{}", prompt_tokens=19, completion_tokens=7)


def test_usage_counts_every_attempt_when_a_fallback_served_the_reply() -> None:
    declined = SimpleNamespace(type="message", input_tokens=10, output_tokens=5,
                               cache_creation_input_tokens=0, cache_read_input_tokens=0)
    served = SimpleNamespace(type="fallback_message", input_tokens=20, output_tokens=7,
                             cache_creation_input_tokens=3, cache_read_input_tokens=4)
    usage = _usage(prompt=20, completion=7, iterations=[declined, served])
    client = _FakeClient(_response(_text("{}"), usage=usage))

    reply = AnthropicLLM(client=client).complete(SYSTEM, MESSAGES)

    assert (reply.prompt_tokens, reply.completion_tokens) == (37, 12)


def test_missing_usage_falls_back_to_estimates() -> None:
    response = _response(_text('{"ok": true}'))
    response.usage = None
    client = _FakeClient(response)

    reply = AnthropicLLM(client=client).complete(SYSTEM, MESSAGES)

    assert reply.prompt_tokens > 0 and reply.completion_tokens > 0


def test_refusal_is_an_error_that_names_the_category() -> None:
    response = _response(stop_reason="refusal", stop_details=SimpleNamespace(category="cyber"))
    llm = AnthropicLLM(client=_FakeClient(response))

    with pytest.raises(LLMError, match="declined.*cyber"):
        llm.complete(SYSTEM, MESSAGES)


def test_reply_without_text_is_an_error() -> None:
    thinking = SimpleNamespace(type="thinking", thinking="", signature="sig")
    llm = AnthropicLLM(client=_FakeClient(_response(thinking, stop_reason="max_tokens")))

    with pytest.raises(LLMError, match="no text.*max_tokens"):
        llm.complete(SYSTEM, MESSAGES)


# --- failures ------------------------------------------------------------------------------


def test_missing_credentials_become_an_error_with_the_sign_in_hint() -> None:
    llm = AnthropicLLM(client=_FakeClient(error=NO_CREDENTIALS, list_error=NO_CREDENTIALS))

    with pytest.raises(LLMError, match="ant auth login"):
        llm.complete(SYSTEM, MESSAGES)
    with pytest.raises(LLMError, match="no Claude credentials"):
        llm.check_access()


def test_bugs_in_the_calling_code_are_not_hidden() -> None:
    llm = AnthropicLLM(client=_FakeClient(error=KeyError("model")))

    with pytest.raises(KeyError):
        llm.complete(SYSTEM, MESSAGES)


def test_check_access_makes_one_free_call() -> None:
    client = _FakeClient()

    AnthropicLLM(client=client).check_access()

    assert client.listed == 1 and client.requests == []


def test_missing_sdk_names_the_extra_to_install(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "anthropic", None)
    monkeypatch.setattr(claude, "_CLIENTS", {})

    with pytest.raises(ValueError, match=r"incident-swarm\[claude\]"):
        AnthropicLLM()


# --- command lines --------------------------------------------------------------------------


def test_offline_cli_stops_early_when_claude_access_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    llm = AnthropicLLM(client=_FakeClient(list_error=NO_CREDENTIALS))
    monkeypatch.setattr(offline_cli, "make_llm", lambda spec: llm)

    with pytest.raises(ValueError, match="--llm claude: no Claude credentials"):
        offline_cli._check_llm("claude")


def test_live_cli_checks_claude_access_before_touching_machines(monkeypatch: pytest.MonkeyPatch) -> None:
    failing = AnthropicLLM(client=_FakeClient(list_error=NO_CREDENTIALS))
    monkeypatch.setattr(live_cli, "make_llm", lambda spec: failing)
    with pytest.raises(ValueError, match="no Claude credentials"):
        live_cli.llm_factory("claude")

    working = AnthropicLLM(client=_FakeClient())
    monkeypatch.setattr(live_cli, "make_llm", lambda spec: working)
    assert live_cli.llm_factory("claude")("lead") is working


# --- the real SDK, over a mock transport -----------------------------------------------------


@pytest.fixture
def sdk() -> Any:
    return pytest.importorskip("anthropic")


def _sdk_client(sdk: Any, handler: Any) -> Any:
    httpx = pytest.importorskip("httpx2")
    transport = httpx.MockTransport(handler)
    # A placeholder key: the mock transport answers every request, nothing leaves the machine.
    return sdk.Anthropic(api_key="test-placeholder", max_retries=0,
                         http_client=sdk.DefaultHttpxClient(transport=transport))


def test_make_llm_builds_claude_backends(sdk: Any) -> None:
    default = make_llm("claude")
    named = make_llm("claude:claude-sonnet-5-5")

    assert isinstance(default, AnthropicLLM) and default.model == CLAUDE_MODEL
    assert default.retries == REMOTE_RETRIES
    assert named.model == "claude-sonnet-5-5"
    with pytest.raises(ValueError, match="empty model"):
        make_llm("claude:")


def test_real_sdk_sends_the_request_and_reads_a_fallback_reply(sdk: Any) -> None:
    httpx = pytest.importorskip("httpx2")
    seen: dict[str, Any] = {}
    body = {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-4-8",
        "content": [
            {"type": "text", "text": '{"partial'},
            {"type": "fallback", "from": {"model": "claude-opus-5-5"}, "to": {"model": "claude-opus-4-8"}},
            {"type": "text", "text": '{"ok": true}'},
        ],
        "stop_reason": "end_turn", "stop_sequence": None,
        "usage": {
            "input_tokens": 20, "output_tokens": 7,
            "cache_creation_input_tokens": 3, "cache_read_input_tokens": 4,
            "iterations": [
                {"type": "message", "input_tokens": 10, "output_tokens": 5,
                 "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0},
                {"type": "fallback_message", "model": "claude-opus-4-8", "input_tokens": 20,
                 "output_tokens": 7, "cache_creation_input_tokens": 3, "cache_read_input_tokens": 4},
            ],
        },
    }

    def handler(request: Any) -> Any:
        seen["path"] = request.url.path
        seen["beta"] = request.headers.get("anthropic-beta", "")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=body)

    reply = AnthropicLLM(client=_sdk_client(sdk, handler)).complete(SYSTEM, MESSAGES)

    assert seen["path"] == "/v1/messages"
    assert CLAUDE_FALLBACK_BETA in seen["beta"]
    assert seen["body"]["thinking"] == {"type": "adaptive"}
    assert seen["body"]["output_config"] == {"effort": "medium"}
    assert seen["body"]["fallbacks"] == "default"
    assert not {"temperature", "top_p", "top_k", "betas"} & set(seen["body"])
    assert reply == LLMReply(text='{"ok": true}', prompt_tokens=37, completion_tokens=12)


def test_real_sdk_auth_failure_becomes_an_error_with_status_and_hint(sdk: Any) -> None:
    httpx = pytest.importorskip("httpx2")

    def handler(request: Any) -> Any:
        error = {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}
        return httpx.Response(401, json=error, headers={"request-id": "req_test"})

    llm = AnthropicLLM(client=_sdk_client(sdk, handler))

    with pytest.raises(LLMError, match=r"AuthenticationError \(HTTP 401\).*ant auth login"):
        llm.complete(SYSTEM, MESSAGES)
    with pytest.raises(LLMError, match="HTTP 401"):
        llm.check_access()
