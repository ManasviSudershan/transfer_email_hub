"""Anthropic client plus the one helper every agent uses: a call with a FORCED tool whose input_schema is the JSON schema,
so the model's answer arrives as the tool input (the replacement for Azure OpenAI strict JSON-schema output).

Usage numbers: `input_tokens` is the TOTAL input (uncached + cache reads + cache writes), like Azure's prompt_tokens, and
`cached_tokens` is the part read from the cache, so cost math (input - cached) keeps working in llm_usage.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Protocol

from transfer_agent.agents.llm.claude_options import ClaudeOptions


@dataclass(frozen=True, slots=True)
class ToolCallResult:
    data: dict[str, Any]
    model: str
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    elapsed: timedelta
    stop_reason: str | None = None


@dataclass(frozen=True, slots=True)
class TextCallResult:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    elapsed: timedelta


class ClaudeClient(Protocol):
    """What the agents depend on (fake this in tests)."""

    def call_tool(self, *, system: str, user: str, tool_name: str, tool_description: str, schema: dict[str, Any],
                  max_tokens: int | None = None, temperature: float | None = 0.0) -> ToolCallResult: ...

    def call_text(self, *, user: str, system: str | None = None, max_tokens: int = 64) -> TextCallResult: ...


def create_anthropic(options: ClaudeOptions) -> Any:
    import anthropic

    kwargs: dict[str, Any] = {"api_key": options.api_key or None, "max_retries": options.max_retries,
                              "timeout": options.timeout_seconds}
    if options.base_url:
        kwargs["base_url"] = options.base_url
    return anthropic.Anthropic(**kwargs)


def _usage(u: Any) -> tuple[int, int, int]:
    inp = getattr(u, "input_tokens", 0) or 0
    out = getattr(u, "output_tokens", 0) or 0
    read = getattr(u, "cache_read_input_tokens", 0) or 0
    write = getattr(u, "cache_creation_input_tokens", 0) or 0
    return inp + read + write, out, read


class AnthropicClaudeClient:
    def __init__(self, options: ClaudeOptions, sdk_client: Any | None = None) -> None:
        self.options = options
        self._sdk = sdk_client if sdk_client is not None else create_anthropic(options)

    @property
    def model(self) -> str:
        return self.options.model

    def call_tool(self, *, system: str, user: str, tool_name: str, tool_description: str, schema: dict[str, Any],
                  max_tokens: int | None = None, temperature: float | None = 0.0) -> ToolCallResult:
        kwargs: dict[str, Any] = dict(
            model=self.options.model,
            max_tokens=max_tokens or self.options.max_tokens,
            # static instructions first and cached; the untrusted text goes last, in the user message
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            tools=[{"name": tool_name, "description": tool_description, "input_schema": schema}],
            tool_choice={"type": "tool", "name": tool_name},
            messages=[{"role": "user", "content": user}],
        )
        # `temperature` is accepted for compatibility but not sent: current Claude models and SDKs (anthropic >= 2) manage sampling themselves
        # and reject the argument.
        started = time.perf_counter()
        r = self._sdk.messages.create(**kwargs)
        elapsed = timedelta(seconds=time.perf_counter() - started)
        block = next((b for b in r.content if getattr(b, "type", None) == "tool_use"), None)
        if block is None:
            raise RuntimeError("The model returned no data.")
        if getattr(r, "stop_reason", None) == "max_tokens":
            raise RuntimeError("The model's answer was cut off (max_tokens reached).")
        data = block.input
        if not isinstance(data, dict):
            raise RuntimeError("The model returned no data.")
        i, o, c = _usage(r.usage)
        return ToolCallResult(data, getattr(r, "model", self.options.model), i, o, c, elapsed, getattr(r, "stop_reason", None))

    def call_text(self, *, user: str, system: str | None = None, max_tokens: int = 64) -> TextCallResult:
        kwargs: dict[str, Any] = dict(model=self.options.model, max_tokens=max_tokens,
                                      messages=[{"role": "user", "content": user}])
        if system:
            kwargs["system"] = system
        started = time.perf_counter()
        r = self._sdk.messages.create(**kwargs)
        elapsed = timedelta(seconds=time.perf_counter() - started)
        text = "".join(getattr(b, "text", "") for b in r.content if getattr(b, "type", None) == "text")
        i, o, c = _usage(r.usage)
        return TextCallResult(text, getattr(r, "model", self.options.model), i, o, c, elapsed)


def create_client(options: ClaudeOptions) -> ClaudeClient:
    """The Anthropic API client, or the local Claude Code CLI one when Anthropic:Backend is "cli"."""
    if options.backend == "cli":
        from transfer_agent.agents.llm.claude_cli_client import ClaudeCliClient
        return ClaudeCliClient(options)
    if options.backend == "sambanova":
        from transfer_agent.agents.llm.sambanova_client import SambaNovaClient
        return SambaNovaClient(options)
    return AnthropicClaudeClient(options)
