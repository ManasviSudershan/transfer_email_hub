"""Port of EmailTemplateRepository.cs. Email templates live in the database (email_templates); edit them there, no redeploy needed."""
from __future__ import annotations

from dataclasses import dataclass

from transfer_agent.data.connection import InvalidOperationError, SqlConnectionFactory, map_row


@dataclass(frozen=True, slots=True)
class EmailTemplate:
    key: str
    subject_template: str
    text_template: str
    html_template: str | None


class EmailTemplateRepository:
    def __init__(self, factory: SqlConnectionFactory) -> None:
        self._f = factory

    def get(self, key: str) -> EmailTemplate:
        row = self._f.query_one(
            """SELECT template_key AS "key", subject_template AS SubjectTemplate, text_template AS TextTemplate, html_template AS HtmlTemplate
              FROM email_templates WHERE template_key = @key""", {"key": key})
        if row is None:
            raise InvalidOperationError(f"Email template '{key}' not found in email_templates.")
        return map_row(EmailTemplate, row)
