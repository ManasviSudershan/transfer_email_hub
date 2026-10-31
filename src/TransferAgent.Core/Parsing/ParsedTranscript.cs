using TransferAgent.Core.Formats;

namespace TransferAgent.Core.Parsing;

// How sure the model says it is that the value is exactly what the document prints (0 to 1). A missing value has confidence 0.
public sealed record FieldConfidence(double Code, double Title, double Credits, double Grade, double Term);

// Everything is kept exactly as printed: credits are NOT converted (quarter to semester is the rules engine's job),
// grades keep their + and -, terms keep the document's own wording.
// Credits is the course's credit value (when a document prints both Attempted and Earned, the ATTEMPTED figure). CreditsEarned is the
// earned figure, or null when the document does not print one; 0 with no grade means in progress or not yet graded.
// Grade is the mark or letter the document prints; when a document prints BOTH a numeric mark and a result word (Pass, Fail), Grade is the
// mark and Result is the word. Result is null when there is no separate result column.
// Source is where the credit was earned: "institution" (taken at the issuing school), "transfer" (accepted by it from another school) or "exam" (AP, IB, CLEP).
public sealed record ParsedCourse(string? Code, string? Title, decimal? Credits, string? Grade, string? Term, FieldConfidence Confidence, decimal? CreditsEarned = null, string? Result = null, string? Source = null);

public sealed record ParsedTranscript(
    string DocumentType,              // transcript | syllabus | other
    double DocumentTypeConfidence,
    string? Institution,
    double InstitutionConfidence,
    string Calendar,                  // semester | quarter | trimester | other | unknown (only when the document says so)
    double CalendarConfidence,
    string? StudentName,
    double StudentNameConfidence,
    string? StudentId,
    IReadOnlyList<ParsedCourse> Courses,
    FormatSignature? Format = null);   // the template, as the model describes it; cleaned by FormatMatcher.Sanitize before anything is stored
