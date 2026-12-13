"""Claude through the official ``anthropic`` SDK (SPEC "llm.py", backend ``claude``).

The SDK is an optional extra (``pip install 'incident-swarm[claude]'``) and is imported only when a
Claude backend is built, so the core keeps working with the standard library alone. Credentials
resolve the SDK's usual way: ANTHROPIC_API_KEY, or the profile that ``ant auth login`` stores. This
module never reads, stores or prints them.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .llm import LLMError, LLMReply, _is_count, _prompt_text, estimate_tokens

CLAUDE_MODEL = "claude-opus-5-5"
# Thinking counts toward max_tokens. Replies are one JSON object, so this is a ceiling, not a target.
CLAUDE_MAX_TOKENS = 16_000
# Set explicitly: Opus 5.5 defaults to medium, other models to high.
CLAUDE_EFFORT = "medium"
# Server-side fallback: when the model declines a request, the API runs it again inside the same
# call on a fallback model chosen by the refusal category.
CLAUDE_FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Models that accept ``fallbacks: "default"``; any other model is called without it.
CLAUDE_FALLBACK_MODELS = frozenset(
    {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1"}
)
_USAGE_INPUTS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
_NO_CREDENTIALS = "Could not resolve authentication method"
_SIGN_IN_HINT = "sign in with `ant auth login` or set ANTHROPIC_API_KEY"
_AUTH_STATUSES = frozenset({401, 403})
_CLIENTS: dict[int, Any] = {}
_CLIENTS_LOCK = threading.Lock()


def _client(retries: int) -> Any:
    """One SDK client per retry setting, shared by every agent thread."""
    try:
        import anthropic
    except ImportError:
        raise ValueError(
            "the claude backend needs the anthropic package: pip install 'incident-swarm[claude]'"
        ) from None
    with _CLIENTS_LOCK:
        if retries not in _CLIENTS:
            _CLIENTS[retries] = anthropic.Anthropic(max_retries=retries)
        return _CLIENTS[retries]


def _sdk_failure(exc: Exception) -> str | None:
    """Why an SDK call failed, or None when ``exc`` is not an SDK failure (a bug: re-raise it)."""
    if isinstance(exc, TypeError) and _NO_CREDENTIALS in str(exc):
        return f"no Claude credentials found; {_SIGN_IN_HINT}"
    try:
        import anthropic
    except ImportError:
        return None
    if not isinstance(exc, anthropic.AnthropicError):
        return None
    status = getattr(exc, "status_code", None)
    request_id = getattr(exc, "request_id", None)
    reason = f"Claude API {type(exc).__name__}"
    if status is not None:
        reason += f" (HTTP {status})"
    reason += f": {getattr(exc, 'message', None) or exc}"
    if request_id:
        reason += f" [request {request_id}]"
    if status in _AUTH_STATUSES:
        reason += f"; {_SIGN_IN_HINT}"
    return reason


def _messages(messages: Sequence[Mapping[str, str]]) -> list[dict[str, str]]:
    """The conversation in Messages API shape; it must open with the user."""
    converted = [
        {"role": str(message.get("role", "user")), "content": str(message.get("content", ""))}
        for message in messages
    ]
    if not converted:
        raise LLMError("no messages to send")
    if converted[0]["role"] != "user":
        raise LLMError("the first message must come from the user")
    return converted


def _served_text(blocks: Sequence[Any]) -> str:
    """Text of the model that served the reply: what follows the last fallback switch, if any."""
    start = 0
    for index, block in enumerate(blocks):
        if getattr(block, "type", None) == "fallback":
            start = index + 1
    return "".join(
        getattr(block, "text", "")
        for block in blocks[start:]
        if getattr(block, "type", None) == "text"
    )


def _usage(usage: Any) -> tuple[int | None, int | None]:
    """Tokens billed for one call: every attempt, prompt tokens with cache writes and reads.

    After a server-side fallback the top-level usage covers only the attempt that served the reply;
    ``usage.iterations`` lists every attempt, the declined one included.
    """
    if usage is None:
        return None, None
    attempts = list(getattr(usage, "iterations", None) or ()) or [usage]
    prompt = completion = 0
    for attempt in attempts:
        inputs = [getattr(attempt, name, None) for name in _USAGE_INPUTS]
        output = getattr(attempt, "output_tokens", None)
        if not _is_count(inputs[0]) or not _is_count(output):
            return None, None
        prompt += sum(value for value in inputs if _is_count(value))
        completion += output
    return prompt, completion


def _reply(response: Any, system: str, messages: Sequence[Mapping[str, str]]) -> LLMReply:
    stop_reason = getattr(response, "stop_reason", None)
    if stop_reason == "refusal":
        category = getattr(getattr(response, "stop_details", None), "category", None)
        raise LLMError(f"Claude declined the request (refusal, category {category!r})")
    text = _served_text(list(getattr(response, "content", None) or ()))
    if not text:
        raise LLMError(f"Claude reply has no text (stop_reason {stop_reason!r})")
    prompt_tokens, completion_tokens = _usage(getattr(response, "usage", None))
    if prompt_tokens is None or completion_tokens is None:
        prompt_tokens = estimate_tokens(_prompt_text(system, messages))
        completion_tokens = estimate_tokens(text)
    return LLMReply(text=text, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)


@dataclass(frozen=True)
class AnthropicLLM:
    """Messages API backend for Claude: ``--llm claude`` or ``--llm claude:<model>``.

    Requests use adaptive thinking at an explicit effort and send no sampling parameters, which
    current models reject. The SDK retries rate limits, overloads, server errors and dropped
    connections ``retries`` times; what still fails becomes ``LLMError``, and so does a refusal the
    server-side fallback could not rescue. Replies are one short JSON object, so calls are not
    streamed: at this ``max_tokens`` the SDK's own check keeps a call inside its 10-minute timeout.
    """

    model: str = CLAUDE_MODEL
    max_tokens: int = CLAUDE_MAX_TOKENS
    effort: str = CLAUDE_EFFORT
    retries: int = 2
    client: Any = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.client is None:
            object.__setattr__(self, "client", _client(self.retries))

    def complete(self, system: str, messages: Sequence[Mapping[str, str]]) -> LLMReply:
        request = self._request(system, messages)
        try:
            response = self.client.beta.messages.create(**request)
        except Exception as exc:
            reason = _sdk_failure(exc)
            if reason is None:
                raise
            raise LLMError(reason) from None
        return _reply(response, system, messages)

    def check_access(self) -> None:
        """Prove the credentials work with one free call, before anything costs money."""
        try:
            self.client.models.list(limit=1)
        except Exception as exc:
            reason = _sdk_failure(exc)
            if reason is None:
                raise
            raise LLMError(reason) from None

    def _request(self, system: str, messages: Sequence[Mapping[str, str]]) -> dict[str, object]:
        request: dict[str, object] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": _messages(messages),
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": self.effort},
            # Automatic prompt caching: each call of an agent loop repeats the previous prefix.
            "cache_control": {"type": "ephemeral"},
        }
        if self.model in CLAUDE_FALLBACK_MODELS:
            request["betas"] = [CLAUDE_FALLBACK_BETA]
            request["fallbacks"] = "default"
        return request
