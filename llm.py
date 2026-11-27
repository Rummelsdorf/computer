"""Computer (Minimal CLI Agent Harness) – OpenAI-kompatibler Chat-Client.

Unterstützt normale Antworten und SSE-Streaming inkl. reasoning_content.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Callable

DeltaHandler = Callable[[str, str], None]  # (kind, text) mit kind = reasoning|content


class LLMError(RuntimeError):
    pass


class LLM:
    """Spricht /v1/chat/completions mit einer beliebigen OpenAI-kompatiblen URL."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout: int = 120,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout

    @property
    def endpoint(self) -> str:
        url = self.base_url
        if url.endswith("/chat/completions"):
            return url
        if url.endswith("/v1"):
            return url + "/chat/completions"
        return url + "/v1/chat/completions"

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 0,
        thinking: bool | None = None,
        stream: bool = False,
        on_delta: DeltaHandler | None = None,
    ) -> dict[str, Any]:
        if on_delta is not None:
            stream = True
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "stream": stream,
        }
        if max_tokens > 0:
            payload["max_tokens"] = max_tokens
        if thinking is not None:
            # llama.cpp nutzt chat_template_kwargs, Ollama das top-level "think".
            payload["chat_template_kwargs"] = {"enable_thinking": bool(thinking)}
            payload["think"] = bool(thinking)
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream, application/json",
        }
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        request = urllib.request.Request(
            self.endpoint, data=body, headers=headers, method="POST"
        )
        if stream:
            return self._chat_stream(request, on_delta)

        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:1000]
            raise LLMError(f"HTTP {exc.code} von {self.endpoint}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise LLMError(f"{self.endpoint} nicht erreichbar: {exc.reason}") from exc
        except (TimeoutError, OSError) as exc:
            raise LLMError(f"Request fehlgeschlagen: {exc}") from exc

        try:
            choice = data["choices"][0]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"Unerwartete Antwort: {str(data)[:500]}") from exc

        raw_message = choice.get("message") or {}
        return {
            "message": _clean_message(raw_message),
            "reasoning": raw_message.get("reasoning_content"),
            "finish_reason": choice.get("finish_reason"),
            "usage": data.get("usage"),
            "timings": data.get("timings"),
        }

    def _chat_stream(
        self, request: urllib.request.Request, on_delta: DeltaHandler | None
    ) -> dict[str, Any]:
        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        tool_calls: dict[int, dict[str, Any]] = {}
        usage: dict[str, Any] | None = None
        timings: dict[str, Any] | None = None
        finish_reason: str | None = None

        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                for raw_line in response:
                    line = raw_line.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    payload_text = line[5:].strip()
                    if payload_text == "[DONE]":
                        break
                    try:
                        chunk = json.loads(payload_text)
                    except json.JSONDecodeError:
                        continue
                    if chunk.get("error"):
                        raise LLMError(str(chunk["error"])[:500])
                    usage = chunk.get("usage") or usage
                    timings = chunk.get("timings") or timings
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    choice = choices[0]
                    finish_reason = choice.get("finish_reason") or finish_reason
                    delta = choice.get("delta") or {}

                    reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                    if reasoning:
                        reasoning_parts.append(reasoning)
                        if on_delta:
                            on_delta("reasoning", reasoning)
                    text = delta.get("content")
                    if text:
                        content_parts.append(text)
                        if on_delta:
                            on_delta("content", text)

                    for call in delta.get("tool_calls") or []:
                        index = _as_int(call.get("index"))
                        entry = tool_calls.setdefault(
                            index,
                            {
                                "id": "call_unknown",
                                "type": "function",
                                "function": {"name": "", "arguments": ""},
                            },
                        )
                        if call.get("id"):
                            entry["id"] = call["id"]
                        if call.get("type"):
                            entry["type"] = call["type"]
                        function = call.get("function") or {}
                        if function.get("name"):
                            entry["function"]["name"] += function["name"]
                        if function.get("arguments"):
                            entry["function"]["arguments"] += function["arguments"]
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:1000]
            raise LLMError(f"HTTP {exc.code} von {self.endpoint}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise LLMError(f"{self.endpoint} nicht erreichbar: {exc.reason}") from exc
        except (TimeoutError, OSError) as exc:
            raise LLMError(f"Stream fehlgeschlagen: {exc}") from exc

        raw_message: dict[str, Any] = {
            "role": "assistant",
            "content": "".join(content_parts),
        }
        if tool_calls:
            raw_message["tool_calls"] = [tool_calls[i] for i in sorted(tool_calls)]
        return {
            "message": _clean_message(raw_message),
            "reasoning": "".join(reasoning_parts) or None,
            "finish_reason": finish_reason,
            "usage": usage,
            "timings": timings,
        }


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _clean_message(raw: dict[str, Any]) -> dict[str, Any]:
    """Nur felder behalten, die die API als Assistant-Nachricht akzeptiert."""
    message: dict[str, Any] = {"role": raw.get("role", "assistant")}
    content = raw.get("content")
    if content is not None:
        message["content"] = content

    calls: list[dict[str, Any]] = []
    for call in raw.get("tool_calls") or []:
        function = call.get("function") or {}
        arguments = function.get("arguments", "{}")
        if not isinstance(arguments, str):
            arguments = json.dumps(arguments, ensure_ascii=False)
        calls.append(
            {
                "id": call.get("id") or "call_unknown",
                "type": "function",
                "function": {
                    "name": function.get("name", ""),
                    "arguments": arguments,
                },
            }
        )
    if calls:
        message["tool_calls"] = calls
    return message
