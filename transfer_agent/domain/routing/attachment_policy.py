"""What we will open (readable) and what we will never open (unsafe). Used by routing rules R2 and R6 and by file storage."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

MAX_BYTES = 15 * 1024 * 1024


class AttachmentStatus(Enum):
    Accepted = 0
    Unsafe = 1
    Unsupported = 2
    TooLarge = 3
    Empty = 4


@dataclass(frozen=True, slots=True)
class AttachmentVerdict:
    """Reason is plain language, shown to the student and kept in the documents table."""

    status: AttachmentStatus
    reason: str

    @property
    def accepted(self) -> bool:
        return self.status == AttachmentStatus.Accepted


_READABLE = frozenset({".pdf", ".docx", ".doc", ".png", ".jpg", ".jpeg", ".tif", ".tiff"})

# Executables, scripts, shortcuts, disk images and macro-enabled Office files.
_BLOCKED = frozenset({
    ".exe", ".dll", ".com", ".scr", ".bat", ".cmd", ".msi", ".msp", ".js", ".jse", ".vbs", ".vbe", ".wsf", ".wsh",
    ".ps1", ".psm1", ".jar", ".lnk", ".hta", ".reg", ".iso", ".img", ".cpl", ".inf", ".sh",
    ".docm", ".dotm", ".xlsm", ".xltm", ".xlam", ".pptm", ".potm", ".ppam", ".sldm",
})

_BLOCKED_CONTENT_TYPES = (
    "application/x-msdownload", "application/x-dosexec", "application/x-msdos-program", "application/x-sh",
    "application/java-archive",
)

_RLO = "‮"


def _get_extension(path: str) -> str:
    """Path.GetExtension: from the last dot of the final segment (a leading dot counts); empty when none or trailing."""
    leaf = path.replace("\\", "/").rsplit("/", 1)[-1]
    i = leaf.rfind(".")
    if i < 0 or i == len(leaf) - 1:
        return ""
    return leaf[i:]


def _clean(file_name: str) -> str:
    return file_name.strip().rstrip(". ")


def is_unsafe(file_name: str, content_type: str) -> bool:
    name = _clean(file_name)
    # U+202E (right-to-left override) makes "invoice-fdp.exe" display as "invoice-exe.pdf".
    if _RLO in name:
        return True

    # Every dot-separated part after the first counts, so "transcript.pdf.exe" is caught.
    parts = name.split(".")[1:]
    if any(("." + p.strip()).lower() in _BLOCKED for p in parts):
        return True

    ctype = content_type.lower()
    return ctype in _BLOCKED_CONTENT_TYPES or "macroenabled" in ctype


def is_readable_document(file_name: str, size_bytes: int) -> bool:
    return 0 < size_bytes <= MAX_BYTES and _get_extension(_clean(file_name)).lower() in _READABLE


def assess(file_name: str, content_type: str, size_bytes: int) -> AttachmentVerdict:
    """One verdict per attachment, checked in order of seriousness."""
    if is_unsafe(file_name, content_type):
        return AttachmentVerdict(AttachmentStatus.Unsafe, "a program, script or macro-enabled file")
    if size_bytes <= 0:
        return AttachmentVerdict(AttachmentStatus.Empty, "empty file")
    if size_bytes > MAX_BYTES:
        return AttachmentVerdict(AttachmentStatus.TooLarge, "larger than 15 MB")
    if _get_extension(_clean(file_name)).lower() not in _READABLE:
        return AttachmentVerdict(AttachmentStatus.Unsupported, "a file type we cannot read")
    return AttachmentVerdict(AttachmentStatus.Accepted, "")
