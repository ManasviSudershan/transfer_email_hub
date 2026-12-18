"""Small in-memory fakes shared by the stage tests of the worker services."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from transfer_agent.data.repositories.email_template_repository import EmailTemplate
from transfer_agent.mail.mail_models import CaseInsensitiveHeaders, InboundMessage
from transfer_agent.infrastructure.guarded_mail_sender import SendOutcome

TEMPLATES = {
    "evaluator_packet": ("[{{ case_id }}] [{{ token }}] {{ department }} ({{ items.size }})",
                         "Hello {{ evaluator_name }}\n{{ for it in items }}{{ it.label }} {{ it.code }} {{ it.recommendation }} | {{ it.reply_line }} | {{ it.credits_line }}\n{{ end }}",
                         None),
    "evaluator_reminder": ("Reminder [{{ case_id }}] [{{ token }}] {{ original_subject }}",
                           "{{ days }} days, final={{ final }}\n{{ for w in waiting }}{{ w.label }} {{ w.code }}\n{{ end }}", None),
    "decision_confirm": ("{{ subject }}",
                         "{{ for d in decisions }}{{ d.label }}: {{ d.text }}\n{{ end }}{{ for e in errors }}ERR {{ e }}\n{{ end }}"
                         "{{ for w in waiting }}WAIT {{ w }}\n{{ end }}final={{ final }} confirm={{ mailto_confirm }}\n{{ for n in notes }}NOTE {{ n }}\n{{ end }}", None),
    "decision_notice": ("{{ subject }}", "{{ message }}", None),
    "student_question": ("{{ subject }}", "{{ first_name }}: {{ course }} {{ question }}", None),
    "staff_alert": ("Alert {{ case_id }}: {{ headline }}", "{{ reason }} / {{ action }} / {{ student }}", None),
    "status_update": ("{{ subject }}", "{{ intro }} {{ headline }} {{ secured_credits }}", None),
    "posting_list": ("Posting list ({{ rows }})", "{{ for c in cases }}{{ c.case_id }} {{ c.credits }}\n{{ end }}", None),
    "case_closed": ("{{ subject }}", "{{ first_name }} closed {{ posted_credits }}", None),
}


class FakeTemplates:
    def get(self, key: str) -> EmailTemplate:
        s, t, h = TEMPLATES[key]
        return EmailTemplate(key, s, t, h)


class FakeSender:
    """Records every send(message, kind, case_id); `block` makes it refuse like the circuit breaker."""

    def __init__(self, block: bool = False) -> None:
        self.sent: list[tuple] = []
        self.block = block

    def send(self, message, kind, case_id=None):
        if self.block:
            return SendOutcome(False, None, "blocked for the test")
        self.sent.append((message, kind, case_id))
        return SendOutcome(True, f"mid-{len(self.sent)}", None)


def make_message(subject: str = "Re: [BU-TC-2026-0001] [DEC-1.1.0123456789abcdef] packet", body: str = "", sender: str = "eval@bu.example",
                 message_id: str = "m1") -> InboundMessage:
    return InboundMessage("INBOX", 1, message_id, None, [], sender, None, ["agent@example.com"], subject,
                          datetime(2026, 1, 1, tzinfo=timezone.utc), body, None, CaseInsensitiveHeaders(), [])


def ns(**kw) -> SimpleNamespace:
    return SimpleNamespace(**kw)
