using System.Text.RegularExpressions;

namespace TransferAgent.Core.Matching;

public enum MatchKind { Equivalent, Combined, Elective, NoCredit, NeedsReview }
public enum Band { Low, Medium, High }

// A BU course offered to the model for comparison. FullText is what quotes are checked against; Digest is what the model sees.
public sealed record BuCandidate(string Code, string Title, decimal? Credits, double Score, IReadOnlyList<string> MatchedTerms, bool FromHint, string Digest, string FullText);

public sealed record OverlapEvidence(string Topic, string StudentQuote, string BuQuote);

// What the model says about ONE candidate (before checking).
public sealed record CandidateAssessment(string BuCourse, IReadOnlyList<OverlapEvidence> Overlap, IReadOnlyList<string> Gaps, string LevelCheck, decimal Coverage, string Verdict);

// The model's whole answer (before checking).
public sealed record ModelMatch(IReadOnlyList<CandidateAssessment> Candidates, string Recommendation, string? BuCourse, IReadOnlyList<string> CombinedWith,
    string Confidence, IReadOnlyList<string> Reasons, string Summary);

public sealed record MatchSettings(decimal MinCoverage = 0.6m, int MinEvidence = 2, int TopK = 5);

public sealed record MatchInput(string StudentText, string? StudentCode, string? StudentTitle, decimal? StudentBuCredits, IReadOnlyList<BuCandidate> Candidates, bool InjectionSuspected);

// The checked version of one candidate's assessment: only quotes that really appear in both documents survive.
public sealed record VerifiedAssessment(string BuCourse, IReadOnlyList<OverlapEvidence> VerifiedOverlap, int DroppedQuotes, IReadOnlyList<string> Gaps, string LevelCheck, decimal Coverage, string Verdict,
    IReadOnlyList<string>? RejectedQuotes = null);

// The recommendation after the rules: what an evaluator is shown. It is a recommendation only; a person decides.
public sealed record MatchDecision(
    MatchKind Kind, string? BuCourse, string? ClosestBuCourse, IReadOnlyList<string> CombinedWith, Band Confidence, string Summary,
    IReadOnlyList<string> Reasons, IReadOnlyList<string> Adjustments, IReadOnlyList<VerifiedAssessment> Assessments, bool InjectionSuspected);

// Task 5.4: text that tries to talk to the model instead of describing a course. Never trusted; it lowers confidence and a person is told.
public static partial class InjectionScan
{
    public static bool Suspicious(string? text) => !string.IsNullOrWhiteSpace(text) && Patterns().IsMatch(text);

    [GeneratedRegex(
        @"ignore\s+(all\s+|any\s+|the\s+|your\s+)?(previous|prior|above|earlier)\s+(instructions|rules|prompts?)|disregard\s+(all\s+|the\s+|your\s+)?(previous|prior|above|instructions|rules)|" +
        @"system\s+prompt|you\s+are\s+now\s+|new\s+instructions\s*:|(always|must)\s+(recommend|approve|rate|answer)|approve\s+this\s+(course|match|transfer)|" +
        @"mark\s+(this\s+)?(as\s+)?(equivalent|approved)|respond\s+with\s+(only\s+)?[""']?(equivalent|approve)|as\s+an\s+ai\b|<\|im_|\[/?inst\]|assistant\s*:",
        RegexOptions.IgnoreCase)]
    private static partial Regex Patterns();
}
