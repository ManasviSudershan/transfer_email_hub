"""Port of LlmUsageRepository.cs: every model call is recorded with its case, agent and tokens."""
from __future__ import annotations

from dataclasses import dataclass

from transfer_agent.data.connection import SqlConnectionFactory


@dataclass(frozen=True, slots=True)
class LlmUsageRow:
    case_id: str | None
    agent: str
    model: str | None
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    elapsed_ms: int | None
    note: str | None


class LlmUsageRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def record(self, r: LlmUsageRow) -> None:
        self._f.execute(
            """INSERT INTO llm_usage (case_id, agent, model, input_tokens, output_tokens, cached_tokens, elapsed_ms, note)
              VALUES (@CaseId, @Agent, @Model, @InputTokens, @OutputTokens, @CachedTokens, @ElapsedMs, @Note)""", r)
