using TransferAgent.Core.Routing;

namespace TransferAgent.Core.Tests;

public class RouterTests
{
    // A normal first email from an admitted student with a transcript PDF. Each test changes only what it is about.
    private static InboundFacts Student() => new(
        Auto: AutoMailVerdict.Normal, AuthPassed: true, HasUnsafeAttachment: false, HasAttachment: true, HasReadableDocument: true,
        Sender: SenderRole.Student, HasDecisionTag: false, DecisionTokenValid: false, CaseTag: CaseTagStatus.None);

    private static void Expect(InboundFacts facts, string rule, string? statusKey, RouteAction action)
    {
        var d = Router.RouteInbound(facts);
        Assert.Equal(rule, d.Rule);
        Assert.Equal(statusKey, d.StatusKey);
        Assert.Equal(action, d.Action);
        Assert.False(string.IsNullOrWhiteSpace(d.Reason));
    }

    // ---- R1 ----
    [Theory]
    [InlineData(AutoMailKind.AutoReply)]
    [InlineData(AutoMailKind.Bounce)]
    [InlineData(AutoMailKind.Bulk)]
    public void R1_auto_mail_is_ignored_and_quarantined(AutoMailKind kind) =>
        Expect(Student() with { Auto = new(kind, "test") }, "R1", "quarantine", RouteAction.Ignore);

    [Fact]
    public void R1_own_mail_is_filed_with_the_outbound_copies() =>
        Expect(Student() with { Auto = new(AutoMailKind.OwnMessage, "own") }, "R1", "outbound_log", RouteAction.Ignore);

    // ---- R2 ----
    [Fact]
    public void R2_failed_authentication_is_quarantined() =>
        Expect(Student() with { AuthPassed = false }, "R2", "quarantine", RouteAction.AlertStaff);

    [Fact]
    public void R2_unsafe_attachment_is_quarantined() =>
        Expect(Student() with { HasUnsafeAttachment = true }, "R2", "quarantine", RouteAction.AlertStaff);

    // ---- R3 / R3b ----
    [Fact]
    public void R3_valid_evaluator_decision_goes_to_evaluator_replies() =>
        Expect(Student() with { Sender = SenderRole.Evaluator, HasDecisionTag = true, DecisionTokenValid = true, HasAttachment = false, HasReadableDocument = false },
            "R3", "evaluator_replies", RouteAction.CaptureDecision);

    [Fact]
    public void R3b_decision_tag_from_a_student_is_a_forgery() =>
        Expect(Student() with { HasDecisionTag = true, DecisionTokenValid = true }, "R3b", "quarantine", RouteAction.AlertStaff);

    [Fact]
    public void R3b_decision_tag_from_an_unknown_sender_is_a_forgery() =>
        Expect(Student() with { Sender = SenderRole.Unknown, HasDecisionTag = true }, "R3b", "quarantine", RouteAction.AlertStaff);

    [Fact]
    public void R3b_evaluator_with_an_invalid_token_is_quarantined() =>
        Expect(Student() with { Sender = SenderRole.Evaluator, HasDecisionTag = true, DecisionTokenValid = false }, "R3b", "quarantine", RouteAction.AlertStaff);

    // ---- R4 / R9 / case-tag handling ----
    [Fact]
    public void R4_document_for_the_senders_own_case_goes_to_matching() =>
        Expect(Student() with { CaseTag = CaseTagStatus.OwnedBySender }, "R4", "matching", RouteAction.MatchSyllabus);

    [Fact]
    public void R9_question_about_own_case_stays_where_it_is() =>
        Expect(Student() with { CaseTag = CaseTagStatus.OwnedBySender, HasAttachment = false, HasReadableDocument = false }, "R9", null, RouteAction.AnswerStatus);

    [Fact]
    public void Own_case_with_an_unreadable_attachment_asks_for_a_readable_file() =>
        Expect(Student() with { CaseTag = CaseTagStatus.OwnedBySender, HasReadableDocument = false }, "R6", "needs_info", RouteAction.ReplyNeedsInfo);

    [Theory]
    [InlineData(CaseTagStatus.Unknown)]
    [InlineData(CaseTagStatus.OwnedByOther)]
    public void R10_case_tag_that_is_not_the_senders_goes_to_a_person(CaseTagStatus tag) =>
        Expect(Student() with { CaseTag = tag }, "R10", "human_review", RouteAction.HumanReview);

    // ---- R5 / R6 / R7 / R10 ----
    [Fact]
    public void R5_new_submission_from_an_admitted_student_goes_to_intake() =>
        Expect(Student(), "R5", "intake", RouteAction.IntakeAndParse);

