"""ImapMailGateway pieces that need no server: message mapping, UTF-7 names, LIST parsing, outbound MIME."""
from email import message_from_bytes, policy

from transfer_agent.mail.imap_mail_gateway import (ImapMailGateway, map_message, parse_list_response, quote_mailbox, strip_id, utf7_decode,
                                                   utf7_encode)
from transfer_agent.mail.mail_models import MailAttachment, OutboundMessage
from transfer_agent.mail.mail_options import MailOptions

RAW = (
    b"Return-Path: <bounce@x.org>\r\n"
    b"Authentication-Results: mx.google.com;\r\n\tspf=pass smtp.mailfrom=s@school.edu;\r\n\tdkim=pass header.i=@school.edu\r\n"
    b"From: =?utf-8?q?Jos=C3=A9_Student?= <Student@School.EDU>\r\n"
    b"To: Evaluator <Eval@bu.edu>, other@bu.edu\r\n"
    b"Subject: =?utf-8?q?Re=3A_Transfer_=E2=9C=93?= [BU-TC-2026-0001]\r\n"
    b"Date: Tue, 03 Feb 2026 10:00:00 -0500\r\n"
    b"Message-ID: <abc123@mail.school.edu>\r\n"
    b"In-Reply-To: <prev@bu.edu>\r\n"
    b"References: <first@bu.edu>\r\n <prev@bu.edu>\r\n"
    b"MIME-Version: 1.0\r\n"
    b"Content-Type: multipart/mixed; boundary=B1\r\n\r\n"
    b"--B1\r\nContent-Type: multipart/alternative; boundary=B2\r\n\r\n"
    b"--B2\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nHello plain\r\n"
    b"--B2\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<p>Hello html</p>\r\n--B2--\r\n"
    b"--B1\r\nContent-Type: application/pdf; name=t.pdf\r\nContent-Disposition: attachment; filename=\"transcript.pdf\"\r\n"
    b"Content-Transfer-Encoding: base64\r\n\r\nJVBERi0xLjQK\r\n"
    b"--B1\r\nContent-Type: image/png\r\nContent-Disposition: inline; filename=\"logo.png\"\r\nContent-Transfer-Encoding: base64\r\n\r\niVBORw0K\r\n"
    b"--B1\r\nContent-Type: application/zip\r\nContent-Transfer-Encoding: base64\r\n\r\nUEsDBAo=\r\n"
    b"--B1--\r\n"
)


def test_map_message():
    m = map_message("INBOX", 42, message_from_bytes(RAW, policy=policy.default))
    assert (m.folder, m.uid) == ("INBOX", 42)
    assert m.message_id == "abc123@mail.school.edu"
    assert m.in_reply_to == "prev@bu.edu"
    assert list(m.references) == ["first@bu.edu", "prev@bu.edu"]
    assert m.from_address == "student@school.edu" and m.from_name == "José Student"
    assert list(m.to) == ["eval@bu.edu", "other@bu.edu"]
    assert m.subject == "Re: Transfer ✓ [BU-TC-2026-0001]"
    assert m.date.utcoffset().total_seconds() == -5 * 3600 and m.date.hour == 10
    assert m.text_body.strip() == "Hello plain" and m.html_body.strip() == "<p>Hello html</p>"
    assert m.headers["Authentication-Results"] == "mx.google.com; spf=pass smtp.mailfrom=s@school.edu; dkim=pass header.i=@school.edu"
    assert m.headers["return-path"] == "<bounce@x.org>"
    assert [(a.file_name, a.content_type, a.content) for a in m.attachments] == [
        ("transcript.pdf", "application/pdf", b"%PDF-1.4\n"),
        ("attachment", "application/zip", b"PK\x03\x04\n"),
    ]


def test_missing_ids_and_date():
    raw = b"From: a@b.org\r\nSubject: x\r\nContent-Type: text/plain\r\n\r\nbody"
    m = map_message("F", 7, message_from_bytes(raw, policy=policy.default))
    assert m.message_id == "missing-F-7" and m.in_reply_to is None and list(m.references) == []
    assert m.date.year == 1 and m.html_body is None and m.attachments == []


def test_strip_id():
    assert strip_id(" <a@b> ") == "a@b"


def test_utf7_roundtrip_and_quoting():
    assert utf7_encode("BU-Transfer/01-Intake") == "BU-Transfer/01-Intake"
    assert utf7_encode("A&B") == "A&-B"
    assert utf7_encode("Entwürfe") == "Entw&APw-rfe"
    assert utf7_decode("Entw&APw-rfe") == "Entwürfe" and utf7_decode("A&-B") == "A&B"
    assert quote_mailbox('a"b') == '"a\\"b"'


def test_parse_list_response():
    items = [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasChildren \\Noselect) "/" "[Gmail]"', b'(\\HasNoChildren) "/" BU-Transfer/01-Intake',
             (b'(\\HasNoChildren) "/" {9}', b"My Folder")]
    assert parse_list_response(items) == [
        ("INBOX", "/", "\\HasNoChildren"), ("[Gmail]", "/", "\\HasChildren \\Noselect"),
        ("BU-Transfer/01-Intake", "/", "\\HasNoChildren"), ("My Folder", "/", "\\HasNoChildren")]


def test_outbound_mime_and_invalid_addresses_are_never_sent():
    gw = ImapMailGateway(MailOptions(user="agent@gmail.com", app_password="abcd efgh"))
    msg = OutboundMessage("s@school.edu", "Subject\nline", "plain", "<p>html</p>", "<prev@x>", ["a@x", "<b@x>"],
                          [MailAttachment("a.pdf", "application/pdf", b"%PDF")], {"X-Test": "1"})
    mime, mid = gw._build_mime(msg)
    assert mime["From"] == "agent@gmail.com" and mime["To"] == "s@school.edu" and mime["Subject"] == "Subject line"
    assert mime["In-Reply-To"] == "<prev@x>" and mime["References"] == "<a@x> <b@x>"
    assert mime["Auto-Submitted"] == "auto-generated" and mime["X-Test"] == "1"
    assert mime["Message-ID"] == f"<{mid}>" and mid.endswith("@gmail.com")
    kinds = [p.get_content_type() for p in mime.walk()]
    assert kinds == ["multipart/mixed", "multipart/alternative", "text/plain", "text/html", "application/pdf"]
    assert gw.send(OutboundMessage("someone@test.invalid", "s", "b")).startswith("not-sent-")
