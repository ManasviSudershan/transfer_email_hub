"""Task 6.3, second step: when an evaluator answers in free text, a model reads it and returns the same lines the regex would have produced.

The result goes through the same checks, is marked as interpreted, and is ALWAYS read back for confirmation before anything happens.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Protocol

from transfer_agent.domain.decisions.reply_parser import PacketItemInfo, ReplyLine


@dataclass(frozen=True, slots=True)
class InterpretationResult:
    lines: Sequence[ReplyLine]
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    elapsed: timedelta = field(default_factory=lambda: timedelta(0))


class IDecisionInterpreter(Protocol):
    def interpret(self, reply_text: str, items: Sequence[PacketItemInfo]) -> InterpretationResult: ...
