from decimal import Decimal as D

import pytest

from transfer_agent.domain.decisions import reply_parser
from transfer_agent.domain.decisions.reply_parser import DecisionAction, PacketItemInfo

ITEMS = [
    PacketItemInfo(1, "CIS 210", "Data Structures", D(4)),
    PacketItemInfo(2, "CS 12", "Introduction to Programming", D("2.66")),
    PacketItemInfo(3, "BIOL 220", "Cell and Genetic Biology", D(4)),
]

CATALOG = [
    ("CAS CS 111", D(4), False), ("CAS CS 112", D(4), False), ("CAS CS 320", D(4), True),
    ("CAS BI 108", D(4), False), ("CAS MA 123", D(4), False), ("CAS PS 123", D(4), False),
]


def test_one_line_per_course_is_read_in_every_action():
    r = reply_parser.parse("C1: APPROVE CAS CS 112\nC2: ELECTIVE 2.66\nC3: DENY  reason: no laboratory\nC4: INFO please send the lab manual")
    assert len(r.lines) == 4
    assert [l.action for l in r.lines] == [DecisionAction.Approve, DecisionAction.Elective, DecisionAction.Deny, DecisionAction.Info]
    assert r.lines[0].argument == "CAS CS 112"
    assert r.lines[2].argument == "reason: no laboratory"
    assert r.unreadable == []
    assert not r.is_confirm


@pytest.mark.parametrize("line", [
    "c1: approve cas cs 112", "C1 : APPROVE CAS CS 112", "C1 - APPROVE CAS CS 112", "C1) approved CAS CS 112",
    "- C1: APPROVE: CAS CS 112", "  • C1: Approve CAS CS 112  ",
])
def test_letter_case_spacing_bullets_and_separators_do_not_matter(line):
    r = reply_parser.parse(line)
    assert len(r.lines) == 1
    assert r.lines[0].item_no == 1
    assert r.lines[0].action == DecisionAction.Approve
    assert r.lines[0].argument.lower() == "CAS CS 112".lower()


def test_quoted_text_of_the_packet_and_everything_below_a_reply_header_is_ignored():
    body = "C1: APPROVE CAS CS 112\n\nThanks\n\nOn Mon, 2 Nov 2026 at 10:00, BU Transfer <x@y> wrote:\n> C2: DENY\n> C3: INFO what\nC4: DENY"
    r = reply_parser.parse(body)
    assert len(r.lines) == 1
    assert r.lines[0].raw == "C1: APPROVE CAS CS 112"

    quoted = reply_parser.parse("> C1: ELECTIVE 4\n> C2: DENY\nC2: APPROVE CAS CS 111")
    assert len(quoted.lines) == 1
    assert quoted.lines[0].item_no == 2
    assert reply_parser.own_text("From: someone\nC1: APPROVE CAS CS 112") == ""


@pytest.mark.parametrize("body", ["CONFIRM", "confirm", "Confirmed.", "Yes, confirm\n\nThanks, Casey", "CONFIRM\n> C1: APPROVE CAS CS 112"])
def test_a_bare_confirm_is_a_confirm(body):
    assert reply_parser.parse(body).is_confirm


@pytest.mark.parametrize("body", [
    "I do not confirm this one", "C1: APPROVE CAS CS 112\nCONFIRM", "please confirm with the department first", "", None,
])
def test_confirm_must_stand_alone_at_the_start(body):
    assert not reply_parser.parse(body).is_confirm


def test_a_line_that_starts_like_an_item_but_says_something_else_is_reported_not_guessed():
    r = reply_parser.parse("C1: MAYBE later\nC2: APPROVE CAS CS 111")
    assert len(r.lines) == 1
    assert r.unreadable == ["C1: MAYBE later"]


def test_approve_accepts_the_full_code_or_an_unambiguous_short_one_and_ignores_case_and_spacing():
    def resolve(text):
        decisions = reply_parser.validate(reply_parser.parse(f"C1: APPROVE {text}").lines, ITEMS, CATALOG).decisions
        return decisions[0].bu_course if decisions else None

    assert resolve("CAS CS 112") == "CAS CS 112"
    assert resolve("cas cs112") == "CAS CS 112"
    assert resolve("CS 112") == "CAS CS 112"
    assert resolve("CS 999") is None
    assert resolve("") is None


def test_a_bu_only_course_an_unknown_item_and_bad_credits_are_refused_with_a_reason():
    check = reply_parser.validate(reply_parser.parse(
        "C1: APPROVE CAS CS 320\nC7: DENY\nC2: ELECTIVE 4\nC3: ELECTIVE 0\nC3: INFO").lines, ITEMS, CATALOG)
    assert check.decisions == []
    assert any("C1" in e and "can only be taken at BU" in e for e in check.errors)
    assert any("no C7" in e for e in check.errors)
    assert any(e.startswith("C2") and "more than the 2.66" in e for e in check.errors)
    assert any(e.startswith("C3") and "how many elective credits" in e for e in check.errors)
    assert any(e.startswith("C3") and "INFO needs your question" in e for e in check.errors)


def test_elective_without_a_number_means_the_credits_the_course_earns_and_a_later_line_for_the_same_course_wins():
    check = reply_parser.validate(reply_parser.parse("C2: ELECTIVE\nC1: APPROVE CAS CS 111\nC1: APPROVE CAS CS 112").lines, ITEMS, CATALOG)
    assert next(d for d in check.decisions if d.item_no == 2).credits == D("2.66")
    assert next(d for d in check.decisions if d.item_no == 1).bu_course == "CAS CS 112"
    assert len(check.decisions) == 2


def test_deny_keeps_the_reason_without_its_label_and_info_keeps_the_question():
    check = reply_parser.validate(reply_parser.parse("C1: DENY reason: no lab\nC2: DENY\nC3: INFO Does it include a lab?").lines, ITEMS, CATALOG)
    assert check.decisions[0].text == "no lab"
    assert not check.decisions[1].text
    assert check.decisions[2].text == "Does it include a lab?"


def test_a_short_code_that_fits_two_bu_courses_is_not_guessed():
    cat = [("CAS MA 123", D(4), False), ("CAS PS 123", D(4), False)]
    check = reply_parser.validate(reply_parser.parse("C1: APPROVE 123").lines, ITEMS, cat)
    assert check.decisions == []
    assert any("more than one BU course" in e for e in check.errors)
