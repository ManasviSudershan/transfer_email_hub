"""Port of OutcomeDeriver.cs: learning outcomes for a catalogue entry, from its title, description and prerequisites only."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from transfer_agent.agents.llm.claude_client import ClaudeClient

SYSTEM_PROMPT = (
    "You write learning outcomes for a university course catalogue entry that is used to compare courses between institutions. "
    "Use ONLY information stated or directly implied by the course title, description and prerequisites. "
    "Do not add topics, tools, methods or skills that are not present in that text. "
    "Write 3 to 5 outcomes, each one sentence starting with a verb such as Explain, Apply, Analyze, Design or Evaluate. "
    "Return JSON only, in the form {\"outcomes\": [\"...\"]}."
)

SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["outcomes"],
    "properties": {"outcomes": {"type": "array", "items": {"type": "string"}}},
}


@dataclass(frozen=True, slots=True)
class DerivedOutcomes:
    outcomes: list[str]
    model: str
    input_tokens: int
    output_tokens: int


class OutcomeDeriver:
    def __init__(self, client: ClaudeClient) -> None:
        self._client = client

    def derive(self, code: str, title: str, description: str, prerequisites: str | None = None) -> DerivedOutcomes:
        user = (f"Course: {code} - {title}\nDescription: {description}\n"
                f"Prerequisites: {prerequisites if prerequisites is not None else 'none stated'}")
        r = self._client.call_tool(system=SYSTEM_PROMPT, user=user, tool_name="outcomes",
                                   tool_description="Record the learning outcomes.", schema=SCHEMA,
                                   max_tokens=1024, temperature=0.0)
        outcomes = [s.strip() for s in r.data["outcomes"] if s is not None and s.strip()]
        return DerivedOutcomes(outcomes, r.model, r.input_tokens, r.output_tokens)
