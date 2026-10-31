using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

public sealed record RequestResult(bool Sent, int Requested, string Summary);

// Task 4.2 (T4): ONE email listing only the courses that need a syllabus, grouped by school, with what a good syllabus contains, where to look
// first, and (for a school new to us) an invitation to send a catalogue link instead. Courses already covered by an earlier BU decision are
// listed too, so the student knows nothing is needed for them. Each requested course becomes AWAITING_SYLLABUS and is logged in
// syllabus_requests; the case becomes AWAITING_SYLLABUS. A course is asked for once: running the stage again sends nothing new.
public sealed class SyllabusRequestStage(
    CourseRepository courses,
    SyllabusRequestRepository requests,
    EquivalencyRepository institutions,
    CatalogRepository catalog,
    CaseRepository cases,
    EmailTemplateRepository templates,
    GuardedMailSender sender,
    ILogger<SyllabusRequestStage> log)
{
    public async Task<RequestResult> RunAsync(CaseRecord theCase, ReviewStudent student, CancellationToken ct = default)
    {
        var rows = await courses.GetForMatchingAsync(theCase.CaseId, ct);
        var needed = rows.Where(r => r.Status == "MAYBE").ToList();
        if (needed.Count == 0) return new(false, 0, "no course needs a syllabus");

        // the term of each course (the match rows do not carry it)
        var terms = (await courses.GetByCaseAsync(theCase.CaseId, ct)).ToDictionary(c => (c.DocId, c.RowNo), c => c.Term);
        var schools = await institutions.GetInstitutionsAsync(rows.Select(r => r.InstitutionId).Where(i => i is not null)!, ct);
        var buTitles = await catalog.GetBuTitlesAsync(ct);
        string School(string? id) => id is not null && schools.TryGetValue(id, out var s) ? s.Name : "Your school";
        static string Title(string name) => System.Globalization.CultureInfo.InvariantCulture.TextInfo.ToTitleCase(name.ToLowerInvariant());

        var groups = needed.GroupBy(r => r.InstitutionId ?? "").OrderBy(g => School(g.Key)).Select(g => (IReadOnlyDictionary<string, object?>)new Dictionary<string, object?>
        {
            ["school"] = Title(School(g.Key)),
            ["courses"] = g.Select(r => (IReadOnlyDictionary<string, object?>)new Dictionary<string, object?>
                { ["code"] = r.Code, ["title"] = r.Title, ["term"] = terms.GetValueOrDefault((r.DocId, r.RowNo)) is { Length: > 0 } t ? Title(t) : null }).ToList(),
        }).ToList();

        var matched = rows.Where(r => r.Status == "MATCHED").Select(r => (IReadOnlyDictionary<string, object?>)new Dictionary<string, object?>
        {
            ["code"] = r.Code, ["title"] = r.Title, ["school"] = Title(School(r.InstitutionId)), ["bu_course"] = r.BuCourse,
            ["bu_title"] = r.BuCourse is not null && buTitles.TryGetValue(r.BuCourse, out var bt) ? bt : "",
            ["bu_credits"] = r.CreditsBu?.ToString("0.00") ?? "",
        }).ToList();

        var newSchools = needed.Where(r => r.InstitutionId is null || !(schools.TryGetValue(r.InstitutionId, out var s) && s.Verified))
            .Select(r => Title(School(r.InstitutionId))).Distinct().ToList();

        var template = await templates.GetAsync("syllabus_request", ct);
        var rendered = TemplateRenderer.Render(template.SubjectTemplate, template.TextTemplate, template.HtmlTemplate, new Dictionary<string, object?>
        {
            ["subject"] = theCase.ThreadSubject,
            ["first_name"] = student.Name.Split(' ', StringSplitOptions.RemoveEmptyEntries).FirstOrDefault() ?? "",
            ["case_id"] = theCase.CaseId,
            ["matched"] = matched,
            ["groups"] = groups,
            ["example"] = needed[0].Code?.Trim() ?? "CS 101",
            ["any_new_school"] = newSchools.Count > 0,
            ["new_schools"] = string.Join(" and ", newSchools),
        });

        var references = new List<string>();
        if (!string.IsNullOrWhiteSpace(theCase.StudentMessageId)) references.Add(theCase.StudentMessageId);
        if (!string.IsNullOrWhiteSpace(theCase.ReceiptMessageId)) references.Add(theCase.ReceiptMessageId);
        var sent = await sender.SendAsync(
            new OutboundMessage(student.Email, rendered.Subject, rendered.Text, rendered.Html, InReplyTo: theCase.ReceiptMessageId ?? theCase.StudentMessageId, References: references),
            "syllabus_request", theCase.CaseId, ct);

        if (!sent.Sent)
        {
            // Nothing is marked as requested, so a later run asks again instead of silently never asking.
            log.LogWarning("Syllabus request for {Case} was not sent: {Reason}", theCase.CaseId, sent.BlockedReason);
            return new(false, 0, $"syllabus request NOT sent ({sent.BlockedReason})");
        }

        foreach (var r in needed)
        {
            await requests.AddAsync(theCase.CaseId, r.CourseId, ct);
            await courses.SetStatusAsync(r.CourseId, "AWAITING_SYLLABUS", ct);
        }
        await cases.SetStatusAsync(theCase.CaseId, "AWAITING_SYLLABUS", ct);
        return new(true, needed.Count, $"syllabus requested for {needed.Count} course(s): {string.Join(", ", needed.Select(r => r.Code))}");
    }
}
