using System.Text.RegularExpressions;

namespace TransferAgent.Core.Equivalency;

// A course a syllabus was asked for and has not arrived for yet.
public sealed record SyllabusCandidate(long RequestId, long CourseId, string? Code);

public enum AttachKind { ByFileName, ByContent, None, Ambiguous }

public sealed record AttachDecision(AttachKind Kind, SyllabusCandidate? Candidate, string Reason)
{
    public bool Attached => Candidate is not null;
}

// Task 4.3: which outstanding course does a file (or a link) belong to? Pure code, no AI. The student was told to name each file with
// the course code, so the file name decides first; the top of the document is the second look. A guess is never made: a file that fits
// two courses, or none, is reported back to the student instead.
public static partial class SyllabusMatcher
{
    private const int HeaderChars = 1500;

    public static AttachDecision Match(string fileName, string? text, IReadOnlyList<SyllabusCandidate> open)
    {
        var byName = Hits(Path.GetFileNameWithoutExtension(fileName), open);
        if (byName.Count == 1) return new(AttachKind.ByFileName, byName[0], "the file name carries the course code");
        if (byName.Count > 1) return new(AttachKind.Ambiguous, null, "the file name fits more than one course");

        if (!string.IsNullOrWhiteSpace(text))
        {
            var head = text.Length > HeaderChars ? text[..HeaderChars] : text;
            var byText = Hits(head, open);
            if (byText.Count == 1) return new(AttachKind.ByContent, byText[0], "the top of the document names the course");
            if (byText.Count > 1) return new(AttachKind.Ambiguous, null, "the top of the document names more than one course");
        }
        return new(AttachKind.None, null, "no course code in the file name or at the top of the document");
    }

    // Candidates whose code appears as whole words in the text ("CS 12" is not found in "CS 120").
    private static List<SyllabusCandidate> Hits(string? text, IReadOnlyList<SyllabusCandidate> open)
    {
        var haystack = " " + CourseCode.Normalise(text) + " ";
        var found = open.Where(c => CourseCode.Normalise(c.Code) is { Length: > 0 } code && haystack.Contains($" {code} ")).ToList();
        // two requests with the same code (two schools) cannot be told apart by the code alone
        return found;
    }

    public sealed record LinkRef(string Url, string Line);

    // Web links the student wrote (quoted text of earlier mails is ignored), each with the line it stood on and the line before it.
    public static IReadOnlyList<LinkRef> Links(string? body)
    {
        var result = new List<LinkRef>();
        if (string.IsNullOrWhiteSpace(body)) return result;
        var lines = body.Replace("\r", "").Split('\n');
        for (var i = 0; i < lines.Length; i++)
        {
            var line = lines[i];
            if (line.TrimStart().StartsWith('>')) continue;
            foreach (Match m in Url().Matches(line))
            {
                var url = m.Value.TrimEnd('.', ',', ';', ')', ']', '>', '"', '\'');
                if (url.Length is < 10 or > 500) continue;
                var before = i > 0 && !lines[i - 1].TrimStart().StartsWith('>') ? lines[i - 1] : "";
                result.Add(new(url, before + " " + line.Replace(m.Value, " ")));
            }
        }
        return result;
    }

    // Does the mail carry a link that sits next to something that looks like a course code? (Routes a link-only reply to syllabus intake;
    // a signature link does not.)
    public static bool HasCourseLink(string? body) => Links(body).Any(l => CodeLike().IsMatch(l.Line));

    // The one outstanding course a link is about: its code must stand on the link's line or the line before.
    public static AttachDecision MatchLink(LinkRef link, IReadOnlyList<SyllabusCandidate> open)
    {
        var hits = Hits(link.Line, open);
        return hits.Count switch
        {
            1 => new(AttachKind.ByFileName, hits[0], "the link stands next to the course code"),
            > 1 => new(AttachKind.Ambiguous, null, "the link stands next to more than one course code"),
            _ => new(AttachKind.None, null, "no course code next to the link"),
        };
    }

    [GeneratedRegex(@"https?://[^\s<>""]+", RegexOptions.IgnoreCase)] private static partial Regex Url();
    [GeneratedRegex(@"\b[A-Za-z]{2,6}[\s\-_]?\d{2,4}[A-Za-z]?\b")] private static partial Regex CodeLike();
}
