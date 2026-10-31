using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

// Previews of the emails, written as .html and .txt files so they can be opened and read. Nothing is saved to the database and nothing is sent.
//   --preview-packet <case id> [folder]   the evaluator packet(s) of a real case, exactly as they would be sent
//   --preview-emails [folder]             the other emails (read-back, reminder, receipt, syllabus request and acknowledgement, status update) filled with sample values
// Both accept  --templates <folder>  to render with template files (<key>.html / <key>.txt) instead of the ones in the database, to try a new wording before it is saved.
public static class EmailPreview
{
    // Templates from a folder where a file exists, otherwise from the database.
    public sealed class FolderTemplates(ISqlConnectionFactory factory, string folder) : EmailTemplateRepository(factory)
    {
        public override async Task<EmailTemplate> GetAsync(string key, CancellationToken ct = default)
        {
            var template = await base.GetAsync(key, ct);
            var html = Path.Combine(folder, key + ".html");
            var text = Path.Combine(folder, key + ".txt");
            if (File.Exists(html)) template = template with { HtmlTemplate = await File.ReadAllTextAsync(html, ct) };
            if (File.Exists(text)) template = template with { TextTemplate = await File.ReadAllTextAsync(text, ct) };
            return template;
        }
    }

    public static async Task<int> PacketAsync(PacketStage stage, string caseId, string folder, CancellationToken ct = default)
    {
        var messages = await stage.PreviewAsync(caseId, ct);
        if (messages.Count == 0) { Console.WriteLine($"{caseId}: no course with a recommendation to show (is the case id right?)."); return 1; }
        Directory.CreateDirectory(folder);
        var n = 0;
        foreach (var m in messages)
        {
            n++;
            var stem = Path.Combine(folder, $"{caseId}-packet-{n}");
            await File.WriteAllTextAsync(stem + ".html", m.HtmlBody ?? "", ct);
            await File.WriteAllTextAsync(stem + ".txt", $"To: {m.To}\nSubject: {m.Subject}\nAttachments: {string.Join(", ", (m.Attachments ?? []).Select(a => a.FileName))}\n\n{m.TextBody}", ct);
            Console.WriteLine($"{stem}.html  (to {m.To}; subject: {m.Subject}; {(m.Attachments ?? []).Count} attachment(s))");
        }
        return 0;
    }

    private static IReadOnlyDictionary<string, object?> D(params (string Key, object? Value)[] pairs) => pairs.ToDictionary(p => p.Key, p => p.Value);

