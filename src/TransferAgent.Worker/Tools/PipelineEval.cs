using System.Text.Json;
using Dapper;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using TransferAgent.Core.Files;
using TransferAgent.Data;
using MatchRow = TransferAgent.Data.CourseRepository.CourseMatchRow;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

// Task 3.12 end to end, with the REAL model and the real database: Jordan Lee emails the two Case A transcript PDFs; the intake opens a case,
// sends the receipt, reads and checks both documents, saves the six courses and runs the rules on each. Only the mailbox is a recording stand-in.
// Cleans up its rows and restores the case counter; the formats it learns are removed again unless they were already remembered.
public static class PipelineEval
{
    private const string Own = "bu.transfer.intake@gmail.com";
    private const string GmailPass = "mx.google.com; dkim=pass header.i=@gmail.com; spf=pass smtp.mailfrom=x@gmail.com; dmarc=pass header.from=gmail.com";

    public static async Task<bool> RunAsync(ISqlConnectionFactory factory, SchemaMigrator schema, IDocumentAnalyzer analyzer, FormatRepository formatRepo, string transcriptsDir, CancellationToken ct = default)
    {
        var failures = 0;
        void Check(bool ok, string what, string? detail = null)
        {
            Console.WriteLine($"{(ok ? "PASS" : "FAIL")}  {what}{(detail is null ? "" : $"  [{detail}]")}");
            if (!ok) failures++;
        }

        await schema.ApplyAsync(ct);
        await using var conn = await factory.OpenAsync(ct);
        // A temporary student named like the transcripts, so the real roster (whose names and mailboxes change) is not involved.
        var jordan = $"pipeline-{Guid.NewGuid():N}@test.invalid";
        await conn.ExecuteAsync("DELETE FROM dbo.students WHERE bu_id = 'UTEST201'");
        await conn.ExecuteAsync("INSERT dbo.students (bu_id, name, email, program, start_term) VALUES ('UTEST201', 'Jordan A. Lee', @jordan, 'Computer Science', 'Fall 2026')", new { jordan });
        var year = DateTime.UtcNow.Year;
        var counterBefore = await conn.QuerySingleOrDefaultAsync<int?>("SELECT last_number FROM dbo.case_counters WHERE year = @year", new { year });
        var schools = new[] { "Lakeshore Community College", "Harbor College" };
        var knownFormatsBefore = (await formatRepo.GetAllAsync(ct)).Select(f => f.FormatId).ToHashSet();
        await new EquivalencyRepository(factory, formatRepo).SeedDemoAsync(ct);   // the three approved decisions behind A1 to A3 (task 1.7)
        var reuseBefore = (await conn.QueryAsync<(int Id, int Times)>("SELECT equivalency_id AS Id, times_reused AS Times FROM dbo.equivalency_official")).ToList();

        var key = $"pipelinetest-{Guid.NewGuid().ToString("N")[..8]}";
        var storage = Path.Combine(Path.GetTempPath(), $"bu-pipeline-test-{key}", "storage");
        var gateway = new IntakeTest.RecordingGateway();
        var options = Options.Create(new MailOptions { User = Own });
        var identities = new IdentityRepository(factory);
        var cases = new CaseRepository(factory);
        var documents = new DocumentRepository(factory);
        var courses = new CourseRepository(factory);
        var templates = new EmailTemplateRepository(factory);
        var guarded = new GuardedMailSender(gateway, new OutboundLogRepository(factory), options, NullLogger<GuardedMailSender>.Instance);
        var rulesRepo = new RulesConfigRepository(factory);
        var equivalencies = new EquivalencyRepository(factory, formatRepo);
        var stage = new EquivalencyStage(courses, equivalencies, new CatalogRepository(factory), cases, rulesRepo, TimeProvider.System, NullLogger<EquivalencyStage>.Instance);
        var syllabusRepo = new SyllabusRequestRepository(factory);
        var packetRepoP = new PacketRepository(factory);
        var statusRepo = new StatusRepository(factory);
        var snapshotLoader = new CaseSnapshotLoader(cases, identities, courses, new DecisionRepository(factory), syllabusRepo, packetRepoP, new MatchRepository(factory), equivalencies);
        var statusStage = new StatusStage(snapshotLoader, statusRepo, new CatalogRepository(factory), rulesRepo, templates, guarded, TimeProvider.System, NullLogger<StatusStage>.Instance);
        var staffDir = new StaffDirectory(rulesRepo);
        var postingStage = new PostingStage(snapshotLoader, statusRepo, cases, new CatalogRepository(factory), equivalencies, rulesRepo, staffDir, templates, guarded, TimeProvider.System, NullLogger<PostingStage>.Instance);
        var requestStage = new SyllabusRequestStage(courses, syllabusRepo, equivalencies, new CatalogRepository(factory), cases, templates, guarded, NullLogger<SyllabusRequestStage>.Instance);
        var reviewer = new DocumentReviewer(analyzer, documents, cases, courses, rulesRepo, stage, requestStage, templates, guarded, TimeProvider.System, NullLogger<DocumentReviewer>.Instance, statusStage);
        var processor = new MessageProcessor(gateway, new FactsBuilder(identities, new DbCaseDirectory(cases), options), new ProcessedMessageRepository(factory),
            new StatusFolderRepository(factory), cases, identities, templates, documents, new LocalFileStore(storage), guarded, reviewer,
            new SyllabusIntake(syllabusRepo, courses, documents, cases, templates, guarded, NullLogger<SyllabusIntake>.Instance),
            new MatchingStage(courses, syllabusRepo, documents, new LocalFileStore(storage), new BuSyllabusRepository(factory), equivalencies, rulesRepo, new MatchRepository(factory), cases, new IntakeTest.NoModelMatcher(), NullLogger<MatchingStage>.Instance),
            new NoPackets(),
            new DecisionCapture(new PacketRepository(factory), new DecisionRepository(factory), courses, cases, identities, new CatalogRepository(factory), rulesRepo, equivalencies, documents, syllabusRepo, templates, guarded, NullLogger<DecisionCapture>.Instance),
            new InfoAnswerStage(courses, cases, new InfoAnswerRepository(factory), documents, templates, guarded, new NoPackets(), NullLogger<InfoAnswerStage>.Instance),
            statusStage, postingStage,
            TimeProvider.System, NullLogger<MessageProcessor>.Instance);

        string? caseId = null;
        try
        {
            var files = new[] { "Lakeshore_CC_Transcript_Jordan_Lee.pdf", "Harbor_College_Transcript_Jordan_Lee.pdf" };
            var attachments = new List<MailAttachment>();
            foreach (var f in files) attachments.Add(new MailAttachment(f, "application/pdf", await File.ReadAllBytesAsync(Path.Combine(transcriptsDir, f), ct)));
            var message = new InboundMessage("INBOX", 1, $"{key}@test.invalid", null, [], jordan, null, [Own], "My transfer transcripts",
                new DateTimeOffset(2026, 10, 29, 9, 30, 0, TimeSpan.Zero), "Hello", null, new Dictionary<string, string> { ["Authentication-Results"] = GmailPass }, attachments);

            Console.WriteLine("-- Jordan Lee emails both real transcript PDFs");
            var result = await processor.ProcessAsync(message, ct);
            caseId = result.CaseId;
            Console.WriteLine($"   {result.Detail}");
            Check(result.Status == ProcessStatus.Processed && caseId is not null, "the submission is accepted and a case is opened", caseId);
            if (caseId is null) return false;

            var theCase = (await cases.FindAsync(caseId, ct))!;
            Check(theCase.Status == "AWAITING_SYLLABUS", "both documents were verified, the lookup ran and a syllabus was requested: the case is AWAITING_SYLLABUS", theCase.Status);
            Check(gateway.Sent.Count == 2 && gateway.Sent.All(m => m.Subject.StartsWith($"[{caseId}]")), "two emails were sent, both in the case thread: the receipt and the syllabus request (no notice: nothing was wrong)", $"{gateway.Sent.Count} email(s)");
            Check(gateway.Moves.Last().Destination == "BU-Transfer/03-Awaiting-Syllabus", "the original email is filed in 03-Awaiting-Syllabus");
            Check(await conn.QuerySingleAsync<int>("SELECT COUNT(*) FROM dbo.documents WHERE case_id = @caseId AND content_status = 'verified'", new { caseId }) == 2, "both documents are recorded as verified");

            Console.WriteLine("-- the six courses and what the rules decided");
            var saved = await courses.GetByCaseAsync(caseId, ct);
            foreach (var c in saved)
                Console.WriteLine($"   {c.Code,-10} {c.Calendar,-9} {c.CreditsRaw,5:0.##} cr  {c.Grade,-3} {c.Term,-24} -> {c.RuleOutcome,-12} BU credits {(c.CreditsBu?.ToString("0.00") ?? "-")}");
            Check(saved.Count == 6, "six course rows are saved", $"{saved.Count}");

            var expected = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(transcriptsDir, "Case_A_expected.json"), ct)).RootElement.EnumerateArray()
                .SelectMany(s => s.GetProperty("terms").EnumerateArray()).SelectMany(t => t.GetProperty("courses").EnumerateArray())
                .Select(c => (Code: c.GetProperty("code").GetString()!, Credits: c.GetProperty("credits").GetDecimal(), Grade: c.GetProperty("grade").GetString()!)).ToList();
            Check(expected.All(e => saved.Any(c => Norm(c.Code) == Norm(e.Code) && c.CreditsRaw == e.Credits && Norm(c.Grade) == Norm(e.Grade))),
                "every course matches the answer key (code, credits as printed, grade)");
            Check(saved.All(c => c.RuleOutcome == "eligible" && !c.EvaluatorConfirms && c.ParseFlagsJson is null), "all six are eligible, with nothing flagged");

