"""LLM backends and reply parsing (SPEC "llm.py").

The protocol is deliberately tiny: ``complete(system, messages) -> LLMReply``.
Three backends ship: the deterministic offline ``ScriptedLLM`` (defined in
scripted.py and re-exported here), an OpenAI-compatible HTTP client used for
DeepSeek and Ollama, and ``AnthropicLLM`` (claude.py) for Claude through the official SDK.
"""

from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Mapping, Protocol, Sequence

DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-flash"
DEEPSEEK_KEY_ENV = "DEEPSEEK_API_KEY"
OLLAMA_BASE_URL = "http://localhost:11434/v1"
COMPLETIONS_PATH = "/chat/completions"
TEMPERATURE = 0.2
TRANSIENT_HTTP_STATUSES = frozenset({429, 500, 502, 503, 504})
# A remote API gets 7 retries with pauses of 1, 2, 4, 8, 16, 30 and 30 seconds: about 90 seconds in
# all, enough to ride out a dropped Wi-Fi or DNS hiccup without failing the agent.
REMOTE_RETRIES = 7


class LLMError(Exception):
    """An LLM call failed (network, HTTP, bad configuration or malformed reply)."""


class _TransientError(LLMError):
    """A failure worth retrying: rate limit, server error, timeout or lost connection."""


@dataclass(frozen=True)
class LLMReply:
    """One assistant reply plus the token usage it cost."""

    text: str
    prompt_tokens: int
    completion_tokens: int


class LLM(Protocol):
    """Minimal chat interface implemented by every backend."""

    def complete(self, system: str, messages: Sequence[Mapping[str, str]]) -> LLMReply:
        ...


