import pytest

from transfer_agent.domain.equivalency.syllabus_matcher import (
    AttachKind, SyllabusCandidate, has_course_link, links, match, match_link)

CIS = SyllabusCandidate(1, 10, "CIS 210")
BIO = SyllabusCandidate(2, 11, "BIOL 220")
CS12 = SyllabusCandidate(3, 12, "CS 12")
CS120 = SyllabusCandidate(4, 13, "CS 120")
UA = SyllabusCandidate(5, 14, "CSCI-UA 202")


@pytest.mark.parametrize("name,request_id", [
    ("CIS 210.pdf", 1),
    ("cis210.pdf", 1),
    ("CIS_210_Syllabus_Fall2025.docx", 1),
    ("Syllabus - BIOL-220.pdf", 2),
    ("biol 220 syllabus (1).PDF", 2),
])
def test_the_file_name_decides(name, request_id):
    d = match(name, None, [CIS, BIO])
    assert d.kind == AttachKind.ByFileName
    assert d.candidate.request_id == request_id


def test_a_code_is_matched_as_whole_words():
    assert match("CS 12.pdf", None, [CS120, CS12]).candidate.request_id == 3
    assert match("CS120.pdf", None, [CS12, CS120]).candidate.request_id == 4
    assert not match("CS 1200.pdf", None, [CS12, CS120]).attached


def test_a_code_with_a_department_part_is_matched():
    assert match("CSCI-UA 202 syllabus.pdf", None, [CIS, UA]).candidate.request_id == 5


def test_two_codes_in_the_name_are_not_guessed():
    d = match("CIS 210 and BIOL 220.pdf", None, [CIS, BIO])
    assert d.kind == AttachKind.Ambiguous
    assert not d.attached


def test_no_code_in_the_name_and_no_text_means_no_match():
    assert match("syllabus.pdf", None, [CIS, BIO]).kind == AttachKind.NONE
    assert match("syllabus.pdf", "  ", [CIS, BIO]).kind == AttachKind.NONE


def test_the_top_of_the_document_is_the_second_look():
    d = match("scan.pdf", "Lakeshore Community College\nBIOL 220 General Genetics\nFall 2025\nPrerequisite: CHEM 101", [CIS, BIO])
    assert d.kind == AttachKind.ByContent
    assert d.candidate.request_id == 2


def test_a_course_named_only_far_down_the_document_does_not_count():
    text = "x" * 2000 + " CIS 210"
    assert match("scan.pdf", text, [CIS, BIO]).kind == AttachKind.NONE


def test_the_file_name_wins_over_the_text():
    d = match("CIS 210.pdf", "BIOL 220 General Genetics", [CIS, BIO])
    assert d.kind == AttachKind.ByFileName
    assert d.candidate.request_id == 1


def test_only_open_courses_are_candidates():
    assert not match("CIS 210.pdf", None, [BIO]).attached


def test_two_requests_with_the_same_code_cannot_be_told_apart():
    other = SyllabusCandidate(9, 99, "CIS 210")
    assert match("CIS 210.pdf", None, [CIS, other]).kind == AttachKind.Ambiguous


def test_links_next_to_a_course_code_are_found_and_matched():
    body = "Hi,\nCIS 210 course page: https://catalog.example.edu/cis210.\nThanks"
    found = links(body)
    assert len(found) == 1
    assert found[0].url == "https://catalog.example.edu/cis210"   # the full stop is not part of the link
    assert has_course_link(body)
    assert match_link(found[0], [CIS, BIO]).candidate.request_id == 1


def test_a_code_on_the_line_before_the_link_counts():
    found = links("BIOL 220:\nhttps://catalog.example.edu/biol220")
    assert match_link(found[0], [CIS, BIO]).candidate.request_id == 2


@pytest.mark.parametrize("body", [
    "Thanks!\n--\nAlex Student https://example.test/profile",
    "> CIS 210 https://old.example.test/quoted\nthanks",
    "see https://example.test",
    "",
    None,
])
def test_a_link_without_a_course_code_is_not_a_syllabus(body):
    assert not has_course_link(body)


def test_a_link_beside_two_codes_is_not_guessed():
    found = links("CIS 210 and BIOL 220 https://catalog.example.edu/all")
    assert match_link(found[0], [CIS, BIO]).kind == AttachKind.Ambiguous


def test_a_course_link_without_a_file_is_routed_to_syllabus_intake():
    router = pytest.importorskip("transfer_agent.domain.routing.router")
    from transfer_agent.domain.routing.auto_mail_detector import AutoMailKind, AutoMailVerdict

    def facts(document=False, link=False, attachment=False):
        return router.InboundFacts(AutoMailVerdict(AutoMailKind.NONE, ""), True, False, attachment, document, router.SenderRole.Student,
                                   False, False, router.CaseTagStatus.OwnedBySender, link)

    assert router.route_inbound(facts(link=True)).rule == "R4"
    assert router.route_inbound(facts()).rule == "R9"
    assert router.route_inbound(facts(document=True, attachment=True)).rule == "R4"
