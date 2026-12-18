"""Claude backend that runs the local Claude Code CLI in headless mode (`claude -p`) instead of calling the Anthropic API.

It uses whatever the CLI is logged in with (a Claude subscription works), so no API key or API credit is needed. Same interface as
AnthropicClaudeClient, so the agents do not change. Config: Anthropic:Backend = "cli", Anthropic:CliPath = path to claude(.exe)
(empty = look it up on PATH, then in the VS Code extension folder).

Safety: the CLI runs with NO tools (`--tools ""`), in an empty temp folder, with no session saved, so the untrusted document text it
reads can only produce an answer, never run a command or touch a file. The system prompt goes in a temp file and the user text on stdin.
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import tempfile
import time
from datetime import timedelta
from typing import Any

from transfer_agent.agents.llm.claude_client import TextCallResult, ToolCallResult
from transfer_agent.agents.llm.claude_options import ClaudeOptions


def find_cli(configured: str = "") -> str:
    if configured:
        if os.path.isfile(configured):
            return configured
        raise FileNotFoundError(f"Anthropic:CliPath '{configured}' does not exist.")
    on_path = shutil.which("claude")
    if on_path:
        return on_path
    home = os.path.expanduser("~")
    for pattern in (os.path.join(home, ".vscode", "extensions", "anthropic.claude-code-*", "resources", "native-binary", "claude*"),
                    os.path.join(home, ".claude", "local", "claude*")):
        hits = sorted(h for h in glob.glob(pattern) if os.path.isfile(h))
        if hits:
            return hits[-1]
    raise FileNotFoundError("The claude CLI was not found. Install Claude Code, or set Anthropic:CliPath to the claude executable.")


def _usage(d: dict[str, Any]) -> tuple[int, int, int]:
    u = d.get("usage") or {}
    read = int(u.get("cache_read_input_tokens") or 0)
    write = int(u.get("cache_creation_input_tokens") or 0)
    inp = int(u.get("input_tokens") or 0)
    return inp + read + write, int(u.get("output_tokens") or 0), read


class ClaudeCliClient:
    def __init__(self, options: ClaudeOptions) -> None:
        self.options = options
        self._cli = find_cli(options.cli_path)

    @property
    def model(self) -> str:
        return self.options.model

    def _run(self, *, user: str, system: str | None, schema: dict[str, Any] | None) -> tuple[dict[str, Any], timedelta]:
        with tempfile.TemporaryDirectory(prefix="claude-cli-") as work:
            cmd = [self._cli, "-p", "--output-format", "json", "--tools", "", "--no-session-persistence", "--model", self.options.model]
            if system:
                path = os.path.join(work, "system.txt")
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(system)
                cmd += ["--system-prompt-file", path]
            if schema is not None:
                cmd += ["--json-schema", json.dumps(schema, separators=(",", ":"))]
            env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}   # make the CLI use its own login
            started = time.perf_counter()
            try:
                p = subprocess.run(cmd, input=user.encode("utf-8"), capture_output=True, cwd=work, env=env,
                                   timeout=max(self.options.timeout_seconds, 180.0))
            except subprocess.TimeoutExpired as e:
                raise RuntimeError("The claude CLI timed out.") from e
            elapsed = timedelta(seconds=time.perf_counter() - started)
        out = p.stdout.decode("utf-8", "replace").strip()
        try:
            data = json.loads(out)
        except ValueError:
            raise RuntimeError(f"The claude CLI returned no JSON (exit {p.returncode}): {(out or p.stderr.decode('utf-8', 'replace'))[:300]}")
        if p.returncode != 0 or data.get("is_error"):
            raise RuntimeError(f"The claude CLI failed: {str(data.get('result') or p.stderr.decode('utf-8', 'replace'))[:300]}")
        return data, elapsed

    def call_tool(self, *, system: str, user: str, tool_name: str, tool_description: str, schema: dict[str, Any],
                  max_tokens: int | None = None, temperature: float | None = 0.0) -> ToolCallResult:
        data, elapsed = self._run(user=user, system=f"{system}\n\n{tool_description}".strip(), schema=schema)
        out = data.get("structured_output")
        if out is None:
            try:
                out = json.loads(data.get("result") or "")
            except ValueError:
                out = None
        if not isinstance(out, dict):
            raise RuntimeError("The model returned no data.")
        i, o, c = _usage(data)
        model = next(iter(data.get("modelUsage") or {}), self.options.model)
        return ToolCallResult(out, model, i, o, c, elapsed, data.get("stop_reason"))

    def call_text(self, *, user: str, system: str | None = None, max_tokens: int = 64) -> TextCallResult:
        data, elapsed = self._run(user=user, system=system, schema=None)
        i, o, c = _usage(data)
        model = next(iter(data.get("modelUsage") or {}), self.options.model)
        return TextCallResult(str(data.get("result") or ""), model, i, o, c, elapsed)
