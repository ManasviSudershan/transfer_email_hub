using TransferAgent.Core.Equivalency;

namespace TransferAgent.Core.Matching;

// One BU course as the retriever sees it. Text is the official BU syllabus when there is one, otherwise the bulletin description and outcomes.
public sealed record BuCorpusEntry(string Code, string Title, decimal? Credits, string Text, bool BuOnly, bool OfficialSyllabus);

// Tasks 5.1 and 5.9: the BU courses most like a student's syllabus, found by keyword search over the official BU syllabus text.
// BU-only courses (Group C) are never offered. A course the workbook already suggests for this school and code is always added (a hint, not a decision).
public static class CandidateRetriever
{
    // Below this BM25 score nothing in the BU catalogue resembles the course (measured: History of Jazz tops out near 14, real matches score 90+).
    public const double MinScore = 25;

    public static IReadOnlyList<BuCandidate> Retrieve(IReadOnlyList<BuCorpusEntry> corpus, string studentText, string? studentTitle, IEnumerable<string> hintCodes, int topK = 6, double minScore = MinScore)
    {
        var offered = corpus.Where(c => !c.BuOnly).ToList();
        var byCode = offered.ToDictionary(c => CourseCode.Normalise(c.Code));

        var index = new Bm25Index();
        foreach (var c in offered) index.Add(c.Code, $"{c.Title} {c.Title} {SyllabusSections.Digest(c.Text)}");

        var query = $"{studentTitle} {studentTitle} {SyllabusSections.Digest(studentText, null, 6000)}";
        var hits = index.Search(query, topK).Where(h => h.MatchedTerms.Count >= 1).ToList();
        // nothing resembles the course: no candidates, so no model call and no forced match (task 5.3)
        if (hits.Count > 0 && hits[0].Score < minScore) hits.Clear();

        var result = new List<BuCandidate>();
        foreach (var h in hits)
        {
            var c = byCode[CourseCode.Normalise(h.Id)];
            result.Add(new(c.Code, c.Title, c.Credits, h.Score, h.MatchedTerms, false, SyllabusSections.Digest(c.Text, $"{c.Code} {c.Title} ({c.Credits:0.##} credits)"), c.Text));
        }
        foreach (var hint in hintCodes.Select(CourseCode.Normalise).Distinct())
        {
            if (result.Any(r => CourseCode.Normalise(r.Code) == hint) || !byCode.TryGetValue(hint, out var c)) continue;
            result.Add(new(c.Code, c.Title, c.Credits, 0, [], true, SyllabusSections.Digest(c.Text, $"{c.Code} {c.Title} ({c.Credits:0.##} credits)"), c.Text));
        }
        return result;
    }
}
