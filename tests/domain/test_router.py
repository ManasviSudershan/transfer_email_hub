from dataclasses import replace

import pytest

from transfer_agent.domain.routing import attachment_policy, authentication_results, router, subject_tags
from transfer_agent.domain.routing.attachment_policy import AttachmentStatus
from transfer_agent.domain.routing.auto_mail_detector import NORMAL, AutoMailKind, AutoMailVerdict
from transfer_agent.domain.routing.router import CaseTagStatus, InboundFacts, ParseFacts, RouteAction, SenderRole


def student() -> InboundFacts:
    """A normal first email from an admitted student with a transcript PDF. Each test changes only what it is about."""
    return InboundFacts(
        auto=NORMAL, auth_passed=True, has_unsafe_attachment=False, has_attachment=True, has_readable_document=True,
        sender=SenderRole.Student, has_decision_tag=False, decision_token_valid=False, case_tag=CaseTagStatus.NONE)


def expect(facts, rule, status_key, action):
    d = router.route_inbound(facts)
    assert d.rule == rule
    assert d.status_key == status_key
    assert d.action == action
    assert d.reason.strip() != ""


# ---- R1 ----
@pytest.mark.parametrize("kind", [AutoMailKind.AutoReply, AutoMailKind.Bounce, AutoMailKind.Bulk])
def test_r1_auto_mail_is_ignored_and_quarantined(kind):
    expect(replace(student(), auto=AutoMailVerdict(kind, "test")), "R1", "quarantine", RouteAction.Ignore)


def test_r1_own_mail_is_filed_with_the_outbound_copies():
    expect(replace(student(), auto=AutoMailVerdict(AutoMailKind.OwnMessage, "own")), "R1", "outbound_log", RouteAction.Ignore)


# ---- R2 ----
def test_r2_failed_authentication_is_quarantined():
    expect(replace(student(), auth_passed=False), "R2", "quarantine", RouteAction.AlertStaff)


def test_r2_unsafe_attachment_is_quarantined():
    expect(replace(student(), has_unsafe_attachment=True), "R2", "quarantine", RouteAction.AlertStaff)


# ---- R3 / R3b ----
def test_r3_valid_evaluator_decision_goes_to_evaluator_replies():
    expect(replace(student(), sender=SenderRole.Evaluator, has_decision_tag=True, decision_token_valid=True, has_attachment=False, has_readable_document=False),
           "R3", "evaluator_replies", RouteAction.CaptureDecision)


def test_r3b_decision_tag_from_a_student_is_a_forgery():
    expect(replace(student(), has_decision_tag=True, decision_token_valid=True), "R3b", "quarantine", RouteAction.AlertStaff)


def test_r3b_decision_tag_from_an_unknown_sender_is_a_forgery():
    expect(replace(student(), sender=SenderRole.Unknown, has_decision_tag=True), "R3b", "quarantine", RouteAction.AlertStaff)


def test_r3b_evaluator_with_an_invalid_token_is_quarantined():
    expect(replace(student(), sender=SenderRole.Evaluator, has_decision_tag=True, decision_token_valid=False), "R3b", "quarantine", RouteAction.AlertStaff)


# ---- R4 / R9 / case-tag handling ----
def test_r4_document_for_the_senders_own_case_goes_to_matching():
    expect(replace(student(), case_tag=CaseTagStatus.OwnedBySender), "R4", "matching", RouteAction.MatchSyllabus)


def test_r9_question_about_own_case_stays_where_it_is():
    expect(replace(student(), case_tag=CaseTagStatus.OwnedBySender, has_attachment=False, has_readable_document=False), "R9", None, RouteAction.AnswerStatus)


def test_own_case_with_an_unreadable_attachment_asks_for_a_readable_file():
    expect(replace(student(), case_tag=CaseTagStatus.OwnedBySender, has_readable_document=False), "R6", "needs_info", RouteAction.ReplyNeedsInfo)


