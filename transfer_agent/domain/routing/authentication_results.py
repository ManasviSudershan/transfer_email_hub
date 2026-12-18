"""Reads the Authentication-Results header that the receiving server (Gmail) adds. Used by rule R2."""
from __future__ import annotations

import re
from dataclasses import dataclass

_RESULT = re.compile(r"\b(spf|dkim|dmarc)\s*=\s*([a-z]+)", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class AuthenticationResults:
    spf_pass: bool
    dkim_pass: bool
    dmarc_pass: bool
    dmarc_fail: bool
    header_present: bool

    @property
    def passed(self) -> bool:
        """Trusted when SPF or DKIM passed and DMARC did not fail. A missing header is not trusted."""
        return self.header_present and (self.spf_pass or self.dkim_pass) and not self.dmarc_fail


def parse(header: str | None) -> AuthenticationResults:
    if header is None or header.strip() == "":
        return AuthenticationResults(False, False, False, False, False)

    results = [(m.group(1).lower(), m.group(2).lower()) for m in _RESULT.finditer(header)]

    def any_(method: str, value: str) -> bool:
        return any(r[0] == method and r[1] == value for r in results)

    dmarc_pass = any_("dmarc", "pass")
    return AuthenticationResults(any_("spf", "pass"), any_("dkim", "pass"), dmarc_pass,
                                 (not dmarc_pass) and any_("dmarc", "fail"), True)
