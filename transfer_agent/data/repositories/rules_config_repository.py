"""Port of RulesConfigRepository.cs: the rules engine's settings live in SQL Server (rule_settings); edit a row there and the next evaluation uses it."""
from __future__ import annotations

from dataclasses import dataclass

from transfer_agent.data.connection import SqlConnectionFactory, map_rows


@dataclass(frozen=True, slots=True)
class RuleSettingRow:
    key: str
    value: str
    confirmed: bool
    source: str | None
    description: str | None


class RulesConfigRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def get_all(self) -> list[RuleSettingRow]:
        return map_rows(RuleSettingRow, self._f.query(
            "SELECT setting_key AS key, value AS Value, confirmed AS Confirmed, source AS Source, description AS Description FROM rule_settings ORDER BY setting_key"))

    def load(self) -> "RulesConfig":  # noqa: F821
        from transfer_agent.domain.rules.rules_config import RulesConfig

        return RulesConfig.from_settings([(r.key, r.value, r.confirmed) for r in self.get_all()])
