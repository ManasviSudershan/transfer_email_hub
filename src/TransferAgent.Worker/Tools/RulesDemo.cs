using System.Text.Json;
using TransferAgent.Core.Rules;
using TransferAgent.Data;

namespace TransferAgent.Worker;

// Task 3.3 check against Azure SQL: the settings table must agree with the engine's built-in defaults, and the Case A courses are run
// through the engine with the settings loaded from the database. No AI is involved, so it is free to run.
public static class RulesDemo
{
    public static async Task<bool> RunAsync(RulesConfigRepository repo, CatalogRepository catalog, string transcriptsDir, string student, string startTerm, DateOnly today, CancellationToken ct = default)
    {
        var failures = 0;
        void Check(bool ok, string what, string? detail = null)
        {
            Console.WriteLine($"{(ok ? "PASS" : "FAIL")}  {what}{(detail is null ? "" : $"  [{detail}]")}");
            if (!ok) failures++;
        }

        var rows = await repo.GetAllAsync(ct);
        var cfg = await repo.LoadAsync(ct);

        Console.WriteLine($"-- rule_settings in Azure SQL ({rows.Count} rows; confirmed = brief or BU, assumption = confirm with BU)");
        foreach (var r in rows) Console.WriteLine($"   {r.Key,-26} {r.Value,-12} {(r.Confirmed ? "confirmed" : "ASSUMPTION"),-10} {r.Source}");

        Console.WriteLine("-- the database settings agree with the engine's defaults");
        var d = RulesConfig.Default;
        Check(cfg.Rounding == d.Rounding && cfg.MinimumGrade == d.MinimumGrade && cfg.DeadlineMonths == d.DeadlineMonths && cfg.ReminderDays.SequenceEqual(d.ReminderDays), "rounding, grade floor, deadline length and reminders");
        Check(cfg.Ratios.Keys.All(k => cfg.Ratios[k] == d.Ratios[k]), "credit ratios and their confirmed flags");
        Check(cfg.TermStarts.Keys.All(k => cfg.TermStarts[k] == d.TermStarts[k]) && cfg.HubNote == d.HubNote, "term start dates and the Hub note");
        Check(cfg.Programs == d.Programs || (cfg.Programs.BuOnlyMarker == d.Programs.BuOnlyMarker && cfg.Programs.EconomicsUpperTransferMax == d.Programs.EconomicsUpperTransferMax
              && cfg.Programs.EconomicsUpperLevelFrom == d.Programs.EconomicsUpperLevelFrom && cfg.Programs.BiologyBeyondIntroMinAtBu == d.Programs.BiologyBeyondIntroMinAtBu
              && cfg.Programs.BiologyIntroCourses.SequenceEqual(d.Programs.BiologyIntroCourses) && cfg.Programs.BiologyBeyondIntroTotal == d.Programs.BiologyBeyondIntroTotal),
            "program rule settings (Group C marker, Economics cap, Biology residency)");
        Check(CreditConverter.Convert(4m, "quarter", cfg).BuCredits == 2.66m, "with the database settings, 4 quarter credits = 2.66 BU credits");

        Console.WriteLine($"-- Case A courses for {student} (start term {startTerm}, today {today:yyyy-MM-dd})");
        var key = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(transcriptsDir, "Case_A_expected.json"), ct)).RootElement;
        var results = new List<(string Code, string Calendar, string Grade, CourseRuleResult Result)>();
        foreach (var school in key.EnumerateArray())
        {
            var calendar = school.GetProperty("calendar").GetString()!;
            foreach (var term in school.GetProperty("terms").EnumerateArray())
                foreach (var c in term.GetProperty("courses").EnumerateArray())
                {
                    var code = c.GetProperty("code").GetString()!;
                    var grade = c.GetProperty("grade").GetString()!;
                    var credits = c.GetProperty("credits").GetDecimal();
                    var res = RulesEngine.Evaluate(new CourseInput(code, c.GetProperty("title").GetString(), credits, credits, grade, null, calendar), new StudentInput(startTerm), today, cfg);
                    results.Add((code, calendar, grade, res));
                    Console.WriteLine($"   {code,-10} {calendar,-9} {credits,4:0.##} cr  grade {grade,-3} -> {res.Eligibility,-10} BU credits {(res.BuCredits?.ToString("0.00") ?? "-"),5}");
                }
        }
        Check(results.Count == 6 && results.All(r => r.Result.Eligibility == Eligibility.Eligible), "all six Case A courses are eligible", string.Join(", ", results.Select(r => r.Result.Eligibility)));
        Check(results.Where(r => r.Calendar == "semester").All(r => r.Result.BuCredits == 4m), "the five semester courses keep their 4 credits");
        var harbor = results.Single(r => r.Calendar == "quarter");
        Check(harbor.Result.BuCredits == 2.66m, "Harbor CS 12: 4 quarter credits become 2.66 BU credits (case A6)");
        Console.WriteLine($"   the student is told: {harbor.Result.Reasons.First(x => x.Contains("two-thirds"))}");
        Console.WriteLine($"   and: {harbor.Result.Notes[0]}");

        Console.WriteLine("-- what-ifs");
        foreach (var (label, grade, calendar, earned) in new[]
                 {
                     ("a C-", "C-", "semester", 4m), ("pass/fail", "P", "semester", 4m), ("in progress", "PR", "semester", 0m),
                     ("unknown calendar", "A", "unknown", 4m), ("German scale", "1,7", "semester", 6m),
                 })
        {
            var r = RulesEngine.Evaluate(new CourseInput("X 100", "Example", 4m, earned, grade, null, calendar), new StudentInput(startTerm), today, cfg);
            Console.WriteLine($"   {label,-18} -> {r.Eligibility,-18} {r.Reasons[0]}");
        }

        // ---- program rules against the real BU catalog in Azure SQL ----
        var catalogRows = await catalog.GetBuCatalogAsync(ct);
        BuCourse Bu(string code) => catalogRows.Single(c => c.Code == code);
        Console.WriteLine($"-- program rules with the BU catalog from Azure SQL ({catalogRows.Count} courses)");
        Check(catalogRows.Count(c => c.RequirementType?.Contains(cfg.Programs.BuOnlyMarker, StringComparison.OrdinalIgnoreCase) == true) == 3, "the catalog marks exactly three BU-only courses (CS 320, 332, 350)",
            string.Join(", ", catalogRows.Where(c => c.RequirementType?.Contains("BU only") == true).Select(c => c.Code)));

        var jordanMappings = new[]
        {
            new MappedCourse("MATH 151", Bu("CAS MA 123"), 4m), new MappedCourse("ECON 201", Bu("CAS EC 101"), 4m), new MappedCourse("PSYC 101", Bu("CAS PS 101"), 4m),
            new MappedCourse("CIS 210", Bu("CAS CS 112"), 4m), new MappedCourse("BIOL 220", Bu("CAS BI 203"), 4m), new MappedCourse("Harbor CS 12", Bu("CAS CS 111"), 2.66m),
        };
        var jordanFlags = ProgramRules.Evaluate("Computer Science", jordanMappings, cfg);
        foreach (var f in jordanFlags.Flags) Console.WriteLine($"   [{f.Severity}] {f.TransferCode} -> {f.BuCode}: {f.Message}");
        Check(jordanFlags.Flags.Count == 1 && jordanFlags.Flags[0].Kind == ProgramFlagKind.CreditMismatch && jordanFlags.Flags[0].TransferCode == "Harbor CS 12",
            "Jordan (Computer Science): only the quarter course is flagged, for 2.66 against CS 111's 4 credits (an evaluator decides, case A6)");

        var groupC = ProgramRules.Evaluate("Computer Science", [new MappedCourse("NEU CS 4400", Bu("CAS CS 320"), 4m), new MappedCourse("NEU CS 3800", Bu("CAS CS 332"), 4m), new MappedCourse("NEU CS 2510", Bu("CAS CS 112"), 4m)], cfg);
        Check(groupC.Blocks("NEU CS 4400", "CAS CS 320") && groupC.Blocks("NEU CS 3800", "CAS CS 332") && !groupC.Blocks("NEU CS 2510", "CAS CS 112"), "Group C: CS 320 and CS 332 are blocked, CS 112 is not");

        var econ = ProgramRules.Evaluate("Economics", [new MappedCourse("A", Bu("CAS EC 201"), 4m), new MappedCourse("B", Bu("CAS EC 202"), 4m), new MappedCourse("C", Bu("CAS EC 203"), 4m), new MappedCourse("D", Bu("CAS EC 204"), 4m), new MappedCourse("E", Bu("CAS EC 204"), 4m)], cfg);
        Check(econ.Flags.Count(f => f.Kind == ProgramFlagKind.CapExceeded) == 1 && econ.Flags.Any(f => f.Kind == ProgramFlagKind.CapReached && f.TransferCode == "D"), "Economics: the fourth 200+ course reaches the limit, the fifth is warned about");

        var bio = ProgramRules.Evaluate("Biology", [new MappedCourse("A", Bu("CAS BI 107"), 4m), new MappedCourse("B", Bu("CAS BI 203"), 4m), new MappedCourse("C", Bu("CAS BI 206"), 4m)], cfg);
        Check(bio.Flags.Count(f => f.Kind == ProgramFlagKind.ResidencyCheck) == 2 && !bio.For("A", "CAS BI 107").Any(), "Biology: BI 203 and BI 206 trigger a residency check, the intro course BI 107 does not");

        var deadline = DeadlinePolicy.Status(startTerm, today, cfg);
        Console.WriteLine($"-- deadline for start term {startTerm}: {deadline?.Deadline:yyyy-MM-dd} ({deadline?.DaysRemaining} days left{(deadline?.Approximate == true ? ", approximate: term start date is an assumption" : "")}); reminders {string.Join(", ", deadline!.ReminderDates.Select(x => x.ToString("yyyy-MM-dd")))}");

        Console.WriteLine(failures == 0 ? "ALL PASS" : $"{failures} FAILED");
        return failures == 0;
    }
}
