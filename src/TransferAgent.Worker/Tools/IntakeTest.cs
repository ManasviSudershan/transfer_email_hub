using System.Text;
using System.Text.RegularExpressions;
using Dapper;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using TransferAgent.Core.Decisions;
using TransferAgent.Core.Files;
using TransferAgent.Core.Parsing;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

// Tasks 2.6 and 2.7 integration test: MessageProcessor against the real Azure SQL tables and a real temporary storage folder,
// with a recording stand-in for the mailbox so nothing is sent. Cleans up its rows and files and restores the case counter,
// so the first real case is still BU-TC-<year>-0001.
public static class IntakeTest
{
    internal sealed class RecordingGateway : IMailGateway
    {
        public List<OutboundMessage> Sent = [];
        public List<(string Folder, uint Uid, string Destination)> Copies = [];
        public List<(string Folder, uint Uid, string Destination)> Moves = [];
        public List<string> Ensured = [];
        public Task<string> SendAsync(OutboundMessage message, CancellationToken ct = default) { Sent.Add(message); return Task.FromResult($"recorded-{Sent.Count}@test.invalid"); }
        public Task CopyAsync(string folder, uint uid, string destination, CancellationToken ct = default) { Copies.Add((folder, uid, destination)); return Task.CompletedTask; }
        public Task MoveAsync(string folder, uint uid, string destination, CancellationToken ct = default) { Moves.Add((folder, uid, destination)); return Task.CompletedTask; }
        public Task EnsureFoldersAsync(IEnumerable<string> folders, CancellationToken ct = default) { Ensured.AddRange(folders); return Task.CompletedTask; }
        public Task ConnectAsync(CancellationToken ct = default) => throw new NotSupportedException();
        public Task<IReadOnlyList<string>> ListFoldersAsync(CancellationToken ct = default) => throw new NotSupportedException();
        public Task<int> CountMessagesAsync(string folder, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<IReadOnlyList<MessageRef>> ListMessagesAsync(string folder = "INBOX", CancellationToken ct = default) => throw new NotSupportedException();
        public Task<InboundMessage> GetMessageAsync(string folder, uint uid, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<bool> WaitForNewMailAsync(TimeSpan timeout, CancellationToken ct = default) => throw new NotSupportedException();
        public ValueTask DisposeAsync() => ValueTask.CompletedTask;
    }

    // Stands in for the model. The file name picks what the "document" is; by default it is a good transcript in the sender's own name.
    // The intake tests send junk bytes as syllabi, so the model must never be asked; a call is a failure.
    internal sealed class NoModelMatcher : TransferAgent.Agents.ICourseMatcher
    {
        public int Calls;
        public Task<TransferAgent.Agents.MatchModelResult> CompareAsync(TransferAgent.Core.Matching.MatchInput input, CancellationToken ct = default) { Calls++; throw new InvalidOperationException("the model must not be called in this test"); }
    }

    // A model that answers from a script, quoting the real texts so the checks can pass (or, in "bad" mode, trying to cheat).
    // Reads a free-text reply from a script (no model): "looks fine ... 112" means approve CAS CS 112 for C1.
    internal sealed class LateDispatcher : IPacketDispatcher
    {
        public IPacketDispatcher? Inner;
        public Task<PacketRunResult> RunForCaseAsync(string caseId, CancellationToken ct = default) => Inner is null ? Task.FromResult(new PacketRunResult(0, 0, "no packet stage in this run")) : Inner.RunForCaseAsync(caseId, ct);
    }

    internal sealed class CannedInterpreter : TransferAgent.Core.Decisions.IDecisionInterpreter
    {
        public Task<TransferAgent.Core.Decisions.InterpretationResult> InterpretAsync(string replyText, IReadOnlyList<TransferAgent.Core.Decisions.PacketItemInfo> items, CancellationToken ct = default) =>
            Task.FromResult(new TransferAgent.Core.Decisions.InterpretationResult(replyText.Contains("looks fine", StringComparison.OrdinalIgnoreCase)
                ? [new(1, TransferAgent.Core.Decisions.DecisionAction.Approve, "CAS CS 112", "C1: APPROVE CAS CS 112")] : []));
    }

    private static string mcWrongCase(string id) => id.Length > 4 ? id[..^1] + (id[^1] == '9' ? '8' : '9') : id + "9";

    internal sealed class CannedMatcher(string studentText) : TransferAgent.Agents.ICourseMatcher
    {
        public int Calls;
        public string Mode = "good";
        public Task<TransferAgent.Agents.MatchModelResult> CompareAsync(TransferAgent.Core.Matching.MatchInput input, CancellationToken ct = default)
        {
            Calls++;
            if (Mode == "down") throw new HttpRequestException("the model is not reachable");
            // quotes copied from the two real texts
            string Q(string text, string startsWith, int words) { var i = text.IndexOf(startsWith, StringComparison.OrdinalIgnoreCase); return i < 0 ? startsWith : string.Join(' ', text[i..].Split([' ', '\n', '\r'], StringSplitOptions.RemoveEmptyEntries).Take(words)); }
            var student = input.StudentText;
            TransferAgent.Core.Matching.ModelMatch match;
            if ((input.StudentCode ?? "").StartsWith("CS 12"))
            {
                // introductory course, nothing close enough: an elective with no BU course named
                match = new([], "elective", null, [], "medium", ["introductory level"], "canned answer: elective, no close BU course");
            }
            else if ((input.StudentCode ?? "").StartsWith("BIOL"))
            {
                var bi = input.Candidates.First(c => c.Code == "CAS BI 108");
                match = new([new("CAS BI 108", [new("cells", Q(student, "cell structure", 5), Q(bi.FullText, "cell & molecular", 4)), new("genetics", Q(student, "DNA replication", 3), Q(bi.FullText, "molecular genetics", 3)),
                                                new("heredity", Q(student, "Mendelian", 4), Q(bi.FullText, "Mendelian", 3))], [], "same", 0.8m, "equivalent")],
                    "equivalent", "CAS BI 108", [], "high", ["same topics"], "canned answer");
            }
            else
            {
                var cs112 = input.Candidates.First(c => c.Code == "CAS CS 112");
                var good = Mode == "good";
                var overlap = good
                    ? new List<TransferAgent.Core.Matching.OverlapEvidence>
                    {
                        new("linked lists and stacks", Q(student, "linked lists", 6), Q(cs112.FullText, "linked lists", 4)),
                        new("trees", Q(student, "binary search trees", 4), Q(cs112.FullText, "Trees", 1) is var t && t.Length >= 6 ? t : "Trees and more"),
                        new("hashing", Q(student, "hash tables", 3), Q(cs112.FullText, "Tables and hashing", 3)),
                    }
                    : [new("invented", "this sentence is not in the syllabus at all", "neither is this one in the BU course")];
                match = new([new(good ? "CAS CS 112" : "CAS CS 320", overlap, [], "same", 0.9m, "equivalent")],
                    "equivalent", good ? "CAS CS 112" : "CAS CS 320", [], "high", ["same topics"], "canned answer");
            }
            return Task.FromResult(new TransferAgent.Agents.MatchModelResult(match, new("canned", 100, 50, 0, TimeSpan.Zero), System.Text.Json.JsonSerializer.Serialize(match, new System.Text.Json.JsonSerializerOptions { PropertyNamingPolicy = System.Text.Json.JsonNamingPolicy.SnakeCaseLower })));
        }
    }

    private sealed class FakeAnalyzer : IDocumentAnalyzer
    {
        public string Name = "";
        public bool Down = true;   // the "boom" document fails while Down
        public string? LakeshoreId;
        public string? HarborId;
        private static FieldConfidence Sure => new(0.99, 0.99, 0.99, 0.99, 0.99);
        private ParsedTranscript Transcript(string type = "transcript", string? name = null) =>
            new(type, 0.99, "Lakeshore Community College", 0.99, "semester", 0.95, name ?? Name, 0.99, null,
                [new ParsedCourse("MATH 151", "Calculus I", 4m, "A-", "Fall 2025", Sure)]);

        public Task<DocumentAnalysis> AnalyzeAsync(byte[] content, string fileName, string sha256, CancellationToken ct = default)
        {
            var f = fileName.ToLowerInvariant();
            if (f.Contains("boom") && Down) throw new HttpRequestException("the model is not reachable");
            if (f.Contains("harbor_case"))
            {
                var ht = new ParsedTranscript("transcript", 0.99, "Harbor College", 0.99, "quarter", 0.95, Name, 0.99, null,
                    [new ParsedCourse("CS 12", "Introduction to Programming", 4m, "B+", "Winter Quarter 2026", Sure)]);
                return Task.FromResult(new DocumentAnalysis(AnalysisKind.Text, ht, new ParseReport([]), "quarter", null, HarborId));
            }
            if (f.Contains("lakeshore_bio"))
            {
                var bt = new ParsedTranscript("transcript", 0.99, "Lakeshore Community College", 0.99, "semester", 0.95, Name, 0.99, null,
                    [new ParsedCourse("CIS 210", "Data Structures", 4m, "B", "Spring Semester 2026", Sure), new ParsedCourse("BIOL 220", "Cell and Genetic Biology", 4m, "B+", "Spring Semester 2026", Sure)]);
                return Task.FromResult(new DocumentAnalysis(AnalysisKind.Text, bt, new ParseReport([]), "semester", null, LakeshoreId));
            }
            if (f.Contains("lakeshore_case") || f.Contains("lakeshore_groupc"))
            {
                // a Lakeshore transcript: three courses BU already approved, one it has not (or, for the Group C file, one that maps to a BU-only course)
                var rows = f.Contains("groupc")
                    ? new[] { ("CIS 350", "Computer Systems") }
                    : new[] { ("MATH 151", "Calculus I"), ("ECON 201", "Principles of Microeconomics"), ("PSYC 101", "General Psychology"), ("CIS 210", "Data Structures") };
                var lt = new ParsedTranscript("transcript", 0.99, "Lakeshore Community College", 0.99, "semester", 0.95, Name, 0.99, null,
                    rows.Select(r => new ParsedCourse(r.Item1, r.Item2, 4m, "B+", "Fall 2025", Sure)).ToList());
                return Task.FromResult(new DocumentAnalysis(AnalysisKind.Text, lt, new ParseReport([]), "semester", null, LakeshoreId));
            }
            if (f.EndsWith(".docx")) return Task.FromResult(new DocumentAnalysis(AnalysisKind.Unsupported, null, null));
            if (f.Contains("scan")) return Task.FromResult(new DocumentAnalysis(AnalysisKind.Scanned, null, null));
            var t = f.Contains("syllabus") ? Transcript("syllabus") : f.Contains("someone_else") ? Transcript(name: "Riley M. Parker") : Transcript();
            return Task.FromResult(new DocumentAnalysis(AnalysisKind.Text, t, new ParseReport([]), "semester"));
        }
    }

    private const string Own = "bu.transfer.intake@gmail.com";
    private const string GmailPass = "mx.google.com; dkim=pass header.i=@gmail.com; spf=pass smtp.mailfrom=x@gmail.com; dmarc=pass header.from=gmail.com";

    public static async Task<bool> RunAsync(ISqlConnectionFactory factory, SchemaMigrator schema, CancellationToken ct = default)
    {
        var failures = 0;
        void Check(bool ok, string what, string? detail = null)
        {
            Console.WriteLine($"{(ok ? "PASS" : "FAIL")}  {what}{(detail is null ? "" : $"  [{detail}]")}");
            if (!ok) failures++;
        }

        await schema.ApplyAsync(ct);
        await using var conn = await factory.OpenAsync(ct);
        var year = DateTime.UtcNow.Year;
        var counterBefore = await conn.QuerySingleOrDefaultAsync<int?>("SELECT last_number FROM dbo.case_counters WHERE year = @year", new { year });

        var tag = Guid.NewGuid().ToString("N")[..8];
        var key = $"intaketest-{tag}";

        // The four people of these scenarios are temporary students with throwaway addresses (removed at the end), so the test never depends on, or
        // adds to, the real mailboxes in the roster and the 6-emails-per-hour limit cannot be used up by real mail.
        var jordan = $"{key}-jordan@test.invalid"; var sam = $"{key}-sam@test.invalid"; var priya = $"{key}-priya@test.invalid"; var alex = $"{key}-alex@test.invalid";
        await conn.ExecuteAsync(@"INSERT dbo.students (bu_id, name, email, program, start_term) VALUES ('UTEST101', 'Jordan A. Lee', @j, 'Computer Science', 'Fall 2026'),
            ('UTEST102', 'Sam Rivera', @s, 'Computer Science', 'Fall 2026'), ('UTEST103', 'Priya Patel', @p, 'Computer Science', 'Fall 2026'), ('UTEST104', 'Alex Kim', @a, 'Computer Science', 'Fall 2026')",
            new { j = jordan, s = sam, p = priya, a = alex });
        var names = (await conn.QueryAsync<(string Email, string Name)>("SELECT email AS Email, name AS Name FROM dbo.students")).ToDictionary(x => x.Email, x => x.Name);
        var stranger = $"{key}-stranger@test.invalid";
        var storage = Path.Combine(Path.GetTempPath(), $"bu-intake-test-{tag}", "storage");
        var storageFull = Path.GetFullPath(storage);
        var gateway = new RecordingGateway();
        var options = Options.Create(new MailOptions { User = Own });
        var identities = new IdentityRepository(factory);
        var cases = new CaseRepository(factory);
        var processed = new ProcessedMessageRepository(factory);
        var documents = new DocumentRepository(factory);
        var guarded = new GuardedMailSender(gateway, new OutboundLogRepository(factory), options, NullLogger<GuardedMailSender>.Instance);
        var templates = new EmailTemplateRepository(factory);
        var analyzer = new FakeAnalyzer();
        var noModel = new NoModelMatcher();
        var packetRepo = new PacketRepository(factory);
        var staffBefore = await conn.QuerySingleOrDefaultAsync<string>("SELECT value FROM dbo.rule_settings WHERE setting_key = 'staff.posting_email'") ?? "";
        var lateDispatcher = new LateDispatcher();   // the real packet stage, once the scenarios that need it have built it
        var decisionOptions = Options.Create(new DecisionOptions { HmacKey = "intake-test-key-0123456789abcdef" });
        var csEvaluatorsBefore = (await conn.QueryAsync<int>("SELECT id FROM dbo.evaluators WHERE department IN ('Computer Science', 'Biology') AND active = 1")).ToList();
        var courseRepo = new CourseRepository(factory);
        var rulesRepo = new RulesConfigRepository(factory);
        var equivalencies = new EquivalencyRepository(factory, new FormatRepository(factory));
        var stage = new EquivalencyStage(courseRepo, equivalencies, new CatalogRepository(factory), cases, rulesRepo, TimeProvider.System, NullLogger<EquivalencyStage>.Instance);
        var syllabusRepo = new SyllabusRequestRepository(factory);
        var statusRepo = new StatusRepository(factory);
        var snapshotLoader = new CaseSnapshotLoader(cases, identities, courseRepo, new DecisionRepository(factory), syllabusRepo, packetRepo, new MatchRepository(factory), equivalencies);
        var statusStage = new StatusStage(snapshotLoader, statusRepo, new CatalogRepository(factory), rulesRepo, templates, guarded, TimeProvider.System, NullLogger<StatusStage>.Instance);
        var staffDir = new StaffDirectory(rulesRepo);
        var postingStage = new PostingStage(snapshotLoader, statusRepo, cases, new CatalogRepository(factory), equivalencies, rulesRepo, staffDir, templates, guarded, TimeProvider.System, NullLogger<PostingStage>.Instance);
        var requestStage = new SyllabusRequestStage(courseRepo, syllabusRepo, equivalencies, new CatalogRepository(factory), cases, templates, guarded, NullLogger<SyllabusRequestStage>.Instance);
        var reviewer = new DocumentReviewer(analyzer, documents, cases, courseRepo, rulesRepo, stage, requestStage, templates, guarded, TimeProvider.System, NullLogger<DocumentReviewer>.Instance, statusStage);
        var processor = new MessageProcessor(
            gateway,
            new FactsBuilder(identities, new DbCaseDirectory(cases), options, new DecisionVerifier(packetRepo, decisionOptions), staffDir),
            processed, new StatusFolderRepository(factory), cases, identities, templates,
            documents, new LocalFileStore(storage), guarded, reviewer,
            new SyllabusIntake(syllabusRepo, courseRepo, documents, cases, templates, guarded, NullLogger<SyllabusIntake>.Instance),
            new MatchingStage(courseRepo, syllabusRepo, documents, new LocalFileStore(storage), new BuSyllabusRepository(factory), equivalencies, rulesRepo, new MatchRepository(factory), cases, noModel, NullLogger<MatchingStage>.Instance),
            new NoPackets(),
            new DecisionCapture(packetRepo, new DecisionRepository(factory), courseRepo, cases, identities, new CatalogRepository(factory), rulesRepo, equivalencies, documents, syllabusRepo, templates, guarded, NullLogger<DecisionCapture>.Instance, new CannedInterpreter(), statusStage),
            new InfoAnswerStage(courseRepo, cases, new InfoAnswerRepository(factory), documents, templates, guarded, lateDispatcher, NullLogger<InfoAnswerStage>.Instance),
            statusStage, postingStage,
            TimeProvider.System, NullLogger<MessageProcessor>.Instance);

        await equivalencies.SeedDemoAsync(ct);
        analyzer.LakeshoreId = (await new FormatRepository(factory).FindOrCreateInstitutionAsync("Lakeshore Community College", ct)).Id;
        analyzer.HarborId = (await new FormatRepository(factory).FindOrCreateInstitutionAsync("Harbor College", ct)).Id;
        var reuseBefore = (await conn.QueryAsync<(int Id, int Times)>("SELECT equivalency_id AS Id, times_reused AS Times FROM dbo.equivalency_official")).ToList();

        var created = new List<string>();
        uint uid = 100;
        InboundMessage Msg(string from, string subject, string suffix, IEnumerable<MailAttachment>? files = null,
            Dictionary<string, string>? headers = null, bool authenticated = true, IReadOnlyList<string>? refs = null, string body = "body")
        {
            analyzer.Name = names.GetValueOrDefault(from, "");
            var h = headers ?? [];
            if (authenticated) h["Authentication-Results"] = GmailPass;
            return new InboundMessage("INBOX", ++uid, $"{key}-{suffix}@test.invalid", null, refs ?? [], from, null, [Own],
                subject, new DateTimeOffset(2026, 10, 29, 9, 30, 0, TimeSpan.Zero), body, null, h, (files ?? []).ToList());
        }
        // Content depends on the name, so two differently named files are different files (and have different hashes).
        byte[] Bytes(string name, int size = 150 * 1024)
        {
            var seed = Encoding.UTF8.GetBytes(key + name);
            var b = new byte[size];
            for (var i = 0; i < b.Length; i++) b[i] = seed[i % seed.Length];
            return b;
        }
        MailAttachment Pdf(string name) => new(name, "application/pdf", Bytes(name));

        try
        {
            // A. a new submission from an admitted student
            var a = Msg(jordan, $"My transcripts {key}", "a", [Pdf("Lakeshore_CC_Transcript.pdf"), Pdf("Harbor <College> & Co.pdf")], refs: ["earlier@test.invalid"]);
            var ra = await processor.ProcessAsync(a, ct);
            var caseId = ra.CaseId;
            if (caseId is not null) created.Add(caseId);
            Check(ra.Status == ProcessStatus.Processed && ra.Decision.Rule == "R5", $"A. student with transcripts -> R5, processed ({ra.Detail})");
            Check(caseId is not null && Regex.IsMatch(caseId, @"^BU-TC-\d{4}-\d{4}$"), $"A. case ID has the BU-TC-YYYY-NNNN shape ({caseId})");
            var row = caseId is null ? null : await cases.FindAsync(caseId, ct);
            Check(row is { Status: "PARSED", BuId: "UTEST101" } && row.ThreadSubject == $"[{caseId}] Transfer credit evaluation" && row.StudentMessageId == a.MessageId,
                "A. case row saved: Jordan, PARSED once the documents were verified, thread subject carries the case tag");
            var receipt = gateway.Sent.FirstOrDefault();
            Check(gateway.Sent.Count == 1 && receipt!.To == jordan && receipt.Subject == row?.ThreadSubject, "A. exactly one receipt, to the student, with the case tag in the subject");
            Check(receipt?.InReplyTo == a.MessageId && receipt.References!.SequenceEqual(["earlier@test.invalid", a.MessageId]), "A. receipt threads onto the student's message (In-Reply-To + References)");
            Check(receipt!.TextBody.Contains($"Case ID: {caseId}") && receipt.TextBody.Contains($"Hi {names[jordan].Split(' ')[0]},") && receipt.TextBody.Contains("Lakeshore_CC_Transcript.pdf (150 KB)")
                  && receipt.TextBody.Contains("Harbor <College> & Co.pdf") && !receipt.TextBody.Contains("We could not use"), "A. plain-text receipt has name, case ID and both files, and no 'could not use' section");
            Check(receipt.HtmlBody!.Contains("Harbor &lt;College&gt; &amp; Co.pdf") && !receipt.HtmlBody.Contains("<College>"), "A. HTML receipt escapes a hostile file name");
            Check(gateway.Copies.Any(c => c.Destination == $"BU-Transfer/Cases/{caseId}") && gateway.Ensured.Contains($"BU-Transfer/Cases/{caseId}")
                  && gateway.Moves.Any(m => m.Destination == "BU-Transfer/01-Intake"), "A. filed in 01-Intake and labelled with the case");
            Check(await conn.QuerySingleAsync<int>("SELECT COUNT(*) FROM dbo.processed_messages WHERE message_id = @id AND status = 'done' AND case_id = @caseId",
                      new { id = a.MessageId, caseId }) == 1, "A. processed_messages: done, linked to the case");
            Check(await conn.QuerySingleAsync<int>("SELECT COUNT(*) FROM dbo.outbound_log WHERE case_id = @caseId AND kind = 'receipt' AND blocked = 0", new { caseId }) == 1,
                "A. outbound_log: receipt recorded against the case");
            Check(row?.ReceiptMessageId == "recorded-1@test.invalid", "A. receipt Message-ID stored on the case (for later threading)");

            // A (2.7). both files hashed, saved under the case, and recorded
            var docsA = (await conn.QueryAsync<(string FileName, string Sha256, string Status, string? Path)>(
                "SELECT file_name AS FileName, sha256 AS Sha256, status AS Status, path AS Path FROM dbo.documents WHERE case_id = @caseId", new { caseId })).ToList();
            var expected = new[] { "Lakeshore_CC_Transcript.pdf", "Harbor <College> & Co.pdf" }.ToDictionary(n => n, n => FileHash.Sha256Hex(Bytes(n)));
            Check(docsA.Count == 2 && docsA.All(d => d.Status == "stored" && expected[d.FileName] == d.Sha256), "A. 2.7 documents: both rows 'stored' with the correct SHA-256");
            Check(docsA.All(d => File.Exists(Path.Combine(storageFull, d.Path!)) && FileHash.Sha256Hex(File.ReadAllBytes(Path.Combine(storageFull, d.Path!))) == d.Sha256),
                "A. 2.7 the saved files exist and their bytes hash to the recorded SHA-256");
            Check(docsA.All(d => d.Path!.StartsWith($"cases/{caseId}/") && !d.Path.Contains("..") && !d.Path.Contains('<') && !d.Path.Contains('>')),
                "A. 2.7 stored under storage/cases/<case-id>/ with a cleaned name");

            Check(docsA.All(d => true) && (await conn.QuerySingleAsync<int>("SELECT COUNT(*) FROM dbo.documents WHERE case_id = @caseId AND content_status = 'verified'", new { caseId })) == 2,
                "A. 3.8 both documents were checked and are marked verified (a transcript in the student's own name)");
            Check((await cases.FindAsync(caseId!, ct))?.Status == "PARSED" && gateway.Sent.Count == 1, "A. 3.8 a clean submission gets only the receipt: no extra email, case becomes PARSED");

            var saved = await courseRepo.GetByCaseAsync(caseId!, ct);
            Check(saved.Count == 2 && saved.All(c => c.Code == "MATH 151" && c.CreditsRaw == 4m && c.Calendar == "semester" && c.RuleOutcome == "eligible" && c.CreditsBu == 4m && !c.EvaluatorConfirms),
                "A. 3.12 each verified document's course is saved as printed, with the rules' verdict: eligible, 4.00 BU credits");
            Check(saved.All(c => c.RuleReasonsJson.Contains("one-year deadline") && c.RuleNotesJson.Contains("Hub units")) && saved.All(c => c.ConfidenceJson!.Contains("\"code\"")),
                "A. 3.12 the plain-English reasons, the Hub note and the field confidences are stored with each course");

            // B. the same message again (restart / duplicate delivery)
            var rb = await processor.ProcessAsync(a, ct);
            Check(rb.Status == ProcessStatus.AlreadyProcessed && gateway.Sent.Count == 1, "B. the same message again: no second receipt, no second case");
            Check(await conn.QuerySingleAsync<int>("SELECT COUNT(*) FROM dbo.documents WHERE case_id = @caseId", new { caseId }) == 2, "B. ...and no duplicate document rows");
            Check((await courseRepo.GetByCaseAsync(caseId!, ct)).Count == 2, "B. ...and no duplicate course rows");

            // C. a file for Jordan's own case that is not waiting for any syllabus: reviewed like a new document (here a transcript in the right name)
            var c = Msg(jordan, $"Re: [{caseId}] Transfer credit evaluation {key}", "c", [Pdf("extra.pdf")]);
            var sentBeforeC = gateway.Sent.Count;
            var rc = await processor.ProcessAsync(c, ct);
            Check(rc.Status == ProcessStatus.Processed && rc.Decision.Rule == "R4" && gateway.Moves.Last().Destination == "BU-Transfer/01-Intake" && gateway.Sent.Count == sentBeforeC
                  && rc.Detail.Contains("reviewed as new documents"), "C. 4.3 R4: a file on a case that asked for no syllabus is reviewed as a new document; it verifies, so nothing is sent", rc.Detail);
            Check(await conn.QuerySingleAsync<int>("SELECT COUNT(*) FROM dbo.documents WHERE case_id = @caseId AND file_name = 'extra.pdf' AND status = 'stored' AND kind = 'unclassified' AND content_status = 'verified'", new { caseId }) == 1
                  && (await cases.FindAsync(caseId!, ct))!.Status == "PARSED", "C. 4.3 the file is stored and verified, and the case stays PARSED");

            // D. another person quoting Jordan's case tag
            var d = Msg(stranger, $"Re: [{caseId}] hello {key}", "d", [Pdf("x.pdf")]);
            var rd = await processor.ProcessAsync(d, ct);
            Check(rd.Status == ProcessStatus.Processed && rd.Decision.Rule == "R10" && gateway.Moves.Last().Destination == "BU-Transfer/98-Human-Review" && gateway.Sent.Count == 1,
                "D. someone else's case tag -> R10 human review, no reply");

            // E. student, no attachment
            var e = Msg(jordan, $"Hello {key}", "e");
            var re = await processor.ProcessAsync(e, ct);
            Check(re.Decision.Rule == "R6" && gateway.Sent.Last().Subject == $"Re: Hello {key}" && gateway.Sent.Last().TextBody.Contains("did not include an attachment")
                  && gateway.Moves.Last().Destination == "BU-Transfer/02-Needs-Info", "E. no attachment -> R6, T2 asks for the transcript, filed in 02-Needs-Info");

            // F. student, attachment we cannot read
            var f = Msg(jordan, $"Re: Re: files {key}", "f", [new MailAttachment("notes.txt", "text/plain", new byte[500])]);
            var rf = await processor.ProcessAsync(f, ct);
            Check(rf.Decision.Rule == "R6" && gateway.Sent.Last().TextBody.Contains("could not open") && gateway.Sent.Last().TextBody.Contains("notes.txt")
                  && gateway.Sent.Last().Subject == $"Re: files {key}", "F. unreadable attachment -> R6, T2 names the file; one 'Re:' only");

            // G. stranger with a PDF
            var g = Msg(stranger, $"Please evaluate {key}", "g", [Pdf("t.pdf")]);
            var sentBeforeG = gateway.Sent.Count;
            var rg = await processor.ProcessAsync(g, ct);
            Check(rg.Decision.Rule == "R7" && gateway.Sent.Count == sentBeforeG + 1 && gateway.Sent.Last().To == stranger
                  && gateway.Sent.Last().TextBody.Contains("registered with your BU admission record"), "G. unknown sender -> R7, T3 tells them to use the registered email");

            // H. auto-reply, J. no authentication: quarantined, nothing sent
            var sentBeforeH = gateway.Sent.Count;
            var rh = await processor.ProcessAsync(Msg(jordan, $"Automatic reply: hi {key}", "h", headers: new() { ["Auto-Submitted"] = "auto-replied" }), ct);
            var rj = await processor.ProcessAsync(Msg(jordan, $"Transcript {key}", "j", [Pdf("t.pdf")], authenticated: false), ct);
            Check(rh.Decision.Rule == "R1" && rj.Decision.Rule == "R2" && gateway.Sent.Count == sentBeforeH
                  && gateway.Moves.TakeLast(2).All(m => m.Destination == "BU-Transfer/99-Quarantine"), "H/J. auto-reply and unauthenticated mail -> quarantine, nothing sent");

            // K. header injection through the subject
            var sentBeforeK = gateway.Sent.Count;
            await processor.ProcessAsync(Msg(stranger, $"Hi {key}\r\nBcc: victim@test.invalid", "k", [Pdf("t.pdf")]), ct);
            Check(gateway.Sent.Count == sentBeforeK + 1 && !gateway.Sent.Last().Subject.Contains('\n') && !gateway.Sent.Last().Subject.Contains('\r'), "K. a CR/LF in the incoming subject cannot inject headers into our reply");

            // M (2.7). one email with a good file, an exact duplicate, a type we cannot read, and a hostile path
            var good = Pdf("t1.pdf");
            var m1 = Msg(sam, $"Sam transcripts {key}", "m", [good, new("t1 copy.pdf", "application/pdf", good.Content), new("notes.txt", "text/plain", Bytes("notes.txt", 400)),
                new("..\\..\\evil.pdf", "application/pdf", Bytes("evil.pdf"))]);
            var rm = await processor.ProcessAsync(m1, ct);
            if (rm.CaseId is not null) created.Add(rm.CaseId);
            var mCase = rm.CaseId;
            Check(rm.Status == ProcessStatus.Processed && rm.Decision.Rule == "R5" && mCase is not null && mCase != caseId, $"M. second submission opens its own case ({mCase})");
            var docsM = (await conn.QueryAsync<(string FileName, string Status, string? Reason, string? Path)>(
                "SELECT file_name AS FileName, status AS Status, reject_reason AS Reason, path AS Path FROM dbo.documents WHERE case_id = @mCase", new { mCase })).ToList();
            Check(docsM.Count(x => x.Status == "stored") == 2 && docsM.Count(x => x.Status == "rejected") == 2, "M. 2 files stored, 2 rejected (duplicate, unreadable type)");
            Check(docsM.Any(x => x.FileName == "t1 copy.pdf" && x.Reason!.Contains("already received")) && docsM.Any(x => x.FileName == "notes.txt" && x.Reason!.Contains("cannot read")),
                "M. rejected rows carry a plain-language reason");
            var storedM = docsM.Where(x => x.Status == "stored").Select(x => x.Path!).ToList();
            Check(storedM.All(p => p.StartsWith($"cases/{mCase}/") && !p.Contains("..") && !p.Contains('\\') && File.Exists(Path.Combine(storageFull, p))
                                  && Path.GetFullPath(Path.Combine(storageFull, p)).StartsWith(storageFull + Path.DirectorySeparatorChar)), "M. every stored file is inside the case folder, even with a hostile name");
            Check(!File.Exists(Path.GetFullPath(Path.Combine(storageFull, "..", "evil.pdf"))) && !File.Exists(Path.GetFullPath(Path.Combine(storageFull, "..", "..", "evil.pdf"))),
                "M. '..\\..\\evil.pdf' did not escape the storage folder");
            var receiptM = gateway.Sent.Last();
            Check(receiptM.TextBody.Contains("We could not use these file(s):") && receiptM.TextBody.Contains("t1 copy.pdf (a copy of this file was already received)")
                  && receiptM.TextBody.Contains("notes.txt (a file type we cannot read)") && receiptM.HtmlBody!.Contains("We could not use"), "M. the receipt lists the files we could not use, with reasons");

            // N (2.7). a student attaches a program: quarantined, not saved, and told why
            var casesDir = Path.Combine(storageFull, "cases");
            var exe = new MailAttachment("transcript.pdf.exe", "application/pdf", Bytes("transcript.pdf.exe", 2000));
            var sentBeforeN = gateway.Sent.Count;
            var rn = await processor.ProcessAsync(Msg(priya, $"My transcript {key}", "n", [exe, Pdf("t2.pdf")]), ct);
            Check(rn.Decision.Rule == "R2" && gateway.Moves.Last().Destination == "BU-Transfer/99-Quarantine", "N. attachment with a double extension -> R2 quarantine");
            Check(gateway.Sent.Count == sentBeforeN + 1 && gateway.Sent.Last().To == priya && gateway.Sent.Last().TextBody.Contains("transcript.pdf.exe")
                  && gateway.Sent.Last().TextBody.Contains("macro-enabled") && !gateway.Sent.Last().TextBody.Contains("t2.pdf") && gateway.Sent.Last().Subject == $"Re: My transcript {key}",
                "N. the student is told which file was refused and what to send instead (only the unsafe file is named)");
            var docsN = (await conn.QueryAsync<(string FileName, string Sha256, string Status, string? Path, string? CaseId)>(
                "SELECT file_name AS FileName, sha256 AS Sha256, status AS Status, path AS Path, case_id AS CaseId FROM dbo.documents WHERE message_id = @id", new { id = $"{key}-n@test.invalid" })).ToList();
            Check(docsN.Count == 2 && docsN.All(x => x.Status == "rejected" && x.Path is null && x.CaseId is null) && docsN.Any(x => x.Sha256 == FileHash.Sha256Hex(exe.Content)),
                "N. both attachments recorded as rejected with their SHA-256, no path, no case");
            Check(Directory.GetDirectories(casesDir).Length == created.Count, "N. nothing from the quarantined message was written to disk (only the case folders exist)");

            // O. the same program from a stranger, or from a student whose sender check failed: quarantined, no reply at all
            var sentBeforeO = gateway.Sent.Count;
            var ro1 = await processor.ProcessAsync(Msg(stranger, $"Open this {key}", "o1", [new MailAttachment("run.js", "text/javascript", Bytes("run.js", 300))]), ct);
            var ro2 = await processor.ProcessAsync(Msg(priya, $"Transcript {key}", "o2", [new MailAttachment("macro.docm", "application/msword", Bytes("macro.docm", 300))], authenticated: false), ct);
            Check(ro1.Decision.Rule == "R2" && ro2.Decision.Rule == "R2" && gateway.Sent.Count == sentBeforeO, "O. unsafe file from a stranger or an unauthenticated sender: quarantined silently (no reply to a possible forger)");

            // ---- 3.8: wrong content ----
            async Task<(ProcessResult Result, OutboundMessage? Issues, string Status)> Submit(string who, string label, params MailAttachment[] files)
            {
                var before = gateway.Sent.Count;
                var r = await processor.ProcessAsync(Msg(who, $"{label} {key}", $"r-{label}", files), ct);
                if (r.CaseId is not null) created.Add(r.CaseId);
                var status = r.CaseId is null ? "" : (await cases.FindAsync(r.CaseId, ct))!.Status;
                return (r, gateway.Sent.Count > before + 1 ? gateway.Sent[^1] : null, status);
            }
            async Task<string?> ContentStatus(string messageSuffix, string file) => await conn.QuerySingleOrDefaultAsync<string>(
                "SELECT content_status FROM dbo.documents WHERE message_id = @id AND file_name = @file", new { id = $"{key}-r-{messageSuffix}@test.invalid", file });

            // P. one good transcript and one syllabus in the same email
            var p = await Submit(priya, "mixed", Pdf("transcript.pdf"), Pdf("syllabus_cs112.pdf"));
            Check(p.Result.Status == ProcessStatus.Processed && p.Status == "PARSED" && gateway.Moves.Last().Destination == "BU-Transfer/01-Intake", "P. a good transcript plus a syllabus: the case goes on in 01-Intake");
            Check(p.Issues is not null && p.Issues.TextBody.Contains("\"syllabus_cs112.pdf\" looks like a course syllabus, not a transcript") && !p.Issues.TextBody.Contains("transcript.pdf\" looks"),
                "P. the student is told about the syllabus only");
            Check(p.Issues!.Subject.StartsWith("[BU-TC-") && p.Issues.InReplyTo == (await cases.FindAsync(p.Result.CaseId!, ct))!.ReceiptMessageId, "P. the notice is in the case thread (same subject, replies to the receipt)");
            Check((await courseRepo.GetByCaseAsync(p.Result.CaseId!, ct)).Count == 1, "P. 3.12 only the transcript's course is saved: nothing is kept from the syllabus");
            Check(await ContentStatus("mixed", "transcript.pdf") == "verified" && await ContentStatus("mixed", "syllabus_cs112.pdf") == "not_a_transcript", "P. each document records its own result");

            // Q. only a syllabus
            var q = await Submit(sam, "syllabus-only", Pdf("syllabus_notes.pdf"));
            Check(q.Status == "NEEDS_INFO" && gateway.Moves.Last().Destination == "BU-Transfer/02-Needs-Info", "Q. only a syllabus: the case is NEEDS_INFO and the email goes to 02-Needs-Info");
            Check(q.Issues is not null && q.Issues.TextBody.Contains("Please reply to this email with the correct file attached") && !q.Issues.TextBody.Contains("A person at BU has also been told"),
                "Q. the student is asked for the transcript and no person is needed");

            Check((await courseRepo.GetByCaseAsync(q.Result.CaseId!, ct)).Count == 0, "Q. 3.12 a syllabus leaves no course rows");

            // R. someone else's transcript
            var rr = await Submit(sam, "wrong-person", Pdf("someone_else.pdf"));
            Check(rr.Status == "HUMAN_REVIEW" && gateway.Moves.Last().Destination == "BU-Transfer/98-Human-Review", "R. another person's transcript: the case is HUMAN_REVIEW and the email goes to 98-Human-Review");
            Check(rr.Issues is not null && rr.Issues.TextBody.Contains("Riley M. Parker") && rr.Issues.TextBody.Contains("does not match the name in your admission record")
                  && rr.Issues.TextBody.Contains("If your name has changed") && rr.Issues.TextBody.Contains("A person at BU has also been told"),
                "R. the student is told whose name is on the file, that it does not match, and that a changed name is a valid reason");
            Check(!rr.Issues!.TextBody.Contains("Rivera") && !rr.Issues.HtmlBody!.Contains("Rivera"), "R. the message never reveals the name in the admission record");
            var reason = await conn.QuerySingleOrDefaultAsync<string>("SELECT content_reason FROM dbo.documents WHERE message_id = @id", new { id = $"{key}-r-wrong-person@test.invalid" });
            Check(await ContentStatus("wrong-person", "someone_else.pdf") == "name_mismatch" && reason is not null && !reason.Contains("Riley") && !reason.Contains("Parker"),
                "R. the record says name_mismatch and keeps no other person's name");

            Check((await courseRepo.GetByCaseAsync(rr.Result.CaseId!, ct)).Count == 0, "R. 3.12 nothing is kept from another person's transcript: no course rows");

            // S. a scan, T. a Word file
            var sc = await Submit(priya, "scan", Pdf("scan_of_transcript.pdf"));
            Check(sc.Status == "HUMAN_REVIEW" && sc.Issues is not null && sc.Issues.TextBody.Contains("looks like a scan or a photo") && !sc.Issues.TextBody.Contains("Please reply"),
                "S. a scan goes to a person and the student is not asked to resend");
            var wd = await Submit(alex, "word", new MailAttachment("transcript.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", Bytes("transcript.docx", 5000)));
            Check(wd.Status == "HUMAN_REVIEW" && wd.Issues is not null && wd.Issues.TextBody.Contains("cannot read automatically yet"), "T. a Word file is kept for a person (no reader yet)");

            Check((await courseRepo.GetByCaseAsync(sc.Result.CaseId!, ct)).Count == 0 && (await courseRepo.GetByCaseAsync(wd.Result.CaseId!, ct)).Count == 0, "S/T. 3.12 a scan and a Word file produce no course rows (nothing readable yet)");

            // U. a fault of ours (the model is down): nothing is held or rejected
            var sentBeforeU = gateway.Sent.Count;
            var u = await Submit(alex, "boom", Pdf("boom.pdf"));
            Check(u.Status == "INTAKE" && gateway.Moves.Last().Destination == "BU-Transfer/01-Intake" && gateway.Sent.Count == sentBeforeU + 1,
                "U. when the check itself fails, the case stays in 01-Intake and only the receipt is sent", $"status {u.Status}, moved to {gateway.Moves.Last().Destination}, emails sent {gateway.Sent.Count - sentBeforeU}");
            Check(await ContentStatus("boom", "boom.pdf") == "check_failed" && u.Result.Detail.Contains("deferred"), "U. the document is marked check_failed so it can be retried");

            // V. the model comes back: the retry checks the document that could not be checked, once, without a second notice
            analyzer.Down = false;
            var tools = new CaseTools(cases, identities, documents, courseRepo, new LocalFileStore(storage), reviewer);
            var sentBeforeV = gateway.Sent.Count;
            var retried = await tools.RetryAsync(u.Result.CaseId!, ct);
            Check(await ContentStatus("boom", "boom.pdf") == "verified" && (await cases.FindAsync(u.Result.CaseId!, ct))!.Status == "PARSED" && (await courseRepo.GetByCaseAsync(u.Result.CaseId!, ct)).Count == 1,
                "V. 3.12 the retry checks the deferred document: verified, its course saved, the case becomes PARSED", retried);
            Check(gateway.Sent.Count == sentBeforeV, "V. a successful retry sends no email");
            Check((await tools.RetryAsync(u.Result.CaseId!, ct)).Contains("no document is waiting"), "V. a second retry finds nothing to do (a checked document is never checked again)");
            var listing = await tools.DescribeAsync(u.Result.CaseId!, ct);
            Check(listing.Contains("PARSED") && listing.Contains("MATH 151") && listing.Contains("eligible"), "V. --case lists the case, its documents and its courses with the verdicts");

            // W. a person's hold is not undone by a later review of another document in the same case
            analyzer.Down = true;
            var held = await Submit(alex, "held", Pdf("scan_a.pdf"), Pdf("boom_b.pdf"));
            Check(held.Status == "HUMAN_REVIEW" && await ContentStatus("held", "boom_b.pdf") == "check_failed", "W. a scan (person) and a document that could not be checked: the case is HUMAN_REVIEW");
            analyzer.Down = false;
            await tools.RetryAsync(held.Result.CaseId!, ct);
            Check(await ContentStatus("held", "boom_b.pdf") == "verified" && (await cases.FindAsync(held.Result.CaseId!, ct))!.Status == "HUMAN_REVIEW",
                "W. after the retry verifies the second document, the person's hold on the case is NOT undone");

            // ---- 4.1: the equivalency lookup ----
            long Reuses(IEnumerable<string> ids) => conn.QuerySingle<long>("SELECT COUNT(*) FROM dbo.reuse_log WHERE case_id IN @ids", new { ids = ids.DefaultIfEmpty("none").ToArray() });
            var timesBefore = conn.QuerySingle<int>("SELECT SUM(times_reused) FROM dbo.equivalency_official");

            // temporary students for these scenarios, removed again at the end
            var tmpA = $"{key}-xavier@test.invalid"; var tmpB = $"{key}-yara@test.invalid"; var tmpC = $"{key}-zane@test.invalid"; var tmpD = $"{key}-dana@test.invalid"; var tmpE = $"{key}-esme@test.invalid"; var tmpF = $"{key}-fay@test.invalid"; var tmpG = $"{key}-gus@test.invalid"; var tmpH = $"{key}-hana@test.invalid"; var tmpI = $"{key}-ivan@test.invalid";
            await conn.ExecuteAsync(@"INSERT dbo.students (bu_id, name, email, program, start_term) VALUES ('UTEST001', 'Xavier Testa', @a, 'Computer Science', 'Fall 2026'),
                ('UTEST002', 'Yara Testb', @b, 'Computer Science', 'Fall 2026'), ('UTEST003', 'Zane Testc', @c, 'Computer Science', 'Fall 2026'),
                ('UTEST004', 'Dana Testd', @d, 'Computer Science', 'Fall 2026'), ('UTEST005', 'Esme Teste', @e, 'Computer Science', 'Fall 2026'),
                ('UTEST006', 'Fay Testf', @f, 'Computer Science', 'Fall 2026'), ('UTEST007', 'Gus Testg', @g, 'Computer Science', 'Fall 2026'), ('UTEST008', 'Hana Testh', @h, 'Computer Science', 'Fall 2026'), ('UTEST009', 'Ivan Testi', @i, 'Computer Science', 'Fall 2026')", new { a = tmpA, b = tmpB, c = tmpC, d = tmpD, e = tmpE, f = tmpF, g = tmpG, h = tmpH, i = tmpI });
            names[tmpA] = "Xavier Testa"; names[tmpB] = "Yara Testb"; names[tmpC] = "Zane Testc"; names[tmpD] = "Dana Testd"; names[tmpE] = "Esme Teste"; names[tmpF] = "Fay Testf"; names[tmpG] = "Gus Testg"; names[tmpH] = "Hana Testh"; names[tmpI] = "Ivan Testi";

            // X. a student whose transcript has three courses BU already approved and one it has not

            var x = await Submit(tmpA, "lookup-1", Pdf("lakeshore_case.pdf"));
            var xRows = await courseRepo.GetForMatchingAsync(x.Result.CaseId!, ct);
            string St(string code) => xRows.Single(r => r.Code == code).Status;
            Check(St("MATH 151") == "MATCHED" && St("ECON 201") == "MATCHED" && St("PSYC 101") == "MATCHED" && St("CIS 210") == "AWAITING_SYLLABUS", "X. 4.1/4.2 three approved courses are MATCHED, the unknown one was a Maybe and is now AWAITING_SYLLABUS");
            Check(xRows.Single(r => r.Code == "MATH 151").BuCourse == "CAS MA 123" && xRows.Single(r => r.Code == "ECON 201").BuCourse == "CAS EC 101" && xRows.Single(r => r.Code == "PSYC 101").BuCourse == "CAS PS 101"
                  && xRows.Single(r => r.Code == "MATH 151").MatchSource == "official", "X. 4.1 each is mapped to the BU course BU approved (MA 123, EC 101, PS 101)");
            Check(xRows.Single(r => r.Code == "CIS 210").MatchSource == "none" && xRows.Single(r => r.Code == "CIS 210").MatchDetailJson!.Contains("syllabus is needed"), "X. 4.1 the Maybe says why: nothing known, a syllabus is needed");
            Check(x.Status == "AWAITING_SYLLABUS", "X. 4.1/4.2 with a Maybe left the case is not ready to post: a syllabus is requested and the case is AWAITING_SYLLABUS", x.Status);
            Check(gateway.Moves.Last().Destination == "BU-Transfer/03-Awaiting-Syllabus", "X. 4.2 the email is filed in 03-Awaiting-Syllabus");
            var req = x.Issues!;
            var needed = req.TextBody[req.TextBody.IndexOf("For the courses below", StringComparison.Ordinal)..];
            Check(req.TextBody.Contains("Lakeshore Community College") && needed.Contains("CIS 210 Data Structures (Fall 2025)") && !needed.Contains("MATH 151") && !needed.Contains("ECON 201") && !needed.Contains("PSYC 101"),
                "X. 4.2 the request names exactly the course that needs a syllabus (CIS 210), with its school and term, and none of the approved ones");
            Check(req.TextBody.Contains("3 of your courses are already covered") && req.TextBody.Contains("MATH 151 Calculus I (Lakeshore Community College): counts as CAS MA 123 Calculus I, 4.00 BU credits"),
                "X. 4.2 the approved courses are listed separately, so the student knows nothing is needed for them");
            Check(req.TextBody.Contains("name each file with the course code (for example \"CIS 210.pdf\")") && req.TextBody.Contains("weekly topics") && req.TextBody.Contains("learning outcomes") && req.TextBody.Contains("old course pages")
                  && !req.TextBody.Contains("is new to us"), "X. 4.2 it says what a good syllabus contains, where to look first, and (for a known school) no 'new to us' line");
            Check(req.Subject == (await cases.FindAsync(x.Result.CaseId!, ct))!.ThreadSubject && req.InReplyTo == (await cases.FindAsync(x.Result.CaseId!, ct))!.ReceiptMessageId, "X. 4.2 the request is in the case thread");
            var reqRows = await syllabusRepo.GetByCaseAsync(x.Result.CaseId!, ct);
            Check(reqRows.Count == 1 && reqRows[0].Status == "requested" && (await courseRepo.GetForMatchingAsync(x.Result.CaseId!, ct)).Single(r => r.Code == "CIS 210").Status == "AWAITING_SYLLABUS"
                  && (await courseRepo.GetForMatchingAsync(x.Result.CaseId!, ct)).Count(r => r.Status == "MATCHED") == 3, "X. 4.2 one request is logged and the course is AWAITING_SYLLABUS; the three approved courses stay MATCHED");
            Check(Reuses([x.Result.CaseId!]) == 3 && conn.QuerySingle<int>("SELECT SUM(times_reused) FROM dbo.equivalency_official") == timesBefore + 3, "X. 4.1 three reuses are logged and counted (no AI call was needed for them)");

            // Y. a second student with the same courses: the same decisions are reused, again for free (Case A2 in the plan)
            var y = await Submit(tmpB, "lookup-2", Pdf("lakeshore_case.pdf"));
            var yRows = await courseRepo.GetForMatchingAsync(y.Result.CaseId!, ct);
            Check(yRows.Count(r => r.Status == "MATCHED") == 3 && yRows.Count(r => r.Status == "AWAITING_SYLLABUS") == 1 && Reuses([y.Result.CaseId!]) == 3
                  && conn.QuerySingle<int>("SELECT SUM(times_reused) FROM dbo.equivalency_official") == timesBefore + 6, "Y. 4.1 a second student gets the same three decisions applied; the reuse counters show 6 in total");
            Check(conn.QuerySingle<int>("SELECT COUNT(*) FROM dbo.reuse_log WHERE case_id = @id AND step = 'exact' AND saved_llm_call = 1", new { id = y.Result.CaseId }) == 3, "Y. 4.1 each reuse is logged as step 'exact' with an AI call saved");

            // Z. running the stage again must not count the same reuse twice
            var again = await stage.RunAsync(x.Result.CaseId!, "Economics", "MATCHING", ct);
            Check(again.Matched == 0 && again.Maybe == 0 && Reuses([x.Result.CaseId!]) == 3, "Z. 4.1 running the stage again changes nothing (no double counting)");
            var sentBeforeRepeat = gateway.Sent.Count;
            var repeat = await requestStage.RunAsync((await cases.FindAsync(x.Result.CaseId!, ct))!, new ReviewStudent("Xavier Testa", tmpA, "Fall 2026", "Computer Science"), ct);
            Check(!repeat.Sent && gateway.Sent.Count == sentBeforeRepeat, "Z. 4.2 a course is asked for once: running the request stage again sends nothing", repeat.Summary);

            // H. a school new to us (Harbor College, unverified): the request also invites a catalogue link
            var h = await Submit(tmpA, "lookup-harbor", Pdf("harbor_case.pdf"));
            Check(h.Issues is not null && h.Issues.TextBody.Contains("Harbor College") && h.Issues.TextBody.Contains("CS 12 Introduction to Programming (Winter Quarter 2026)")
                  && h.Issues.TextBody.Contains("Harbor College is new to us, so you can also send a link to the course page"), "H. 4.2 an unverified school is flagged and the student may send a catalogue link instead");
            Check(h.Issues!.HtmlBody!.Contains("Harbor College") && h.Issues.HtmlBody.Contains("is new to us"), "H. 4.2 the HTML version carries the same content");

            // AA. 4.3 the student replies to the request with the file named after the course
            string Subj(string cid) => $"Re: [{cid}] Transfer credit evaluation {key}";
            var xCase = x.Result.CaseId!;
            var sentBeforeAa = gateway.Sent.Count;
            var aa = await processor.ProcessAsync(Msg(tmpA, Subj(xCase), "aa", [Pdf("CIS 210 syllabus.pdf")]), ct);
            Check(aa.Status == ProcessStatus.Processed && aa.Decision.Rule == "R4" && gateway.Moves.Last().Destination == "BU-Transfer/04-Matching", "AA. 4.3 the reply is processed (R4) and filed in 04-Matching because every syllabus is in", aa.Detail);
            var aaReq = (await syllabusRepo.GetByCaseAsync(xCase, ct)).Single();
            var aaDoc = await conn.QuerySingleAsync<(string Kind, string? Status, long Id)>("SELECT kind AS Kind, content_status AS Status, doc_id AS Id FROM dbo.documents WHERE case_id = @xCase AND file_name = 'CIS 210 syllabus.pdf'", new { xCase });
            Check(aaReq.Status == "received" && aaDoc.Kind == "syllabus" && aaDoc.Status == "syllabus_attached" && await conn.QuerySingleAsync<long?>("SELECT received_doc_id FROM dbo.syllabus_requests WHERE request_id = @id", new { id = aaReq.RequestId }) == aaDoc.Id,
                "AA. 4.3 the request is marked received and points at the stored file, which is marked as a syllabus");
            Check((await courseRepo.GetForMatchingAsync(xCase, ct)).Single(r => r.Code == "CIS 210").Status == "MATCH_PROPOSED" && (await cases.FindAsync(xCase, ct))!.Status == "READY_FOR_EVALUATOR",
                "AA. 4.3 + 5.x the syllabus arrived, the matcher ran (the junk file cannot be read, so a person must read it): the course is MATCH_PROPOSED and the case READY_FOR_EVALUATOR");
            var aaMatch = (await new MatchRepository(factory).GetByCaseAsync(xCase, ct)).Single();
            Check(aaMatch.Kind == "NeedsReview" && aaMatch.Source == "unreadable" && aaMatch.Confidence == "Low" && noModel.Calls == 0,
                "AA. 5.x an unreadable syllabus is not guessed at: a NeedsReview recommendation, no model call", aaMatch.Summary);
            var ack = gateway.Sent.Last();
            Check(gateway.Sent.Count == sentBeforeAa + 1 && ack.To == tmpA && ack.Subject == (await cases.FindAsync(xCase, ct))!.ThreadSubject && ack.TextBody.Contains("CIS 210 Data Structures (Lakeshore Community College): the file CIS 210 syllabus.pdf")
                  && ack.TextBody.Contains("That is every syllabus we asked for") && !ack.TextBody.Contains("still waiting"), "AA. 4.3 one acknowledgement in the case thread names the course and says nothing is missing", ack.TextBody);
            Check(ack.InReplyTo == $"{key}-aa@test.invalid" && ack.HtmlBody!.Contains("every syllabus we asked for"), "AA. 4.3 the acknowledgement replies to the student's message and has an HTML version");

            // AB. the same file again: nothing is waiting any more
            var sentBeforeAb = gateway.Sent.Count;
            var ab = await processor.ProcessAsync(Msg(tmpA, Subj(xCase), "ab", [Pdf("CIS 210 syllabus.pdf")]), ct);
            Check(ab.Status == ProcessStatus.Processed && gateway.Moves.Last().Destination == "BU-Transfer/98-Human-Review" && gateway.Sent.Count == sentBeforeAb + 1 && (await syllabusRepo.GetByCaseAsync(xCase, ct)).Single().Status == "received"
                  && gateway.Sent.Last().TextBody.Contains("We could not use \"CIS 210 syllabus.pdf\": a copy of this file was already received") && gateway.Sent.Last().TextBody.Contains("not the old one"),
                "AB. 4.3 a repeated file after everything arrived goes to a person, changes no request, and the student is told the file was already received", ab.Detail);

            // AC. one file, one course waiting, no code in the name: attached by elimination, and the acknowledgement says so
            var yCase = y.Result.CaseId!;
            var ac = await processor.ProcessAsync(Msg(tmpB, Subj(yCase), "ac", [Pdf("my_notes.pdf")]), ct);
            var acReq = (await syllabusRepo.GetByCaseAsync(yCase, ct)).Single();
            Check(ac.Status == ProcessStatus.Processed && acReq.Status == "received" && gateway.Sent.Last().TextBody.Contains("the only one still missing") && gateway.Moves.Last().Destination == "BU-Transfer/04-Matching",
                "AC. 4.3 the only file for the only waiting course is attached even without a code in its name (and the student is told)", ac.Detail);

            // AE. a link in a signature is not a syllabus: it is a question, which the status agent will answer
            var ae = await processor.ProcessAsync(Msg(tmpA, Subj(xCase), "ae", body: "Thanks!\n--\nAlex Student https://example.test/profile"), ct);
            Check(ae.Status == ProcessStatus.Processed && ae.Decision.Rule == "R9" && ae.Detail.Contains("question answered with the status update"), "AE. 4.3 a plain link with no course code stays a question (R9), not a syllabus: it is answered with the status update", ae.Detail);

            // G. an approved decision that maps to a BU-ONLY course cannot stand (Group C)
            var lake = analyzer.LakeshoreId!;
            await conn.ExecuteAsync(@"INSERT dbo.equivalency_official (institution_id, code_normalised, credits, bu_course, bu_credits, approved_by, scope, status)
                                      VALUES (@lake, 'CIS 350', 4, 'CAS CS 320', 4, 'test', 'reusable', 'active')", new { lake });
            try
            {
                var grp = await Submit(tmpC, "lookup-groupc", Pdf("lakeshore_groupc.pdf"));
                var gRow = (await courseRepo.GetForMatchingAsync(grp.Result.CaseId!, ct)).Single();
                Check(gRow.Status == "AWAITING_SYLLABUS" && gRow.MatchSource == "official-blocked" && gRow.ProgramFlagsJson!.Contains("BuOnlyCourse") && gRow.ProgramFlagsJson.Contains("Block"),
                    "G. 4.1 + 3.4 an approved decision mapping to CS 320 (BU only) is blocked: back to a Maybe with the reason, and its syllabus is requested for the evaluator", gRow.Status + " / " + gRow.MatchSource);

                // AD. 4.3 two files that name no course: both kept, neither guessed, the student is asked to rename them; then a link next to the code
                var gCase = grp.Result.CaseId!;
                var sentBeforeAd = gateway.Sent.Count;
                var ad = await processor.ProcessAsync(Msg(tmpC, Subj(gCase), "ad", [Pdf("scan1.pdf"), Pdf("scan2.pdf")]), ct);
                var adAck = gateway.Sent.Last();
                Check(ad.Status == ProcessStatus.Processed && gateway.Moves.Last().Destination == "BU-Transfer/03-Awaiting-Syllabus" && (await syllabusRepo.GetByCaseAsync(gCase, ct)).Single().Status == "requested"
                      && await conn.QuerySingleAsync<int>("SELECT COUNT(*) FROM dbo.documents WHERE case_id = @gCase AND kind = 'unassigned'", new { gCase }) == 2,
                    "AD. 4.3 two files that fit no course are stored as unassigned; the request stays open; the email stays in 03-Awaiting-Syllabus", ad.Detail);
                Check(gateway.Sent.Count == sentBeforeAd + 1 && adAck.TextBody.Contains("We could not tell which course these belong to") && adAck.TextBody.Contains("scan1.pdf") && adAck.TextBody.Contains("scan2.pdf")
                      && adAck.TextBody.Contains("We are still waiting for") && adAck.TextBody.Contains("CIS 350") && adAck.TextBody.Contains("name each file with the course code"),
                    "AD. 4.3 the acknowledgement lists the unmatched files, asks for the code in the name, and still lists CIS 350 as missing", adAck.TextBody);
                var link = "https://catalog.lakeshore.test/courses/cis350";
                var af = await processor.ProcessAsync(Msg(tmpC, Subj(gCase), "af", body: $"Hi, I could not find the PDF.\nCIS 350 course page: {link}\nThanks"), ct);
                var afReq = (await syllabusRepo.GetByCaseAsync(gCase, ct)).Single();
                Check(af.Decision.Rule == "R4" && afReq.Status == "received" && await conn.QuerySingleAsync<string?>("SELECT source_url FROM dbo.syllabus_requests WHERE request_id = @id", new { id = afReq.RequestId }) == link
                      && gateway.Moves.Last().Destination == "BU-Transfer/04-Matching" && (await cases.FindAsync(gCase, ct))!.Status == "READY_FOR_EVALUATOR"
                      && (await new MatchRepository(factory).GetByCaseAsync(gCase, ct)).Single().Source == "link",
                    "AF. 4.3 a link next to the course code completes the request (the link is stored; nothing is fetched); a person must read the page, so the recommendation is NeedsReview", af.Detail);
            }
            finally { await conn.ExecuteAsync("DELETE FROM dbo.equivalency_official WHERE institution_id = @lake AND code_normalised = 'CIS 350'", new { lake }); }

            // RA-RG. 4.4 reminders at day 5 and 10, escalation at day 14, driven by a moved clock; only this test's case is looked at
            var dCase = (await Submit(tmpD, "reminders", Pdf("lakeshore_case.pdf"))).Result.CaseId!;
            var onlyD = new[] { dCase };
            async Task<ReminderRun> Remind(double days) =>
                await new SyllabusReminders(syllabusRepo, cases, identities, rulesRepo, templates, guarded, new OffsetTimeProvider(TimeSpan.FromDays(days)), NullLogger<SyllabusReminders>.Instance).RunAsync(onlyD, ct);
            async Task<int> Level() => await conn.QuerySingleAsync<int>("SELECT MAX(reminders_sent) FROM dbo.syllabus_requests WHERE case_id = @dCase", new { dCase });
            Check((await cases.FindAsync(dCase, ct))!.Status == "AWAITING_SYLLABUS", "RA. 4.4 the test case is waiting for a syllabus");

            var sentBeforeR = gateway.Sent.Count;
            var r4 = await Remind(4);
            Check(r4.Reminded == 0 && r4.Escalated == 0 && gateway.Sent.Count == sentBeforeR && await Level() == 0, "RA. 4.4 day 4: nothing is sent yet");

            var r5 = await Remind(5.5);
            var rem1 = gateway.Sent.Last();
            Check(r5.Reminded == 1 && gateway.Sent.Count == sentBeforeR + 1 && rem1.To == tmpD && rem1.Subject == (await cases.FindAsync(dCase, ct))!.ThreadSubject && await Level() == 1,
                "RB. 4.4 day 5: one reminder in the case thread", r5.Summary);
            Check(rem1.TextBody.Contains("This is a reminder for case " + dCase) && rem1.TextBody.Contains("CIS 210 Data Structures (Lakeshore Community College)") && !rem1.TextBody.Contains("final")
                  && rem1.TextBody.Contains("5 days ago") && rem1.HtmlBody!.Contains("CIS 210"), "RB. 4.4 it names what is missing and the days waited; the first one is not 'final'", rem1.TextBody);

            var again5 = await Remind(6);
            Check(again5.Reminded == 0 && gateway.Sent.Count == sentBeforeR + 1, "RC. 4.4 day 6: no second copy of the same reminder");

            var r10 = await Remind(10.5);
            var rem2 = gateway.Sent.Last();
            Check(r10.Reminded == 1 && gateway.Sent.Count == sentBeforeR + 2 && await Level() == 2 && rem2.TextBody.Contains("final reminder") && rem2.TextBody.Contains("will contact you"),
                "RD. 4.4 day 10: the second reminder says it is the final one and that a person will follow up", r10.Summary);

            var sentBeforeEsc = gateway.Sent.Count;
            var r15 = await Remind(15);
            Check(r15.Escalated == 1 && r15.Reminded == 0 && (await cases.FindAsync(dCase, ct))!.Status == "HUMAN_REVIEW" && gateway.Sent.Count == sentBeforeEsc && await Level() == 3,
                "RE. 4.4 day 14+: the case goes to a person (HUMAN_REVIEW), and the student is not emailed again", r15.Summary);
            var r30 = await Remind(30);
            Check(r30.Reminded == 0 && r30.Escalated == 0 && gateway.Sent.Count == sentBeforeEsc, "RF. 4.4 later runs do nothing more for that case");

            // RG. a student who replies after the escalation still gets the syllabus attached and the case moves on
            var lateReply = await processor.ProcessAsync(Msg(tmpD, Subj(dCase), "rg", [Pdf("CIS 210.pdf")]), ct);
            Check(lateReply.Decision.Rule == "R4" && (await syllabusRepo.GetByCaseAsync(dCase, ct)).Single().Status == "received" && (await cases.FindAsync(dCase, ct))!.Status == "READY_FOR_EVALUATOR",
                "RG. 4.4 + 4.3 a late reply after escalation is still accepted and the case moves on", lateReply.Detail);
            var r40 = await Remind(40);
            Check(r40.Reminded == 0 && r40.Escalated == 0, "RH. 4.4 a received syllabus is never reminded about");

            // SA-SC. the student sent someone else's transcript, is told, and replies with the right one (the real case BU-TC-2026-0006)
            var wrong = await Submit(tmpE, "wrong-first", Pdf("someone_else.pdf"));
            var eCase = wrong.Result.CaseId!;
            Check(wrong.Status == "HUMAN_REVIEW", "SA. 4.3 the wrong person's transcript holds the case (HUMAN_REVIEW)");
            var sentBeforeS = gateway.Sent.Count;
            var again2 = await processor.ProcessAsync(Msg(tmpE, Subj(eCase), "wrong2", [Pdf("someone_else_again.pdf")]), ct);
            Check(again2.Decision.Rule == "R4" && (await cases.FindAsync(eCase, ct))!.Status == "HUMAN_REVIEW" && gateway.Moves.Last().Destination == "BU-Transfer/98-Human-Review"
                  && gateway.Sent.Count == sentBeforeS + 1 && gateway.Sent.Last().TextBody.Contains("does not match the name"),
                "SB. 4.3 a second wrong file keeps the case with a person and tells the student again", again2.Detail);
            var fix = await processor.ProcessAsync(Msg(tmpE, Subj(eCase), "fix", [Pdf("my_own_transcript.pdf")]), ct);
            var eDocs = await conn.QueryAsync<(string File, string? Status)>("SELECT file_name AS [File], content_status AS Status FROM dbo.documents WHERE case_id = @eCase AND status = 'stored'", new { eCase });
            Check(fix.Decision.Rule == "R4" && eDocs.Single(d => d.File == "my_own_transcript.pdf").Status == "verified"
                  && eDocs.Where(d => d.File.StartsWith("someone_else")).All(d => d.Status == "superseded"),
                "SC. 4.3 the corrected transcript verifies and the wrong ones are marked superseded (kept on file)", fix.Detail);
            var eStatus = (await cases.FindAsync(eCase, ct))!.Status;
            Check(eStatus != "HUMAN_REVIEW" && gateway.Moves.Last().Destination != "BU-Transfer/98-Human-Review" && (await courseRepo.GetByCaseAsync(eCase, ct)).Count == 1,
                "SC. 4.3 the hold is released: the case goes on and the corrected transcript's course is saved (nothing was kept from the wrong ones)", eStatus + " / " + gateway.Moves.Last().Destination);

            // MA-MD. Phase 5 offline: a real student syllabus PDF, the real BU syllabi in Azure SQL, a canned model answer; the cache serves the second student
            static string? Root()
            {
                foreach (var start in new[] { AppContext.BaseDirectory, Directory.GetCurrentDirectory() })
                    for (var d = new DirectoryInfo(start); d is not null; d = d.Parent)
                        if (File.Exists(Path.Combine(d.FullName, "TransferAgent.slnx"))) return d.FullName;
                return null;
            }
            var syllabusFile = Path.Combine(Root() ?? ".", "data", "synthetic", "student_syllabi", "CIS 210.pdf");
            if (File.Exists(syllabusFile) && await conn.QuerySingleAsync<int>("SELECT COUNT(*) FROM dbo.bu_syllabi WHERE course_code = 'CAS CS 112' AND is_current = 1") == 1)
            {
                var syllabusBytes = await File.ReadAllBytesAsync(syllabusFile);
                var studentText = (await TransferAgent.Agents.Documents.PdfTextExtractor.ExtractAsync(syllabusBytes)).Text;
                var canned = new CannedMatcher(studentText);
                var matchRepo = new MatchRepository(factory);
                var stage2 = new MatchingStage(courseRepo, syllabusRepo, documents, new LocalFileStore(storage), new BuSyllabusRepository(factory), equivalencies, rulesRepo, matchRepo, cases, canned, NullLogger<MatchingStage>.Instance);

                // two students, each with a Lakeshore CIS 210 in a new case: reuse tmpG (case y was already closed), so use fresh submissions
                var mc1 = (await Submit(tmpF, "match-1", Pdf("lakeshore_case.pdf"))).Result.CaseId!;
                var sent0 = gateway.Sent.Count;
                var mr1 = await processor.ProcessAsync(Msg(tmpF, Subj(mc1), "ma", [new MailAttachment("CIS 210.pdf", "application/pdf", syllabusBytes)]), ct);
                // the processor's own stage used the no-model matcher, which must not have been needed: the PDF is readable, so it WAS asked and failed; run ours
                var rowsAfter = await courseRepo.GetForMatchingAsync(mc1, ct);
                var run1 = await stage2.RunForCaseAsync(mc1, ct);
                var rec1 = (await matchRepo.GetByCaseAsync(mc1, ct)).SingleOrDefault();
                Check(rec1 is not null && rec1.Kind == "Equivalent" && rec1.BuCourse == "CAS CS 112" && rec1.Source == "ai" && canned.Calls == 1,
                    "MA. 5.x a readable syllabus: candidates found in the real BU syllabi, one model call, an Equivalent recommendation to CAS CS 112 with its evidence stored", run1.Summary + " / " + rowsAfter.Single(r => r.Code == "CIS 210").Status + " / " + mr1.Detail);
                Check((await courseRepo.GetForMatchingAsync(mc1, ct)).Single(r => r.Code == "CIS 210").Status == "MATCH_PROPOSED" && (await cases.FindAsync(mc1, ct))!.Status == "READY_FOR_EVALUATOR",
                    "MA. 5.x the course is MATCH_PROPOSED and the case READY_FOR_EVALUATOR");
                Check(rec1!.DecisionJson.Contains("verified_overlap") && rec1.CandidatesJson!.Contains("CAS CS 112") && !rec1.CandidatesJson.Contains("CAS CS 320"),
                    "MA. 5.x the stored decision carries the verified evidence and the list of BU courses offered (never a BU-only course)");

                // the same syllabus from a second student: served from the cache, no second model call (task 5.6)
                var mc2 = (await Submit(tmpG, "match-2", Pdf("lakeshore_case.pdf"))).Result.CaseId!;
                await processor.ProcessAsync(Msg(tmpG, Subj(mc2), "mb", [new MailAttachment("CIS 210.pdf", "application/pdf", syllabusBytes)]), ct);
                await courseRepo.SetStatusAsync((await courseRepo.GetForMatchingAsync(mc2, ct)).Single(r => r.Code == "CIS 210").CourseId, "SYLLABUS_RECEIVED", ct);   // undo the processor's attempt, as a restart would
                var run2 = await stage2.RunForCaseAsync(mc2, ct);
                var rec2 = (await matchRepo.GetByCaseAsync(mc2, ct)).Single();
                Check(canned.Calls == 1 && rec2.Source == "cache" && rec2.Kind == "Equivalent" && rec2.BuCourse == "CAS CS 112",
                    "MB. 5.6 the same syllabus again (another student): the stored answer is reused, no model call, same recommendation", run2.Summary);

                // PA-PG. Phase 6 (6.1, 6.2, 6.7): the evaluator packet for mcase1, whose recommendation is Equivalent to CAS CS 112
                var evalEmail = $"{key}-evaluator@test.invalid";
                await conn.ExecuteAsync("UPDATE dbo.evaluators SET active = 0 WHERE department = 'Computer Science'");   // restored at the end
                await conn.ExecuteAsync("INSERT dbo.evaluators (department, name, email) VALUES ('Computer Science', 'Dr. Test Evaluator', @e)", new { e = evalEmail });
                var packetStage = new PacketStage(courseRepo, matchRepo, syllabusRepo, documents, new LocalFileStore(storage), new BuSyllabusRepository(factory), new CatalogRepository(factory), new InfoAnswerRepository(factory),
                    packetRepo, identities, cases, equivalencies, templates, guarded, options, decisionOptions, NullLogger<PacketStage>.Instance);
                lateDispatcher.Inner = packetStage;
                await courseRepo.SetStatusAsync((await courseRepo.GetForMatchingAsync(mc1, ct)).Single(r => r.Code == "CIS 210").CourseId, "MATCH_PROPOSED", ct);   // as after matching
                await cases.SetStatusAsync(mc1, "READY_FOR_EVALUATOR", ct);
                var sentBeforePacket = gateway.Sent.Count;
                var pr = await packetStage.RunForCaseAsync(mc1, ct);
                var packetMail = gateway.Sent.Last();
                var packets1 = await packetRepo.GetByCaseAsync(mc1, ct);
                Check(pr.Packets == 1 && pr.Courses == 1 && gateway.Sent.Count == sentBeforePacket + 1 && packetMail.To == evalEmail && packets1.Count == 1 && packets1[0] is { Version: 1, Status: "open", Department: "Computer Science" },
                    "PA. 6.1 one packet, to the evaluator of the department that owns CAS CS 112, version 1 and open", pr.Summary);
                var tokenInSubject = System.Text.RegularExpressions.Regex.Match(packetMail.Subject, @"\[(DEC-[^\]]+)\]").Groups[1].Value;
                Check(packetMail.Subject.StartsWith($"[{mc1}][DEC-") && packetMail.Subject.Contains("Fay Testf") && packetMail.Subject.Contains("Computer Science") && !packetMail.Subject.Contains('\n'),
                    "PA. 6.1 the subject carries the case tag, the signed token, the student and the department", packetMail.Subject);
                Check(packetMail.TextBody.Contains("Dear Dr. Test Evaluator") && packetMail.TextBody.Contains("C1: CIS 210 Data Structures") && packetMail.TextBody.Contains("RECOMMENDATION: EQUIVALENT to CAS CS 112")
                      && packetMail.TextBody.Contains("Closest BU courses:") && packetMail.TextBody.Contains("CAS CS 112 Introduction to Computer Science 2 (4 credits)") && packetMail.TextBody.Contains("verified overlap(s)")
                      && packetMail.TextBody.Contains("every one is only a recommendation"),
                    "PA. 6.1 the packet names the course, the recommendation, the closest BU courses with their evidence counts, and says it is only a recommendation", packetMail.TextBody);
                Check(packetMail.TextBody.Contains("Side by side (CAS CS 112)") && packetMail.TextBody.Contains("Student syllabus: \"") && packetMail.TextBody.Contains("BU syllabus:      \"")
                      && packetMail.TextBody.Contains("official BU syllabus (Fall 2026, v1.0)") && packetMail.TextBody.Contains("Student syllabus: attached as CIS 210.pdf"),
                    "PA. 6.7 quoted evidence is shown side by side, with the origin of the BU text (official BU syllabus, term, version) and where the student's syllabus is", packetMail.TextBody);
                Check(packetMail.Attachments!.Any(a => a.FileName == "CIS 210.pdf" && a.Content.SequenceEqual(syllabusBytes)) && packetMail.Attachments!.Any(a => a.FileName == "CAS_CS_112_Syllabus.pdf" && a.Content.Length > 10_000)
                      && packetMail.Attachments!.Select(a => a.FileName).Distinct().Count() == packetMail.Attachments!.Count,
                    "PA. 6.7 both syllabi are attached: the student's file exactly as received and the official BU PDF (each once)");
                Check(packetMail.TextBody.Contains("C1: APPROVE CAS CS 112") && packetMail.TextBody.Contains("C1: ELECTIVE <credits>") && packetMail.TextBody.Contains("mailto:") && packetMail.TextBody.Contains("C1%3A%20APPROVE%20CAS%20CS%20112")
                      && packetMail.TextBody.Contains(Uri.EscapeDataString(packetMail.Subject)),
                    "PA. 6.1 how to answer is explained, and the ready-made reply link has the subject (with the token) and the line C1: APPROVE CAS CS 112");
                Check(packetMail.HtmlBody!.Contains("<table") && packetMail.HtmlBody.Contains("The same topics in both syllabi") && packetMail.HtmlBody.Contains("Your decision for C1") && packetMail.HtmlBody.Contains("AI recommendation") && packetMail.HtmlBody.Contains("&amp;body="),
                    "PA. 6.1 the HTML version has the tables and a correctly escaped reply link");
                Check((await courseRepo.GetForMatchingAsync(mc1, ct)).Single(r => r.Code == "CIS 210").Status == "WITH_EVALUATOR" && (await cases.FindAsync(mc1, ct))!.Status == "WITH_EVALUATOR"
                      && (await packetRepo.GetItemsAsync(packets1[0].PacketId, ct)).Single() is { ItemNo: 1 },
                    "PB. 6.1 the course is WITH_EVALUATOR, the case is WITH_EVALUATOR, and the packet item C1 points at the course");

                var verifier = new DecisionVerifier(packetRepo, decisionOptions);
                var hmacKey = decisionOptions.Value.Key();
                Check(await verifier.VerifyAsync(tokenInSubject, evalEmail, ct) && await verifier.VerifyAsync(tokenInSubject, evalEmail.ToUpperInvariant(), ct),
                    "PC. 6.2 the token verifies for the evaluator it was sent to (any letter case)");
                Check(!await verifier.VerifyAsync(tokenInSubject, tmpF, ct) && !await verifier.VerifyAsync(tokenInSubject, "someone.else@test.invalid", ct),
                    "PC. 6.2 the same token from any other address is rejected (a forwarded packet)");
                var forged = tokenInSubject[..^1] + (tokenInSubject[^1] == '0' ? '1' : '0');
                Check(!await verifier.VerifyAsync(forged, evalEmail, ct) && !await verifier.VerifyAsync(tokenInSubject.Replace("DEC-" + packets1[0].PacketId + ".", "DEC-" + (packets1[0].PacketId + 1) + "."), evalEmail, ct) && !await verifier.VerifyAsync("DEC-abc", evalEmail, ct) && !await verifier.VerifyAsync(null, evalEmail, ct),
                    "PC. 6.2 a changed signature, a changed packet number, garbage and no token are all rejected");
                Check(DecisionToken.Verify(hmacKey, tokenInSubject, mcWrongCase(mc1), evalEmail) == TokenCheck.BadSignature, "PC. 6.2 the token does not verify for a different case");

                // route a reply: valid token from the evaluator -> R3 (the decision parser is the next task, so it is left unclaimed); forged or stranger -> R3b quarantine
                var okReply = await processor.ProcessAsync(Msg(evalEmail, $"Re: {packetMail.Subject}", "pe1", body: "C1: APPROVE CAS CS 112"), ct);
                Check(okReply.Decision.Rule == "R3" && okReply.Status == ProcessStatus.Processed, "PD. 6.2 a reply with the valid token from the evaluator is recognised (R3) and read", okReply.Decision.Rule + " " + okReply.Status + " " + okReply.Detail);
                var forgedReply = await processor.ProcessAsync(Msg(evalEmail, $"Re: [{mc1}][{forged}] Decision needed", "pe2", body: "C1: APPROVE CAS CS 112"), ct);
                Check(forgedReply.Decision.Rule == "R3b" && forgedReply.Status == ProcessStatus.Processed && gateway.Moves.Last().Destination == "BU-Transfer/99-Quarantine",
                    "PD. 6.2 + 6.6 the evaluator's own address with a forged token is quarantined (R3b)", forgedReply.Decision.Rule);
                var strangerReply = await processor.ProcessAsync(Msg(tmpF, $"Re: {packetMail.Subject}", "pe3", body: "C1: APPROVE CAS CS 112"), ct);
                Check(strangerReply.Decision.Rule == "R3b" && gateway.Moves.Last().Destination == "BU-Transfer/99-Quarantine", "PD. 6.2 + 6.6 a real token sent by a student (not an evaluator) is quarantined (R3b)", strangerReply.Decision.Rule);

                // a newer packet makes the older token invalid
                await courseRepo.SetStatusAsync((await courseRepo.GetForMatchingAsync(mc1, ct)).Single(r => r.Code == "CIS 210").CourseId, "MATCH_PROPOSED", ct);
                await cases.SetStatusAsync(mc1, "READY_FOR_EVALUATOR", ct);
                await packetStage.RunForCaseAsync(mc1, ct);
                var packets2 = await packetRepo.GetByCaseAsync(mc1, ct);
                var newToken = System.Text.RegularExpressions.Regex.Match(gateway.Sent.Last().Subject, @"\[(DEC-[^\]]+)\]").Groups[1].Value;
                var packet2Subject = gateway.Sent.Last().Subject;
                Check(packets2.Count == 2 && packets2[0].Status == "superseded" && packets2[1] is { Version: 2, Status: "open" } && await verifier.VerifyAsync(tokenInSubject, evalEmail, ct) && await verifier.VerifyAsync(newToken, evalEmail, ct),
                    "PE. 6.2 a second packet makes the first one superseded; both tokens are still genuine (they are signed)");
                var sentBeforeOld = gateway.Sent.Count;
                var proposedBeforeOld = conn.QuerySingle<int>("SELECT COUNT(*) FROM dbo.evaluator_decisions WHERE status = 'proposed'");
                var oldReply = await processor.ProcessAsync(Msg(evalEmail, $"Re: {packetMail.Subject}", "pe4", body: "C1: ELECTIVE 4"), ct);
                Check(oldReply.Decision.Rule == "R3" && oldReply.Status == ProcessStatus.Processed && gateway.Moves.Last().Destination == "BU-Transfer/90-Evaluator-Replies" && gateway.Sent.Count == sentBeforeOld + 1
                      && gateway.Sent.Last().TextBody.Contains("replaced by a newer one") && conn.QuerySingle<int>("SELECT COUNT(*) FROM dbo.evaluator_decisions WHERE status = 'proposed'") == proposedBeforeOld,
                    "PE. 6.2 a genuine reply to the replaced packet is not quarantined: the evaluator is told it was replaced and nothing changes", oldReply.Detail);

                // no evaluator for the department: nothing is sent, the courses wait, a warning is the result
                await courseRepo.SetStatusAsync((await courseRepo.GetForMatchingAsync(mc1, ct)).Single(r => r.Code == "CIS 210").CourseId, "MATCH_PROPOSED", ct);
                await cases.SetStatusAsync(mc1, "READY_FOR_EVALUATOR", ct);
                await conn.ExecuteAsync("UPDATE dbo.evaluators SET active = 0 WHERE email = @e", new { e = evalEmail });
                var sentBeforeNone = gateway.Sent.Count;
                var noEval = await packetStage.RunForCaseAsync(mc1, ct);
                Check(noEval.Packets == 0 && gateway.Sent.Count == sentBeforeNone && noEval.Summary.Contains("no active evaluator") && (await courseRepo.GetForMatchingAsync(mc1, ct)).Single(r => r.Code == "CIS 210").Status == "MATCH_PROPOSED",
                    "PF. 6.1 with no active evaluator for the department nothing is sent and the course keeps waiting", noEval.Summary);
                await conn.ExecuteAsync("UPDATE dbo.evaluators SET active = 1 WHERE email = @e", new { e = evalEmail });

                // PG-PO. Phase 6 (6.3, 6.5): the evaluator answers the open packet (version 2) of mcase1
                await courseRepo.SetStatusAsync((await courseRepo.GetForMatchingAsync(mc1, ct)).Single(r => r.Code == "CIS 210").CourseId, "WITH_EVALUATOR", ct);
                await cases.SetStatusAsync(mc1, "WITH_EVALUATOR", ct);
                var decRepo = new DecisionRepository(factory);
                async Task<ProcessResult> Reply(string suffix, string body) => await processor.ProcessAsync(Msg(evalEmail, "Re: " + packet2Subject, suffix, body: body), ct);
                var p2Id = packets2[1].PacketId;

                var sentBeforeRead = gateway.Sent.Count;
                var pg = await Reply("pg", "C1: APPROVE CAS CS 112\n\nOn Mon, 2 Nov 2026 the system wrote:\n> C1: ELECTIVE 4\n> C9: DENY");
                var readBack = gateway.Sent.Last();
                Check(pg.Status == ProcessStatus.Processed && gateway.Moves.Last().Destination == "BU-Transfer/90-Evaluator-Replies" && gateway.Sent.Count == sentBeforeRead + 1 && readBack.To == evalEmail,
                    "PG. 6.3 a reply is read, saved as a PROPOSAL, filed in 90-Evaluator-Replies, and read back to the evaluator", pg.Detail);
                Check(readBack.Subject == "Re: " + packet2Subject && readBack.TextBody.Contains("Here is what we understood") && readBack.TextBody.Contains("C1: CIS 210 Data Structures -> APPROVE CAS CS 112 (4 BU credits)")
                      && readBack.TextBody.Contains("Reply CONFIRM to make this final") && readBack.TextBody.Contains("Nothing is final until you confirm") && !readBack.TextBody.Contains("ELECTIVE") && !readBack.TextBody.Contains("C9"),
                    "PG. 6.5 the read-back lists exactly what was understood (quoted text of the packet is ignored) and asks for CONFIRM", readBack.TextBody);
                Check((await decRepo.GetAsync(p2Id, "proposed", ct)).Single() is { Action: "Approve", BuCourse: "CAS CS 112", Source: "regex" } && (await decRepo.GetAsync(p2Id, "confirmed", ct)).Count == 0
                      && (await courseRepo.GetForMatchingAsync(mc1, ct)).Single(r => r.Code == "CIS 210").Status == "WITH_EVALUATOR",
                    "PG. 6.5 nothing is final yet: the course is still WITH_EVALUATOR and the decision is only proposed");

                // a correction replaces the line; bad lines are explained and change nothing
                await Reply("ph1", "C1: ELECTIVE 4");
                Check((await decRepo.GetAsync(p2Id, "proposed", ct)).Single() is { Action: "Elective", Credits: 4m } && gateway.Sent.Last().TextBody.Contains("ELECTIVE credit, 4 credits, no BU equivalent"),
                    "PH. 6.3 a corrected line replaces the earlier proposal (the older one is superseded) and is read back");
                await Reply("ph2", "C9: APPROVE CAS CS 112\nC1: APPROVE CAS CS 320\nC1: ELECTIVE 9\nC1: APPROVE CAS XX 999\nC1: MAYBE later");
                var bad = gateway.Sent.Last().TextBody;
                Check(bad.Contains("there is no C9 in this packet") && bad.Contains("CAS CS 320 can only be taken at BU") && bad.Contains("9 elective credits is more than the 4 BU credits") && bad.Contains("\"CAS XX 999\" is not a BU course")
                      && bad.Contains("Could not read: \"C1: MAYBE later\"") && (await decRepo.GetAsync(p2Id, "proposed", ct)).Single().Action == "Elective",
                    "PH. 6.3 wrong lines (no such item, a BU-only course, too many credits, an unknown course, an unknown word) are explained and change nothing", bad);

                // free text: the interpreter reads it, and the read-back says so
                await Reply("pi", "Looks fine to me, go ahead with 112.");
                Check((await decRepo.GetAsync(p2Id, "proposed", ct)).Single() is { Action: "Approve", BuCourse: "CAS CS 112", Source: "llm" } && gateway.Sent.Last().TextBody.Contains("We read your reply as free text"),
                    "PI. 6.3 a free-text reply is interpreted, marked as such, and read back for confirmation");
                var sentBeforeJunk = gateway.Sent.Count;
                await Reply("pi2", "Thanks, will think about it.");
                Check(gateway.Sent.Count == sentBeforeJunk + 1 && gateway.Sent.Last().TextBody.Contains("We could not find a decision in your reply") && gateway.Sent.Last().TextBody.Contains("C1: CIS 210 Data Structures -> APPROVE CAS CS 112")
                      && (await decRepo.GetAsync(p2Id, "proposed", ct)).Single().Action == "Approve",
                    "PI. 6.3 a reply with no decision is told so, shows the proposal that still stands, and changes nothing");

                // CONFIRM makes it final
                var sentBeforeConfirm = gateway.Sent.Count;
                var timesBeforeApproval = conn.QuerySingle<int>("SELECT COUNT(*) FROM dbo.equivalency_official");
                var pj = await Reply("pj", "CONFIRM");
                var finalMail = gateway.Sent.Last();
                Check(pj.Status == ProcessStatus.Processed && gateway.Moves.Last().Destination == "BU-Transfer/07-Ready-to-Post" && gateway.Sent.Count == sentBeforeConfirm + 2,
                    "PJ. 6.5 only CONFIRM moves the case on: the reply goes to 07-Ready-to-Post (this case has nothing else open); the evaluator gets the recorded note and the student a status update", pj.Detail);
                var finalRow = (await courseRepo.GetForMatchingAsync(mc1, ct)).Single(r => r.Code == "CIS 210");
                Check(finalRow is { Status: "APPROVED", BuCourse: "CAS CS 112", MatchSource: "evaluator" } && (await cases.FindAsync(mc1, ct))!.Status == "READY_TO_POST"
                      && (await decRepo.GetAsync(p2Id, "confirmed", ct)).Count == 1 && (await packetRepo.GetAsync(p2Id, ct))!.Status == "decided",
                    "PJ. 6.5 the course is APPROVED as CAS CS 112, the case READY_TO_POST, the decision confirmed and the packet decided");
                Check(finalMail.TextBody.Contains("These decisions are now recorded") && finalMail.TextBody.Contains("C1: CIS 210 Data Structures -> APPROVE CAS CS 112") && finalMail.TextBody.Contains("standing BU decision")
                      && finalMail.TextBody.Contains("Credit Evaluation staff will post the credit"), "PJ. 6.5 the evaluator gets a final note that says what was recorded and what happens next", finalMail.TextBody);
                Check(conn.QuerySingle<int>("SELECT COUNT(*) FROM dbo.equivalency_official") == timesBeforeApproval + 1
                      && conn.QuerySingle<int>("SELECT COUNT(*) FROM dbo.equivalency_official WHERE code_normalised = 'CIS 210' AND bu_course = 'CAS CS 112' AND credits = 4 AND approved_by = @e AND scope = 'reusable' AND status = 'active'", new { e = evalEmail }) == 1,
                    "PK. 6.5 the approval is stored as a reusable BU decision for that school, course and credits");

                // the payoff: another student with the same course is matched at once, no syllabus is requested, nobody is asked
                var sentBeforeReuse = gateway.Sent.Count;
                var reuse = await Submit(tmpE, "reuse", Pdf("lakeshore_case.pdf"));
                var reuseRows = await courseRepo.GetForMatchingAsync(reuse.Result.CaseId!, ct);
                Check(reuseRows.All(r => r.Status == "MATCHED") && reuseRows.Single(r => r.Code == "CIS 210").BuCourse == "CAS CS 112" && gateway.Sent.Count == sentBeforeReuse + 2 && (await cases.FindAsync(reuse.Result.CaseId!, ct))!.Status == "READY_TO_POST" && gateway.Moves.Last().Destination == "BU-Transfer/07-Ready-to-Post",
                    "PK. 6.5 + 4.1 the next student with CIS 210 gets CAS CS 112 applied automatically: no syllabus request, no evaluator, case READY_TO_POST; they get the receipt and the status update (and the email is filed in 07)", string.Join(", ", reuseRows.Select(r => r.Code + "=" + r.Status)));

                // the standing decision is removed again so the later scenarios (which need CIS 210 to be undecided) are not changed by it
                await conn.ExecuteAsync("DELETE FROM dbo.equivalency_official WHERE approved_by = @e", new { e = evalEmail });

                // a decided packet accepts no further replies (a replayed CONFIRM is quarantined)
                var replay = await Reply("pl", "CONFIRM");
                Check(replay.Decision.Rule == "R3" && replay.Status == ProcessStatus.Processed && gateway.Sent.Last().TextBody.Contains("already confirmed") && (await courseRepo.GetForMatchingAsync(mc1, ct)).Single(r => r.Code == "CIS 210").Status == "APPROVED",
                    "PL. 6.2 a replayed CONFIRM on a decided packet is answered ('already confirmed') and changes nothing", replay.Detail);

                // INFO: the question goes to the student; DENY: no credit. Each on a case of its own.
                async Task<(string Subject, int PacketId)> Dispatch(string caseId)
                {
                    await courseRepo.SetStatusAsync((await courseRepo.GetForMatchingAsync(caseId, ct)).Single(r => r.Code == "CIS 210").CourseId, "MATCH_PROPOSED", ct);
                    await cases.SetStatusAsync(caseId, "READY_FOR_EVALUATOR", ct);
                    await packetStage.RunForCaseAsync(caseId, ct);
                    return (gateway.Sent.Last().Subject, (await packetRepo.GetByCaseAsync(caseId, ct)).Last().PacketId);
                }
                var info = await Dispatch(mc2);
                await processor.ProcessAsync(Msg(evalEmail, "Re: " + info.Subject, "pm1", body: "C1: INFO Does the course include a laboratory?"), ct);
                var sentBeforeInfo = gateway.Sent.Count;
                var infoConfirm = await processor.ProcessAsync(Msg(evalEmail, "Re: " + info.Subject, "pm2", body: "confirm"), ct);
                var question = gateway.Sent.First(x => x.To == tmpG && x.TextBody.Contains("has a question about"));
                Check(question.TextBody.Contains("Does the course include a laboratory?") && question.TextBody.Contains("CIS 210") && question.Subject == (await cases.FindAsync(mc2, ct))!.ThreadSubject
                      && (await courseRepo.GetForMatchingAsync(mc2, ct)).Single(r => r.Code == "CIS 210").Status == "INFO_REQUESTED" && (await cases.FindAsync(mc2, ct))!.Status == "AWAITING_STUDENT"
                      && gateway.Moves.Last().Destination == "BU-Transfer/06-Decision-Received",
                    "PM. 6.5 INFO: the evaluator's question is sent to the student in the case thread, the course is INFO_REQUESTED, the case AWAITING_STUDENT", infoConfirm.Detail);

                // PM2. the student answers the question in a plain text reply (no attachment, so the router calls it a question about the case)
                await conn.ExecuteAsync("UPDATE dbo.evaluators SET active = 1 WHERE email = @e", new { e = evalEmail });
                var sentBeforeAnswer = gateway.Sent.Count;
                var answer = await processor.ProcessAsync(Msg(tmpG, Subj(mc2), "pm3", body: "Yes, the course has a 3 hour laboratory every week.\n\n> Does the course include a laboratory?"), ct);
                var answerMails = gateway.Sent.Skip(sentBeforeAnswer).ToList();
                var thanks = answerMails.FirstOrDefault(x => x.To == tmpG);
                var v2 = answerMails.FirstOrDefault(x => x.To == evalEmail);
                Check(answer.Decision.Rule == "R9" && answer.Status == ProcessStatus.Processed && gateway.Moves.Last().Destination == "BU-Transfer/05-With-Evaluator"
                      && thanks is not null && thanks.TextBody.Contains("passed your answer about CIS 210") && thanks.Subject == (await cases.FindAsync(mc2, ct))!.ThreadSubject
                      && (await courseRepo.GetForMatchingAsync(mc2, ct)).Single(r => r.Code == "CIS 210").Status == "WITH_EVALUATOR" && (await cases.FindAsync(mc2, ct))!.Status == "WITH_EVALUATOR",
                    "PM2. 6.5 the student's text answer to an INFO question is accepted (not left as an unhandled question): thanked, and the course goes back to the evaluator", answer.Detail);
                Check(v2 is not null && v2.Subject.Contains("[DEC-") && v2.TextBody.Contains("The student answered your question: \"Yes, the course has a 3 hour laboratory every week.\"") && !v2.TextBody.Contains("Does the course include a laboratory?\"")
                      && (await packetRepo.GetByCaseAsync(mc2, ct)).Count == 2 && (await packetRepo.GetByCaseAsync(mc2, ct)).Count(x => x.Status == "open") == 1,
                    "PM2. 6.1 a NEW packet (older ones superseded) shows the evaluator the student's answer, and not the quoted question", v2?.TextBody);
                await processor.ProcessAsync(Msg(evalEmail, "Re: " + v2!.Subject, "pm4", body: "C1: APPROVE CAS CS 112"), ct);
                await processor.ProcessAsync(Msg(evalEmail, "Re: " + v2.Subject, "pm5", body: "CONFIRM"), ct);
                Check((await courseRepo.GetForMatchingAsync(mc2, ct)).Single(r => r.Code == "CIS 210").Status == "APPROVED" && (await cases.FindAsync(mc2, ct))!.Status == "READY_TO_POST",
                    "PM2. 6.5 after the answer the evaluator decides, and the case reaches READY_TO_POST");
                await conn.ExecuteAsync("DELETE FROM dbo.equivalency_official WHERE approved_by LIKE 'intaketest-%'");

                var mcDeny = (await Submit(tmpH, "deny-case", Pdf("lakeshore_case.pdf"))).Result.CaseId!;
                await processor.ProcessAsync(Msg(tmpH, Subj(mcDeny), "mdn", [new MailAttachment("CIS 210.pdf", "application/pdf", syllabusBytes)]), ct);
                await courseRepo.SetStatusAsync((await courseRepo.GetForMatchingAsync(mcDeny, ct)).Single(r => r.Code == "CIS 210").CourseId, "SYLLABUS_RECEIVED", ct);
                await stage2.RunForCaseAsync(mcDeny, ct);
                var deny = await Dispatch(mcDeny);
                await processor.ProcessAsync(Msg(evalEmail, "Re: " + deny.Subject, "pn1", body: "C1: DENY  reason: no laboratory component"), ct);
                Check(gateway.Sent.Last().TextBody.Contains("NO CREDIT (reason: no laboratory component)"), "PN. 6.3 DENY with a reason is read back");
                await processor.ProcessAsync(Msg(evalEmail, "Re: " + deny.Subject, "pn2", body: "Confirm."), ct);
                Check((await courseRepo.GetForMatchingAsync(mcDeny, ct)).Single(r => r.Code == "CIS 210").Status == "DENIED" && (await cases.FindAsync(mcDeny, ct))!.Status == "READY_TO_POST"
                      && conn.QuerySingle<int>("SELECT COUNT(*) FROM dbo.equivalency_official WHERE approved_by = @e", new { e = evalEmail }) == 0,
                    "PN. 6.5 a confirmed DENY: the course is DENIED, nothing is stored as a reusable decision");

                // QA-QJ. more cases of the evaluator loop: a packet with two courses, two evaluators, two departments, and replies that must not work
                var cs12Bytes = await File.ReadAllBytesAsync(Path.Combine(Root() ?? ".", "data", "synthetic", "student_syllabi", "CS 12.pdf"));
                var bioBytes = await File.ReadAllBytesAsync(Path.Combine(Root() ?? ".", "data", "synthetic", "student_syllabi", "BIOL 220.pdf"));
                async Task<ProcessResult> Say(string from, string subject, string suffix, string body) => await processor.ProcessAsync(Msg(from, "Re: " + subject, suffix, body: body), ct);
                async Task Receive(string caseId, string student, string suffix, params (string Name, byte[] Bytes)[] syllabi)
                {
                    await processor.ProcessAsync(Msg(student, Subj(caseId), suffix, syllabi.Select(f => new MailAttachment(f.Name, "application/pdf", f.Bytes)).ToList()), ct);   // the processor's own matching has no model and fails
                    foreach (var r in (await courseRepo.GetForMatchingAsync(caseId, ct)).Where(r => syllabi.Any(f => f.Name.StartsWith(r.Code!))))
                        await courseRepo.SetStatusAsync(r.CourseId, "SYLLABUS_RECEIVED", ct);
                    await conn.ExecuteAsync("DELETE FROM dbo.match_cache");
                    await stage2.RunForCaseAsync(caseId, ct);
                }
                string Status(string caseId, string code) => courseRepo.GetForMatchingAsync(caseId, ct).Result.Single(r => r.Code == code).Status;

                // one packet with two courses; a CONFIRM before anything is proposed; a partial confirm; the rest later
                var qa = (await Submit(tmpA, "multi", Pdf("lakeshore_case.pdf"), Pdf("harbor_case.pdf"))).Result.CaseId!;
                await Receive(qa, tmpA, "qa1", ("CIS 210.pdf", syllabusBytes), ("CS 12.pdf", cs12Bytes));
                await packetStage.RunForCaseAsync(qa, ct);
                var multi = gateway.Sent.Last();
                var multiSubject = multi.Subject;
                Check(multi.To == evalEmail && multi.Subject.Contains("(2 courses)") && multi.TextBody.Contains("2 courses are waiting") && multi.TextBody.IndexOf("C1: CIS 210 Data Structures") is var i1 and >= 0 && multi.TextBody.IndexOf("C2: CS 12 Introduction to Programming") is var i2 and >= 0 && i1 < i2
                      && multi.TextBody.Contains("ELECTIVE (no close BU course)") && multi.TextBody.Contains("2.66 BU credits"),
                    "QA. 6.1 two courses from two transcripts go in ONE packet, in a stable order (the Lakeshore course is C1, the Harbor one C2)", multi.Subject);
                await Say(evalEmail, multiSubject, "qa2", "CONFIRM");
                Check(gateway.Sent.Last().TextBody.Contains("There is nothing waiting for confirmation.") && gateway.Sent.Last().TextBody.Contains("C1: CIS 210") && gateway.Sent.Last().TextBody.Contains("C2: CS 12") && Status(qa, "CIS 210") == "WITH_EVALUATOR",
                    "QB. 6.5 CONFIRM before anything was proposed changes nothing and says what is still waiting");
                await Say(evalEmail, multiSubject, "qa3", "C1: APPROVE CAS CS 112");
                Check(gateway.Sent.Last().TextBody.Contains("Still waiting for your decision on:") && gateway.Sent.Last().TextBody.Contains("C2: CS 12 Introduction to Programming"), "QB. 6.5 the read-back also lists the course that has no decision yet");
                var partial = await Say(evalEmail, multiSubject, "qa4", "CONFIRM");
                var qaPacket = (await packetRepo.GetByCaseAsync(qa, ct)).Last();
                Check(Status(qa, "CIS 210") == "APPROVED" && Status(qa, "CS 12") == "WITH_EVALUATOR" && (await cases.FindAsync(qa, ct))!.Status == "DECISION_RECEIVED" && gateway.Moves.Last().Destination == "BU-Transfer/06-Decision-Received"
                      && (await packetRepo.GetAsync(qaPacket.PacketId, ct))!.Status == "open" && gateway.Sent.Last().TextBody.Contains("Still waiting for your decision on:") && gateway.Sent.Last().TextBody.Contains("C2: CS 12"),
                    "QC. 6.5 a partial CONFIRM applies C1 only: C2 stays WITH_EVALUATOR, the case is DECISION_RECEIVED (06), the packet stays open, and the final note lists what is still waiting", partial.Detail);
                await Say(evalEmail, multiSubject, "qa5", "C2: ELECTIVE");
                Check(gateway.Sent.Last().TextBody.Contains("ELECTIVE credit, 2.66 credits, no BU equivalent"), "QC. 6.3 ELECTIVE with no number means the credits the course earns (2.66 for the quarter course)");
                await Say(evalEmail, multiSubject, "qa6", "confirm");
                Check(Status(qa, "CS 12") == "ELECTIVE" && (await cases.FindAsync(qa, ct))!.Status == "READY_TO_POST" && gateway.Moves.Last().Destination == "BU-Transfer/07-Ready-to-Post" && (await packetRepo.GetAsync(qaPacket.PacketId, ct))!.Status == "decided",
                    "QC. 6.5 the second CONFIRM completes the case: READY_TO_POST (07) and the packet is decided");

                // two evaluators in one department: the first confirmed decision wins, the second is told
                var evalEmail2 = $"{key}-evaluator2@test.invalid";
                await conn.ExecuteAsync("INSERT dbo.evaluators (department, name, email) VALUES ('Computer Science', 'Dr. Second Evaluator', @e)", new { e = evalEmail2 });
                var qd = (await Submit(tmpB, "two-eval", Pdf("lakeshore_case.pdf"))).Result.CaseId!;
                await Receive(qd, tmpB, "qd1", ("CIS 210.pdf", syllabusBytes));
                await conn.ExecuteAsync("DELETE FROM dbo.equivalency_official WHERE approved_by LIKE 'intaketest-%'");   // the approval of QA must not apply here
                await packetStage.RunForCaseAsync(qd, ct);
                var twoMails = gateway.Sent.TakeLast(2).ToList();
                var token1 = System.Text.RegularExpressions.Regex.Match(twoMails.Single(x => x.To == evalEmail).Subject, @"DEC-[^\]]+").Value;
                var token2 = System.Text.RegularExpressions.Regex.Match(twoMails.Single(x => x.To == evalEmail2).Subject, @"DEC-[^\]]+").Value;
                Check(twoMails.Select(x => x.To).OrderBy(x => x).SequenceEqual(new[] { evalEmail, evalEmail2 }.OrderBy(x => x)) && token1 != token2 && (await packetRepo.GetByCaseAsync(qd, ct)).Count == 2,
                    "QD. 6.1 every active evaluator of the department gets their own packet with their own token");
                var swap = await Say(evalEmail2, twoMails.Single(x => x.To == evalEmail).Subject, "qd2", "C1: DENY reason: not mine");
                Check(swap.Decision.Rule == "R3b" && gateway.Moves.Last().Destination == "BU-Transfer/99-Quarantine", "QE. 6.2 an evaluator using the OTHER evaluator's token is quarantined (the token is bound to its recipient)", swap.Decision.Rule);
                await Say(evalEmail, twoMails.Single(x => x.To == evalEmail).Subject, "qd3", "C1: APPROVE CAS CS 112");
                await Say(evalEmail, twoMails.Single(x => x.To == evalEmail).Subject, "qd4", "CONFIRM");
                await Say(evalEmail2, twoMails.Single(x => x.To == evalEmail2).Subject, "qd5", "C1: DENY reason: no laboratory");
                await Say(evalEmail2, twoMails.Single(x => x.To == evalEmail2).Subject, "qd6", "CONFIRM");
                Check(Status(qd, "CIS 210") == "APPROVED" && gateway.Sent.Last().To == evalEmail2 && gateway.Sent.Last().TextBody.Contains("was already decided by someone else") && (await cases.FindAsync(qd, ct))!.Status == "READY_TO_POST"
                      && conn.QuerySingle<int>("SELECT COUNT(*) FROM dbo.evaluator_decisions WHERE status = 'confirmed' AND packet_id IN (SELECT packet_id FROM dbo.evaluator_packets WHERE case_id = @qd)", new { qd }) == 2,
                    "QF. 6.5 the second evaluator's later decision is recorded but not applied: the course stays APPROVED, and the second evaluator is told", gateway.Sent.Last().TextBody);
                await conn.ExecuteAsync("DELETE FROM dbo.evaluators WHERE email = @e", new { e = evalEmail2 });

                // two departments: the case is ready only when BOTH have confirmed
                await conn.ExecuteAsync("DELETE FROM dbo.equivalency_official WHERE approved_by LIKE 'intaketest-%'");
                // a fresh Computer Science evaluator for the rest of the run: the earlier address has used up its 30 emails an hour
                var evalC = $"{key}-evaluator-c@test.invalid";
                await conn.ExecuteAsync("UPDATE dbo.evaluators SET active = 0 WHERE department = 'Computer Science'");
                await conn.ExecuteAsync("INSERT dbo.evaluators (department, name, email) VALUES ('Computer Science', 'Dr. Third Evaluator', @e)", new { e = evalC });
                var bioEmail = $"{key}-evaluator-bio@test.invalid";
                await conn.ExecuteAsync("UPDATE dbo.evaluators SET active = 0 WHERE department = 'Biology'");   // restored at the end
                await conn.ExecuteAsync("INSERT dbo.evaluators (department, name, email) VALUES ('Biology', 'Dr. Bio Evaluator', @e)", new { e = bioEmail });
                var qg = (await Submit(tmpC, "multi-dept", Pdf("lakeshore_bio.pdf"))).Result.CaseId!;
                await Receive(qg, tmpC, "qg1", ("CIS 210.pdf", syllabusBytes), ("BIOL 220.pdf", bioBytes));
                await packetStage.RunForCaseAsync(qg, ct);
                var deptMails = gateway.Sent.TakeLast(2).ToList();
                var csMail = deptMails.SingleOrDefault(x => x.To == evalC);
                var bioMail = deptMails.SingleOrDefault(x => x.To == bioEmail);
                Check(csMail is not null && bioMail is not null && csMail.Subject.Contains("Computer Science") && bioMail.Subject.Contains("Biology") && csMail.TextBody.Contains("CIS 210") && !csMail.TextBody.Contains("BIOL 220") && bioMail.TextBody.Contains("BIOL 220") && !bioMail.TextBody.Contains("CIS 210")
                      && bioMail.TextBody.Contains("APPROVE CAS BI 108"),
                    "QG. 6.1 courses go to the department that owns the BU course: CIS 210 to Computer Science, BIOL 220 to Biology, each in its own packet", string.Join(" / ", deptMails.Select(x => x.To + " " + x.Subject)));
                await Say(evalC, csMail!.Subject, "qg2", "C1: APPROVE CAS CS 112");
                await Say(evalC, csMail.Subject, "qg3", "CONFIRM");
                Check(Status(qg, "CIS 210") == "APPROVED" && Status(qg, "BIOL 220") == "WITH_EVALUATOR" && (await cases.FindAsync(qg, ct))!.Status == "DECISION_RECEIVED" && gateway.Moves.Last().Destination == "BU-Transfer/06-Decision-Received",
                    "QH. 6.5 when only one department has confirmed, the case is NOT ready: DECISION_RECEIVED while Biology is still deciding");
                await Say(bioEmail, bioMail!.Subject, "qg4", "C1: APPROVE CAS BI 108");
                await Say(bioEmail, bioMail.Subject, "qg5", "CONFIRM");
                Check(Status(qg, "BIOL 220") == "APPROVED" && (await cases.FindAsync(qg, ct))!.Status == "READY_TO_POST" && gateway.Moves.Last().Destination == "BU-Transfer/07-Ready-to-Post",
                    "QH. 6.5 once Biology confirms too, the case is READY_TO_POST");

                // replies that must not work
                var late = await Say(evalC, csMail.Subject, "qg6", "C1: APPROVE CAS CS 111");
                Check(late.Decision.Rule == "R3" && late.Status == ProcessStatus.Processed && gateway.Moves.Last().Destination == "BU-Transfer/90-Evaluator-Replies" && gateway.Sent.Last().TextBody.Contains("already confirmed"),
                    "QI. 6.2 a genuine late reply to a decided packet is answered, not applied", late.Detail);
                Check(Status(qg, "CIS 210") == "APPROVED" && (await courseRepo.GetForMatchingAsync(qg, ct)).Single(r => r.Code == "CIS 210").BuCourse == "CAS CS 112", "QI. 6.2 and the decision that was already confirmed did not change");
                var attachmentOnly = await processor.ProcessAsync(Msg(evalC, "Re: " + deptMails[0].Subject, "qg7", [Pdf("something.pdf")], body: ""), ct);
                Check(attachmentOnly.Decision.Rule == "R3" && attachmentOnly.Status == ProcessStatus.Processed && gateway.Sent.Last().TextBody.Contains("already confirmed") && Status(qg, "CIS 210") == "APPROVED",
                    "QJ. 6.2 an evaluator mail with an attachment to a decided packet is answered the same way and changes nothing", attachmentOnly.Detail);
                await conn.ExecuteAsync("DELETE FROM dbo.equivalency_official WHERE approved_by LIKE 'intaketest-%'");   // later scenarios need CIS 210 to be undecided

                // QK-QL. INFO answered with a file; an answer with nothing in it; a question when nobody waits for an answer
                var qk = (await Submit(tmpA, "info-file", Pdf("lakeshore_case.pdf"))).Result.CaseId!;
                await Receive(qk, tmpA, "qk1", ("CIS 210.pdf", syllabusBytes));
                await packetStage.RunForCaseAsync(qk, ct);
                var qkSubject = gateway.Sent.Last().Subject;
                await Say(evalC, qkSubject, "qk2", "C1: INFO Please send the laboratory manual");
                await Say(evalC, qkSubject, "qk3", "confirm");
                Check(Status(qk, "CIS 210") == "INFO_REQUESTED", "QK. 6.5 INFO on a second case: the course waits for the student");
                var emptyAnswer = await processor.ProcessAsync(Msg(tmpA, Subj(qk), "qk4", body: "\n> Please send the laboratory manual"), ct);
                Check(Status(qk, "CIS 210") == "INFO_REQUESTED" && emptyAnswer.Status == ProcessStatus.Processed && gateway.Moves.Last().Destination == "BU-Transfer/98-Human-Review",
                    "QK. 6.5 a reply that contains only the quoted question is not an answer: nothing changes and a person looks at it", emptyAnswer.Detail);
                var sentBeforeFile = gateway.Sent.Count;
                var fileAnswer = await processor.ProcessAsync(Msg(tmpA, Subj(qk), "qk5", [new MailAttachment("lab manual.pdf", "application/pdf", Bytes("lab manual", 9000))], body: "Here is the lab manual."), ct);
                var fileMails = gateway.Sent.Skip(sentBeforeFile).ToList();
                var withFile = fileMails.FirstOrDefault(x => x.To == evalC);
                Check(fileAnswer.Status == ProcessStatus.Processed && Status(qk, "CIS 210") == "WITH_EVALUATOR" && withFile is not null && withFile.Attachments!.Any(a => a.FileName == "lab manual.pdf") && withFile.TextBody.Contains("Here is the lab manual.")
                      && fileMails.Any(x => x.To == tmpA && x.TextBody.Contains("passed your answer")),
                    "QK. 6.5 an answer with a file: the file is kept as the answer (not reviewed as a new transcript) and goes to the evaluator attached to the new packet", fileAnswer.Detail);
                var sentBeforeQuestion = gateway.Sent.Count;
                var noOne = await processor.ProcessAsync(Msg(tmpA, Subj(qa), "ql1", body: "How long will this take?"), ct);
                var asked = gateway.Sent.Skip(sentBeforeQuestion).SingleOrDefault();
                Check(noOne.Status == ProcessStatus.Processed && noOne.Decision.Rule == "R9" && asked is not null && asked.To == tmpA && asked.TextBody.Contains("Here is where your transfer credit stands") && asked.TextBody.Contains("All 5 courses decided")
                      && gateway.Moves.Last().Destination == "BU-Transfer/07-Ready-to-Post",
                    "QL. 7.1 a student's question about their case is answered with the status update, even when nothing changed, and filed by the case status", noOne.Detail);

                // ST. 7.1 the status update the student received while the cases above went through
                string Thread(string caseId) => cases.FindAsync(caseId, ct).Result!.ThreadSubject;
                var firstDecision = gateway.Sent.First(x => x.To == tmpA && x.TextBody.Contains("A BU faculty member has made a decision") && x.TextBody.Contains(qa));
                Check(firstDecision.TextBody.Contains("4 of 5 courses decided") && firstDecision.TextBody.Contains("Secured so far: 16 BU credits") && firstDecision.TextBody.Contains("CIS 210 Data Structures (Lakeshore Community College) -> CAS CS 112 Introduction to Computer Science 2, 4 credits")
                      && firstDecision.TextBody.Contains("Still in review") && firstDecision.TextBody.Contains("CS 12 Introduction to Programming: with a BU faculty member") && firstDecision.TextBody.Contains("Deadline to finish all transfers:")
                      && firstDecision.TextBody.Contains("do not earn BU Hub units") && firstDecision.TextBody.Contains("not an official degree audit") && firstDecision.Subject == Thread(qa),
                    "ST. 7.1 after a partial CONFIRM the student gets a status update: 4 of 5 decided, credit secured, what is still with the faculty, the deadline and the Hub note, in the case thread", firstDecision.TextBody);
                var lastDecision = gateway.Sent.Last(x => x.To == tmpA && x.TextBody.Contains("A BU faculty member has made a decision") && x.TextBody.Contains(qa));
                Check(lastDecision.TextBody.Contains("All 5 courses decided") && lastDecision.TextBody.Contains("Secured so far: 18.66 BU credits") && lastDecision.TextBody.Contains("CS 12 Introduction to Programming (Harbor College) -> elective credit, 2.66 credits") && !lastDecision.TextBody.Contains("Still in review"),
                    "ST. 7.1 after the last CONFIRM: all 5 decided, 18.66 credits (the quarter course as 2.66 elective credit), nothing left in review");
                Check(lastDecision.TextBody.Contains("CAS CS 320, CAS CS 332, CAS CS 350 must be taken at BU") && lastDecision.TextBody.Contains("CAS CS 112 Introduction to Computer Science 2 (Core (Group A)): satisfied by transfer credit"),
                    "ST. 7.1 the degree block shows which requirement CIS 210 satisfies and which courses must be taken at BU");
                var sentBeforeSame = gateway.Sent.Count;
                var repeatNews = await statusStage.SendAsync(qa, "decision", false, ct);
                Check(!repeatNews.Sent && repeatNews.Summary.Contains("already has this news") && gateway.Sent.Count == sentBeforeSame, "ST. 7.1 the same news is never sent twice");
                Check(!gateway.Sent.Any(x => x.To == tmpA && x.TextBody.Contains("question about CIS 210") && x.TextBody.Contains("Secured so far")), "ST. 7.1 an INFO question goes to the student on its own, without a status update next to it");

                // SP. 7.2 the posting-ready list, for this test's cases only
                var staffEmail = $"{key}-staff@test.invalid";
                await conn.ExecuteAsync("UPDATE dbo.rule_settings SET value = @v WHERE setting_key = 'staff.posting_email'", new { v = staffEmail });
                var ours = new[] { qa, qd };
                var preview = await postingStage.RunAsync(force: true, preview: true, ct: ct, onlyCases: ours);
                var csvLines = preview.Csv!.Split("\r\n", StringSplitOptions.RemoveEmptyEntries);
                Check(preview.Cases == 2 && preview.Rows == 9 && csvLines.Length == 10 && csvLines[0] == "bu_id,student_name,case_id,transfer_school,transfer_course,transfer_title,term,transfer_credits,bu_course,bu_title,bu_credits_awarded,grade,approved_by,decision_date,decision_source",
                    "SP. 7.2 the posting list has one row per course that earns credit (5 + 4), with the agreed columns", string.Join(" | ", csvLines.Take(3)));
                Check(csvLines.Any(l => l.Contains(",CIS 210,Data Structures,") && l.Contains(",CAS CS 112,") && l.Contains(",4.00,T,") && l.Contains(evalEmail) && l.EndsWith("evaluator decision"))
                      && csvLines.Any(l => l.Contains(",CS 12,") && l.Contains(",ELECTIVE,") && l.Contains(",2.66,T,")) && csvLines.Any(l => l.Contains(",MATH 151,") && l.Contains(",CAS MA 123,") && l.Contains(",T,") && l.Contains("standing BU decision")),
                    "SP. 7.2 an approval names the evaluator, an elective says ELECTIVE with its credits, a course matched by an earlier BU decision says so, and every grade is T", preview.Csv);
                Check(ours.All(c => cases.FindAsync(c, ct).Result!.Status == "READY_TO_POST"), "SP. 7.2 a preview changes nothing");
                var sentBeforeList = gateway.Sent.Count;
                var list = await postingStage.RunAsync(force: true, preview: false, ct: ct, onlyCases: ours);
                var listMail = gateway.Sent.Last();
                Check(list.Cases == 2 && list.Rows == 9 && gateway.Sent.Count == sentBeforeList + 1 && listMail.To == staffEmail && listMail.Subject == "Posting-ready transfer credit: 9 courses for 2 cases"
                      && listMail.TextBody.Contains("POSTED " + qa) && listMail.Attachments!.Single() is { FileName: var csvName, ContentType: "text/csv" } && csvName.EndsWith(".csv")
                      && System.Text.Encoding.UTF8.GetString(listMail.Attachments![0].Content).Contains("CAS CS 112"),
                    "SP. 7.2 one email to the staff address with the CSV attached, naming each case and how to answer (POSTED <case id>)", listMail.Subject);
                Check(ours.All(c => cases.FindAsync(c, ct).Result!.Status == "POSTING_SENT") && conn.QuerySingle<int>("SELECT COUNT(*) FROM dbo.posting_items WHERE case_id IN @ours", new { ours }) == 9,
                    "SP. 7.2 the cases are marked POSTING_SENT and every posted course is recorded, so nothing is listed twice");
                Check((await postingStage.RunAsync(force: true, preview: false, ct: ct, onlyCases: ours)).Summary.Contains("nothing is waiting") && !(await postingStage.RunAsync(force: false, preview: false, ct: ct, onlyCases: [qg])).Summary.Contains("sent to"),
                    "SP. 7.2 a second run finds nothing new, and the automatic run does not send another list within the day");

                // CL. 7.3 closing
                var sentBeforeClose = gateway.Sent.Count;
                var closeReply = await processor.ProcessAsync(Msg(staffEmail, "Re: " + listMail.Subject, "cl1", body: $"POSTED {qa}\nposted {qd}\nPOSTED BU-TC-2026-9999\n\n> POSTED {qg}"), ct);
                Check(closeReply.Decision.Rule == "R11" && closeReply.Status == ProcessStatus.Processed && gateway.Moves.Last().Destination == "BU-Transfer/08-Closed"
                      && cases.FindAsync(qa, ct).Result!.Status == "CLOSED" && cases.FindAsync(qd, ct).Result!.Status == "CLOSED" && cases.FindAsync(qg, ct).Result!.Status == "READY_TO_POST"
                      && closeReply.Detail.Contains("no such case"),
                    "CL. 7.3 POSTED lines from staff close those cases (quoted text and unknown cases are ignored) and the reply is filed in 08-Closed", closeReply.Detail);
                var closedMail = gateway.Sent.Skip(sentBeforeClose).First(x => x.To == tmpA);
                Check(gateway.Sent.Count == sentBeforeClose + 2 && closedMail.TextBody.Contains($"Your transfer credit case {qa} is complete.") && closedMail.TextBody.Contains("Posted to your record: 18.66 BU credits") && closedMail.Subject == Thread(qa)
                      && closedMail.TextBody.Contains("CIS 210 Data Structures (Lakeshore Community College) -> CAS CS 112"),
                    "CL. 7.3 each student gets a closing email in their case thread with what was posted", closedMail.TextBody);
                var forgedClose = await processor.ProcessAsync(Msg(tmpC, "POSTED " + qg, "cl2", body: $"POSTED {qg}"), ct);
                var evaluatorClose = await processor.ProcessAsync(Msg(evalC, "Re: " + listMail.Subject, "cl3", body: $"POSTED {qg}"), ct);
                Check(forgedClose.Decision.Rule == "R11b" && evaluatorClose.Decision.Rule == "R11b" && gateway.Moves.Last().Destination == "BU-Transfer/99-Quarantine" && cases.FindAsync(qg, ct).Result!.Status == "READY_TO_POST",
                    "CL. 7.3 POSTED from a student or an evaluator is quarantined (R11b): only the staff address can close a case", forgedClose.Decision.Rule + " " + evaluatorClose.Decision.Rule);
                var notReady = await processor.ProcessAsync(Msg(staffEmail, "Re: " + listMail.Subject, "cl4", body: $"POSTED {qk}"), ct);
                Check(notReady.Detail.Contains("not waiting to be posted") && cases.FindAsync(qk, ct).Result!.Status != "CLOSED", "CL. 7.3 POSTED for a case that is not ready is refused with a reason and changes nothing", notReady.Detail);
                var posted2 = await processor.ProcessAsync(Msg(staffEmail, "Re: " + listMail.Subject, "cl5", body: $"POSTED {qa}"), ct);
                Check(posted2.Detail.Contains("not waiting to be posted (status CLOSED)"), "CL. 7.3 a repeated POSTED does nothing and sends nothing", posted2.Detail);

                // a case where every course is denied has nothing to post: it closes at once
                var qm = (await Submit(tmpC, "all-denied", Pdf("lakeshore_groupc.pdf"))).Result.CaseId!;
                await Receive(qm, tmpC, "qm1", ("CIS 350.pdf", syllabusBytes));
                await packetStage.RunForCaseAsync(qm, ct);
                var qmSubject = gateway.Sent.Last().Subject;
                await Say(evalC, qmSubject, "qm2", "C1: DENY reason: the course is not equivalent to a BU course");
                var sentBeforeDeny = gateway.Sent.Count;
                await Say(evalC, qmSubject, "qm3", "CONFIRM");
                var denyStatus = gateway.Sent.Skip(sentBeforeDeny).First(x => x.To == tmpC);
                Check(cases.FindAsync(qm, ct).Result!.Status == "READY_TO_POST" && denyStatus.TextBody.Contains("Not accepted") && denyStatus.TextBody.Contains("did not approve credit (the course is not equivalent to a BU course)") && !denyStatus.TextBody.Contains("Secured so far"),
                    "ST. 7.1 a denied course is shown under 'Not accepted' with the evaluator's reason", denyStatus.TextBody);
                var sentBeforeAuto = gateway.Sent.Count;
                var auto = await postingStage.RunAsync(force: true, preview: false, ct: ct, onlyCases: [qm]);
                var autoClosed = gateway.Sent.Skip(sentBeforeAuto).SingleOrDefault();
                Check(cases.FindAsync(qm, ct).Result!.Status == "CLOSED" && auto.Summary.Contains("closed") && autoClosed is not null && autoClosed.To == tmpC && autoClosed.TextBody.Contains("is complete") && autoClosed.TextBody.Contains("Not accepted") && !autoClosed.TextBody.Contains("Posted to your record"),
                    "CL. 7.3 a case with nothing to post (everything denied) is closed at once, the student is told, and no list goes to staff", auto.Summary);
                await conn.ExecuteAsync("UPDATE dbo.rule_settings SET value = @v WHERE setting_key = 'staff.posting_email'", new { v = staffBefore });

                // the checks run on every use: a model that names a BU-only course, or invents a quote, cannot get through
                canned.Mode = "bad";
                var mc3 = (await Submit(tmpH, "match-3", Pdf("lakeshore_case.pdf"))).Result.CaseId!;
                await conn.ExecuteAsync("DELETE FROM dbo.match_cache");   // the processor's own run must not find an earlier answer
                await processor.ProcessAsync(Msg(tmpH, Subj(mc3), "mc", [new MailAttachment("CIS 210.pdf", "application/pdf", syllabusBytes)]), ct);
                await courseRepo.SetStatusAsync((await courseRepo.GetForMatchingAsync(mc3, ct)).Single(r => r.Code == "CIS 210").CourseId, "SYLLABUS_RECEIVED", ct);
                await stage2.RunForCaseAsync(mc3, ct);
                var rec3 = (await matchRepo.GetByCaseAsync(mc3, ct)).Single();
                Check(rec3.Kind == "Elective" && rec3.BuCourse is null && rec3.Confidence == "Low" && rec3.DecisionJson.Contains("was not offered"),
                    "MC. 5.4 a model answer that names a BU-only course and invents its quotes is downgraded to a Low-confidence elective", rec3.Kind + " " + rec3.BuCourse);

                // a failing model leaves the course waiting, and the sweep picks it up later
                canned.Mode = "down";
                var mc4 = (await Submit(tmpI, "match-4", Pdf("lakeshore_case.pdf"))).Result.CaseId!;
                await conn.ExecuteAsync("DELETE FROM dbo.match_cache");   // the processor's own run must not find an earlier answer
                await processor.ProcessAsync(Msg(tmpI, Subj(mc4), "md", [new MailAttachment("CIS 210.pdf", "application/pdf", syllabusBytes)]), ct);
                await courseRepo.SetStatusAsync((await courseRepo.GetForMatchingAsync(mc4, ct)).Single(r => r.Code == "CIS 210").CourseId, "SYLLABUS_RECEIVED", ct);
                var run4 = await stage2.RunForCaseAsync(mc4, ct);
                Check((await courseRepo.GetForMatchingAsync(mc4, ct)).Single(r => r.Code == "CIS 210").Status == "SYLLABUS_RECEIVED" && (await matchRepo.GetByCaseAsync(mc4, ct)).Count == 0 && run4.Matched == 0,
                    "MD. 5.x when the model is down the course stays SYLLABUS_RECEIVED with no recommendation, to be retried by the sweep", run4.Summary + " / status " + (await courseRepo.GetForMatchingAsync(mc4, ct)).Single(r => r.Code == "CIS 210").Status + " / records " + (await matchRepo.GetByCaseAsync(mc4, ct)).Count);
                canned.Mode = "good";
                var sweep = await stage2.RunPendingAsync(ct, [mc4]);
                Check(sweep.Contains(mc4) && (await matchRepo.GetByCaseAsync(mc4, ct)).Count == 1, "MD. 5.x the sweep finds it and makes the recommendation once the model is back", sweep);
                await conn.ExecuteAsync("DELETE FROM dbo.match_cache");
            }
            else Console.WriteLine("SKIP  MA-MD: the BU syllabi are not loaded or student_syllabi/CIS 210.pdf is missing (run --load-bu-syllabi first)");

            Console.WriteLine();
            Console.WriteLine("---- the notice about someone else's transcript, as the student receives it ----");
            Console.WriteLine(rr.Issues.TextBody);
            Console.WriteLine("---- the receipt for the second submission (some files skipped) ----");
            Console.WriteLine(receiptM.TextBody);
            Console.WriteLine("---- the refusal email ----");
            Console.WriteLine(gateway.Sent.Single(x => x.TextBody.Contains("could not accept")).TextBody);
            Console.WriteLine("---------------------------------------------------------------------");
        }
        finally
        {
            // also find cases created by a run that crashed before it could record them
            created.AddRange((await conn.QueryAsync<string>("SELECT case_id FROM dbo.cases WHERE student_message_id LIKE @like", new { like = key + "%" })).Except(created));
            await conn.ExecuteAsync("UPDATE dbo.rule_settings SET value = @v WHERE setting_key = 'staff.posting_email'", new { v = staffBefore });
            await conn.ExecuteAsync("DELETE FROM dbo.posting_items WHERE case_id IN @created", new { created = created.DefaultIfEmpty("none").ToArray() });
            await conn.ExecuteAsync("DELETE FROM dbo.posting_batches WHERE recipient LIKE 'intaketest-%'");
            await conn.ExecuteAsync("DELETE FROM dbo.status_notifications WHERE case_id IN @created", new { created = created.DefaultIfEmpty("none").ToArray() });
            await conn.ExecuteAsync("DELETE FROM dbo.info_answers WHERE case_id IN @created", new { created = created.DefaultIfEmpty("none").ToArray() });
            await conn.ExecuteAsync("DELETE FROM dbo.evaluator_decisions WHERE packet_id IN (SELECT packet_id FROM dbo.evaluator_packets WHERE case_id IN @created)", new { created = created.DefaultIfEmpty("none").ToArray() });
            await conn.ExecuteAsync("DELETE FROM dbo.packet_items WHERE packet_id IN (SELECT packet_id FROM dbo.evaluator_packets WHERE case_id IN @created)", new { created = created.DefaultIfEmpty("none").ToArray() });
            await conn.ExecuteAsync("DELETE FROM dbo.evaluator_packets WHERE case_id IN @created", new { created = created.DefaultIfEmpty("none").ToArray() });
            await conn.ExecuteAsync("DELETE FROM dbo.evaluator_decisions WHERE packet_id IN (SELECT packet_id FROM dbo.evaluator_packets WHERE case_id IN @created)", new { created = created.DefaultIfEmpty("none").ToArray() });
            await conn.ExecuteAsync("DELETE FROM dbo.equivalency_official WHERE approved_by LIKE 'intaketest-%'");
            await conn.ExecuteAsync("DELETE FROM dbo.evaluators WHERE email LIKE 'intaketest-%'");
            if (csEvaluatorsBefore.Count > 0) await conn.ExecuteAsync("UPDATE dbo.evaluators SET active = 1 WHERE id IN @ids", new { ids = csEvaluatorsBefore });
            await conn.ExecuteAsync("DELETE FROM dbo.course_matches WHERE case_id IN @created", new { created = created.DefaultIfEmpty("none").ToArray() });
            await conn.ExecuteAsync("DELETE FROM dbo.syllabus_requests WHERE case_id IN @created", new { created = created.DefaultIfEmpty("none").ToArray() });
            await conn.ExecuteAsync("DELETE FROM dbo.reuse_log WHERE case_id IN @created", new { created = created.DefaultIfEmpty("none").ToArray() });
            foreach (var (id, times) in reuseBefore) await conn.ExecuteAsync("UPDATE dbo.equivalency_official SET times_reused = @times WHERE equivalency_id = @id", new { id, times });
            await conn.ExecuteAsync("DELETE FROM dbo.courses WHERE case_id IN @created", new { created = created.DefaultIfEmpty("none").ToArray() });
            await conn.ExecuteAsync("DELETE FROM dbo.documents WHERE message_id LIKE @like OR case_id IN @created", new { like = key + "%", created = created.DefaultIfEmpty("none").ToArray() });
            await conn.ExecuteAsync("DELETE FROM dbo.processed_messages WHERE message_id LIKE @like", new { like = key + "%" });
            await conn.ExecuteAsync("DELETE FROM dbo.outbound_log WHERE subject LIKE @like OR case_id IN @created OR to_address LIKE @like2",
                new { like = "%" + key + "%", created = created.DefaultIfEmpty("none").ToArray(), like2 = key + "%" });
            await conn.ExecuteAsync("DELETE FROM dbo.cases WHERE case_id IN @created", new { created = created.DefaultIfEmpty("none").ToArray() });
            await conn.ExecuteAsync("DELETE FROM dbo.students WHERE bu_id LIKE 'UTEST%'");
            if (counterBefore is null) await conn.ExecuteAsync("DELETE FROM dbo.case_counters WHERE year = @year", new { year });
            else await conn.ExecuteAsync("UPDATE dbo.case_counters SET last_number = @n WHERE year = @year", new { n = counterBefore.Value, year });
            try { Directory.Delete(Path.GetDirectoryName(storageFull)!, true); } catch (IOException) { }
        }

        Console.WriteLine(failures == 0 ? "ALL PASS" : $"{failures} FAILED");
        return failures == 0;
    }
}
