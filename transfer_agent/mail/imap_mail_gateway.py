"""Port of ImapMailGateway.cs: IMAP (imaplib) for reading and filing, SMTP (smtplib) for sending. Defaults suit Gmail (993 / 465).

Not thread-safe: one worker loop owns one gateway. All message operations are UID based.
"""
from __future__ import annotations

import base64
import imaplib
import logging
import re
import smtplib
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from email import message_from_bytes, policy
from email.header import decode_header, make_header
from email.message import EmailMessage, Message
from email.utils import getaddresses, make_msgid, parseaddr, parsedate_to_datetime
from typing import Iterable, Sequence

from transfer_agent.mail.mail_models import CaseInsensitiveHeaders, InboundMessage, MailAttachment, MessageRef, OutboundMessage
from transfer_agent.mail.mail_options import MailOptions

log = logging.getLogger(__name__)

# Headers the routing rules need (R1 auto-reply/bounce, R2 SPF/DKIM). Everything else is ignored.
KEPT_HEADERS = (
    "Authentication-Results", "Auto-Submitted", "Precedence", "X-Auto-Response-Suppress",
    "List-Id", "List-Unsubscribe", "Return-Path", "X-Failed-Recipients", "Reply-To",
)

_MIN_DATE = datetime(1, 1, 1, tzinfo=timezone.utc)

# imaplib refuses commands it does not know; MOVE (RFC 6851) is supported by Gmail.
imaplib.Commands.setdefault("MOVE", ("SELECTED",))


class ImapError(RuntimeError):
    """An IMAP command that the server answered with NO / BAD."""


# --------------------------------------------------------------------------------------------------------------------------------
# helpers (pure, unit-testable)
# --------------------------------------------------------------------------------------------------------------------------------
def strip_id(message_id: str) -> str:
    """Message-ID, In-Reply-To and References are kept without angle brackets."""
    return message_id.strip().strip("<>")


def utf7_encode(name: str) -> str:
    """Modified UTF-7 (RFC 3501 section 5.1.3) for mailbox names."""
    out: list[str] = []
    pending: list[str] = []

    def flush() -> None:
        if pending:
            raw = "".join(pending).encode("utf-16-be")
            out.append("&" + base64.b64encode(raw).decode("ascii").rstrip("=").replace("/", ",") + "-")
            pending.clear()

    for ch in name:
        if 0x20 <= ord(ch) <= 0x7E:
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            pending.append(ch)
    flush()
    return "".join(out)


def utf7_decode(name: str) -> str:
    def repl(m: re.Match[str]) -> str:
        body = m.group(1)
        if body == "":
            return "&"
        b64 = body.replace(",", "/")
        b64 += "=" * (-len(b64) % 4)
        return base64.b64decode(b64).decode("utf-16-be")

    return re.sub(r"&([^-]*)-", repl, name)


def quote_mailbox(name: str) -> str:
    """A mailbox name as an IMAP quoted string (imaplib does not quote for us)."""
    return '"' + utf7_encode(name).replace("\\", "\\\\").replace('"', '\\"') + '"'


_LIST_RE = re.compile(r'^\((?P<flags>[^)]*)\)\s+(?P<delim>"(?:[^"\\]|\\.)*"|NIL)\s+(?P<name>.*)$', re.DOTALL)


def parse_list_response(items: Sequence[object]) -> list[tuple[str, str | None, str]]:
    """Parses the data of an IMAP LIST response -> [(name, delimiter, flags)]."""
    result: list[tuple[str, str | None, str]] = []
    for item in items:
        if item is None:
            continue
        if isinstance(item, tuple):  # name sent as a literal: (b'(flags) "/" {n}', b'name')
            head = item[0].decode("utf-8", "replace")
            m = _LIST_RE.match(re.sub(r"\s*\{\d+\}\s*$", " X", head))
            if not m:
                continue
            raw_name = item[1].decode("utf-8", "replace")
        else:
            text = item.decode("utf-8", "replace") if isinstance(item, bytes) else str(item)
            m = _LIST_RE.match(text.strip())
            if not m:
                continue
            raw_name = m.group("name").strip()
            if raw_name.startswith('"') and raw_name.endswith('"') and len(raw_name) >= 2:
                raw_name = re.sub(r"\\(.)", r"\1", raw_name[1:-1])
        delim = m.group("delim")
        delim_value = None if delim == "NIL" else re.sub(r"\\(.)", r"\1", delim[1:-1])
        result.append((utf7_decode(raw_name), delim_value, m.group("flags")))
    return result


