from datetime import timedelta

import pytest

from transfer_agent.web.auth_service import ADMIN, STUDENT, AuthService, RateLimiter, Session
from .fakes import FakeIdentities, FakeLogins, FakeOptions, FakeRules, FakeSender, FakeTemplates, MutableClock, NOW


def make(rules=None, sender=None, clock=None):
    clock = clock or MutableClock()
    sender = sender or FakeSender()
    logins = FakeLogins()
    svc = AuthService(logins, FakeIdentities(), rules or FakeRules(), FakeTemplates(), sender, FakeOptions(), clock)
    return svc, sender, logins, clock


def test_unknown_account_sends_nothing_and_reveals_nothing():
    svc, sender, logins, _ = make()
    svc.request_code(ADMIN, "nobody@example.org")
    svc.request_code(STUDENT, "unknown@example.org")
    svc.request_code("other", "x")
    assert sender.sent == [] and logins.rows == []


def test_admin_code_roundtrip_is_case_insensitive_and_single_use():
    svc, sender, logins, _ = make()
    svc.request_code(ADMIN, "  STAFF@bu.example ")
    msg, kind, case_id = sender.sent[0]
    assert msg.to == "staff@bu.example" and kind == "login_code" and case_id is None
    code = sender.last_code()
    assert len(code) == 6 and code.isdigit()
    s = svc.verify(ADMIN, "staff@bu.example", code)
    assert s is not None and s.role == ADMIN and s.subject == "staff@bu.example"
    assert s.expires == NOW + timedelta(hours=8)
    assert svc.verify(ADMIN, "staff@bu.example", code) is None   # used


def test_posting_email_is_also_staff():
    svc, sender, _, _ = make()
    svc.request_code(ADMIN, "posting@bu.example")
    assert len(sender.sent) == 1


def test_student_by_bu_id_or_email_code_goes_to_address_on_record():
    svc, sender, _, _ = make()
    svc.request_code(STUDENT, "U1234")
    svc.request_code(STUDENT, "Jordan@Example.org")
    assert [m.to for m, _, _ in sender.sent] == ["jordan@example.org", "jordan@example.org"]
    s = svc.verify(STUDENT, "U1234", sender.last_code())
    assert s is not None and s.subject == "U1234" and s.name == "Jordan Lee"


def test_code_digits_only_and_length():
    svc, sender, *_ = make()
    svc.request_code(ADMIN, "staff@bu.example")
    code = sender.last_code()
    assert svc.verify(ADMIN, "staff@bu.example", code[:5]) is None
    assert svc.verify(ADMIN, "staff@bu.example", f"{code[:3]} {code[3:]}") is not None


def test_five_wrong_tries_lock_the_code():
    svc, sender, *_ = make()
    svc.request_code(ADMIN, "staff@bu.example")
    code = sender.last_code()
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        assert svc.verify(ADMIN, "staff@bu.example", wrong) is None
    assert svc.verify(ADMIN, "staff@bu.example", code) is None


def test_expired_code_rejected_and_configurable_minutes():
    svc, sender, _, clock = make(rules=FakeRules(**{"web.login_code_minutes": "2"}))
    svc.request_code(ADMIN, "staff@bu.example")
    assert "valid 2 minutes" in sender.sent[0][0].text_body
    clock.advance(minutes=3)
    assert svc.verify(ADMIN, "staff@bu.example", sender.last_code()) is None


def test_out_of_range_settings_fall_back_to_defaults():
    svc, sender, _, _ = make(rules=FakeRules(**{"web.login_code_minutes": "99", "web.session_hours": "abc"}))
    svc.request_code(ADMIN, "staff@bu.example")
    assert "valid 10 minutes" in sender.sent[0][0].text_body
    s = svc.verify(ADMIN, "staff@bu.example", sender.last_code())
    assert s.expires == NOW + timedelta(hours=8)


def test_at_most_five_codes_per_hour():
    svc, sender, *_ = make()
    for _ in range(8):
        svc.request_code(ADMIN, "staff@bu.example")
    assert len(sender.sent) == 5


def test_blocked_send_does_not_raise():
    svc, sender, *_ = make(sender=FakeSender(allow=False))
    svc.request_code(ADMIN, "staff@bu.example")


def test_request_code_swallows_errors():
    svc, *_ = make()
    svc._templates = None   # AttributeError inside
    svc.request_code(ADMIN, "staff@bu.example")


def test_token_roundtrip_and_tamper():
    svc, *_ = make()
    s = Session(ADMIN, "staff@bu.example", "Staff", NOW + timedelta(hours=1))
    token = svc.create_token(s)
    payload, sig = token.split(".")
    assert "=" not in token and "+" not in token and "/" not in token
    assert svc.read_token(token) == s
    assert svc.read_token(payload + "." + sig[:-2] + "AA") is None
    assert svc.read_token(payload + "x." + sig) is None
    assert svc.read_token(None) is None and svc.read_token("") is None and svc.read_token("a.b.c") is None
    assert svc.read_token("x" * 1501) is None


def test_token_expiry_and_other_key():
    svc, _, _, clock = make()
    token = svc.create_token(Session(STUDENT, "U1", "N", NOW + timedelta(hours=1)))
    clock.advance(hours=2)
    assert svc.read_token(token) is None
    clock.advance(hours=-2)
    other = AuthService(FakeLogins(), FakeIdentities(), FakeRules(), FakeTemplates(), FakeSender(), FakeOptions("z" * 32), clock)
    assert other.read_token(token) is None


def test_token_with_unset_key_reads_as_signed_out():
    class NoKey:
        def key(self):
            raise RuntimeError("Decision:HmacKey is not set")
    svc, *_ = make()
    token = svc.create_token(Session(ADMIN, "a", "a", NOW + timedelta(hours=1)))
    svc._options = NoKey()
    assert svc.read_token(token) is None


def test_rate_limiter_window():
    t = [0.0]
    rl = RateLimiter(2, timedelta(seconds=10), now=lambda: t[0])
    assert rl.allow("a") and rl.allow("a") and not rl.allow("a")
    assert rl.allow("b")
    t[0] = 11
    assert rl.allow("a")
