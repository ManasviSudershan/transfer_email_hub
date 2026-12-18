"""Port of ModelPing.cs: one cheap call to prove the model is reachable (health checks)."""
from __future__ import annotations

from dataclasses import dataclass

from transfer_agent.agents.llm.claude_client import ClaudeClient

PROMPT = "Reply with exactly: Claude OK"


@dataclass(frozen=True, slots=True)
class ModelPingResult:
    reply: str
    model: str
    input_tokens: int
    output_tokens: int


class ModelPing:
    def __init__(self, client: ClaudeClient) -> None:
        self._client = client

    def ping(self) -> ModelPingResult:
        r = self._client.call_text(user=PROMPT, max_tokens=16)
        return ModelPingResult(r.text.strip(), r.model, r.input_tokens, r.output_tokens)
