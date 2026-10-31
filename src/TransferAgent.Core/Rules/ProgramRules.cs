using System.Text.RegularExpressions;

namespace TransferAgent.Core.Rules;

// Numbers for the program rules (source: the BU workbook, sheet Programs). Defaults match the rule_settings seed rows.
public sealed record ProgramRulesConfig(
    string BuOnlyMarker,                  // a BU course whose requirement type contains this text cannot be transferred (Group C)
    string EconomicsProgram,
    int EconomicsUpperLevelFrom,          // 200: EC 2xx and above
    int EconomicsUpperTransferMax,        // 4 courses transferred after matriculation
    string BiologyProgram,
    IReadOnlyList<string> BiologyIntroCourses,   // BI 107, BI 108
    int BiologyBeyondIntroMinAtBu,        // 5 courses must be taken at BU
    int? BiologyBeyondIntroTotal)         // how many BI courses beyond the intro pair the degree has; null until known, so no breach can be computed
{
    public static readonly ProgramRulesConfig Default = new("BU only", "Economics", 200, 4, "Biology", ["BI 107", "BI 108"], 5, null);
}

// A BU course as listed in the catalog (Azure SQL catalog_courses), e.g. Code "CAS BI 203".
public sealed record BuCourse(string Code, string? Program, string? RequirementType, decimal? Credits);

// One proposed mapping of a transfer course to a BU course. CreditsAwarded is the converted value from CreditConverter.
public sealed record MappedCourse(string TransferCode, BuCourse Bu, decimal? CreditsAwarded, bool? AfterMatriculation = null);

public enum ProgramSeverity { Info, Warn, Block }

public enum ProgramFlagKind { BuOnlyCourse, CapReached, CapExceeded, ResidencyCheck, ResidencyBreach, CreditMismatch }

// Block: this mapping cannot stand (the course may still be elective credit; an evaluator confirms). Warn: an evaluator must look.
// Info: worth knowing, nothing to decide.
public sealed record ProgramFlag(ProgramFlagKind Kind, string TransferCode, string BuCode, ProgramSeverity Severity, string Message);

public sealed record ProgramRuleResult(IReadOnlyList<ProgramFlag> Flags)
{
    public IEnumerable<ProgramFlag> For(string transferCode, string buCode) =>
        Flags.Where(f => f.TransferCode == transferCode && f.BuCode == buCode);

    public bool Blocks(string transferCode, string buCode) => For(transferCode, buCode).Any(f => f.Severity == ProgramSeverity.Block);
    public bool NeedsEvaluator => Flags.Any(f => f.Severity >= ProgramSeverity.Warn);
}

