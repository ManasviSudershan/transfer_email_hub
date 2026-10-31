namespace TransferAgent.Core.Formats;

// The TEMPLATE of a transcript, never its content: what the document calls its columns and how it writes terms. Two students'
// transcripts from the same registrar share one signature. It holds no names, ids, courses or grades.
public sealed record FormatSignature(
    IReadOnlyList<string> ColumnHeaders,   // the course-table headings as printed, in order
    string? CreditLabel,                   // "Credits", "Qtr Units", "ECTS"
    string? TermStyle,                     // one printed example, e.g. "Fall Semester 2025", "FA22", "2023/24"
    string? GradeStyle,                    // "letter grades A-F", "percentage marks", "1.0-5.0, 1.0 best"
    int PageColumns,                       // 1, 2 or 3 text columns on the page
    bool MultiPage,
    string? Notes);                        // one short sentence about anything unusual, e.g. "attempted and earned credits"

public static class FormatStatus
{
    public const string Unverified = "unverified";
    public const string Verified = "verified";
    public const string Retired = "retired";
}

// A format remembered in Azure SQL (table transcript_formats).
public sealed record StoredFormat(
    int FormatId,
    string InstitutionId,
    string InstitutionName,
    string Fingerprint,
    string Status,
    string? Calendar,                      // semester | quarter | trimester | other; trusted only when Status is verified
    FormatSignature Signature,
    int TimesSeen,
    int TimesFlagged)
{
    public string Label => $"F-{FormatId:0000}";
    public bool Verified => Status == FormatStatus.Verified;
}

// What a known format tells the parser. Advisory only: the document is always the source of truth.
public sealed record FormatHints(
    string Institution,
    string? Calendar,
    IReadOnlyList<string> ColumnHeaders,
    string? CreditLabel,
    string? TermStyle,
    string? GradeStyle,
    string? Notes);
