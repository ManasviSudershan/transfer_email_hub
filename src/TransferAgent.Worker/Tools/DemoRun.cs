using System.Diagnostics;
using System.Text;
using System.Text.RegularExpressions;
using Dapper;
using Microsoft.Extensions.Options;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

// Tasks 8.3 and 8.7: the whole Case A story, then Case A2 (a second student with the same courses), with the REAL model and the real database. Only the mailbox is a
// recording stand-in and the people are scripted: the student replies with her syllabi, the BU faculty decide (CIS 210 equals CAS CS 112, the other two earn elective
// credit), Credit Evaluation staff post and answer POSTED. Human waiting time is therefore zero here; what is measured is the system's own time, the number of emails,
// the model tokens and cost, and how much of Case A2 is answered without the model. Everything it creates is removed again.
internal static class DemoRun
{
    private const string Own = "bu.transfer.intake@gmail.com";
    private const string GmailPass = "mx.google.com; dkim=pass header.i=@gmail.com; spf=pass smtp.mailfrom=x@gmail.com; dmarc=pass header.from=gmail.com";

    private sealed record Timed(string Name, double Seconds, IReadOnlyList<string> Emails);

    public static async Task<int> RunAsync(IServiceProvider sp, IntakeTest.RecordingGateway gw, string repoRoot, CancellationToken ct = default)
    {
        var factory = sp.GetRequiredService<ISqlConnectionFactory>();
        var processor = sp.GetRequiredService<MessageProcessor>();
        var packetStage = sp.GetRequiredService<PacketStage>();
        var posting = sp.GetRequiredService<PostingStage>();
        await sp.GetRequiredService<SchemaMigrator>().ApplyAsync(ct);
        await using var conn = await factory.OpenAsync(ct);

        var tag = Guid.NewGuid().ToString("N")[..8];
        string Addr(string who) => $"demo-{tag}-{who}@test.invalid";
        string jordanA = Addr("a"), jordanB = Addr("a2"), evalCs = Addr("eval-cs"), evalBio = Addr("eval-bio"), staff = Addr("staff");

        var failures = 0;
        void Check(bool ok, string what, string? detail = null) { Console.WriteLine($"{(ok ? "PASS" : "FAIL")}  {what}{(detail is null ? "" : $"  [{detail}]")}"); if (!ok) failures++; }

        var year = DateTime.UtcNow.Year;
        var counterBefore = await conn.QuerySingleOrDefaultAsync<int?>("SELECT last_number FROM dbo.case_counters WHERE year = @year", new { year });
        var activeBefore = (await conn.QueryAsync<int>("SELECT id FROM dbo.evaluators WHERE department IN ('Computer Science', 'Biology') AND active = 1")).ToList();
        var staffBefore = await conn.QuerySingleOrDefaultAsync<string>("SELECT value FROM dbo.rule_settings WHERE setting_key = 'staff.posting_email'") ?? "";
        var caseIds = new List<string>();
        var timeline = new List<Timed>();
        var overall = Stopwatch.StartNew();

        try
        {
            await sp.GetRequiredService<EquivalencyRepository>().SeedDemoAsync(ct);
            await conn.ExecuteAsync("DELETE FROM dbo.students WHERE bu_id LIKE 'UDEMO%'");
            await conn.ExecuteAsync("INSERT dbo.students (bu_id, name, email, program, start_term) VALUES ('UDEMO1', 'Jordan A. Lee', @a, 'Computer Science', 'Fall 2026'), ('UDEMO2', 'Jordan A. Lee', @b, 'Computer Science', 'Fall 2026')", new { a = jordanA, b = jordanB });
            await conn.ExecuteAsync("UPDATE dbo.evaluators SET active = 0 WHERE department IN ('Computer Science', 'Biology')");
            await conn.ExecuteAsync("INSERT dbo.evaluators (department, name, email) VALUES ('Computer Science', 'Dr. Demo Computing', @e), ('Biology', 'Dr. Demo Biology', @b)", new { e = evalCs, b = evalBio });
            await conn.ExecuteAsync("UPDATE dbo.rule_settings SET value = @v WHERE setting_key = 'staff.posting_email'", new { v = staff });

            byte[] Read(string folder, string file) => File.ReadAllBytes(Path.Combine(repoRoot, "data", "synthetic", folder, file));
            var lakeshore = ("Lakeshore_CC_Transcript_Jordan_Lee.pdf", Read("transcripts", "Lakeshore_CC_Transcript_Jordan_Lee.pdf"));
            var harbor = ("Harbor_College_Transcript_Jordan_Lee.pdf", Read("transcripts", "Harbor_College_Transcript_Jordan_Lee.pdf"));
            var cis = ("CIS 210.pdf", Read("student_syllabi", "CIS 210.pdf"));
            var bio = ("BIOL 220.pdf", Read("student_syllabi", "BIOL 220.pdf"));
            var cs12 = ("CS 12.pdf", Read("student_syllabi", "CS 12.pdf"));

            uint uid = 5000;
            InboundMessage In(string from, string subject, string body, params (string Name, byte[] Bytes)[] files) =>
                new("INBOX", ++uid, $"demo-{tag}-{uid}@test.invalid", null, [], from, null, [Own], subject, DateTimeOffset.UtcNow, body, null,
                    new Dictionary<string, string> { ["Authentication-Results"] = GmailPass }, files.Select(f => new MailAttachment(f.Name, "application/pdf", f.Bytes)).ToList());

            async Task<ProcessResult> Step(string name, InboundMessage m)
            {
                var before = gw.Sent.Count;
                var sw = Stopwatch.StartNew();
                var result = await processor.ProcessAsync(m, ct);
                sw.Stop();
                var emails = gw.Sent.Skip(before).Select(e => $"{Who(e.To)}: {Short(e.Subject)}").ToList();
                timeline.Add(new(name, sw.Elapsed.TotalSeconds, emails));
                Console.WriteLine($"-- {name}  ({sw.Elapsed.TotalSeconds:0.0} s)");
                foreach (var e in emails) Console.WriteLine($"     email  {e}");
                return result;
            }
            string Who(string to) => to == jordanA ? "student A" : to == jordanB ? "student A2" : to == evalCs ? "evaluator CS" : to == evalBio ? "evaluator Bio" : to == staff ? "staff" : to;
            static string Short(string s) => s.Length > 96 ? s[..93] + "..." : s;
            string Thread(string caseId) => $"[{caseId}] Transfer credit evaluation";

            // Evaluators decide every packet that has been sent and not answered yet. Faculty judgement is scripted: CIS 210 is CAS CS 112, anything else is elective credit.
            var answered = new HashSet<string>();
            async Task DecideAllAsync(string caseId)
            {
                foreach (var mail in gw.Sent.Where(e => (e.To == evalCs || e.To == evalBio) && e.Subject.StartsWith($"[{caseId}][DEC-")).ToList())
                {
                    if (!answered.Add(mail.Subject)) continue;
                    var lines = Regex.Matches(mail.TextBody, @"^C(\d+): (CIS 210|BIOL 220|CS 12) ", RegexOptions.Multiline)
                        .Select(m => $"C{m.Groups[1].Value}: {(m.Groups[2].Value == "CIS 210" ? "APPROVE CAS CS 112" : "ELECTIVE")}").ToList();
                    var who = mail.To == evalCs ? "the Computer Science evaluator" : "the Biology evaluator";
                    await Step($"   {who} answers {string.Join(", ", lines.Select(l => l[..2]))}", In(mail.To, "Re: " + mail.Subject, string.Join("\n", lines)));
                    await Step($"   {who} confirms", In(mail.To, "Re: " + mail.Subject, "CONFIRM"));
                }
            }

            async Task<string> RunCaseAsync(string label, string student, bool expectReuse)
            {
                var first = await Step($"{label}: the student emails her transcripts", In(student, "My transfer transcripts", "Hi, please find my transcripts. Thanks, Jordan", lakeshore, harbor));
                var caseId = first.CaseId!;
                caseIds.Add(caseId);
                var request = gw.Sent.Last(e => e.To == student && e.TextBody.Contains("we need the syllabus"));
                // only the part of the request that asks for syllabi (the courses BU already covers are listed above it)
                var asked = request.TextBody[request.TextBody.IndexOf("we need the syllabus", StringComparison.Ordinal)..];
                var needsBio = asked.Contains("BIOL 220");
                var needsCis = asked.Contains("CIS 210");
                Check(gw.Sent.Any(e => e.To == student && e.Subject == Thread(caseId) && e.TextBody.Contains("Case ID")), $"{label}: the student gets a receipt with the case ID");
                Check(asked.Contains("CS 12") && request.TextBody.Contains("already covered") && request.TextBody.Contains("MATH 151") && needsBio && (needsCis != expectReuse),
                    expectReuse ? $"{label}: CIS 210 is already decided by BU, so only BIOL 220 and CS 12 are asked for" : $"{label}: the request lists CIS 210, BIOL 220 and CS 12 and names the three courses BU already covers");

                var files = new List<(string, byte[])>();
                if (needsCis) files.Add(cis);
                files.Add(bio); files.Add(cs12);
                await Step($"{label}: the student sends the syllabi", In(student, $"Re: {Thread(caseId)}", "Here are the syllabi.", files.ToArray()));
                await DecideAllAsync(caseId);
                var status = await conn.QuerySingleAsync<string>("SELECT status FROM dbo.cases WHERE case_id = @caseId", new { caseId });
                Check(status == "READY_TO_POST", $"{label}: all decisions are confirmed, the case is READY_TO_POST", status);

                var list = await posting.RunAsync(force: true, preview: false, ct: ct, onlyCases: [caseId]);
                timeline.Add(new($"{label}: the posting-ready list goes to staff", 0, [list.Summary]));
                Console.WriteLine($"-- {label}: the posting-ready list goes to staff\n     {list.Summary}");
                await Step($"{label}: staff post the credit and reply POSTED", In(staff, "Re: Posting-ready transfer credit", $"POSTED {caseId}"));
                status = await conn.QuerySingleAsync<string>("SELECT status FROM dbo.cases WHERE case_id = @caseId", new { caseId });
                Check(status == "CLOSED" && gw.Sent.Any(e => e.To == student && e.TextBody.Contains("is complete")), $"{label}: the case is CLOSED and the student has the closing email", status);
                return caseId;
            }

            Console.WriteLine("==== Case A: Jordan, Lakeshore + Harbor transcripts, six courses ====");
            var caseA = await RunCaseAsync("A ", jordanA, expectReuse: false);
            var elapsedA = overall.Elapsed.TotalSeconds;
            Console.WriteLine();
            Console.WriteLine("==== Case A2: a second student with the same courses ====");
            var caseB = await RunCaseAsync("A2", jordanB, expectReuse: true);
            overall.Stop();

            // ---- numbers
            var report = sp.GetRequiredService<MetricsReport>();
            var mA = await report.BuildAsync([caseA], ct);
            var mB = await report.BuildAsync([caseB], ct);
            var mAll = await report.BuildAsync([caseA, caseB], ct);
            var emailsA = gw.Sent.Count(e => e.TextBody.Contains(caseA) || e.Subject.Contains(caseA));
            Check(elapsedA < 360, $"Case A runs in under 6 minutes ({elapsedA:0} s of system time, people scripted)", $"{elapsedA:0} s");
            Check(overall.Elapsed.TotalSeconds < 360, $"the whole demo (A and A2) runs in under 6 minutes", $"{overall.Elapsed.TotalSeconds:0} s");
            Check(mB.TotalUsd < mA.TotalUsd, "Case A2 costs less model usage than Case A", $"A {mA.TotalUsd:0.0000} USD, A2 {mB.TotalUsd:0.0000} USD");
            Check(mB.ReuseExact > mA.ReuseExact && mB.MatchCache >= 1, "Case A2 reuses BU's earlier decision and the stored matcher answer", $"reuse A {mA.ReuseExact} -> A2 {mB.ReuseExact}; cache hits {mB.MatchCache}");
            Check(!gw.Sent.Any(e => !(e.To.EndsWith(".invalid"))), "every email went to a made-up address (no real person is ever contacted)");
            Check(mAll.Agents.Any(a => a.Agent == "parse") && mAll.Agents.Any(a => a.Agent == "match"), "the model usage of both agents is recorded per case", string.Join(", ", mAll.Agents.Select(a => $"{a.Agent} {a.Calls}")));

            var sb = new StringBuilder();
            sb.AppendLine("# Demo run: Case A and Case A2").AppendLine();
            sb.AppendLine($"Run on {DateTime.Now:yyyy-MM-dd HH:mm} with the real gpt-4o model and the real database; the mailbox is a recording stand-in and the people are scripted (the student replies at once, the BU faculty decide at once, staff post at once). **Human waiting time is therefore zero here**; what is measured is the system's own work.").AppendLine();
            sb.AppendLine($"Total wall-clock time: **{overall.Elapsed.TotalSeconds:0} s** (Case A {elapsedA:0} s, Case A2 {overall.Elapsed.TotalSeconds - elapsedA:0} s). Emails sent: {gw.Sent.Count}.").AppendLine();
            sb.AppendLine("## Timeline").AppendLine().AppendLine("| Step | Seconds | Emails sent in this step |").AppendLine("|---|---|---|");
            foreach (var t in timeline) sb.AppendLine($"| {t.Name.Trim()} | {t.Seconds:0.0} | {(t.Emails.Count == 0 ? "-" : string.Join("<br>", t.Emails))} |");
            sb.AppendLine().AppendLine("## Case A versus Case A2").AppendLine();
            sb.AppendLine("| | Case A (first student) | Case A2 (same courses) |").AppendLine("|---|---|---|");
            sb.AppendLine($"| Courses resolved by an earlier BU decision (no model, no evaluator) | {mA.ReuseExact} of {mA.Courses} | {mB.ReuseExact} of {mB.Courses} |");
            sb.AppendLine($"| Syllabi asked for | {mA.Flagged} | {mB.Flagged} |");
            sb.AppendLine($"| Matcher answers from the model / from the cache | {mA.MatchAi} / {mA.MatchCache} | {mB.MatchAi} / {mB.MatchCache} |");
            sb.AppendLine($"| Model calls (parse + match) | {mA.Agents.Sum(a => a.Calls)} | {mB.Agents.Sum(a => a.Calls)} |");
            sb.AppendLine($"| Tokens (input + output) | {mA.Agents.Sum(a => a.InputTokens + a.OutputTokens)} | {mB.Agents.Sum(a => a.InputTokens + a.OutputTokens)} |");
            sb.AppendLine($"| Model cost at list price{(mAll.PricesConfirmed ? "" : " (UNVERIFIED prices)")} | {mA.TotalUsd:0.0000} USD | {mB.TotalUsd:0.0000} USD |");
            sb.AppendLine();
            sb.AppendLine("Notes: transcript parsing is not cached yet (a second student's transcript is a different file), so parsing costs the same in both cases; the savings are in matching and evaluator work. An elective decision is specific to one student and is not reused; an approval is.").AppendLine();
            sb.AppendLine(MetricsReport.Render(mA, "Measured metrics, Case A")).AppendLine();
            sb.AppendLine(MetricsReport.Render(mB, "Measured metrics, Case A2")).AppendLine();
            var file = Path.Combine(repoRoot, "docs", "reports", "Demo_Run_Report.md");
            File.WriteAllText(file, sb.ToString());
            Console.WriteLine();
            Console.WriteLine(MetricsReport.Render(mA, "Case A")); Console.WriteLine(MetricsReport.Render(mB, "Case A2"));
            Console.WriteLine($"Report written to {file}");
        }
        finally
        {
            await CleanUpAsync(conn, sp, caseIds, tag, counterBefore, year, activeBefore, staffBefore);
        }

        Console.WriteLine();
        Console.WriteLine(failures == 0 ? "ALL PASS (everything the demo created was removed again)" : $"{failures} CHECK(S) FAILED");
        return failures == 0 ? 0 : 1;
    }