def parse_header_block(raw: bytes) -> Message:
    return message_from_bytes(raw, policy=policy.default)


def _header_text(msg: Message, name: str) -> str | None:
    try:
        value = msg[name]
    except Exception:  # a header the default policy cannot parse
        value = msg.get(name)
        if value is not None and not isinstance(value, str):
            value = str(value)
    return None if value is None else str(value)


def _decode_words(value: str) -> str:
    if "=?" in value and "?=" in value:
        try:
            return str(make_header(decode_header(value)))
        except Exception:
            return value
    return value


def parse_date(value: str | None) -> datetime:
    if not value or not value.strip():
        return _MIN_DATE
    try:
        d = parsedate_to_datetime(value)
    except Exception:
        return _MIN_DATE
    return d if d.tzinfo is not None else d.replace(tzinfo=timezone.utc)


def _mailboxes(msg: Message, name: str) -> list[tuple[str, str]]:
    """[(display name, address)] of an address header, groups flattened."""
    try:
        header = msg[name]
        if header is None:
            return []
        return [(a.display_name, a.addr_spec) for a in header.addresses]
    except Exception:
        values = [str(v) for v in msg.get_all(name, [])]
        return [(n, a) for n, a in getaddresses(values) if a]


def _is_attachment(part: Message) -> bool:
    disp = part.get_content_disposition()
    if part.get("Content-Disposition") is not None and disp is not None:
        return disp == "attachment"
    return not (part.get_content_maintype() in ("text", "multipart"))


def _attachments(msg: Message) -> list[MailAttachment]:
    result: list[MailAttachment] = []

    def visit(part: Message) -> None:
        ctype = part.get_content_type()
        if ctype.startswith("multipart/"):
            for child in part.get_payload() or []:  # type: ignore[union-attr]
                visit(child)
            return
        if not _is_attachment(part):
            return
        if ctype == "message/rfc822":  # not a MimePart in MimeKit: the whole entity is written out
            result.append(MailAttachment("message.eml", ctype, part.as_bytes()))
            return
        filename = part.get_filename()
        filename = _decode_words(filename) if filename else "attachment"
        content = part.get_payload(decode=True)
        result.append(MailAttachment(filename, ctype, content if isinstance(content, bytes) else b""))

    visit(msg)
    return result


def _body_text(part: Message | None) -> str | None:
    if part is None:
        return None
    try:
        return part.get_content()  # type: ignore[attr-defined]
    except Exception:
        payload = part.get_payload(decode=True) or b""
        return payload.decode(part.get_content_charset() or "utf-8", "replace")


def map_message(folder: str, uid: int, msg: EmailMessage) -> InboundMessage:
    """MimeMessage -> InboundMessage (Map in ImapMailGateway.cs)."""
    headers = CaseInsensitiveHeaders()
    for name in KEPT_HEADERS:
        value = _header_text(msg, name)
        if value is not None and value.strip():
            headers[name] = " ".join(value.split())

    from_boxes = _mailboxes(msg, "From")
    from_name, from_addr = from_boxes[0] if from_boxes else ("", "")

    mid_raw = _header_text(msg, "Message-ID")
    m = re.search(r"<([^>]*)>", mid_raw or "")
    mid = m.group(1) if m else (mid_raw or "")
    message_id = strip_id(mid) if mid.strip() else f"missing-{folder}-{uid}"

    irt_raw = _header_text(msg, "In-Reply-To")
    in_reply_to = None
    if irt_raw is not None and irt_raw.strip():
        im = re.search(r"<([^>]*)>", irt_raw)
        in_reply_to = strip_id(im.group(1)) if im else strip_id(irt_raw)

    refs_raw = " ".join(str(v) for v in msg.get_all("References", []))
    references = [strip_id(r) for r in re.findall(r"<([^>]*)>", refs_raw)]

    text_part = msg.get_body(preferencelist=("plain",))
    html_part = msg.get_body(preferencelist=("html",))

    subject = _header_text(msg, "Subject") or ""
    return InboundMessage(
        folder=folder,
        uid=uid,
        message_id=message_id,
        in_reply_to=in_reply_to,
        references=references,
        from_address=(from_addr or "").lower(),
        from_name=from_name if from_name and from_name.strip() else None,
        to=[a.lower() for _, a in _mailboxes(msg, "To")],
        subject=subject,
        date=parse_date(_header_text(msg, "Date")),
        text_body=_body_text(text_part) or "",
        html_body=_body_text(html_part),
        headers=headers,
        attachments=_attachments(msg),
    )


