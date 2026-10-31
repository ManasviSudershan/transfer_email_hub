using System.Globalization;
using System.Text;
using TransferAgent.Core.Equivalency;

namespace TransferAgent.Core.Status;

public enum CourseState { Secured, Elective, Denied, NotEligible, WithEvaluator, AwaitingSyllabus, NeedsStudent, Reviewing }

// One transfer course as the student sees it. Credits = BU credits secured (Secured and Elective only).
public sealed record StatusCourse(string Code, string? Title, string School, CourseState State, decimal? Credits, string? BuCourse, string? BuTitle, string? Note, DateTime? Since);

public sealed record StatusSummary(IReadOnlyList<StatusCourse> Secured, IReadOnlyList<StatusCourse> Pending, IReadOnlyList<StatusCourse> NotAccepted, decimal SecuredCredits, int Decided, int Total)
{
    public bool Complete => Pending.Count == 0;
}

// Tasks 7.1 and 7.6: the plain-language picture of a case, built by code from the stored states. No model is involved, so a routine update costs no tokens.
public static class StatusReport
{
    public static StatusSummary Build(IReadOnlyList<StatusCourse> courses)
    {
        var secured = courses.Where(c => c.State is CourseState.Secured or CourseState.Elective).ToList();
        var notAccepted = courses.Where(c => c.State is CourseState.Denied or CourseState.NotEligible).ToList();
        var pending = courses.Where(c => c.State is CourseState.WithEvaluator or CourseState.AwaitingSyllabus or CourseState.NeedsStudent or CourseState.Reviewing).ToList();
        return new(secured, pending, notAccepted, secured.Sum(c => c.Credits ?? 0m), secured.Count + notAccepted.Count, courses.Count);
    }

    public static string Headline(StatusSummary s) =>
        s.Total == 0 ? "No courses yet" : s.Complete ? $"All {s.Total} courses decided" : $"{s.Decided} of {s.Total} course{(s.Total == 1 ? "" : "s")} decided";

    public static string Credits(decimal c) => c.ToString("0.##", CultureInfo.InvariantCulture);

    public static string SecuredLine(StatusCourse c) =>
        c.State == CourseState.Elective
            ? $"{c.Code} {c.Title} ({c.School}) -> elective credit, {Credits(c.Credits ?? 0)} credits"
            : $"{c.Code} {c.Title} ({c.School}) -> {c.BuCourse} {c.BuTitle}, {Credits(c.Credits ?? 0)} credits".Replace("  ", " ");

    public static string PendingLine(StatusCourse c, DateTime today)
    {
        var days = c.Since is { } s ? (int)Math.Max(0, (today.Date - s.Date).TotalDays) : (int?)null;
        var since = days is null ? "" : days == 0 ? " since today" : $" for {days} day{(days == 1 ? "" : "s")}";
        return c.State switch
        {
            CourseState.AwaitingSyllabus => $"{c.Code} {c.Title}: waiting for your syllabus{since}",
            CourseState.NeedsStudent => $"{c.Code} {c.Title}: a BU faculty member asked you a question{since}; please reply to the earlier email",
            CourseState.WithEvaluator => $"{c.Code} {c.Title}: with a BU faculty member{since} (usually about 5 working days)",
            _ => $"{c.Code} {c.Title}: being prepared for a BU faculty member",
        };
    }

    public static string NotAcceptedLine(StatusCourse c) => $"{c.Code} {c.Title} ({c.School}): {c.Note}";
}

public sealed record BuRequirement(string Code, string Title, string? Program, string? RequirementType);

// "What this means for your degree": which requirements of the student's program the decided courses satisfy. Informational only, never an official audit.
public static class DegreeProgress
{
    public static IReadOnlyList<string> Build(string? studentProgram, IReadOnlyList<BuRequirement> catalog, IReadOnlyCollection<string> satisfiedBuCourses,
        IReadOnlyCollection<string> pendingBuCourses, string buOnlyMarker)
    {
        var lines = new List<string>();
        if (string.IsNullOrWhiteSpace(studentProgram)) return lines;
        var program = catalog.Where(c => string.Equals(c.Program, studentProgram, StringComparison.OrdinalIgnoreCase)).ToList();
        string N(string s) => CourseCode.Normalise(s);
        var done = satisfiedBuCourses.Select(N).ToHashSet();
        var wait = pendingBuCourses.Select(N).ToHashSet();

        foreach (var c in program.Where(c => done.Contains(N(c.Code))).OrderBy(c => c.Code))
            lines.Add($"{c.Code} {c.Title} ({Req(c)}): satisfied by transfer credit");
        foreach (var c in program.Where(c => !done.Contains(N(c.Code)) && wait.Contains(N(c.Code))).OrderBy(c => c.Code))
            lines.Add($"{c.Code} {c.Title} ({Req(c)}): pending the faculty decision");
        var buOnly = buOnlyMarker.Length == 0 ? [] : program.Where(c => (c.RequirementType ?? "").Contains(buOnlyMarker, StringComparison.OrdinalIgnoreCase)).OrderBy(c => c.Code).ToList();
        if (buOnly.Count > 0) lines.Add($"{string.Join(", ", buOnly.Select(c => c.Code))} must be taken at BU (not transferable)");
        return lines;

        static string Req(BuRequirement c) => c.RequirementType ?? "requirement";
    }
}

// Task 7.2: the posting-ready list for Credit Evaluation staff. CSV (RFC 4180), UTF-8. A cell that starts like a spreadsheet formula is neutralised,
// because course titles and names come from outside.
public sealed record PostingRow(string BuId, string StudentName, string CaseId, string School, string Course, string? Title, string? Term, decimal? TransferCredits,
    string BuCourse, string? BuTitle, decimal BuCreditsAwarded, string Grade, string Approver, DateTime? DecisionDate, string Source);

public static class PostingCsv
{
    public static readonly string[] Header =
        ["bu_id", "student_name", "case_id", "transfer_school", "transfer_course", "transfer_title", "term", "transfer_credits", "bu_course", "bu_title", "bu_credits_awarded", "grade", "approved_by", "decision_date", "decision_source"];

    public static string Build(IEnumerable<PostingRow> rows)
    {
        var sb = new StringBuilder();
        sb.Append(string.Join(',', Header)).Append("\r\n");
        foreach (var r in rows)
        {
            sb.Append(string.Join(',', new[]
            {
                r.BuId, r.StudentName, r.CaseId, r.School, r.Course, r.Title ?? "", r.Term ?? "", r.TransferCredits?.ToString("0.##", CultureInfo.InvariantCulture) ?? "",
                r.BuCourse, r.BuTitle ?? "", r.BuCreditsAwarded.ToString("0.00", CultureInfo.InvariantCulture), r.Grade, r.Approver,
                r.DecisionDate?.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture) ?? "", r.Source,
            }.Select(Cell))).Append("\r\n");
        }
        return sb.ToString();
    }

    public static string Cell(string? value)
    {
        var v = (value ?? "").Replace("\r", " ").Replace("\n", " ").Trim();
        if (v.Length > 0 && "=+-@\t".Contains(v[0]) && !decimal.TryParse(v, NumberStyles.Number, CultureInfo.InvariantCulture, out _)) v = "'" + v;
        return v.Contains(',') || v.Contains('"') ? "\"" + v.Replace("\"", "\"\"") + "\"" : v;
    }
}