@pytest.mark.parametrize("tag", [CaseTagStatus.Unknown, CaseTagStatus.OwnedByOther])
def test_r10_case_tag_that_is_not_the_senders_goes_to_a_person(tag):
    expect(replace(student(), case_tag=tag), "R10", "human_review", RouteAction.HumanReview)


# ---- R5 / R6 / R7 / R10 ----
def test_r5_new_submission_from_an_admitted_student_goes_to_intake():
    expect(student(), "R5", "intake", RouteAction.IntakeAndParse)


def test_r6_no_attachment_asks_for_the_transcript():
    expect(replace(student(), has_attachment=False, has_readable_document=False), "R6", "needs_info", RouteAction.ReplyNeedsInfo)


def test_r6_unreadable_attachment_asks_for_a_readable_file():
    expect(replace(student(), has_readable_document=False), "R6", "needs_info", RouteAction.ReplyNeedsInfo)


def test_r6_comes_before_r7_for_an_unknown_sender_without_attachment():
    expect(replace(student(), sender=SenderRole.Unknown, has_attachment=False, has_readable_document=False), "R6", "needs_info", RouteAction.ReplyNeedsInfo)


def test_r7_unknown_sender_with_a_document_is_told_to_use_the_registered_email():
    expect(replace(student(), sender=SenderRole.Unknown), "R7", "needs_info", RouteAction.ReplyUnknownSender)


def test_r10_evaluator_mail_without_a_decision_tag_goes_to_a_person():
    expect(replace(student(), sender=SenderRole.Evaluator), "R10", "human_review", RouteAction.HumanReview)


# ---- ordering ----
def test_auto_mail_wins_over_everything_else():
    expect(replace(student(), auto=AutoMailVerdict(AutoMailKind.AutoReply, "x"), auth_passed=False, has_unsafe_attachment=True, has_decision_tag=True),
           "R1", "quarantine", RouteAction.Ignore)


def test_failed_authentication_wins_over_a_valid_looking_decision():
    expect(replace(student(), auth_passed=False, sender=SenderRole.Evaluator, has_decision_tag=True, decision_token_valid=True),
           "R2", "quarantine", RouteAction.AlertStaff)


def test_unsafe_attachment_from_a_real_student_is_still_quarantined():
    expect(replace(student(), has_unsafe_attachment=True, case_tag=CaseTagStatus.OwnedBySender), "R2", "quarantine", RouteAction.AlertStaff)


# ---- post-parse: R5b and R8 ----
def test_r5b_unknown_institution_creates_a_profile_and_goes_to_new_institution():
    ds = router.route_post_parse(ParseFacts(institution_known=False, low_confidence=False))
    assert len(ds) == 1
    assert (ds[0].rule, ds[0].status_key, ds[0].action) == ("R5b", "new_institution", RouteAction.NewInstitution)


def test_r8_low_confidence_goes_to_human_review():
    ds = router.route_post_parse(ParseFacts(institution_known=True, low_confidence=True))
    assert len(ds) == 1
    assert (ds[0].rule, ds[0].status_key, ds[0].action) == ("R8", "human_review", RouteAction.HumanReview)


def test_r5b_and_r8_can_both_apply_in_plan_order():
    assert [d.rule for d in router.route_post_parse(ParseFacts(False, True))] == ["R5b", "R8"]


def test_a_clean_parse_has_no_post_parse_routing():
    assert router.route_post_parse(ParseFacts(True, False)) == []


# ---- AuthenticationResults ----
GMAIL_PASS = (
    "mx.google.com; dkim=pass header.i=@accounts.google.com header.s=20260707; "
    "spf=pass (google.com: domain of x@gaia.bounces.google.com designates 209.85.220.73 as permitted sender) smtp.mailfrom=x@gaia.bounces.google.com; "
    "dmarc=pass (p=REJECT sp=REJECT dis=NONE) header.from=accounts.google.com; dara=pass header.i=@gmail.com")


def test_real_gmail_header_passes():
    assert authentication_results.parse(GMAIL_PASS).passed


def test_missing_header_is_not_trusted():
    assert not authentication_results.parse(None).passed


def test_blank_header_is_not_trusted():
    assert not authentication_results.parse("  ").passed