    [Fact]
    public void R6_no_attachment_asks_for_the_transcript() =>
        Expect(Student() with { HasAttachment = false, HasReadableDocument = false }, "R6", "needs_info", RouteAction.ReplyNeedsInfo);

    [Fact]
    public void R6_unreadable_attachment_asks_for_a_readable_file() =>
        Expect(Student() with { HasReadableDocument = false }, "R6", "needs_info", RouteAction.ReplyNeedsInfo);

    [Fact]
    public void R6_comes_before_R7_for_an_unknown_sender_without_attachment() =>
        Expect(Student() with { Sender = SenderRole.Unknown, HasAttachment = false, HasReadableDocument = false }, "R6", "needs_info", RouteAction.ReplyNeedsInfo);

    [Fact]
    public void R7_unknown_sender_with_a_document_is_told_to_use_the_registered_email() =>
        Expect(Student() with { Sender = SenderRole.Unknown }, "R7", "needs_info", RouteAction.ReplyUnknownSender);

    [Fact]
    public void R10_evaluator_mail_without_a_decision_tag_goes_to_a_person() =>
        Expect(Student() with { Sender = SenderRole.Evaluator }, "R10", "human_review", RouteAction.HumanReview);

    // ---- ordering ----
    [Fact]
    public void Auto_mail_wins_over_everything_else() =>
        Expect(Student() with { Auto = new(AutoMailKind.AutoReply, "x"), AuthPassed = false, HasUnsafeAttachment = true, HasDecisionTag = true }, "R1", "quarantine", RouteAction.Ignore);

    [Fact]
    public void Failed_authentication_wins_over_a_valid_looking_decision() =>
        Expect(Student() with { AuthPassed = false, Sender = SenderRole.Evaluator, HasDecisionTag = true, DecisionTokenValid = true }, "R2", "quarantine", RouteAction.AlertStaff);

    [Fact]
    public void Unsafe_attachment_from_a_real_student_is_still_quarantined() =>
        Expect(Student() with { HasUnsafeAttachment = true, CaseTag = CaseTagStatus.OwnedBySender }, "R2", "quarantine", RouteAction.AlertStaff);

    // ---- post-parse: R5b and R8 ----
    [Fact]
    public void R5b_unknown_institution_creates_a_profile_and_goes_to_new_institution() =>
        Assert.Collection(Router.RoutePostParse(new(InstitutionKnown: false, LowConfidence: false)),
            d => { Assert.Equal("R5b", d.Rule); Assert.Equal("new_institution", d.StatusKey); Assert.Equal(RouteAction.NewInstitution, d.Action); });

    [Fact]
    public void R8_low_confidence_goes_to_human_review() =>
        Assert.Collection(Router.RoutePostParse(new(InstitutionKnown: true, LowConfidence: true)),
            d => { Assert.Equal("R8", d.Rule); Assert.Equal("human_review", d.StatusKey); Assert.Equal(RouteAction.HumanReview, d.Action); });

    [Fact]
    public void R5b_and_R8_can_both_apply_in_plan_order() =>
        Assert.Equal(new[] { "R5b", "R8" }, Router.RoutePostParse(new(false, true)).Select(d => d.Rule));

    [Fact]
    public void A_clean_parse_has_no_post_parse_routing() =>
        Assert.Empty(Router.RoutePostParse(new(true, false)));
}

public class AuthenticationResultsTests
{
    // Header text as Gmail wrote it on real mail in the intake mailbox (shortened).
    private const string GmailPass =
        "mx.google.com; dkim=pass header.i=@accounts.google.com header.s=20260707; " +
        "spf=pass (google.com: domain of x@gaia.bounces.google.com designates 209.85.220.73 as permitted sender) smtp.mailfrom=x@gaia.bounces.google.com; " +
        "dmarc=pass (p=REJECT sp=REJECT dis=NONE) header.from=accounts.google.com; dara=pass header.i=@gmail.com";

    [Fact]
    public void Real_gmail_header_passes() => Assert.True(AuthenticationResults.Parse(GmailPass).Passed);

    [Fact]
    public void Missing_header_is_not_trusted() => Assert.False(AuthenticationResults.Parse(null).Passed);

    [Fact]
    public void Blank_header_is_not_trusted() => Assert.False(AuthenticationResults.Parse("  ").Passed);

    [Fact]
    public void Dkim_pass_alone_is_enough() =>
        Assert.True(AuthenticationResults.Parse("mx.google.com; dkim=pass header.i=@x.com; spf=softfail; dmarc=none").Passed);