            var semester = saved.Where(c => c.Calendar == "semester").ToList();
            var quarter = saved.Where(c => c.Calendar == "quarter").ToList();
            Check(semester.Count == 5 && semester.All(c => c.CreditsBu == 4m), "the five Lakeshore courses are semester credits and keep 4.00 BU credits");
            Check(quarter.Count == 1 && quarter[0].CreditsRaw == 4m && quarter[0].CreditsBu == 2.66m, "Harbor CS 12 is a quarter course: 4 quarter credits as printed, 2.66 BU credits (case A6)",
                quarter.Count == 1 ? $"{quarter[0].CreditsRaw} -> {quarter[0].CreditsBu}" : $"{quarter.Count} quarter courses");
            Check(quarter.Count == 1 && quarter[0].RuleReasonsJson.Contains("two-thirds of a semester credit"), "the stored reason explains the conversion in plain English");
            Check(saved.All(c => c.RuleNotesJson.Contains("Hub units")), "every course carries the Hub note");
            Check(saved.All(c => c.InstitutionId is not null && c.FormatId is not null), "each course is linked to its school and to the remembered transcript format");

            Console.WriteLine("-- the equivalency lookup (task 4.1): what BU already approved");
            var matches = await courses.GetForMatchingAsync(caseId, ct);
            foreach (var m in matches) Console.WriteLine($"   {m.Code,-10} -> {m.Status,-8} {(m.BuCourse is null ? "" : "= " + m.BuCourse + " ")}({m.MatchSource})");
            MatchRow Row(string code) => matches.Single(r => Norm(r.Code) == Norm(code));
            Check(Row("MATH 151").Status == "MATCHED" && Row("MATH 151").BuCourse == "CAS MA 123", "A1 Lakeshore MATH 151 is MATCHED to CAS MA 123, applied automatically");
            Check(Row("ECON 201").Status == "MATCHED" && Row("ECON 201").BuCourse == "CAS EC 101", "A2 Lakeshore ECON 201 is MATCHED to CAS EC 101");
            Check(Row("PSYC 101").Status == "MATCHED" && Row("PSYC 101").BuCourse == "CAS PS 101", "A3 Lakeshore PSYC 101 is MATCHED to CAS PS 101");
            Check(Row("CIS 210").Status == "AWAITING_SYLLABUS" && Row("BIOL 220").Status == "AWAITING_SYLLABUS" && Row("CS 12").Status == "AWAITING_SYLLABUS" && matches.All(m => m.Status != "AWAITING_SYLLABUS" || m.MatchSource == "none"),
                "A4 CIS 210, A5 BIOL 220 and A6 Harbor CS 12 were Maybes (no earlier decision) and are now AWAITING_SYLLABUS");
            Check((await cases.FindAsync(caseId, ct))!.Status == "AWAITING_SYLLABUS", "with three Maybes left, the case is AWAITING_SYLLABUS");

