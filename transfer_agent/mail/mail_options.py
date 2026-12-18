"""Port of MailOptions.cs."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class MailOptions:
    imap_host: str = "imap.gmail.com"
    imap_port: int = 993
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 465
    user: str = ""
    app_password: str = ""
