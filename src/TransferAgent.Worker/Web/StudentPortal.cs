using System.Globalization;
using Microsoft.Extensions.Options;
using TransferAgent.Core.Status;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

// What a signed-in student sees: their own cases, each course with where it stands and, once the BU faculty member has decided, the result. It is built from the same
// case snapshot and the same wording rules as the status emails (StatusReport), so the website and the emails never disagree. A case is only ever looked up by the
// signed-in student's BU id: the browser never names a case or a student.
public sealed class StudentPortalService(LoginRepository logins, CaseSnapshotLoader snapshots, CatalogRepository catalog, IdentityRepository identities, IOptions<MailOptions> mail, TimeProvider clock)
{
    private static readonly string[] Steps = ["Received", "Courses reviewed", "Syllabi in", "With BU faculty", "Decision"];

    public async Task<object?> DataAsync(string buId, CancellationToken ct = default)
    {
        var student = await identities.FindByBuIdAsync(buId, ct);
        if (student is null) return null;
        var titles = await catalog.GetBuTitlesAsync(ct);
        var today = clock.GetUtcNow().UtcDateTime;

        var cases = new List<object>();
        foreach (var caseId in await logins.GetStudentCaseIdsAsync(buId, ct))
        {
            var snap = await snapshots.LoadAsync(caseId, ct);
            if (snap is null || !string.Equals(snap.Case.BuId, buId, StringComparison.OrdinalIgnoreCase)) continue;   // never show anything that is not this student's
            var courses = snap.Courses.Select(c => (Snap: c, Status: CaseSnapshotLoader.ToStatusCourse(c, titles))).ToList();
            var summary = StatusReport.Build(courses.Select(c => c.Status).ToList());

            // five steps: the first ones are done, the next one is where the case is now
            var waitingOnStudent = courses.Any(c => c.Status.State is CourseState.AwaitingSyllabus or CourseState.NeedsStudent);
            var started = courses.Any(c => c.Status.State is CourseState.WithEvaluator or CourseState.Secured or CourseState.Elective or CourseState.Denied);
            var done = courses.Count == 0 ? 1 : summary.Complete ? 5 : waitingOnStudent ? 2 : started ? 4 : 3;
            var steps = Steps.Select((label, i) => new { label, state = i < done ? "done" : i == done ? "current" : "todo" }).ToList();

            cases.Add(new
            {
                caseId, openedUtc = snap.Case.CreatedAt,   // null only if a record was built by hand headline = StatusReport.Headline(summary), complete = summary.Complete,
                securedCredits = StatusReport.Credits(summary.SecuredCredits), steps,
                courses = courses.Select(c => Describe(c.Status, c.Snap, today)).ToList(),
            });
        }
        return new { student = new { firstName = (student.Name ?? "").Split(' ', StringSplitOptions.RemoveEmptyEntries).FirstOrDefault() ?? "", program = student.Program }, intakeEmail = mail.Value.User, cases };
    }

    // the note is a fragment written for the middle of an email sentence: start it with a capital and end it with a full stop
    private static string Sentence(string? note) => string.IsNullOrWhiteSpace(note) ? "" : char.ToUpperInvariant(note.Trim()[0]) + note.Trim()[1..] + (note.Trim().EndsWith('.') ? "" : ".");

    private static object Describe(StatusCourse c, CourseSnapshot snap, DateTime today)
    {
        var days = c.Since is { } s ? (int)Math.Max(0, (today.Date - s.Date).TotalDays) : (int?)null;
        string Since() => days is null ? "" : days == 0 ? " since today" : $" for {days} day{(days == 1 ? "" : "s")}";
        var (tone, label, detail) = c.State switch
        {
            CourseState.Secured => ("ok", "Credit approved", $"{c.BuCourse} {c.BuTitle} · {StatusReport.Credits(c.Credits ?? 0)} BU credits".Replace("  ", " ")),
            CourseState.Elective => ("ok", "Accepted as elective credit", $"{StatusReport.Credits(c.Credits ?? 0)} BU credits"),
            CourseState.Denied => ("no", "Not accepted", Sentence(c.Note)),
            CourseState.NotEligible => ("no", "Not eligible for transfer credit", Sentence(c.Note)),
            CourseState.WithEvaluator => ("wait", "With a BU faculty member", $"Decisions usually take about 5 working days. It has been with them{Since()}."),
            CourseState.AwaitingSyllabus => ("act", "We need your syllabus", $"Please reply to our email with the syllabus for this course. We asked{Since()}."),
            CourseState.NeedsStudent => ("act", "A BU faculty member has a question", $"Please reply to the earlier email{Since()}."),
            _ => ("wait", "Being prepared for review", "We are comparing this course with BU's."),
        };
        var credits = snap.CreditsRaw is { } r ? $"{StatusReport.Credits(r)} {snap.Calendar ?? ""} credits".Replace("  ", " ") : null;
        return new { code = c.Code, title = c.Title, school = c.School, term = snap.Term, grade = snap.Grade, credits, tone, label, detail };
    }
}
