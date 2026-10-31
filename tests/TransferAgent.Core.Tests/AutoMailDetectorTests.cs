using TransferAgent.Core.Routing;

namespace TransferAgent.Core.Tests;

public class AutoMailDetectorTests
{
    private const string Own = "bu.transfer.intake@gmail.com";

    private static AutoMailVerdict Detect(string from, string subject, params (string, string)[] headers) =>
        AutoMailDetector.Detect(headers.ToDictionary(h => h.Item1, h => h.Item2, StringComparer.OrdinalIgnoreCase), from, subject, Own);

    [Fact]
    public void Normal_student_mail_is_not_auto() =>
        Assert.False(Detect("jordan@example.com", "Transfer credit: my transcripts").IsAuto);

    [Fact]
    public void Evaluator_reply_with_auto_submitted_no_is_not_auto() =>
        Assert.False(Detect("eval@example.com", "Re: [BU-TC-2026-0001] packet", ("Auto-Submitted", "no")).IsAuto);

    [Fact]
    public void Own_mailbox_is_ignored() =>
        Assert.Equal(AutoMailKind.OwnMessage, Detect(Own.ToUpperInvariant(), "anything").Kind);

    [Theory]
    [InlineData("auto-replied")]
    [InlineData("auto-generated")]
    [InlineData("Auto-Replied; owner-email=x@y.z")]
    public void Auto_Submitted_other_than_no_is_an_auto_reply(string value) =>
        Assert.Equal(AutoMailKind.AutoReply, Detect("a@example.com", "Re: hello", ("Auto-Submitted", value)).Kind);

    [Fact]
    public void Exchange_out_of_office_is_an_auto_reply() =>
        Assert.Equal(AutoMailKind.AutoReply, Detect("a@example.com", "Re: hello", ("X-Auto-Response-Suppress", "All")).Kind);

    [Fact]
    public void Empty_return_path_is_a_bounce() =>
        Assert.Equal(AutoMailKind.Bounce, Detect("a@example.com", "Re: hello", ("Return-Path", "<>")).Kind);

    [Fact]
    public void Failed_recipients_header_is_a_bounce() =>
        Assert.Equal(AutoMailKind.Bounce, Detect("a@example.com", "x", ("X-Failed-Recipients", "gone@example.com")).Kind);

    [Theory]
    [InlineData("mailer-daemon@googlemail.com")]
    [InlineData("MAILER-DAEMON@example.com")]
    [InlineData("postmaster@example.com")]
    [InlineData("no-reply@accounts.google.com")]
    [InlineData("noreply@example.com")]
    [InlineData("bounces+12345@mail.example.com")]
    [InlineData("googlecommunityteam-noreply@google.com")]
    [InlineData("alerts.no-reply@bank.example.com")]
    [InlineData("DoNotReply@registrar.example.edu")]
    public void Machine_senders_are_ignored(string from) =>
        Assert.True(Detect(from, "Hello").IsAuto);

    [Theory]
    [InlineData("jordan.lee@example.com")]
    [InlineData("bounce.house.fan@example.com")]
    [InlineData("noah.reply@example.com")]
    [InlineData("registrar@bu.edu")]
    public void Real_people_and_offices_are_not_machine_senders(string from) =>
        Assert.False(MachineAddress.IsMachine(from));

    [Theory]
    [InlineData("Precedence", "bulk")]
    [InlineData("Precedence", "junk")]
    [InlineData("List-Id", "<news.example.com>")]
    [InlineData("List-Unsubscribe", "<mailto:leave@example.com>")]
    public void Newsletters_and_lists_are_bulk(string header, string value) =>
        Assert.Equal(AutoMailKind.Bulk, Detect("a@example.com", "Weekly digest", (header, value)).Kind);

    [Theory]
    [InlineData("Automatic reply: Transfer credit")]
    [InlineData("Out of Office: back Monday")]
    [InlineData("  Undeliverable: Your transcripts")]
    [InlineData("Delivery Status Notification (Failure)")]
    [InlineData("Mail delivery failed: returning message to sender")]
    public void Auto_and_bounce_subjects_are_ignored(string subject) =>
        Assert.True(Detect("a@example.com", subject).IsAuto);

    [Theory]
    [InlineData("Question about out of office hours for the registrar")]
    [InlineData("Auto transmission course (AUTO 101) transfer")]
    [InlineData("Re: Automatic transfer of my credits?")]
    public void Real_questions_that_merely_contain_the_words_are_not_auto(string subject) =>
        Assert.False(Detect("student@example.com", subject).IsAuto);
}

public class OutboundRulesTests
{
    private const string Own = "bu.transfer.intake@gmail.com";

    [Fact]
    public void Normal_recipient_is_allowed() =>
        Assert.True(OutboundRules.Check("jordan@example.com", Own, 0).Allowed);

    [Fact]
    public void Never_send_to_own_mailbox() =>
        Assert.False(OutboundRules.Check("BU.Transfer.Intake@gmail.com", Own, 0).Allowed);

    [Theory]
    [InlineData("mailer-daemon@googlemail.com")]
    [InlineData("noreply@example.com")]
    public void Never_send_to_machine_addresses(string to) =>
        Assert.False(OutboundRules.Check(to, Own, 0).Allowed);

    [Theory]
    [InlineData(5, true)]
    [InlineData(40, true)]
    [InlineData(1000, true)]
    public void No_rate_limit_by_default(int alreadySent, bool allowed) =>
        Assert.Equal(allowed, OutboundRules.Check("jordan@example.com", Own, alreadySent).Allowed);

    [Theory]
    [InlineData(5, true)]
    [InlineData(29, true)]
    [InlineData(30, false)]
    public void The_limit_still_works_when_one_is_given(int alreadySent, bool allowed) =>
        Assert.Equal(allowed, OutboundRules.Check("jordan@example.com", Own, alreadySent, limit: 30).Allowed);
}