# --------------------------------------------------------------------------------------------------------------------------------
# gateway
# --------------------------------------------------------------------------------------------------------------------------------
class ImapMailGateway:
    def __init__(self, options: MailOptions) -> None:
        self._options = options
        # One IMAP connection PER THREAD: the mail loop sits in IDLE on its connection, and imaplib refuses any other command on a
        # connection that is idling, so the reminder loop, staff alerts and the web portal must not share it.
        self._local = threading.local()
        self._delimiter = "/"

    @property
    def _imap(self) -> "imaplib.IMAP4_SSL | None":
        return getattr(self._local, "imap", None)

    @_imap.setter
    def _imap(self, value: "imaplib.IMAP4_SSL | None") -> None:
        self._local.imap = value

    @property
    def _password(self) -> str:
        return self._options.app_password.replace(" ", "")

    # --- connection
    def _alive(self) -> bool:
        if self._imap is None:
            return False
        try:
            self._imap.noop()
            return True
        except Exception:
            return False

    @property
    def _client(self) -> imaplib.IMAP4_SSL:
        if self._imap is None:
            self.connect()   # first use on this thread
        if self._imap is None:
            raise ImapError("Not connected: call connect() first")
        return self._imap

    def connect(self) -> None:
        """Safe to call repeatedly: logs in again only if the connection was lost."""
        if self._alive():
            return
        self._drop()
        imap = imaplib.IMAP4_SSL(self._options.imap_host, self._options.imap_port)
        try:
            self._check(imap.login(self._options.user, self._password), "LOGIN")
        except BaseException:
            try:
                imap.shutdown()
            except Exception:
                pass
            raise
        self._imap = imap

    def _drop(self) -> None:
        if self._imap is not None:
            try:
                self._imap.shutdown()
            except Exception:
                pass
            self._imap = None

    @staticmethod
    def _check(result: tuple, what: str) -> list:
        typ, data = result
        if typ != "OK":
            detail = b" ".join(d for d in (data or []) if isinstance(d, bytes)).decode("utf-8", "replace")
            raise ImapError(f"IMAP {what} failed: {typ} {detail}".strip())
        return list(data or [])

    def _select(self, folder: str, readonly: bool) -> int:
        data = self._check(self._client.select(quote_mailbox(folder), readonly=readonly), f"SELECT {folder}")
        return int(data[0]) if data and data[0] is not None else 0

    # --- folders
    def _list_all(self) -> list[tuple[str, str | None, str]]:
        entries = parse_list_response(self._check(self._client.list('""', '"*"'), "LIST"))
        for _, delim, _ in entries:
            if delim:
                self._delimiter = delim
                break
        return entries

    def list_folders(self) -> list[str]:
        return [name for name, _, _ in self._list_all()]

    def count_messages(self, folder: str) -> int:
        count = self._select(folder, readonly=True)
        try:
            self._client.close()
        except Exception:
            pass
        return count

    def ensure_folders(self, folders: Iterable[str]) -> None:
        """Creates any folder in the list that does not exist yet (Gmail shows them as labels)."""
        existing = {f.lower() for f in self.list_folders()}
        for name in folders:
            if name.lower() not in existing:
                self._create_path(name, existing)

    def _create_path(self, path: str, existing: set[str]) -> None:
        """"BU-Transfer/01-Intake" creates the parent first when it is missing."""
        current = ""
        for part in (p for p in path.split("/") if p):
            current = part if not current else current + self._delimiter + part
            if current.lower() in existing:
                continue
            self._check(self._client.create(quote_mailbox(current)), f"CREATE {current}")
            existing.add(current.lower())

    # --- reading
    def list_messages(self, folder: str = "INBOX") -> list[MessageRef]:
        """Every message in the folder, oldest first, headers only. Read/unread is ignored on purpose."""
        count = self._select(folder, readonly=True)
        if count == 0:
            return []
        uidvalidity = self._uid_validity()
        data = self._check(self._client.uid("FETCH", "1:*", "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID SUBJECT)])"), "FETCH")
        refs: list[MessageRef] = []
        for i, item in enumerate(data):
            if not isinstance(item, tuple):
                continue
            head = item[0].decode("utf-8", "replace")
            um = re.search(r"UID (\d+)", head)
            if not um:  # some servers send the UID after the literal
                tail = data[i + 1] if i + 1 < len(data) else b""
                um = re.search(r"UID (\d+)", tail.decode("utf-8", "replace") if isinstance(tail, bytes) else "")
            if not um:
                continue
            uid = int(um.group(1))
            hdr = parse_header_block(item[1])
            mid_raw = _header_text(hdr, "Message-ID")
            mm = re.search(r"<([^>]*)>", mid_raw or "")
            mid = mm.group(1) if mm else (mid_raw or "")
            message_id = strip_id(mid) if mid.strip() else f"missing-{uidvalidity}-{uid}"
            refs.append(MessageRef(folder, uid, message_id, _header_text(hdr, "Subject") or ""))
        refs.sort(key=lambda r: r.uid)
        return refs

    def _uid_validity(self) -> int:
        typ, data = self._client.response("UIDVALIDITY")
        try:
            return int(data[-1]) if data and data[-1] is not None else 0
        except (TypeError, ValueError):
            return 0

    def get_message(self, folder: str, uid: int) -> InboundMessage:
        self._select(folder, readonly=True)
        data = self._check(self._client.uid("FETCH", str(uid), "(BODY.PEEK[])"), f"FETCH {uid}")
        raw = next((d[1] for d in data if isinstance(d, tuple)), None)
        if raw is None:
            raise ImapError(f"Message {uid} not found in {folder}")
        msg = message_from_bytes(raw, policy=policy.default)
        return map_message(folder, uid, msg)  # type: ignore[arg-type]

    # --- filing
    def copy(self, folder: str, uid: int, destination: str) -> None:
        """Adds the message to another folder (a Gmail label) without removing it from this one."""
        self._select(folder, readonly=False)
        self._check(self._client.uid("COPY", str(uid), quote_mailbox(destination)), f"COPY {uid} to {destination}")

    def move(self, folder: str, uid: int, destination: str) -> None:
        self._select(folder, readonly=False)
        imap = self._client
        caps = {c.upper() for c in imap.capabilities}
        if "MOVE" in caps:
            self._check(imap.uid("MOVE", str(uid), quote_mailbox(destination)), f"MOVE {uid} to {destination}")
            return
        self._check(imap.uid("COPY", str(uid), quote_mailbox(destination)), f"COPY {uid} to {destination}")
        self._check(imap.uid("STORE", str(uid), "+FLAGS.SILENT", r"(\Deleted)"), f"STORE {uid}")
        if "UIDPLUS" in caps:
            self._check(imap.uid("EXPUNGE", str(uid)), f"UID EXPUNGE {uid}")
        else:
            self._check(imap.expunge(), "EXPUNGE")

    def append(self, folder: str, message: OutboundMessage) -> None:
        """Files a copy of a message in one of our own folders without sending it (used for the staff alerts in 97-Escalations)."""
        mime, _ = self._build_mime(message)
        self._check(self._client.append(quote_mailbox(folder), r"(\Seen)", None, mime.as_bytes()), f"APPEND to {folder}")

    # --- sending
    def send(self, message: OutboundMessage) -> str:
        # ".invalid" is a reserved name that never exists: the tests and the demo use it for their made-up students and evaluators, so even
        # if the live worker meets such a case it can never send a real email (or a bounce) to anyone.
        if message.to.strip().lower().endswith(".invalid"):
            return f"not-sent-{uuid.uuid4().hex}@test.invalid"

        mime, message_id = self._build_mime(message)
        opts = self._options
        if opts.smtp_port == 465:
            smtp: smtplib.SMTP = smtplib.SMTP_SSL(opts.smtp_host, opts.smtp_port, timeout=60)
        else:
            smtp = smtplib.SMTP(opts.smtp_host, opts.smtp_port, timeout=60)
            smtp.starttls()
        try:
            smtp.login(opts.user, self._password)
            smtp.send_message(mime, from_addr=opts.user, to_addrs=[parseaddr(message.to)[1] or message.to])
        finally:
            try:
                smtp.quit()
            except Exception:
                pass
        return message_id

    def _build_mime(self, message: OutboundMessage) -> tuple[EmailMessage, str]:
        opts = self._options
        mime = EmailMessage(policy=policy.SMTP)
        mime["From"] = opts.user
        mime["To"] = message.to
        mime["Subject"] = re.sub(r"[\r\n]+", " ", message.subject)
        message_id = make_msgid(domain=opts.user.split("@")[-1])  # "<unique@domain>"
        mime["Message-ID"] = message_id
        if message.in_reply_to and message.in_reply_to.strip():
            mime["In-Reply-To"] = f"<{strip_id(message.in_reply_to)}>"
        refs = [f"<{strip_id(r)}>" for r in (message.references or [])]
        if refs:
            mime["References"] = " ".join(refs)

        # Marks our own mail so that auto-reply and loop protection can recognise it.
        mime["Auto-Submitted"] = "auto-generated"
        for k, v in (message.headers or {}).items():
            del mime[k]
            mime[k] = v

        mime.set_content(message.text_body)
        if message.html_body is not None:
            mime.add_alternative(message.html_body, subtype="html")
        for a in message.attachments or []:
            ctype = a.content_type.split(";")[0].strip() or "application/octet-stream"
            maintype, _, subtype = ctype.partition("/")
            mime.add_attachment(a.content, maintype=maintype or "application", subtype=subtype or "octet-stream", filename=a.file_name)
        return mime, strip_id(message_id)

    # --- waiting
    def wait_for_new_mail(self, timeout: timedelta) -> bool:
        """IMAP IDLE (the server pushes a notification when the INBOX grows). On Gmail the push can lag delivery by ~25 s, which is
        acceptable here. Falls back to a NOOP poll (every 3 s) if the server or the Python version has no IDLE.
        Callers should pass a timeout well under 29 minutes: servers drop idle connections after that."""
        imap = self._client
        before = self._select("INBOX", readonly=True)
        deadline = time.monotonic() + timeout.total_seconds()
        count = before
        caps = {c.upper() for c in imap.capabilities}

        if "IDLE" in caps and hasattr(imap, "idle"):
            remaining = max(0.0, deadline - time.monotonic())
            try:
                with imap.idle(duration=remaining) as idler:  # type: ignore[attr-defined]
                    for typ, data in idler:
                        if typ == "EXISTS":
                            count = int(data[-1])
                            if count > before:
                                break
            except (TimeoutError, OSError):
                pass
        else:
            while time.monotonic() < deadline and count <= before:
                imap.noop()
                typ, data = imap.response("EXISTS")
                if data and data[-1] is not None:
                    count = int(data[-1])
                if count <= before:
                    time.sleep(min(3.0, max(0.0, deadline - time.monotonic())))
        return count > before

    def close(self) -> None:
        if self._imap is not None:
            try:
                self._imap.logout()
            except Exception:
                pass
            self._drop()

    def __enter__(self) -> "ImapMailGateway":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
