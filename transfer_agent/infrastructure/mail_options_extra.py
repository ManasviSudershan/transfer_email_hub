"""Port of MailOptionsExtra.cs: the secret key that signs evaluator decision tokens (task 6.2).
Kept in config.local.json / environment (Decision:HmacKey), never in the repository."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(slots=True)
class DecisionOptions:
    hmac_key: str = ""

    def key(self) -> bytes:
        if self.hmac_key is None or self.hmac_key.strip() == "" or len(self.hmac_key) < 16:
            raise RuntimeError('Decision:HmacKey is not set. Put a random 32+ character value in config.local.json under "Decision": {"HmacKey": "..."} '
                               "or set the environment variable Decision__HmacKey.")
        return self.hmac_key.encode("utf-8")

    @classmethod
    def from_config(cls, config: Mapping[str, Any] | None) -> "DecisionOptions":
        """`config` is the whole settings dict (with a `Decision` section) or the section itself."""
        cfg: Mapping[str, Any] = config or {}
        section = cfg.get("Decision", cfg)
        value = section.get("HmacKey")
        return cls(hmac_key="" if value is None else str(value))