    private static async Task CleanUpAsync(System.Data.Common.DbConnection conn, IServiceProvider sp, List<string> caseIds, string tag, int? counterBefore, int year, List<int> activeBefore, string staffBefore)
    {
        var ids = caseIds.DefaultIfEmpty("none").ToArray();
        var paths = (await conn.QueryAsync<string>("SELECT path FROM dbo.documents WHERE case_id IN @ids AND path IS NOT NULL", new { ids })).ToList();
        foreach (var sql in new[]
        {
            "DELETE FROM dbo.llm_usage WHERE case_id IN @ids", "DELETE FROM dbo.posting_items WHERE case_id IN @ids", "DELETE FROM dbo.status_notifications WHERE case_id IN @ids",
            "DELETE FROM dbo.info_answers WHERE case_id IN @ids",
            "DELETE FROM dbo.evaluator_decisions WHERE packet_id IN (SELECT packet_id FROM dbo.evaluator_packets WHERE case_id IN @ids)",
            "DELETE FROM dbo.packet_items WHERE packet_id IN (SELECT packet_id FROM dbo.evaluator_packets WHERE case_id IN @ids)", "DELETE FROM dbo.evaluator_packets WHERE case_id IN @ids",
            "DELETE FROM dbo.course_matches WHERE case_id IN @ids", "DELETE FROM dbo.reuse_log WHERE case_id IN @ids", "DELETE FROM dbo.syllabus_requests WHERE case_id IN @ids",
            "DELETE FROM dbo.courses WHERE case_id IN @ids", "DELETE FROM dbo.documents WHERE case_id IN @ids", "DELETE FROM dbo.outbound_log WHERE case_id IN @ids",
            "DELETE FROM dbo.processed_messages WHERE case_id IN @ids OR message_id LIKE 'demo-%'", "DELETE FROM dbo.cases WHERE case_id IN @ids",
        }) await conn.ExecuteAsync(sql, new { ids });
        await conn.ExecuteAsync("DELETE FROM dbo.posting_batches WHERE recipient LIKE 'demo-%'");
        await conn.ExecuteAsync("DELETE FROM dbo.equivalency_official WHERE approved_by LIKE 'demo-%'");
        await conn.ExecuteAsync("DELETE FROM dbo.evaluators WHERE email LIKE 'demo-%'");
        if (activeBefore.Count > 0) await conn.ExecuteAsync("UPDATE dbo.evaluators SET active = 1 WHERE id IN @ids", new { ids = activeBefore });
        await conn.ExecuteAsync("UPDATE dbo.rule_settings SET value = @v WHERE setting_key = 'staff.posting_email'", new { v = staffBefore });
        await conn.ExecuteAsync("DELETE FROM dbo.students WHERE bu_id LIKE 'UDEMO%'");
        await conn.ExecuteAsync("DELETE FROM dbo.match_cache");
        if (counterBefore is null) await conn.ExecuteAsync("DELETE FROM dbo.case_counters WHERE year = @year", new { year });
        else await conn.ExecuteAsync("UPDATE dbo.case_counters SET last_number = @n WHERE year = @year", new { n = counterBefore, year });

        var env = sp.GetRequiredService<IHostEnvironment>();
        var root = Path.GetFullPath(Path.Combine(env.ContentRootPath, sp.GetRequiredService<IOptions<StorageOptions>>().Value.Root));
        foreach (var caseId in caseIds) { var dir = Path.Combine(root, "cases", caseId); if (Directory.Exists(dir) && dir.StartsWith(root)) Directory.Delete(dir, true); }
    }
}
