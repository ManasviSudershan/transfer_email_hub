using System.Text.Json;
using TransferAgent.Core.Equivalency;
using TransferAgent.Core.Status;
using TransferAgent.Data;

namespace TransferAgent.Worker;

public sealed record CourseSnapshot(
    long CourseId, string Code, string? Title, string School, string? Term, string? Grade, decimal? CreditsRaw, string? Calendar, string Status, string RuleOutcome, decimal? CreditsBu,
    string? BuCourse, string? MatchSource, string? InstitutionId, string? FirstRuleReason, ConfirmedDecision? Decision, DateTime? RequestedAt, DateTime? PacketSentAt, string? ProposedBuCourse);

public sealed record CaseSnapshot(CaseRecord Case, SenderIdentity? Student, IReadOnlyList<CourseSnapshot> Courses);

// Everything the status email, the posting list and the closing email need to know about one case, read once.
public sealed class CaseSnapshotLoader(
    CaseRepository cases,
    IdentityRepository identities,
    CourseRepository courses,
    DecisionRepository decisions,
    SyllabusRequestRepository requests,
    PacketRepository packets,
    MatchRepository matches,
    EquivalencyRepository equivalencies)
{
    public async Task<CaseSnapshot?> LoadAsync(string caseId, CancellationToken ct = default)
    {
        var theCase = await cases.FindAsync(caseId, ct);
        if (theCase is null) return null;
        var student = theCase.BuId is null ? null : await identities.FindByBuIdAsync(theCase.BuId, ct);

        var printed = (await courses.GetByCaseAsync(caseId, ct)).ToDictionary(c => (c.DocId, c.RowNo));
        var rows = await courses.GetForMatchingAsync(caseId, ct);
        var confirmed = (await decisions.GetConfirmedByCaseAsync(caseId, ct)).GroupBy(d => d.CourseId).ToDictionary(g => g.Key, g => g.Last());
        var asked = (await requests.GetByCaseAsync(caseId, ct)).ToDictionary(r => r.CourseId, r => r.RequestedAt);
        var sent = (await packets.GetByCaseAsync(caseId, ct)).Where(p => p.SentAt is not null).GroupBy(p => p.PacketId).Select(g => g.First()).ToList();
        var sentAt = sent.Count == 0 ? (DateTime?)null : sent.Max(p => p.SentAt);
        var proposals = (await matches.GetByCaseAsync(caseId, ct)).ToDictionary(m => m.CourseId);
        var schools = await equivalencies.GetInstitutionsAsync(rows.Select(r => r.InstitutionId).Where(i => i is not null)!, ct);

        var list = new List<CourseSnapshot>();
        foreach (var r in rows)
        {
            printed.TryGetValue((r.DocId, r.RowNo), out var p);
            string? reason = null;
            try { reason = JsonSerializer.Deserialize<List<string>>(p?.RuleReasonsJson ?? "[]")?.FirstOrDefault(); } catch (JsonException) { }
            var school = r.InstitutionId is not null && schools.TryGetValue(r.InstitutionId, out var s) ? System.Globalization.CultureInfo.InvariantCulture.TextInfo.ToTitleCase(s.Name.ToLowerInvariant()) : "your school";
            proposals.TryGetValue(r.CourseId, out var proposal);
            list.Add(new(r.CourseId, r.Code ?? "?", r.Title, school, p?.Term, p?.Grade, r.CreditsRaw, p?.Calendar, r.Status, r.RuleOutcome, r.CreditsBu, r.BuCourse, r.MatchSource, r.InstitutionId, reason,
                confirmed.GetValueOrDefault(r.CourseId), asked.TryGetValue(r.CourseId, out var at) ? at : null, sentAt, proposal?.BuCourse ?? proposal?.ClosestCourse));
        }
        return new(theCase, student, list);
    }

    // The state a student is told about, from the stored status and rule outcome.
    public static CourseState StateOf(CourseSnapshot c) => c.Status switch
    {
        "MATCHED" or "APPROVED" => CourseState.Secured,
        "ELECTIVE" => CourseState.Elective,
        "DENIED" => CourseState.Denied,
        "WITH_EVALUATOR" => CourseState.WithEvaluator,
        "INFO_REQUESTED" => CourseState.NeedsStudent,
        "AWAITING_SYLLABUS" => CourseState.AwaitingSyllabus,
        _ => c.RuleOutcome is "not_eligible" or "no_credit" ? CourseState.NotEligible : CourseState.Reviewing,
    };

    public static StatusCourse ToStatusCourse(CourseSnapshot c, IReadOnlyDictionary<string, string> buTitles)
    {
        var state = StateOf(c);
        var buCourse = c.Status == "ELECTIVE" ? null : c.BuCourse;
        var credits = state == CourseState.Elective ? c.Decision?.Credits ?? c.CreditsBu : state == CourseState.Secured ? c.Decision?.Credits ?? c.CreditsBu : null;
        var note = state switch
        {
            CourseState.Denied => string.IsNullOrWhiteSpace(c.Decision?.Text) ? "the BU faculty member did not approve credit for this course" : $"the BU faculty member did not approve credit ({c.Decision!.Text})",
            CourseState.NotEligible => c.FirstRuleReason ?? "it does not meet the transfer rules",
            _ => null,
        };
        var since = state switch { CourseState.AwaitingSyllabus => c.RequestedAt, CourseState.WithEvaluator or CourseState.NeedsStudent => c.PacketSentAt, _ => null };
        return new(c.Code, c.Title, c.School, state, credits, buCourse, buCourse is not null && buTitles.TryGetValue(buCourse, out var t) ? t : null, note, since);
    }
}
