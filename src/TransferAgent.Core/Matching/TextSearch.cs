using System.Text.RegularExpressions;

namespace TransferAgent.Core.Matching;

// Task 5.1: keyword retrieval over the BU course texts. BM25 in plain C#: enough for a catalogue of ~40-150 courses, no model call, no cost.
// (Embeddings can be added later behind the same interface.)
public sealed record SearchHit(string Id, double Score, IReadOnlyList<string> MatchedTerms);

public static partial class Tokenizer
{
    private static readonly HashSet<string> Stop = new(StringComparer.Ordinal)
    {
        "the","and","for","are","with","that","this","from","will","have","has","their","they","them","can","not","but","all","any","may","such","each",
        "into","also","than","then","these","those","which","who","what","when","where","how","its","our","your","you","use","used","using","including",
        "include","includes","course","courses","student","students","week","weeks","class","classes","credit","credits","unit","units","fall","spring",
        "winter","summer","semester","quarter","term","exam","exams","final","midterm","grade","grading","grades","page","required","syllabus","topics",
        "topic","outcome","outcomes","upon","able","should","would","about","both","one","two","three","per","see","web","online","office","hours",
    };

    // lower case, letters and digits only, light stemming (plural / -ing / -ed), no stop words, no bare numbers
    public static IReadOnlyList<string> Tokens(string? text)
    {
        var list = new List<string>();
        if (string.IsNullOrWhiteSpace(text)) return list;
        foreach (Match m in Word().Matches(text.ToLowerInvariant()))
        {
            var t = Stem(m.Value);
            if (t.Length >= 3 && !Stop.Contains(t) && !Stop.Contains(m.Value) && !t.All(char.IsDigit)) list.Add(t);
        }
        return list;
    }

    private static string Stem(string w)
    {
        if (w.Length > 5 && w.EndsWith("ies")) return w[..^3] + "y";
        if (w.Length > 6 && w.EndsWith("ing")) return w[..^3];
        if (w.Length > 5 && w.EndsWith("ed")) return w[..^2];
        if (w.Length > 4 && w.EndsWith('s') && !w.EndsWith("ss")) return w[..^1];
        return w;
    }

    [GeneratedRegex(@"[a-z0-9]+")] private static partial Regex Word();
}

public sealed class Bm25Index
{
    private const double K1 = 1.4, B = 0.75;
    private readonly List<(string Id, Dictionary<string, int> Tf, int Len)> _docs = [];
    private readonly Dictionary<string, int> _df = new();
    private double _avgLen;

    public void Add(string id, string text)
    {
        var tokens = Tokenizer.Tokens(text);
        var tf = new Dictionary<string, int>();
        foreach (var t in tokens) tf[t] = tf.GetValueOrDefault(t) + 1;
        foreach (var t in tf.Keys) _df[t] = _df.GetValueOrDefault(t) + 1;
        _docs.Add((id, tf, tokens.Count));
        _avgLen = _docs.Average(d => d.Len);
    }

    public IReadOnlyList<SearchHit> Search(string query, int k)
    {
        var q = Tokenizer.Tokens(query).GroupBy(t => t).ToDictionary(g => g.Key, g => g.Count());
        var n = _docs.Count;
        var hits = new List<SearchHit>();
        foreach (var d in _docs)
        {
            double score = 0;
            var matched = new List<(string Term, double Part)>();
            foreach (var (term, qCount) in q)
            {
                if (!d.Tf.TryGetValue(term, out var f)) continue;
                var idf = Math.Log(1 + (n - _df[term] + 0.5) / (_df[term] + 0.5));
                var part = idf * (f * (K1 + 1)) / (f + K1 * (1 - B + B * d.Len / Math.Max(_avgLen, 1))) * (1 + Math.Log(qCount));
                score += part;
                matched.Add((term, part));
            }
            if (score > 0) hits.Add(new(d.Id, score, matched.OrderByDescending(m => m.Part).Take(8).Select(m => m.Term).ToList()));
        }
        return hits.OrderByDescending(h => h.Score).ThenBy(h => h.Id, StringComparer.Ordinal).Take(k).ToList();
    }
}
