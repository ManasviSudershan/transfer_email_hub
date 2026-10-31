using System.Globalization;
using System.Text.Json;
using Microsoft.Extensions.Options;
using TransferAgent.Core.Decisions;
using TransferAgent.Core.Rules;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

public sealed record PacketRunResult(int Packets, int Courses, string Summary);

// What the message processor calls once recommendations are ready; the tests that do not exercise evaluators plug in a do-nothing version.
public interface IPacketDispatcher
{
    Task<PacketRunResult> RunForCaseAsync(string caseId, CancellationToken ct = default);
}

public sealed class NoPackets : IPacketDispatcher
{
    public Task<PacketRunResult> RunForCaseAsync(string caseId, CancellationToken ct = default) => Task.FromResult(new PacketRunResult(0, 0, "evaluator packets are switched off in this run"));
}

// Tasks 6.1, 6.2 and 6.7: when every recommendation for a case is ready, each department that has courses to decide gets ONE email per evaluator:
// every course with the recommendation and its confidence, the closest BU courses, the checks that changed it, quoted evidence from the student's syllabus
// next to the official BU syllabus (with where each came from), the syllabus files attached, and a ready-made way to answer. The subject carries a signed
// [DEC-...] token so that only a reply to this exact packet, from this evaluator, can be accepted. The courses become WITH_EVALUATOR.
public sealed class PacketStage(
    CourseRepository courses,
    MatchRepository matches,
    SyllabusRequestRepository requests,
    DocumentRepository documents,
    IFileStore files,
    BuSyllabusRepository bu,
    CatalogRepository catalog,
    InfoAnswerRepository infoAnswers,
    PacketRepository packets,
    IdentityRepository identities,
    CaseRepository cases,
    EquivalencyRepository institutions,
    EmailTemplateRepository templates,
    GuardedMailSender sender,
    IOptions<MailOptions> mail,
    IOptions<DecisionOptions> decision,
    ILogger<PacketStage> log) : IPacketDispatcher
{
    private sealed record Item(CourseRepository.CourseMatchRow Row, CourseRow Course, CourseMatchRecord Match, JsonElement Decision, string Department);

    public async Task<string> RunPendingAsync(CancellationToken ct = default, IReadOnlyCollection<string>? onlyCases = null)
    {
        var done = new List<string>();
        foreach (var caseId in (await packets.GetCasesReadyForPacketAsync(ct)).Where(c => onlyCases is null || onlyCases.Contains(c)))
            done.Add($"{caseId}: {(await RunForCaseAsync(caseId, ct)).Summary}");
        return done.Count == 0 ? "nothing waiting to be sent to an evaluator" : string.Join("; ", done);
    }

    public async Task<PacketRunResult> RunForCaseAsync(string caseId, CancellationToken ct = default)
    {
        var collected = await CollectAsync(caseId, st => st == "MATCH_PROPOSED", ct);
        if (collected is null) return new(0, 0, "no course is waiting for an evaluator");
        var (theCase, student, items, titles, catalogRows) = collected.Value;
        var key = decision.Value.Key();

        var sentPackets = 0;
        var covered = new HashSet<long>();
        var notes = new List<string>();
        foreach (var group in items.GroupBy(i => i.Department))
        {
            var evaluators = string.IsNullOrWhiteSpace(group.Key) ? [] : await packets.GetActiveEvaluatorsAsync(group.Key, ct);
            if (evaluators.Count == 0)
            {
                notes.Add($"no active evaluator for \"{group.Key}\" ({string.Join(", ", group.Select(g => g.Row.Code))})");
                log.LogWarning("Case {Case}: no active evaluator for department \"{Dept}\"; its courses wait.", caseId, group.Key);
                continue;
            }
            var ordered = group.OrderBy(i => i.Row.DocId).ThenBy(i => i.Row.RowNo).ToList();
            foreach (var evaluator in evaluators)
            {
                var packet = await packets.CreateAsync(caseId, group.Key, evaluator.Email, evaluator.Name, ordered.Select((it, n) => (n + 1, it.Row.CourseId)).ToList(), ct);
                var token = DecisionToken.Create(key, caseId, packet.PacketId, packet.Version, evaluator.Email);
                var built = await BuildAsync(theCase, student, evaluator, group.Key, token, ordered, titles, catalogRows, ct);
                var outcome = await sender.SendAsync(built, "evaluator_packet", caseId, ct);
                if (!outcome.Sent)
                {
                    await packets.DeleteUnsentAsync(packet.PacketId, ct);   // withdrawn: the next run offers these courses again
                    notes.Add($"packet to {evaluator.Email} NOT sent ({outcome.BlockedReason})");
                    continue;
                }
                await packets.SetMessageIdAsync(packet.PacketId, outcome.MessageId!, ct);
                sentPackets++;
                foreach (var it in ordered) covered.Add(it.Row.CourseId);
            }
        }

        foreach (var id in covered) await courses.SetStatusAsync(id, "WITH_EVALUATOR", ct);
        if (covered.Count > 0) await cases.SetStatusAsync(caseId, "WITH_EVALUATOR", ct);
        return new(sentPackets, covered.Count, $"{sentPackets} packet(s) sent covering {covered.Count} course(s)" + (notes.Count > 0 ? "; " + string.Join("; ", notes) : ""));
    }

    // The courses of a case that have a recommendation in the given states, with the department that decides each one.
    private async Task<(CaseRecord Case, SenderIdentity? Student, List<Item> Items, IReadOnlyDictionary<string, string> Titles, IReadOnlyDictionary<string, BuCourse> CatalogRows)?> CollectAsync(
        string caseId, Func<string, bool> statusFilter, CancellationToken ct)
    {
        var theCase = await cases.FindAsync(caseId, ct);
        var rows = (await courses.GetForMatchingAsync(caseId, ct)).Where(r => statusFilter(r.Status)).ToList();
        if (theCase is null || rows.Count == 0) return null;
        var student = theCase.BuId is null ? null : await identities.FindByBuIdAsync(theCase.BuId, ct);

        var courseRows = (await courses.GetByCaseAsync(caseId, ct)).ToDictionary(c => (c.DocId, c.RowNo));
        var records = (await matches.GetByCaseAsync(caseId, ct)).ToDictionary(r => r.CourseId);
        var catalogRows = (await catalog.GetBuCatalogAsync(ct)).ToDictionary(c => c.Code);
        var titles = await catalog.GetBuTitlesAsync(ct);

        // which department decides each course: that of the BU course recommended, or the closest one, or else the student's program
        var items = new List<Item>();
        foreach (var r in rows)
        {
            if (!records.TryGetValue(r.CourseId, out var rec) || !courseRows.TryGetValue((r.DocId, r.RowNo), out var course)) continue;
            using var doc = JsonDocument.Parse(rec.DecisionJson);
            var buCode = rec.BuCourse ?? rec.ClosestCourse ?? BestAssessed(doc.RootElement);
            var dept = buCode is not null && catalogRows.TryGetValue(buCode, out var cr) ? cr.Program : null;
            items.Add(new(r, course, rec, doc.RootElement.Clone(), dept ?? student?.Program ?? ""));
        }
        return items.Count == 0 ? null : (theCase, student, items, titles, catalogRows);
    }

    // The packet exactly as the first evaluator of each department would get it, built from the case as it is now, WITHOUT saving or sending anything (a preview for --preview-packet).
    // It covers courses that are with an evaluator already, and its decision tag is a placeholder that no reply would be accepted with.
    public async Task<IReadOnlyList<OutboundMessage>> PreviewAsync(string caseId, CancellationToken ct = default)
    {
        var collected = await CollectAsync(caseId, st => st is "MATCH_PROPOSED" or "WITH_EVALUATOR", ct);
        if (collected is null) return [];
        var (theCase, student, items, titles, catalogRows) = collected.Value;
        var result = new List<OutboundMessage>();
        foreach (var group in items.GroupBy(i => i.Department))
        {
            var evaluator = (string.IsNullOrWhiteSpace(group.Key) ? [] : await packets.GetActiveEvaluatorsAsync(group.Key, ct)).FirstOrDefault()
                            ?? new EvaluatorRow(group.Key, "Dr. Faculty Evaluator", "evaluator@example.invalid");
            var ordered = group.OrderBy(i => i.Row.DocId).ThenBy(i => i.Row.RowNo).ToList();
            result.Add(await BuildAsync(theCase, student, evaluator, group.Key, "DEC-preview.0.0000000000000000", ordered, titles, catalogRows, ct));
        }
        return result;
    }

    private async Task<OutboundMessage> BuildAsync(CaseRecord theCase, SenderIdentity? student, EvaluatorRow evaluator, string department, string token, List<Item> items,
        IReadOnlyDictionary<string, string> titles, IReadOnlyDictionary<string, BuCourse> catalogRows, CancellationToken ct)
    {
        var schoolIds = items.Select(i => i.Course.InstitutionId).Where(i => i is not null).Cast<string>().Distinct().ToList();
        var schools = await institutions.GetInstitutionsAsync(schoolIds, ct);
        var received = (await requests.GetReceivedAsync(theCase.CaseId, ct)).ToDictionary(r => r.CourseId);
        var stored = (await documents.GetStoredAsync(theCase.CaseId, ct)).ToDictionary(d => d.DocId);

        // the BU syllabi compared: shown by origin, attached as files
        var compared = items.SelectMany(i => Assessments(i.Decision).Take(3).Select(a => a.Code)).Distinct().ToList();
        var buFiles = (await bu.GetCurrentFilesAsync(compared, ct)).ToDictionary(f => f.CourseCode);
        string Origin(string code) => buFiles.TryGetValue(code, out var f) ? $"official BU syllabus ({f.Term}, v{f.Version})" : "bulletin description only (derived)";

        var attachments = new List<MailAttachment>();
        var seen = new HashSet<string>();
        var studentAnswers = (await infoAnswers.GetByCaseAsync(theCase.CaseId, ct)).GroupBy(a => a.CourseId).ToDictionary(g => g.Key, g => g.Last());
        foreach (var f in await documents.GetInfoAnswerFilesAsync(theCase.CaseId, ct))
            if (seen.Add("A" + f.DocId)) attachments.Add(new MailAttachment(f.FileName, "application/octet-stream", await files.ReadAsync(f.Path, ct)));
        var subject = "";
        var data = new List<IReadOnlyDictionary<string, object?>>();
        var n = 0;
        // the subject is rendered by the template; the reply links need it, so it is built the same way first
        var template = await templates.GetAsync("evaluator_packet", ct);
        subject = TemplateRenderer.Render(template.SubjectTemplate, "", null, new Dictionary<string, object?>
        {
            ["case_id"] = theCase.CaseId, ["token"] = token, ["student_name"] = student?.Name ?? "a student", ["department"] = department,
            ["items"] = items.Select(_ => (object?)null).ToList(),
        }).Subject;

        foreach (var it in items)
        {
            n++;
            var label = $"C{n}";
            var c = it.Course;
            var assessments = Assessments(it.Decision);
            var buCode = it.Match.BuCourse ?? it.Match.ClosestCourse;
            var focus = assessments.FirstOrDefault(a => buCode is not null && a.Code == buCode) ?? assessments.FirstOrDefault(a => a.Overlaps.Count > 0);
            var shown = assessments.OrderByDescending(a => a.Overlaps.Count > 0).ThenByDescending(a => a.Coverage).Take(3).ToList();

            // the student's syllabus: a file (attached) or a link
            string syllabus;
            received.TryGetValue(it.Row.CourseId, out var rcv);
            if (rcv?.DocId is { } docId && stored.TryGetValue(docId, out var file))
            {
                syllabus = $"attached as {file.FileName}";
                if (seen.Add("S" + file.DocId)) attachments.Add(new MailAttachment(file.FileName, "application/pdf", await files.ReadAsync(file.Path, ct)));
            }
            else syllabus = rcv?.SourceUrl is { } url ? $"a link from the student: {url}" : "not available";

            foreach (var a in shown)
                if (buFiles.TryGetValue(a.Code, out var f) && seen.Add("B" + a.Code)) attachments.Add(new MailAttachment(f.FileName, "application/pdf", f.Pdf));

            var kind = it.Match.Kind;
            var recommendation = kind switch
            {
                "Equivalent" => $"EQUIVALENT to {it.Match.BuCourse}",
                "Combined" => $"COMBINED courses: {string.Join(" + ", Combined(it.Match))}",
                "Elective" => it.Match.ClosestCourse is null ? "ELECTIVE (no close BU course)" : $"ELECTIVE (closest BU course: {it.Match.ClosestCourse})",
                "NoCredit" => "NO CREDIT",
                _ => "NEEDS YOUR READING (the matcher could not compare the syllabus)",
            };
            var reply = kind switch
            {
                "Equivalent" => $"{label}: APPROVE {it.Match.BuCourse}",
                "Combined" => $"{label}: APPROVE {Combined(it.Match).FirstOrDefault()}",
                "NoCredit" => $"{label}: DENY  reason: ",
                "Elective" => $"{label}: ELECTIVE {(c.CreditsBu ?? 0m).ToString("0.##", CultureInfo.InvariantCulture)}",
                _ => $"{label}: INFO ",
            };
            // for the HTML email: a coloured badge, a plain headline, and one-click replies (each opens a reply with the answer already typed in)
            var (badge, tone) = kind switch
            {
                "Equivalent" => ("Equivalent", "green"), "Combined" => ("Combined courses", "green"), "Elective" => ("Elective credit", "amber"),
                "NoCredit" => ("No credit", "red"), _ => ("Needs your reading", "slate"),
            };
            var closest = it.Match.ClosestCourse;
            var headline = kind switch
            {
                "Equivalent" => $"{it.Match.BuCourse} \u00b7 {titles.GetValueOrDefault(it.Match.BuCourse ?? "", "")}".TrimEnd(' ', '\u00b7'),
                "Combined" => string.Join(" + ", Combined(it.Match)),
                "Elective" => closest is null ? "No close BU course" : $"No exact equivalent. Closest BU course: {closest} \u00b7 {titles.GetValueOrDefault(closest, "")}".TrimEnd(' ', '\u00b7'),
                "NoCredit" => "The course does not qualify for transfer credit",
                _ => "The AI could not compare this syllabus, so it needs your reading",
            };
            var approveCourse = kind switch { "Equivalent" => it.Match.BuCourse, "Combined" => Combined(it.Match).FirstOrDefault(), _ => closest };
            var electiveCredits = (c.CreditsBu ?? 0m).ToString("0.##", CultureInfo.InvariantCulture);
            var primary = kind switch { "Equivalent" or "Combined" => "approve", "Elective" => "elective", "NoCredit" => "deny", _ => "info" };
            string Reply(string line) => MailtoLink.Build(mail.Value.User, subject, line + "\r\n");
            var warnings = new List<string>();
            if (it.Decision.TryGetProperty("adjustments", out var adj)) warnings.AddRange(adj.EnumerateArray().Select(x => x.GetString() ?? "").Where(x => x.Length > 0));
            if (studentAnswers.TryGetValue(it.Row.CourseId, out var answer))
                warnings.Add(string.IsNullOrWhiteSpace(answer.Text) ? "The student answered your question with the attached file(s)." : $"The student answered your question: \"{answer.Text}\"");
            if (it.Row.MatchSource == "official-blocked") warnings.Add("An earlier BU decision for this course was blocked by a program rule; please decide it again.");

            var calendar = string.IsNullOrWhiteSpace(c.Calendar) ? "" : c.Calendar + " ";
            data.Add(new Dictionary<string, object?>
            {
                ["label"] = label, ["code"] = c.Code, ["title"] = c.Title, ["term"] = c.Term, ["grade"] = c.Grade,
                ["school"] = TitleCase(c.InstitutionId is not null && schools.TryGetValue(c.InstitutionId, out var s) ? s.Name : "the student's school"),
                ["credits_line"] = $"{c.CreditsRaw:0.##} {calendar}credits = {(c.CreditsBu is { } b ? b.ToString("0.00", CultureInfo.InvariantCulture) : "?")} BU credits",
                ["recommendation"] = recommendation, ["confidence"] = it.Match.Confidence, ["summary"] = it.Match.Summary ?? "",
                ["warnings"] = warnings,
                ["candidates"] = shown.Select((a, i) => (IReadOnlyDictionary<string, object?>)new Dictionary<string, object?>
                {
                    ["rank"] = i + 1, ["code"] = a.Code, ["title"] = titles.GetValueOrDefault(a.Code, ""), ["credits"] = catalogRows.TryGetValue(a.Code, out var cr) ? cr.Credits?.ToString("0.##", CultureInfo.InvariantCulture) : "?",
                    ["coverage"] = $"{Math.Round(a.Coverage * 100):0}%", ["coverage_pct"] = (int)Math.Round(a.Coverage * 100), ["overlaps"] = a.Overlaps.Count, ["level"] = a.Level.Replace('_', ' '), ["origin"] = Origin(a.Code),
                }).ToList(),
                ["evidence_course"] = focus?.Code ?? "",
                ["evidence"] = (focus?.Overlaps ?? []).Take(3).Select(o => (IReadOnlyDictionary<string, object?>)new Dictionary<string, object?> { ["student"] = o.Student, ["bu"] = o.Bu }).ToList(),
                ["syllabus"] = syllabus, ["reply_line"] = reply.TrimEnd(),
                ["mailto_primary"] = MailtoLink.Build(mail.Value.User, subject, reply + "\r\n"),
                ["badge"] = badge, ["tone"] = tone, ["headline"] = headline, ["primary"] = primary,
                ["can_approve"] = !string.IsNullOrWhiteSpace(approveCourse), ["approve_course"] = approveCourse ?? "",
                ["mailto_approve"] = approveCourse is null ? "" : Reply($"{label}: APPROVE {approveCourse}"),
                ["mailto_elective"] = Reply($"{label}: ELECTIVE {electiveCredits}"), ["elective_credits"] = electiveCredits,
                ["mailto_deny"] = Reply($"{label}: DENY  reason: "), ["mailto_info"] = Reply($"{label}: INFO  "),
            });
        }

        var rendered = TemplateRenderer.Render(template.SubjectTemplate, template.TextTemplate, template.HtmlTemplate, new Dictionary<string, object?>
        {
            ["case_id"] = theCase.CaseId, ["token"] = token, ["student_name"] = student?.Name ?? "a student", ["bu_id"] = theCase.BuId, ["program"] = student?.Program ?? "",
            ["department"] = department, ["evaluator_name"] = evaluator.Name, ["items"] = data,
        });
        return new OutboundMessage(evaluator.Email, rendered.Subject, rendered.Text, rendered.Html, Attachments: attachments);
    }

    private sealed record AssessedCourse(string Code, decimal Coverage, string Level, List<(string Student, string Bu)> Overlaps);

    private static List<AssessedCourse> Assessments(JsonElement decision)
    {
        var list = new List<AssessedCourse>();
        if (!decision.TryGetProperty("assessments", out var arr)) return list;
        foreach (var a in arr.EnumerateArray())
            list.Add(new(a.GetProperty("bu_course").GetString() ?? "", a.GetProperty("coverage").GetDecimal(), a.GetProperty("level_check").GetString() ?? "unclear",
                a.GetProperty("verified_overlap").EnumerateArray().Select(o => (o.GetProperty("student_quote").GetString() ?? "", o.GetProperty("bu_quote").GetString() ?? "")).ToList()));
        return list;
    }

    private static string? BestAssessed(JsonElement decision) => Assessments(decision).Where(a => a.Overlaps.Count > 0).OrderByDescending(a => a.Coverage).FirstOrDefault()?.Code;

    private static IEnumerable<string> Combined(CourseMatchRecord m) =>
        m.CombinedWith is null ? [] : JsonSerializer.Deserialize<List<string>>(m.CombinedWith) ?? [];

    private static string TitleCase(string s) => CultureInfo.InvariantCulture.TextInfo.ToTitleCase(s.ToLowerInvariant());
}