    public static async Task<int> SamplesAsync(EmailTemplateRepository templates, string folder, CancellationToken ct = default)
    {
        Directory.CreateDirectory(folder);
        async Task Write(string name, string key, IReadOnlyDictionary<string, object?> model)
        {
            var t = await templates.GetAsync(key, ct);
            var r = TemplateRenderer.Render(t.SubjectTemplate, t.TextTemplate, t.HtmlTemplate, model);
            await File.WriteAllTextAsync(Path.Combine(folder, name + ".html"), r.Html ?? "", ct);
            await File.WriteAllTextAsync(Path.Combine(folder, name + ".txt"), $"Subject: {r.Subject}\n\n{r.Text}", ct);
            Console.WriteLine($"{Path.Combine(folder, name)}.html  ({r.Subject})");
        }
        IReadOnlyDictionary<string, object?> Line(string label, string course, string text, string tone) => D(("label", label), ("course", course), ("text", text), ("tone", tone));
        var mailto = "mailto:bu.transfer.intake@gmail.com?subject=Re%3A%20%5BBU-TC-2026-0088%5D&body=CONFIRM";

        // the evaluator's read-back, final note, and "could not read" help
        var lines = new List<IReadOnlyDictionary<string, object?>>
        {
            Line("C1", "CIS 210 Data Structures", "APPROVE CAS CS 112 (4 BU credits)", "green"),
            Line("C2", "MATH 150 Calculus", "ELECTIVE credit, 3 credits, no BU equivalent", "amber"),
            Line("C3", "ART 100 Drawing", "NO CREDIT (reason: content does not match a BU course)", "red"),
        };
        await Write("readback", "decision_confirm", D(("subject", "Re: [BU-TC-2026-0088][DEC-1.1.abc] Decision needed"), ("evaluator_name", "Dr. Casey Morgan"), ("case_id", "BU-TC-2026-0088"), ("decisions", lines),
            ("errors", new List<string> { "C4: APPROVE (no BU course given)" }), ("waiting", new List<string> { "C5: BIOL 220 Cell and Genetic Biology" }), ("final", false), ("from_text", false), ("notes", new List<string>()), ("mailto_confirm", mailto)));
        await Write("recorded", "decision_confirm", D(("subject", "Re: [BU-TC-2026-0088] Decision needed"), ("evaluator_name", "Dr. Casey Morgan"), ("case_id", "BU-TC-2026-0088"), ("decisions", lines),
            ("errors", new List<string>()), ("waiting", new List<string>()), ("final", true), ("from_text", false), ("notes", new List<string> { "The student has been told." }), ("mailto_confirm", "")));

        await Write("reminder", "evaluator_reminder", D(("case_id", "BU-TC-2026-0088"), ("token", "DEC-1.1.abc"), ("student_name", "Jordan A. Lee"), ("department", "Biology"), ("evaluator_name", "Dr. Casey Morgan"), ("days", 3), ("final", false),
            ("original_subject", "[BU-TC-2026-0088][DEC-1.1.abc] Decision needed: Jordan A. Lee, Biology (2 courses)"),
            ("waiting", new List<IReadOnlyDictionary<string, object?>> { D(("label", "C1"), ("code", "BIOL 220"), ("title", "Cell and Genetic Biology")), D(("label", "C2"), ("code", "BIOL 240"), ("title", "Genetics Laboratory")) })));

        // student emails
        await Write("receipt", "receipt", D(("first_name", "Jordan"), ("case_id", "BU-TC-2026-0088"), ("received_date", "October 30, 2026"),
            ("files", new List<IReadOnlyDictionary<string, object?>> { D(("name", "Lakeshore_CC_Transcript_Jordan_Lee.pdf"), ("size", "212 KB")), D(("name", "Harbor_College_Transcript_Jordan_Lee.pdf"), ("size", "187 KB")) }),
            ("skipped_files", new List<IReadOnlyDictionary<string, object?>> { D(("name", "notes.exe"), ("reason", "programs are not accepted")) })));
        var school = "Lakeshore Community College";
        await Write("syllabus-request", "syllabus_request", D(("subject", "[BU-TC-2026-0088] Transfer credit evaluation"), ("first_name", "Jordan"), ("case_id", "BU-TC-2026-0088"), ("example", "BIOL 220"), ("any_new_school", false), ("new_schools", ""),
            ("matched", new List<IReadOnlyDictionary<string, object?>> { D(("code", "MATH 151"), ("title", "Calculus I"), ("school", school), ("bu_course", "CAS MA 123"), ("bu_title", "Calculus I"), ("bu_credits", "4")) }),
            ("groups", new List<IReadOnlyDictionary<string, object?>> { D(("school", school), ("courses", new List<IReadOnlyDictionary<string, object?>> {
                D(("code", "BIOL 220"), ("title", "Cell and Genetic Biology"), ("term", "Spring 2026")), D(("code", "CIS 210"), ("title", "Data Structures"), ("term", "Fall 2025")) })) })));
        IReadOnlyDictionary<string, object?> Course(string code, string title) => D(("code", code), ("title", title), ("school", school));
        await Write("syllabus-received-partial", "syllabus_received", D(("subject", "Re: [BU-TC-2026-0088]"), ("first_name", "Jordan"), ("case_id", "BU-TC-2026-0088"), ("example", "CIS 210"),
            ("received", new List<IReadOnlyDictionary<string, object?>> { D(("code", "BIOL 220"), ("title", "Cell and Genetic Biology"), ("school", school), ("what", "the file BIOL 220.pdf")) }),
            ("unmatched", new List<IReadOnlyDictionary<string, object?>> { D(("name", "syllabus_final.pdf")) }), ("loose_links", new List<string>()), ("skipped", new List<IReadOnlyDictionary<string, object?>>()),
            ("missing", new List<IReadOnlyDictionary<string, object?>> { Course("CIS 210", "Data Structures") })));
        await Write("syllabus-received-complete", "syllabus_received", D(("subject", "Re: [BU-TC-2026-0088]"), ("first_name", "Jordan"), ("case_id", "BU-TC-2026-0088"), ("example", "CIS 210"),
            ("received", new List<IReadOnlyDictionary<string, object?>> { D(("code", "BIOL 220"), ("title", "Cell and Genetic Biology"), ("school", school), ("what", "the file BIOL 220.pdf")), D(("code", "CIS 210"), ("title", "Data Structures"), ("school", school), ("what", "the file CIS 210.pdf")) }),
            ("unmatched", new List<IReadOnlyDictionary<string, object?>>()), ("loose_links", new List<string>()), ("skipped", new List<IReadOnlyDictionary<string, object?>>()), ("missing", new List<IReadOnlyDictionary<string, object?>>())));
        await Write("status-update", "status_update", D(("subject", "[BU-TC-2026-0088] Transfer credit evaluation"), ("first_name", "Jordan"), ("case_id", "BU-TC-2026-0088"), ("intro", "a BU faculty member has decided some of your courses."),
            ("headline", "2 of 5 courses decided"), ("secured_credits", "7"), ("program", "Computer Science"), ("deadline_line", "BU's one-year deadline for transfer credit is September 1, 2027, 306 days away."),
            ("secured", new List<string> { "CIS 210 Data Structures (Lakeshore Community College) -> CAS CS 112 Introduction to Computer Science 2, 4 credits", "MATH 150 Calculus (Lakeshore Community College) -> elective credit, 3 credits" }),
            ("pending", new List<string> { "BIOL 220 Cell and Genetic Biology: with a BU faculty member for 2 days (usually about 5 working days)", "ENGL 101 Composition: waiting for your syllabus for 3 days" }),
            ("not_accepted", new List<string> { "ART 100 Drawing (Lakeshore Community College): the BU faculty member did not approve credit (content does not match a BU course)" }),
            ("progress", new List<string> { "CAS CS 112 Introduction to Computer Science 2 (core requirement): satisfied by transfer credit", "CAS CS 330 must be taken at BU (not transferable)" })));
        return 0;
    }
}