            Console.WriteLine("-- the syllabus request (task 4.2): the email Jordan receives");
            var request = gateway.Sent.Single(m => m.TextBody.Contains("we need the syllabus"));
            Console.WriteLine(request.TextBody);
            Console.WriteLine("-----------------------------------------------------------");
            var needed = request.TextBody[request.TextBody.IndexOf("For the courses below", StringComparison.Ordinal)..];
            Check(needed.Contains("CIS 210") && needed.Contains("BIOL 220") && needed.Contains("CS 12") && needed.Contains("Lakeshore Community College") && needed.Contains("Harbor College"),
                "the request names exactly CIS 210, BIOL 220 and Harbor CS 12, grouped by school");
            Check(!needed.Contains("MATH 151") && !needed.Contains("ECON 201") && !needed.Contains("PSYC 101") && request.TextBody.Contains("3 of your courses are already covered"),
                "the three approved courses are not asked for: they are listed as already covered");
            Check(request.TextBody.Contains("Harbor College is new to us") && !request.TextBody.Contains("Lakeshore Community College is new to us"),
                "Harbor College is flagged as new to us (a catalogue link is welcome); Lakeshore, a known school, is not");
            var states = (await courses.GetForMatchingAsync(caseId, ct)).ToDictionary(r => r.Code!, r => r.Status);
            Check(states.Count(kv => kv.Value == "AWAITING_SYLLABUS") == 3 && states.Count(kv => kv.Value == "MATCHED") == 3, "three courses are AWAITING_SYLLABUS, three are MATCHED");
            Check(await conn.QuerySingleAsync<int>("SELECT COUNT(*) FROM dbo.syllabus_requests WHERE case_id = @caseId AND status = 'requested'", new { caseId }) == 3, "three syllabus requests are logged, ready for the reply (4.3) and the reminders (4.4)");
            Check(await conn.QuerySingleAsync<int>("SELECT COUNT(*) FROM dbo.reuse_log WHERE case_id = @caseId AND step = 'exact' AND saved_llm_call = 1", new { caseId }) == 3, "three reuses are logged: three decisions applied without an AI matcher call or an evaluator email");
            Check(matches.Where(m => m.Status == "MATCHED").All(m => m.ProgramFlagsJson is null), "no program rule flags the three matched courses (Computer Science student)");
        }
        finally
        {
            var created = new List<string>((await conn.QueryAsync<string>("SELECT case_id FROM dbo.cases WHERE student_message_id LIKE @like", new { like = key + "%" })));
            var ids = created.DefaultIfEmpty("none").ToArray();
            await conn.ExecuteAsync("DELETE FROM dbo.course_matches WHERE case_id IN @ids", new { ids });
            await conn.ExecuteAsync("DELETE FROM dbo.syllabus_requests WHERE case_id IN @ids", new { ids });
            await conn.ExecuteAsync("DELETE FROM dbo.reuse_log WHERE case_id IN @ids", new { ids });
            foreach (var (id, times) in reuseBefore) await conn.ExecuteAsync("UPDATE dbo.equivalency_official SET times_reused = @times WHERE equivalency_id = @id", new { id, times });
            await conn.ExecuteAsync("DELETE FROM dbo.courses WHERE case_id IN @ids", new { ids });
            await conn.ExecuteAsync("DELETE FROM dbo.documents WHERE message_id LIKE @like OR case_id IN @ids", new { like = key + "%", ids });
            await conn.ExecuteAsync("DELETE FROM dbo.processed_messages WHERE message_id LIKE @like", new { like = key + "%" });
            await conn.ExecuteAsync("DELETE FROM dbo.outbound_log WHERE case_id IN @ids", new { ids });
            await conn.ExecuteAsync("DELETE FROM dbo.cases WHERE case_id IN @ids", new { ids });
            await conn.ExecuteAsync("DELETE FROM dbo.students WHERE bu_id = 'UTEST201'");
            if (counterBefore is null) await conn.ExecuteAsync("DELETE FROM dbo.case_counters WHERE year = @year", new { year });
            else await conn.ExecuteAsync("UPDATE dbo.case_counters SET last_number = @n WHERE year = @year", new { n = counterBefore.Value, year });
            // formats learned by this run are forgotten again; formats that already existed are kept
            var learned = (await formatRepo.GetAllAsync(ct)).Where(f => !knownFormatsBefore.Contains(f.FormatId) && schools.Contains(f.InstitutionName, StringComparer.OrdinalIgnoreCase)).Select(f => f.InstitutionName).Distinct().ToList();
            if (learned.Count > 0) await formatRepo.DeleteForInstitutionsAsync(learned, ct);
            try { Directory.Delete(Path.GetDirectoryName(storage)!, true); } catch (IOException) { }
        }

        Console.WriteLine(failures == 0 ? "ALL PASS" : $"{failures} FAILED");
        return failures == 0;

        static string Norm(string? s) => string.Join(' ', (s ?? "").Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries)).ToLowerInvariant();
    }
}