// Section 6.3, rules that depend on the BU course a transfer course is mapped to, and on the student's program. They look at the whole
// case at once, because caps and residency count courses together. Plain code, no AI.
public static partial class ProgramRules
{
    public static ProgramRuleResult Evaluate(string studentProgram, IReadOnlyList<MappedCourse> mappings, RulesConfig config)
    {
        var p = config.Programs;
        var flags = new List<ProgramFlag>();

        // ---- Group C: BU only. Data-driven: the catalog marks these courses, so a new one is covered without a code change. ----
        foreach (var m in mappings.Where(m => m.Bu.RequirementType?.Contains(p.BuOnlyMarker, StringComparison.OrdinalIgnoreCase) == true))
            flags.Add(new(ProgramFlagKind.BuOnlyCourse, m.TransferCode, m.Bu.Code, ProgramSeverity.Block,
                $"{m.Bu.Code} must be taken at BU and cannot be transferred, even if {m.TransferCode} looks similar. The course can still be considered as elective credit; an evaluator confirms."));

        // ---- Economics: at most N courses at 200 level or above, counted across the whole case ----
        if (Same(studentProgram, p.EconomicsProgram))
        {
            var upper = mappings.Where(m => Same(m.Bu.Program, p.EconomicsProgram) && Level(m.Bu.Code) >= p.EconomicsUpperLevelFrom && m.AfterMatriculation != false).ToList();
            for (var i = 0; i < upper.Count; i++)
            {
                var m = upper[i];
                if (i + 1 == p.EconomicsUpperTransferMax)
                    flags.Add(new(ProgramFlagKind.CapReached, m.TransferCode, m.Bu.Code, ProgramSeverity.Info,
                        $"This is course {i + 1} of the {p.EconomicsUpperTransferMax} that Economics allows at {p.EconomicsUpperLevelFrom} level or above, so it reaches the limit."));
                else if (i + 1 > p.EconomicsUpperTransferMax)
                    flags.Add(new(ProgramFlagKind.CapExceeded, m.TransferCode, m.Bu.Code, ProgramSeverity.Warn,
                        $"Economics allows at most {p.EconomicsUpperTransferMax} transferred courses at {p.EconomicsUpperLevelFrom} level or above; this would be number {i + 1}, so it may not count."));
            }
        }

        // ---- Biology: at least N BI courses beyond the intro pair must be taken at BU ----
        if (Same(studentProgram, p.BiologyProgram))
        {
            var beyond = mappings.Where(m => IsBiologyBeyondIntro(m.Bu.Code, p)).ToList();
            foreach (var m in beyond)
            {
                var total = p.BiologyBeyondIntroTotal;
                var breach = total is not null && beyond.Count > total.Value - p.BiologyBeyondIntroMinAtBu;
                flags.Add(breach
                    ? new(ProgramFlagKind.ResidencyBreach, m.TransferCode, m.Bu.Code, ProgramSeverity.Warn,
                        $"{beyond.Count} Biology courses beyond {string.Join("/", p.BiologyIntroCourses)} are being transferred, but at least {p.BiologyBeyondIntroMinAtBu} of the {total} must be taken at BU, so this would breach the residency rule.")
                    : new(ProgramFlagKind.ResidencyCheck, m.TransferCode, m.Bu.Code, ProgramSeverity.Warn,
                        $"{beyond.Count} Biology course(s) beyond {string.Join("/", p.BiologyIntroCourses)} are being transferred. At least {p.BiologyBeyondIntroMinAtBu} such courses must be taken at BU, so an evaluator should check the residency requirement."));
            }
        }

        // ---- Credit mismatch: show both numbers, never reject ----
        foreach (var m in mappings.Where(m => m.CreditsAwarded is not null && m.Bu.Credits is not null && m.CreditsAwarded != m.Bu.Credits))
            flags.Add(new(ProgramFlagKind.CreditMismatch, m.TransferCode, m.Bu.Code, ProgramSeverity.Warn,
                $"{m.TransferCode} is worth {m.CreditsAwarded:0.##} BU credits after conversion, but {m.Bu.Code} is worth {m.Bu.Credits:0.##}. The difference is not rejected automatically; an evaluator decides how it is handled."));

        return new ProgramRuleResult(flags);
    }

    // "CAS EC 201" -> 201. Anything without a three-digit number has no level (0), so it never counts as upper level.
    public static int Level(string buCode) =>
        Number().Match(buCode) is { Success: true } m ? int.Parse(m.Groups[1].Value) : 0;

    // "CAS BI 203" -> true; "CAS BI 107" -> false (intro pair); "CAS CH 203" -> false (not BI).
    private static bool IsBiologyBeyondIntro(string buCode, ProgramRulesConfig p)
    {
        var parts = Dept().Match(buCode);
        if (!parts.Success || !parts.Groups[1].Value.Equals("BI", StringComparison.OrdinalIgnoreCase)) return false;
        var normalised = $"BI {parts.Groups[2].Value}";
        return !p.BiologyIntroCourses.Any(c => c.Equals(normalised, StringComparison.OrdinalIgnoreCase));
    }

    private static bool Same(string? a, string? b) => string.Equals(a?.Trim(), b?.Trim(), StringComparison.OrdinalIgnoreCase);

    [GeneratedRegex(@"(\d{3})\s*$")] private static partial Regex Number();
    [GeneratedRegex(@"\b([A-Z]{2,4})\s+(\d{3})\s*$", RegexOptions.IgnoreCase)] private static partial Regex Dept();
}