def test_dkim_pass_alone_is_enough():
    assert authentication_results.parse("mx.google.com; dkim=pass header.i=@x.com; spf=softfail; dmarc=none").passed


def test_spf_pass_alone_is_enough():
    assert authentication_results.parse("mx.google.com; spf=pass smtp.mailfrom=a@x.com; dkim=none").passed


def test_neither_spf_nor_dkim_passing_fails():
    assert not authentication_results.parse("mx.google.com; dkim=fail; spf=softfail; dmarc=fail").passed


def test_dmarc_fail_overrides_a_pass():
    assert not authentication_results.parse("mx.google.com; dkim=pass header.i=@evil.test; spf=pass; dmarc=fail (p=REJECT) header.from=bu.edu").passed


def test_uppercase_is_fine():
    assert authentication_results.parse("MX.GOOGLE.COM; SPF=PASS; DKIM=PASS").passed


# ---- SubjectTags ----
@pytest.mark.parametrize("subject,expected", [
    ("Re: [BU-TC-2026-0042] Status update", "BU-TC-2026-0042"),
    ("[bu-tc-2026-0001] hi", "BU-TC-2026-0001"),
])
def test_finds_the_case_id(subject, expected):
    assert subject_tags.find_case_id(subject) == expected


@pytest.mark.parametrize("subject", ["My transcripts", "BU-TC-2026-0042 without brackets", "[BU-TC-26-1] malformed"])
def test_no_case_id_when_the_tag_is_missing_or_malformed(subject):
    assert subject_tags.find_case_id(subject) is None


def test_finds_the_decision_token():
    assert subject_tags.find_decision_token("Re: [BU-TC-2026-0001] [DEC-abc123.def_456-x] packet") == "DEC-abc123.def_456-x"


def test_no_decision_token_in_a_plain_subject():
    assert subject_tags.find_decision_token("Re: [BU-TC-2026-0001] packet") is None


# ---- AttachmentPolicy ----
@pytest.mark.parametrize("name,ctype", [
    ("setup.exe", "application/octet-stream"),
    ("transcript.pdf.exe", "application/pdf"),
    ("Transcript.PDF.EXE", "application/pdf"),
    ("macro.docm", "application/vnd.ms-word.document.macroEnabled.12"),
    ("run.js", "text/javascript"),
    ("run.ps1", "text/plain"),
    ("photo.lnk", "application/octet-stream"),
    ("disk.iso", "application/octet-stream"),
    ("notes.docx", "application/vnd.ms-excel.sheet.macroEnabled.12"),
    ("harmless.pdf", "application/x-msdownload"),
    ("invoice‮fdp.exe", "application/pdf"),
    ("trailing.exe. ", "application/pdf"),
])
def test_dangerous_files_are_unsafe(name, ctype):
    assert attachment_policy.is_unsafe(name, ctype)


@pytest.mark.parametrize("name,ctype", [
    ("Lakeshore_Transcript.pdf", "application/pdf"),
    ("syllabus.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ("scan.JPG", "image/jpeg"),
    ("Jordan A. Lee transcript v2.pdf", "application/pdf"),
    ("archive.zip", "application/zip"),
])
def test_ordinary_files_are_not_unsafe(name, ctype):
    assert not attachment_policy.is_unsafe(name, ctype)


MB = 1024 * 1024


@pytest.mark.parametrize("name,size,expected", [
    ("transcript.pdf", 1_000, True),
    ("syllabus.DOCX", 1_000, True),
    ("syllabus.doc", 1_000, True),
    ("scan.png", 1_000, True),
    ("scan.tiff", 1_000, True),
    ("transcripts.zip", 1_000, False),
    ("notes.txt", 1_000, False),
    ("noextension", 1_000, False),
    ("empty.pdf", 0, False),
    ("huge.pdf", 16 * MB, False),
    ("at-the-limit.pdf", 15 * MB, True),
])
def test_readable_documents_depend_on_type_and_size(name, size, expected):
    assert attachment_policy.is_readable_document(name, size) == expected
