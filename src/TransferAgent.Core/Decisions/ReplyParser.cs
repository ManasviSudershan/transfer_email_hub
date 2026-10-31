using System.Globalization;
using System.Text.RegularExpressions;
using TransferAgent.Core.Equivalency;

namespace TransferAgent.Core.Decisions;

public enum DecisionAction { Approve, Elective, Deny, Info }

// One line of an evaluator's reply, as written: "C2: APPROVE CAS CS 112".
public sealed record ReplyLine(int ItemNo, DecisionAction Action, string Argument, string Raw);

// What the evaluator decided for one course, after checking it against the packet and the BU catalogue.
public sealed record ProposedDecision(int ItemNo, DecisionAction Action, string? BuCourse, decimal? Credits, string? Text);

public sealed record ParsedReply(IReadOnlyList<ReplyLine> Lines, IReadOnlyList<string> Unreadable, bool IsConfirm);

public sealed record PacketItemInfo(int ItemNo, string Code, string? Title, decimal? BuCredits);

public sealed record DecisionCheck(IReadOnlyList<ProposedDecision> Decisions, IReadOnlyList<string> Errors);

// Task 6.3: reads an evaluator's reply. Regex first: one line per course, "C<n>: APPROVE <BU course>", "C<n>: ELECTIVE <credits>", "C<n>: DENY reason: ...",
// "C<n>: INFO <question>", plus a bare CONFIRM. Nothing is ever decided from a parse alone: the decisions are read back and only a CONFIRM makes them final.
public static partial class ReplyParser
{
    // The evaluator's own words only: quoted text of the packet (lines starting with ">", and everything below "On ... wrote:" or a forwarded header) is dropped.
    public static string OwnText(string? body)
    {
        if (string.IsNullOrWhiteSpace(body)) return "";
        var kept = new List<string>();
        foreach (var raw in body.Replace("\r", "").Split('\n'))
        {
            var line = raw.TrimEnd();
            if (Cutoff().IsMatch(line)) break;
            if (line.TrimStart().StartsWith('>')) continue;
            kept.Add(line);
        }
        return string.Join('\n', kept).Trim();
    }

    public static ParsedReply Parse(string? body)
    {
        var own = OwnText(body);
        var lines = new List<ReplyLine>();
        var unreadable = new List<string>();
        foreach (var raw in own.Split('\n'))
        {
            var text = raw.Trim();
            if (text.Length == 0) continue;
            var m = DecisionLine().Match(text);
            if (m.Success)
            {
                var action = m.Groups[2].Value.ToUpperInvariant() switch
                {
                    "APPROVE" or "APPROVED" => DecisionAction.Approve,
                    "ELECTIVE" => DecisionAction.Elective,
                    "DENY" or "DENIED" or "NO CREDIT" => DecisionAction.Deny,
                    _ => DecisionAction.Info,
                };
                lines.Add(new(int.Parse(m.Groups[1].Value, CultureInfo.InvariantCulture), action, m.Groups[3].Value.Trim(), text));
            }
            else if (LooksLikeItem().IsMatch(text)) unreadable.Add(text);   // starts like "C2: ..." but says something we do not know
        }
        var confirm = lines.Count == 0 && unreadable.Count == 0 && ConfirmWord().IsMatch(own);
        return new(lines, unreadable, confirm);
    }

