using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using System.Text.RegularExpressions;
using Dapper;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

// End-to-end test of the web sign-in against Azure SQL: the real web host runs inside the test (on a local port) with a recording stand-in for the mailbox, so no email is sent
// and the sign-in codes are read from the recorded messages. Temporary students, cases and courses (.invalid addresses) are removed at the end; admin.emails is put back.
// Run with: --auth-test
public static class AuthTest
{
    private const string Own = "bu.transfer.intake@gmail.com";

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
        var tag = Guid.NewGuid().ToString("N")[..8];
        var ada = (Id: "UTESTAU1", Email: $"{tag}-ada@test.invalid", Case: $"BU-TC-9999-A{tag}");
        var bob = (Id: "UTESTAU2", Email: $"{tag}-bob@test.invalid", Case: $"BU-TC-9999-B{tag}");
        var admin = $"{tag}-admin@test.invalid";
        var adminBefore = await conn.QuerySingleOrDefaultAsync<string>("SELECT value FROM dbo.rule_settings WHERE setting_key = 'admin.emails'") ?? "";
        var port = 8131 + Random.Shared.Next(0, 50);
        var baseUri = new Uri($"http://127.0.0.1:{port}");

        var gateway = new IntakeTest.RecordingGateway();
        var options = Options.Create(new MailOptions { User = Own });
        var guarded = new GuardedMailSender(gateway, new OutboundLogRepository(factory), options, NullLogger<GuardedMailSender>.Instance);
        var rules = new RulesConfigRepository(factory);
        var identities = new IdentityRepository(factory);
        var cases = new CaseRepository(factory);
        var courseRepo = new CourseRepository(factory);
        var packetRepo = new PacketRepository(factory);
        var equivalencies = new EquivalencyRepository(factory, new FormatRepository(factory));
        var logins = new LoginRepository(factory);
        var auth = new AuthService(logins, identities, rules, new EmailTemplateRepository(factory), guarded, Options.Create(new DecisionOptions { HmacKey = "auth-test-key-0123456789abcdefghij" }), TimeProvider.System, NullLogger<AuthService>.Instance);
        var snapshots = new CaseSnapshotLoader(cases, identities, courseRepo, new DecisionRepository(factory), new SyllabusRequestRepository(factory), packetRepo, new MatchRepository(factory), equivalencies);
        var portal = new StudentPortalService(logins, snapshots, new CatalogRepository(factory), identities, options, TimeProvider.System);
        var dashboard = new DashboardService(new DashboardRepository(factory), rules, new MetricsReport(new MetricsRepository(factory), rules), new MetricsRepository(factory), TimeProvider.System);
        var config = new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string, string?> { ["ASPNETCORE_URLS"] = baseUri.ToString() }).Build();
        var host = new StatusWebHost(config, factory, new LoopHealth(), dashboard, auth, portal, NullLogger<StatusWebHost>.Instance);

        var jar = new CookieContainer();
        using var http = new HttpClient(new HttpClientHandler { CookieContainer = jar, UseCookies = true }) { BaseAddress = baseUri };
        using var bare = new HttpClient(new HttpClientHandler { UseCookies = false }) { BaseAddress = baseUri };
        async Task<(HttpStatusCode Status, string Body)> Send(HttpClient c, HttpMethod m, string path, object? body = null, bool portalHeader = true)
        {
            using var req = new HttpRequestMessage(m, path);
            if (portalHeader) req.Headers.Add("X-Requested-With", "bu-portal");
            if (body is not null) req.Content = JsonContent.Create(body);
            using var res = await c.SendAsync(req, ct);
            return (res.StatusCode, await res.Content.ReadAsStringAsync(ct));
        }
        string? LastCode() => gateway.Sent.Count == 0 ? null : Regex.Match(gateway.Sent[^1].TextBody, @"code is (\d{6})").Groups[1].Value;
        async Task<HttpStatusCode> Request(string role, string id) => (await Send(http, HttpMethod.Post, "/BUCreditTransfer/auth/request", new { role, id })).Status;
        async Task<HttpStatusCode> Verify(HttpClient c, string role, string id, string code) => (await Send(c, HttpMethod.Post, "/BUCreditTransfer/auth/verify", new { role, id, code })).Status;

        try
        {
            await conn.ExecuteAsync("UPDATE dbo.rule_settings SET value = @admin WHERE setting_key = 'admin.emails'", new { admin });
            await conn.ExecuteAsync("INSERT dbo.students (bu_id, name, email, program, start_term) VALUES (@aid, 'Ada Tester', @aemail, 'Computer Science', 'Fall 2026'), (@bid, 'Bob Other', @bemail, 'Biology', 'Fall 2026')",
                new { aid = ada.Id, aemail = ada.Email, bid = bob.Id, bemail = bob.Email });
            await conn.ExecuteAsync("INSERT dbo.cases (case_id, bu_id, status, thread_subject) VALUES (@ac, @aid, 'WITH_EVALUATOR', 'auth test'), (@bc, @bid, 'WITH_EVALUATOR', 'auth test')", new { ac = ada.Case, aid = ada.Id, bc = bob.Case, bid = bob.Id });
            async Task<long> Doc(string caseId) => await conn.ExecuteScalarAsync<long>("INSERT dbo.documents (case_id, message_id, file_name, size_bytes, sha256, status) OUTPUT inserted.doc_id VALUES (@caseId, @mid, 'x.pdf', 1, @sha, 'stored')",
                new { caseId, mid = $"{tag}-{caseId}@test.invalid", sha = new string('a', 64) });
            var adaDoc = await Doc(ada.Case); var bobDoc = await Doc(bob.Case);
            async Task Course(string caseId, long doc, int row, string code, string title, string status, decimal? buCredits = null, string? buCourse = null) => await conn.ExecuteAsync(
                @"INSERT dbo.courses (case_id, doc_id, row_no, code, title, status, term, grade, credits_raw, credits_bu, bu_course, rule_outcome)
                  VALUES (@caseId, @doc, @row, @code, @title, @status, 'Fall 2025', 'B', 4, @buCredits, @buCourse, 'eligible')", new { caseId, doc, row, code, title, status, buCredits, buCourse });
            await Course(ada.Case, adaDoc, 1, "CIS 210", "Data Structures", "MATCHED", 4, "CAS CS 112");
            await Course(ada.Case, adaDoc, 2, "BIOL 220", "Cell Biology", "WITH_EVALUATOR");
            await Course(ada.Case, adaDoc, 3, "ENGL 101", "Composition", "AWAITING_SYLLABUS");
            await Course(ada.Case, adaDoc, 4, "ART 100", "Drawing", "DENIED");
            await Course(ada.Case, adaDoc, 5, "MATH 150", "Calculus", "ELECTIVE", 3);
            await Course(bob.Case, bobDoc, 1, "SECRET 999", "Bob's private course", "WITH_EVALUATOR");

            await host.StartAsync(ct);
            for (var i = 0; i < 40; i++) { try { if ((await bare.GetAsync("/health", ct)).IsSuccessStatusCode) break; } catch (HttpRequestException) { } await Task.Delay(250, ct); }

            // ---- the page and what is public
            var page = await Send(bare, HttpMethod.Get, "/BUCreditTransfer");
            Check(page.Status == HttpStatusCode.OK && page.Body.Contains("Boston University") && !page.Body.Contains("Synthetic data only") && !page.Body.Contains("SECRET 999"),
                "W1. the page is served, carries the Boston University header, has no 'synthetic data' banner and holds no data");
            foreach (var path in new[] { "/BUCreditTransfer/dashboard/data", "/BUCreditTransfer/dashboard/metrics", "/BUCreditTransfer/dashboard/list?kind=cases&bucket=all", "/BUCreditTransfer/student/data" })
                Check((await Send(bare, HttpMethod.Get, path)).Status == HttpStatusCode.Unauthorized, $"W2. {path} needs a sign-in");
            Check((await Send(http, HttpMethod.Post, "/BUCreditTransfer/auth/request", new { role = "student", id = ada.Id }, portalHeader: false)).Status == HttpStatusCode.BadRequest, "W3. a sign-in request that does not come from our own page is refused");

            // ---- unknown people get the same answer and no email
            var before = gateway.Sent.Count;
            var unknown = await Request("student", $"{tag}-nobody@test.invalid");
            Check(unknown == HttpStatusCode.OK && gateway.Sent.Count == before, "W4. an unknown student gets the same answer as a known one, and no email is sent");
            Check(await Request("admin", ada.Email) == HttpStatusCode.OK && gateway.Sent.Count == before, "W5. a student's address is not a staff address: no staff code is sent");

            // ---- a student: wrong codes lock a code, a new code works
            Check(await Request("student", ada.Id) == HttpStatusCode.OK && gateway.Sent.Count == before + 1 && gateway.Sent[^1].To == ada.Email && LastCode() is { Length: 6 },
                "W6. a student signing in by BU id gets a six-digit code at the address on record", gateway.Sent.LastOrDefault()?.To);
            var good1 = LastCode()!;
            var wrong = good1 == "000000" ? "111111" : "000000";
            for (var i = 0; i < 5; i++) await Verify(http, "student", ada.Id, wrong);
            Check(await Verify(http, "student", ada.Id, good1) == HttpStatusCode.Unauthorized, "W7. after five wrong tries the code is locked, even the right one no longer works");
            Check(await Request("student", ada.Email) == HttpStatusCode.OK && gateway.Sent[^1].To == ada.Email, "W8. signing in by email address works too, and asks for a fresh code");
            var good2 = LastCode()!;
            Check(await Verify(http, "student", ada.Id, good2) == HttpStatusCode.OK, "W9. the right code signs the student in");
            Check(await Verify(bare, "student", ada.Id, good2) == HttpStatusCode.Unauthorized, "W10. a code works only once");

            var me = JsonDocument.Parse((await Send(http, HttpMethod.Get, "/BUCreditTransfer/auth/me")).Body).RootElement;
            Check(me.GetProperty("role").GetString() == "student" && me.GetProperty("name").GetString() == "Ada Tester", "W11. the session says who is signed in");

            // ---- the student's own courses, and nothing else
            var data = await Send(http, HttpMethod.Get, "/BUCreditTransfer/student/data");
            var json = JsonDocument.Parse(data.Body).RootElement;
            var adaCase = json.GetProperty("cases").EnumerateArray().FirstOrDefault(c => c.GetProperty("caseId").GetString() == ada.Case);
            var courses = adaCase.ValueKind == JsonValueKind.Undefined ? [] : adaCase.GetProperty("courses").EnumerateArray().ToDictionary(c => c.GetProperty("code").GetString()!, c => c);
            Check(data.Status == HttpStatusCode.OK && json.GetProperty("student").GetProperty("firstName").GetString() == "Ada" && courses.Count == 5, "W12. the student sees their own case with all five courses", data.Body.Length > 300 ? data.Body[..300] : data.Body);
            Check(courses.GetValueOrDefault("CIS 210").GetProperty("label").GetString() == "Credit approved" && courses["CIS 210"].GetProperty("detail").GetString()!.Contains("CAS CS 112")
                  && courses["MATH 150"].GetProperty("label").GetString() == "Accepted as elective credit" && courses["ART 100"].GetProperty("tone").GetString() == "no"
                  && courses["BIOL 220"].GetProperty("tone").GetString() == "wait" && courses["ENGL 101"].GetProperty("tone").GetString() == "act",
                "W13. every course shows its own state: approved with the BU course, elective, not accepted, with faculty, and a syllabus still needed");
            Check(adaCase.ValueKind != JsonValueKind.Undefined && adaCase.GetProperty("securedCredits").GetString() == "7", "W14. the secured credits add up (4 + 3)");
            Check(!data.Body.Contains("SECRET 999") && !data.Body.Contains("Bob") && !data.Body.Contains(bob.Case) && !data.Body.Contains(bob.Email), "W15. nothing of another student appears");
            Check((await Send(http, HttpMethod.Get, "/BUCreditTransfer/dashboard/data")).Status == HttpStatusCode.Unauthorized && (await Send(http, HttpMethod.Get, "/BUCreditTransfer/dashboard/metrics")).Status == HttpStatusCode.Unauthorized,
                "W16. a student cannot open the staff dashboard or the AI metrics");

            // ---- the cookie cannot be forged, and signing out works
            var cookie = jar.GetCookies(new Uri(baseUri, "/BUCreditTransfer/"))["bu_session"]?.Value ?? "";
            Check(cookie.Length > 40 && jar.GetCookies(new Uri(baseUri, "/BUCreditTransfer/"))["bu_session"]!.HttpOnly, "W16b. the session is a signed cookie the page's scripts cannot read (HttpOnly)");
            using (var forged = new HttpRequestMessage(HttpMethod.Get, "/BUCreditTransfer/student/data"))
            {
                forged.Headers.Add("Cookie", "bu_session=" + cookie[..^3] + (cookie.EndsWith("AAA") ? "BBB" : "AAA"));
                Check((await bare.SendAsync(forged, ct)).StatusCode == HttpStatusCode.Unauthorized, "W17. an altered cookie is rejected");
            }
            using (var other = new HttpRequestMessage(HttpMethod.Get, "/BUCreditTransfer/student/data"))
            {
                // a cookie for Ada cannot be turned into one for Bob by editing the payload: the signature no longer matches
                var parts = cookie.Split('.');
                var payload = Convert.FromBase64String(parts[0].Replace('-', '+').Replace('_', '/').PadRight(parts[0].Length + (4 - parts[0].Length % 4) % 4, '='));
                var edited = Convert.ToBase64String(System.Text.Encoding.UTF8.GetBytes(System.Text.Encoding.UTF8.GetString(payload).Replace(ada.Id, bob.Id))).TrimEnd('=').Replace('+', '-').Replace('/', '_');
                other.Headers.Add("Cookie", $"bu_session={edited}.{parts[1]}");
                Check((await bare.SendAsync(other, ct)).StatusCode == HttpStatusCode.Unauthorized, "W18. a cookie edited to name another student is rejected");
            }
            Check((await Send(http, HttpMethod.Post, "/BUCreditTransfer/auth/logout")).Status == HttpStatusCode.OK && (await Send(http, HttpMethod.Get, "/BUCreditTransfer/student/data")).Status == HttpStatusCode.Unauthorized, "W19. signing out ends the session");

            // ---- an expired code
            await Request("student", bob.Id);
            await conn.ExecuteAsync("UPDATE dbo.login_codes SET expires_at = DATEADD(minute, -1, SYSUTCDATETIME()) WHERE role = 'student' AND subject = @id", new { id = bob.Id });
            Check(await Verify(http, "student", bob.Id, LastCode()!) == HttpStatusCode.Unauthorized, "W20. an expired code is refused");

            // ---- staff
            var sent = gateway.Sent.Count;
            Check(await Request("admin", admin) == HttpStatusCode.OK && gateway.Sent.Count == sent + 1 && gateway.Sent[^1].To == admin, "W21. a staff address on the list gets a code");
            Check(await Verify(http, "admin", admin, LastCode()!) == HttpStatusCode.OK, "W22. the right code signs the staff member in");
            var dash = await Send(http, HttpMethod.Get, "/BUCreditTransfer/dashboard/data");
            Check(dash.Status == HttpStatusCode.OK && dash.Body.Contains("\"cases\"") && (await Send(http, HttpMethod.Get, "/BUCreditTransfer/dashboard/metrics")).Status == HttpStatusCode.OK
                  && (await Send(http, HttpMethod.Get, "/BUCreditTransfer/dashboard/list?kind=cases&bucket=all")).Status == HttpStatusCode.OK, "W23. staff can open the dashboard, the metrics and the lists");
            Check((await Send(http, HttpMethod.Get, "/BUCreditTransfer/student/data")).Status == HttpStatusCode.Unauthorized, "W24. a staff sign-in is not a student sign-in");
        }
        finally
        {
            try { await host.StopAsync(CancellationToken.None); } catch (Exception) { }
            await conn.ExecuteAsync("UPDATE dbo.rule_settings SET value = @adminBefore WHERE setting_key = 'admin.emails'", new { adminBefore });
            await conn.ExecuteAsync(@"DELETE dbo.login_codes WHERE subject IN (@a, @b, @admin);
                DELETE dbo.courses WHERE case_id IN (@ac, @bc);
                DELETE dbo.documents WHERE case_id IN (@ac, @bc);
                DELETE dbo.cases WHERE case_id IN (@ac, @bc);
                DELETE dbo.outbound_log WHERE to_address LIKE @like;
                DELETE dbo.students WHERE bu_id IN (@a, @b)", new { a = ada.Id, b = bob.Id, admin, ac = ada.Case, bc = bob.Case, like = $"%{tag}%" });
        }

        Console.WriteLine(failures == 0 ? "ALL PASSED" : $"{failures} FAILED");
        return failures == 0;
    }
}
