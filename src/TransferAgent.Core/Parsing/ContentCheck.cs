namespace TransferAgent.Core.Parsing;

public enum ContentOutcome
{
    Pass,
    NotATranscript,   // a syllabus, a receipt, a blank page, unrelated text
    NoCourses,        // transcript-like but nothing could be read from it
    Scanned,          // a PDF with no text layer (the scan path is task 3.6)
    NotReadableYet,   // a Word file or a photo: no reader built yet (tasks 3.9 and 3.6)
    SchoolUnknown,    // the institution is not printed in the document
    NameMissing,      // no student name on the document
    NameUncertain,    // only an initial or a prefix of the first name matches
    NameMismatch,     // another person's name
    NeedsLookingAt,   // a transcript, but some values failed their checks
}

// StudentMessage is plain English for the student and never contains anything from the admission record. InternalReason is for staff.
// Retain says whether the parsed courses may be kept: never for a document that appears to belong to someone else.
public sealed record ContentVerdict(ContentOutcome Outcome, string StudentMessage, string InternalReason, bool NeedsPerson, bool AskStudent, bool Retain)
{
    public bool Passed => Outcome == ContentOutcome.Pass;
}

// Task 3.8: is this document really a transcript, and is it this student's? The model only extracted; every decision here is code.
public static class ContentCheck
{
    // A file type the system has no reader for yet. It is kept and a person looks at it; the student is not asked to resend.
    public static ContentVerdict NotReadableYet(string fileName) =>
        new(ContentOutcome.NotReadableYet, $"\"{Clean(fileName)}\" is a type of file we cannot read automatically yet, so a person at BU will look at it. You do not need to do anything now.",
            "file type without a reader yet (Word or image)", NeedsPerson: true, AskStudent: false, Retain: true);

    public static ContentVerdict Evaluate(string fileName, bool looksScanned, ParsedTranscript? t, ParseReport? report, string recordName)
    {
        var file = $"\"{Clean(fileName)}\"";

        if (looksScanned)
            return new(ContentOutcome.Scanned, $"{file} looks like a scan or a photo. We cannot read those automatically yet, so a person at BU will look at it. You do not need to do anything now.",
                "no text layer; needs the scan path (3.6) or a person", NeedsPerson: true, AskStudent: false, Retain: true);

        if (t is null)
            return new(ContentOutcome.NoCourses, $"We could not read {file}. Please send your transcript again as a PDF or Word file.",
                "the document could not be parsed", NeedsPerson: false, AskStudent: true, Retain: false);

        if (!t.DocumentType.Equals("transcript", StringComparison.OrdinalIgnoreCase))
            return new(ContentOutcome.NotATranscript, t.DocumentType.Equals("syllabus", StringComparison.OrdinalIgnoreCase)
                    ? $"{file} looks like a course syllabus, not a transcript. Please send your transcript. If we need a syllabus for a course later, we will ask for it separately."
                    : $"{file} does not look like a transcript: we could not find courses and grades in it. Please send your transcript.",
                $"document type is '{t.DocumentType}'", NeedsPerson: false, AskStudent: true, Retain: false);

        if (t.Courses.Count == 0)
            return new(ContentOutcome.NoCourses, $"We could not find any courses in {file}. Please check that it is the complete transcript and send it again.",
                "a transcript with no readable courses", NeedsPerson: false, AskStudent: true, Retain: false);

        if (string.IsNullOrWhiteSpace(t.Institution))
            return new(ContentOutcome.SchoolUnknown, $"We could not tell which school {file} is from. A person at BU will look at it.",
                "no institution name on the document", NeedsPerson: true, AskStudent: false, Retain: false);

        switch (NameMatcher.Compare(recordName, t.StudentName))
        {
            case NameMatch.Missing:
                return new(ContentOutcome.NameMissing, $"We could not find a student name on {file}. A person at BU will look at it; if you have a version that shows your name, you can send it.",
                    "no student name on the document", NeedsPerson: true, AskStudent: true, Retain: false);
            case NameMatch.Mismatch:
                return new(ContentOutcome.NameMismatch,
                    $"The name on {file} ({t.StudentName!.Trim()}) does not match the name in your admission record. If your name has changed, reply and tell us. Otherwise please send your own transcript. A person at BU will also look at this.",
                    "the name on the document does not match the admission record (the name is not copied here: open the file)", NeedsPerson: true, AskStudent: true, Retain: false);
            case NameMatch.Likely:
                return new(ContentOutcome.NameUncertain, $"The name on {file} ({t.StudentName!.Trim()}) is close to the name in your admission record, but not the same. A person at BU will confirm it; you do not need to do anything now.",
                    "only an initial or a prefix of the first name matches (the name is not copied here: open the file)", NeedsPerson: true, AskStudent: false, Retain: false);
        }

        // A doubt about the document itself (its type, school, name, calendar, totals) holds the document. A doubt about one row holds only that row
        // (it is saved as needs_review and staff are alerted), so the student's other courses go on. When most rows fail, the reading itself is suspect.
        var documentDoubt = report is not null && report.ReviewFlags.Any(f => f.CourseIndex is null);
        var rowsInDoubt = report?.ReviewFlags.Where(f => f.CourseIndex is not null).Select(f => f.CourseIndex).Distinct().Count() ?? 0;
        if (documentDoubt || rowsInDoubt * 2 > t.Courses.Count)
            return new(ContentOutcome.NeedsLookingAt, $"A person at BU is checking some details in {file}. You do not need to do anything now.",
                "values failed their checks: " + string.Join("; ", report.ReviewFlags.Take(5).Select(f => $"{f.Scope} {f.Field}: {f.Reason}")),
                NeedsPerson: true, AskStudent: false, Retain: true);

        return new(ContentOutcome.Pass, "", "", NeedsPerson: false, AskStudent: false, Retain: true);
    }

    // A file name is chosen by the sender: one line, no markup-looking characters, not too long.
    private static string Clean(string name)
    {
        var s = string.Join(' ', name.Split(['\r', '\n', '"', '<', '>'], StringSplitOptions.RemoveEmptyEntries)).Trim();
        return s.Length > 80 ? s[..80] : s;
    }
}
