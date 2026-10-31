using Microsoft.Extensions.Options;
using TransferAgent.Core.Equivalency;
using TransferAgent.Core.Routing;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

// Resolves the case tag in a subject against the sender.
public interface ICaseDirectory
{
    Task<CaseTagStatus> ResolveAsync(string? caseId, string senderEmail, CancellationToken ct = default);
}

public sealed class DbCaseDirectory(CaseRepository cases) : ICaseDirectory
{
    public async Task<CaseTagStatus> ResolveAsync(string? caseId, string senderEmail, CancellationToken ct = default)
    {
        if (caseId is null) return CaseTagStatus.None;
        var owner = await cases.GetOwnerEmailAsync(caseId, ct);
        if (owner is null) return CaseTagStatus.Unknown;
        return string.Equals(owner, senderEmail.Trim(), StringComparison.OrdinalIgnoreCase) ? CaseTagStatus.OwnedBySender : CaseTagStatus.OwnedByOther;
    }
}

// Turns a downloaded message into the plain facts the router needs.
public sealed class FactsBuilder(IdentityRepository identities, ICaseDirectory cases, IOptions<MailOptions> options, IDecisionVerifier? verifier = null, IStaffDirectory? staff = null)
{
    public async Task<InboundFacts> BuildAsync(InboundMessage m, CancellationToken ct = default)
    {
        var auto = AutoMailDetector.Detect(m.Headers, m.FromAddress, m.Subject, options.Value.User);
        m.Headers.TryGetValue("Authentication-Results", out var authHeader);
        var auth = AuthenticationResults.Parse(authHeader);

        var identity = await identities.FindAsync(m.FromAddress, ct);
        // An address on both lists is treated as an evaluator: the stricter path.
        var role = identity.IsEvaluator ? SenderRole.Evaluator : identity.IsStudent ? SenderRole.Student : SenderRole.Unknown;

        var decisionToken = SubjectTags.FindDecisionToken(m.Subject);
        var caseTag = await cases.ResolveAsync(SubjectTags.FindCaseId(m.Subject), m.FromAddress, ct);

        return new InboundFacts(
            Auto: auto,
            AuthPassed: auth.Passed,
            HasUnsafeAttachment: m.Attachments.Any(a => AttachmentPolicy.IsUnsafe(a.FileName, a.ContentType)),
            HasAttachment: m.Attachments.Count > 0,
            HasReadableDocument: m.Attachments.Any(a => AttachmentPolicy.IsReadableDocument(a.FileName, a.Content.Length)),
            Sender: role,
            HasDecisionTag: decisionToken is not null,
            DecisionTokenValid: decisionToken is not null && verifier is not null && await verifier.VerifyAsync(decisionToken, m.FromAddress, ct),
            CaseTag: caseTag,
            HasCourseLink: SyllabusMatcher.HasCourseLink(m.TextBody),
            HasPostedCommand: TransferAgent.Core.Decisions.PostedCommand.Has(m.TextBody, m.Subject),
            SenderIsStaff: staff is not null && await staff.IsStaffAsync(m.FromAddress, ct));
    }
}
