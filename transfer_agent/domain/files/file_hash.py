"""File identity for duplicate detection and the audit trail."""
from __future__ import annotations

import hashlib


def sha256_hex(content: bytes) -> str:
    """Lower-case hex SHA-256."""
    return hashlib.sha256(content).hexdigest().lower()