def estimate_tokens(text: str) -> int:
    """Cheap token estimate, used when a backend reports no usage."""
    return max(1, len(text) // 4)


def _prompt_text(system: str, messages: Sequence[Mapping[str, str]]) -> str:
    parts = [system]
    for message in messages:
        content = message.get("content")
        if isinstance(content, str):
            parts.append(content)
    return "\n".join(parts)


def _match_brace(text: str, start: int) -> int | None:
    """Return the index just past the balanced object opening at ``start``."""
    depth = 0
    in_string = False
    escaped = False
    for position in range(start, len(text)):
        char = text[position]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return position + 1
    return None


def parse_json_reply(text: str) -> dict:
    """Return the first valid JSON object embedded in ``text``.

    Tolerates ```json fences and prose around the object; braces inside JSON
    strings do not confuse the scanner. Raises ``ValueError`` when no valid
    object is present.
    """
    if not isinstance(text, str):
        raise ValueError("reply must be a string")
    index = text.find("{")
    while index != -1:
        end = _match_brace(text, index)
        if end is not None:
            try:
                data = json.loads(text[index:end])
            except json.JSONDecodeError:
                data = None
            if isinstance(data, dict):
                return data
        index = text.find("{", index + 1)
    raise ValueError("no JSON object found in the reply")


@dataclass(frozen=True)
class OpenAICompatLLM:
    """Chat-completions client for any OpenAI-compatible endpoint."""

    base_url: str
    model: str
    api_key_env: str | None = None
    timeout: float = 60.0
    json_mode: bool = True
    thinking: bool | None = None
    retries: int = 2
    retry_backoff_s: float = 1.0
    max_backoff_s: float = 30.0

    def complete(self, system: str, messages: Sequence[Mapping[str, str]]) -> LLMReply:
        payload = self._post_with_retries(self._request_body(system, messages))
        return self._reply(payload, system, messages)

    def _post_with_retries(self, body: dict[str, object]) -> dict[str, object]:
        """Retry transient failures with a doubling pause up to a cap; others raise at once."""
        for attempt in range(self.retries + 1):
            try:
                return self._post(body)
            except _TransientError as exc:
                if attempt == self.retries:
                    raise LLMError(f"{exc} (after {attempt + 1} attempts)") from None
                time.sleep(min(self.retry_backoff_s * 2**attempt, self.max_backoff_s))
        raise LLMError("retries must not be negative")

    def _request_body(
        self, system: str, messages: Sequence[Mapping[str, str]]
    ) -> dict[str, object]:
        body: dict[str, object] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, *messages],
            "temperature": TEMPERATURE,
        }
        if self.json_mode:
            body["response_format"] = {"type": "json_object"}
        if self.thinking is not None:
            body["thinking"] = {"type": "enabled" if self.thinking else "disabled"}
        return body

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key_env is not None:
            key = os.environ.get(self.api_key_env)
            if not key:
                raise LLMError(f"environment variable {self.api_key_env} is not set")
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _post(self, body: dict[str, object]) -> dict[str, object]:
        url = self.base_url.rstrip("/") + COMPLETIONS_PATH
        request = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers=self._headers(),
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            error = _TransientError if exc.code in TRANSIENT_HTTP_STATUSES else LLMError
            raise error(f"HTTP {exc.code} from {url}") from None
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as exc:
            # HTTPException covers a body cut off mid-read (IncompleteRead) and garbled status lines.
            reason = getattr(exc, "reason", exc)
            raise _TransientError(f"request to {url} failed: {reason}") from None
        try:
            payload = json.loads(raw.decode("utf-8"))
        except UnicodeDecodeError:
            raise LLMError(f"response from {url} is not UTF-8") from None
        except json.JSONDecodeError:
            raise LLMError(f"invalid JSON response from {url}") from None
        if not isinstance(payload, dict):
            raise LLMError(f"unexpected response shape from {url}")
        return payload

    def _reply(
        self, payload: Mapping[str, object], system: str, messages: Sequence[Mapping[str, str]]
    ) -> LLMReply:
        try:
            content = payload["choices"][0]["message"]["content"]  # type: ignore[index]
        except (KeyError, IndexError, TypeError):
            raise LLMError("malformed chat completion response") from None
        if not isinstance(content, str):
            raise LLMError("chat completion response has no text content")
        prompt_tokens, completion_tokens = self._usage(payload)
        if prompt_tokens is None or completion_tokens is None:
            prompt_tokens = estimate_tokens(_prompt_text(system, messages))
            completion_tokens = estimate_tokens(content)
        return LLMReply(
            text=content, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens
        )

    @staticmethod
    def _usage(payload: Mapping[str, object]) -> tuple[int | None, int | None]:
        usage = payload.get("usage")
        if not isinstance(usage, dict):
            return None, None
        prompt = usage.get("prompt_tokens")
        completion = usage.get("completion_tokens")
        if _is_count(prompt) and _is_count(completion):
            return prompt, completion
        return None, None


def _is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def make_llm(spec: str, seed: int = 0, error_rate: float = 0.0) -> LLM:
    """Build a backend from a preset string (SPEC "make_llm")."""
    if spec == "scripted":
        from .scripted import ScriptedLLM

        return ScriptedLLM(seed=seed, error_rate=error_rate)
    if spec == "deepseek" or spec.startswith("deepseek:"):
        return OpenAICompatLLM(
            base_url=DEEPSEEK_BASE_URL,
            model=DEEPSEEK_MODEL if spec == "deepseek" else _model_from_spec(spec),
            api_key_env=DEEPSEEK_KEY_ENV,
            thinking=False,
            retries=REMOTE_RETRIES,
        )
    if spec.startswith("ollama:"):
        return OpenAICompatLLM(base_url=OLLAMA_BASE_URL, model=_model_from_spec(spec))
    if spec == "claude" or spec.startswith("claude:"):
        from .claude import CLAUDE_MODEL, AnthropicLLM

        return AnthropicLLM(
            model=CLAUDE_MODEL if spec == "claude" else _model_from_spec(spec),
            retries=REMOTE_RETRIES,
        )
    raise ValueError(f"unknown LLM spec: {spec!r}")


def _model_from_spec(spec: str) -> str:
    model = spec.partition(":")[2].strip()
    if not model:
        raise ValueError(f"empty model in LLM spec: {spec!r}")
    return model


def __getattr__(name: str) -> object:
    """Expose ScriptedLLM lazily so llm.py and scripted.py do not import-cycle."""
    if name == "ScriptedLLM":
        from .scripted import ScriptedLLM

        return ScriptedLLM
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
