"""SambaNova backend (OpenAI-compatible chat completions, e.g. model `gpt-oss-120b`). Same interface as AnthropicClaudeClient, so the
agents do not change. Config: Anthropic:Backend = "sambanova", Anthropic:ApiKey = the SambaNova key, Anthropic:Model = "gpt-oss-120b",
Anthropic:BaseUrl (default https://api.sambanova.ai/v1).

Structured answers: the JSON schema goes in `response_format` (json_schema) AND is repeated in the system prompt; if the server rejects
`response_format` (HTTP 400) the call is retried once with plain JSON mode. The reply is parsed defensively (code fences, extra prose).
"""
from __future__ import annotations

import json
import re
import time
from datetime import timedelta
from typing import Any

import httpx

from transfer_agent.agents.llm.claude_client import TextCallResult, ToolCallResult
from transfer_agent.agents.llm.claude_options import ClaudeOptions

DEFAULT_BASE_URL = "https://api.sambanova.ai/v1"
DEFAULT_MODEL = "gpt-oss-120b"
RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}
MIN_TEXT_TOKENS = 512        # gpt-oss is a reasoning model: tiny caps can be used up before any visible answer


def extract_json(text: str) -> dict[str, Any] | None:
    """The first JSON object in `text` (bare, in a ``` fence, or surrounded by prose), or None."""
    text = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    for candidate in ([fence.group(1)] if fence else []) + [text]:
        try:
            v = json.loads(candidate.strip())
            if isinstance(v, dict):
                return v
        except ValueError:
            pass
    start = text.find("{")
    while start != -1:
        try:
            v, _ = json.JSONDecoder().raw_decode(text[start:])
            if isinstance(v, dict):
                return v
        except ValueError:
            pass
        start = text.find("{", start + 1)
    return None


def _usage(u: dict[str, Any] | None) -> tuple[int, int, int]:
    u = u or {}
    cached = int(((u.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0)
    return int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0), cached


class SambaNovaClient:
    def __init__(self, options: ClaudeOptions, http: httpx.Client | None = None) -> None:
        if not options.api_key:
            raise ValueError("Anthropic:ApiKey (the SambaNova API key) is not set.")
        self.options = options
        # a Claude model name is meaningless here: fall back to the SambaNova default
        self._model = DEFAULT_MODEL if options.model.lower().startswith("claude") else options.model
        base = (options.base_url or DEFAULT_BASE_URL).rstrip("/")
        self._http = http or httpx.Client(base_url=base, timeout=options.timeout_seconds,
                                          headers={"Authorization": f"Bearer {options.api_key}"})

    @property
    def model(self) -> str:
        return self._model

    def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        delay = 1.0
        for attempt in range(self.options.max_retries + 1):
            try:
                r = self._http.post("/chat/completions", json=body)
            except httpx.TransportError as e:
                if attempt >= self.options.max_retries:
                    raise RuntimeError(f"SambaNova request failed: {e}") from e
            else:
                if r.status_code < 400:
                    return r.json()
                if r.status_code not in RETRY_STATUS or attempt >= self.options.max_retries:
                    raise _HttpError(r.status_code, r.text[:300])
            time.sleep(delay)
            delay = min(delay * 2, 20.0)
        raise RuntimeError("SambaNova request failed.")

    def _chat(self, messages: list[dict[str, str]], max_tokens: int, temperature: float | None,
              response_format: dict[str, Any] | None) -> tuple[dict[str, Any], timedelta]:
        body: dict[str, Any] = {"model": self._model, "messages": messages, "max_tokens": max_tokens}
        if temperature is not None:
            body["temperature"] = temperature
        if response_format:
            body["response_format"] = response_format
        started = time.perf_counter()
        try:
            data = self._post(body)
        except _HttpError as e:
            if response_format and e.status == 400:      # server does not support json_schema output: retry in plain JSON mode
                body["response_format"] = {"type": "json_object"}
                try:
                    data = self._post(body)
                except _HttpError:
                    del body["response_format"]
                    data = self._post(body)
            else:
                raise RuntimeError(f"SambaNova returned HTTP {e.status}: {e.body}") from e
        return data, timedelta(seconds=time.perf_counter() - started)

    def call_tool(self, *, system: str, user: str, tool_name: str, tool_description: str, schema: dict[str, Any],
                  max_tokens: int | None = None, temperature: float | None = 0.0) -> ToolCallResult:
        sys_text = (f"{system}\n\n{tool_description}\n\nRespond with ONE JSON object only (no prose, no code fence) that "
                    f"conforms to this JSON schema:\n{json.dumps(schema, separators=(',', ':'))}")
        rf = {"type": "json_schema", "json_schema": {"name": tool_name, "schema": schema}}
        data, elapsed = self._chat([{"role": "system", "content": sys_text}, {"role": "user", "content": user}],
                                   max_tokens or self.options.max_tokens, temperature, rf)
        choice = (data.get("choices") or [{}])[0]
        if choice.get("finish_reason") == "length":
            raise RuntimeError("The model's answer was cut off (max_tokens reached).")
        out = extract_json((choice.get("message") or {}).get("content") or "")
        if out is None:
            raise RuntimeError("The model returned no data.")
        i, o, c = _usage(data.get("usage"))
        return ToolCallResult(out, data.get("model") or self._model, i, o, c, elapsed, choice.get("finish_reason"))

    def call_text(self, *, user: str, system: str | None = None, max_tokens: int = 64) -> TextCallResult:
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": user}]
        data, elapsed = self._chat(messages, max(max_tokens, MIN_TEXT_TOKENS), None, None)
        text = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        i, o, c = _usage(data.get("usage"))
        return TextCallResult(text, data.get("model") or self._model, i, o, c, elapsed)


class _HttpError(Exception):
    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"HTTP {status}")
        self.status, self.body = status, body