    [Fact]
    public void Spf_pass_alone_is_enough() =>
        Assert.True(AuthenticationResults.Parse("mx.google.com; spf=pass smtp.mailfrom=a@x.com; dkim=none").Passed);

    [Fact]
    public void Neither_spf_nor_dkim_passing_fails() =>
        Assert.False(AuthenticationResults.Parse("mx.google.com; dkim=fail; spf=softfail; dmarc=fail").Passed);

    [Fact]
    public void Dmarc_fail_overrides_a_pass() =>
        Assert.False(AuthenticationResults.Parse("mx.google.com; dkim=pass header.i=@evil.test; spf=pass; dmarc=fail (p=REJECT) header.from=bu.edu").Passed);

    [Fact]
    public void Uppercase_is_fine() =>
        Assert.True(AuthenticationResults.Parse("MX.GOOGLE.COM; SPF=PASS; DKIM=PASS").Passed);
}

public class SubjectTagsTests
{
    [Theory]
    [InlineData("Re: [BU-TC-2026-0042] Status update", "BU-TC-2026-0042")]
    [InlineData("[bu-tc-2026-0001] hi", "BU-TC-2026-0001")]
    public void Finds_the_case_id(string subject, string expected) => Assert.Equal(expected, SubjectTags.FindCaseId(subject));

    [Theory]
    [InlineData("My transcripts")]
    [InlineData("BU-TC-2026-0042 without brackets")]
    [InlineData("[BU-TC-26-1] malformed")]
    public void No_case_id_when_the_tag_is_missing_or_malformed(string subject) => Assert.Null(SubjectTags.FindCaseId(subject));

    [Fact]
    public void Finds_the_decision_token() =>
        Assert.Equal("DEC-abc123.def_456-x", SubjectTags.FindDecisionToken("Re: [BU-TC-2026-0001] [DEC-abc123.def_456-x] packet"));

    [Fact]
    public void No_decision_token_in_a_plain_subject() => Assert.Null(SubjectTags.FindDecisionToken("Re: [BU-TC-2026-0001] packet"));
}

public class AttachmentPolicyTests
{
    [Theory]
    [InlineData("setup.exe", "application/octet-stream")]
    [InlineData("transcript.pdf.exe", "application/pdf")]
    [InlineData("Transcript.PDF.EXE", "application/pdf")]
    [InlineData("macro.docm", "application/vnd.ms-word.document.macroEnabled.12")]
    [InlineData("run.js", "text/javascript")]
    [InlineData("run.ps1", "text/plain")]
    [InlineData("photo.lnk", "application/octet-stream")]
    [InlineData("disk.iso", "application/octet-stream")]
    [InlineData("notes.docx", "application/vnd.ms-excel.sheet.macroEnabled.12")]
    [InlineData("harmless.pdf", "application/x-msdownload")]
    [InlineData("invoice‮fdp.exe", "application/pdf")]
    [InlineData("trailing.exe. ", "application/pdf")]
    public void Dangerous_files_are_unsafe(string name, string type) => Assert.True(AttachmentPolicy.IsUnsafe(name, type));

    [Theory]
    [InlineData("Lakeshore_Transcript.pdf", "application/pdf")]
    [InlineData("syllabus.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")]
    [InlineData("scan.JPG", "image/jpeg")]
    [InlineData("Jordan A. Lee transcript v2.pdf", "application/pdf")]
    [InlineData("archive.zip", "application/zip")]
    public void Ordinary_files_are_not_unsafe(string name, string type) => Assert.False(AttachmentPolicy.IsUnsafe(name, type));

    [Theory]
    [InlineData("transcript.pdf", 1_000, true)]
    [InlineData("syllabus.DOCX", 1_000, true)]
    [InlineData("syllabus.doc", 1_000, true)]
    [InlineData("scan.png", 1_000, true)]
    [InlineData("scan.tiff", 1_000, true)]
    [InlineData("transcripts.zip", 1_000, false)]
    [InlineData("notes.txt", 1_000, false)]
    [InlineData("noextension", 1_000, false)]
    [InlineData("empty.pdf", 0, false)]
    [InlineData("huge.pdf", 16L * 1024 * 1024, false)]
    [InlineData("at-the-limit.pdf", 15L * 1024 * 1024, true)]
    public void Readable_documents_depend_on_type_and_size(string name, long size, bool expected) =>
        Assert.Equal(expected, AttachmentPolicy.IsReadableDocument(name, size));
}