    // Checks each line against the packet and the BU catalogue. Errors are written for the evaluator, who sees them in the read-back.
    public static DecisionCheck Validate(IReadOnlyList<ReplyLine> lines, IReadOnlyList<PacketItemInfo> items, IReadOnlyList<(string Code, decimal? Credits, bool BuOnly)> catalog)
    {
        var decisions = new Dictionary<int, ProposedDecision>();
        var errors = new List<string>();
        foreach (var line in lines)
        {
            var item = items.FirstOrDefault(i => i.ItemNo == line.ItemNo);
            if (item is null) { errors.Add($"C{line.ItemNo}: there is no C{line.ItemNo} in this packet."); continue; }
            switch (line.Action)
            {
                case DecisionAction.Approve:
                    var resolved = Resolve(line.Argument, catalog, out var problem);
                    if (resolved is null) { errors.Add($"C{line.ItemNo}: {problem}"); continue; }
                    if (resolved.Value.BuOnly) { errors.Add($"C{line.ItemNo}: {resolved.Value.Code} can only be taken at BU, so it cannot be approved as a transfer."); continue; }
                    decisions[line.ItemNo] = new(line.ItemNo, DecisionAction.Approve, resolved.Value.Code, item.BuCredits, null);
                    break;
                case DecisionAction.Elective:
                    var credits = FirstNumber(line.Argument) ?? item.BuCredits;
                    if (credits is null or <= 0) { errors.Add($"C{line.ItemNo}: say how many elective credits, for example \"C{line.ItemNo}: ELECTIVE 4\"."); continue; }
                    if (item.BuCredits is { } cap && credits > cap) { errors.Add($"C{line.ItemNo}: {credits:0.##} elective credits is more than the {cap:0.##} BU credits this course earns."); continue; }
                    decisions[line.ItemNo] = new(line.ItemNo, DecisionAction.Elective, null, credits, null);
                    break;
                case DecisionAction.Deny:
                    decisions[line.ItemNo] = new(line.ItemNo, DecisionAction.Deny, null, null, StripLabel(line.Argument, "reason"));
                    break;
                default:
                    var question = line.Argument.Trim();
                    if (question.Length == 0) { errors.Add($"C{line.ItemNo}: INFO needs your question for the student."); continue; }
                    decisions[line.ItemNo] = new(line.ItemNo, DecisionAction.Info, null, null, question);
                    break;
            }
        }
        return new(decisions.Values.OrderBy(d => d.ItemNo).ToList(), errors);
    }

    // "CAS CS 112", "cs112" or "CS 112" (when only one BU course ends that way) -> the catalogue code.
    private static (string Code, decimal? Credits, bool BuOnly)? Resolve(string argument, IReadOnlyList<(string Code, decimal? Credits, bool BuOnly)> catalog, out string problem)
    {
        problem = "";
        var wanted = CourseCode.Normalise(argument);
        if (wanted.Length == 0) { problem = "say which BU course, for example \"APPROVE CAS CS 112\"."; return null; }
        var exact = catalog.Where(c => CourseCode.Normalise(c.Code) == wanted).ToList();
        if (exact.Count == 1) return exact[0];
        var tail = catalog.Where(c => CourseCode.Normalise(c.Code).EndsWith(" " + wanted, StringComparison.Ordinal)).ToList();
        if (tail.Count == 1) return tail[0];
        problem = tail.Count > 1 ? $"\"{argument.Trim()}\" fits more than one BU course ({string.Join(", ", tail.Select(t => t.Code))}); write the full code." : $"\"{argument.Trim()}\" is not a BU course in our catalogue.";
        return null;
    }

    private static decimal? FirstNumber(string s) =>
        Number().Match(s) is { Success: true } m && decimal.TryParse(m.Value, NumberStyles.Number, CultureInfo.InvariantCulture, out var d) ? d : null;

    private static string StripLabel(string s, string label)
    {
        var t = s.Trim();
        return t.StartsWith(label, StringComparison.OrdinalIgnoreCase) ? t[label.Length..].TrimStart(' ', ':', '-') : t;
    }

    [GeneratedRegex(@"^\s*[\-\*•]?\s*C\s?(\d{1,2})\s*[:\-\.\)]\s*(APPROVED?|ELECTIVE|DEN(?:Y|IED)|NO CREDIT|INFO)\b\s*[:\-]?\s*(.*)$", RegexOptions.IgnoreCase)] private static partial Regex DecisionLine();
    [GeneratedRegex(@"^\s*[\-\*•]?\s*C\s?\d{1,2}\s*[:\-\.\)]", RegexOptions.IgnoreCase)] private static partial Regex LooksLikeItem();
    [GeneratedRegex(@"^\s*(?:yes[,.]?\s*)?confirm(?:ed)?\b", RegexOptions.IgnoreCase)] private static partial Regex ConfirmWord();
    [GeneratedRegex(@"\d+(?:\.\d+)?")] private static partial Regex Number();
    [GeneratedRegex(@"^(On .+ wrote:|-{2,}\s*(Original Message|Forwarded message)|From:\s.+|_{5,})", RegexOptions.IgnoreCase)] private static partial Regex Cutoff();
}
