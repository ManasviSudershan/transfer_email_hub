using TransferAgent.Agents;
using TransferAgent.Core.Formats;
using TransferAgent.Core.Parsing;
using TransferAgent.Data;

namespace TransferAgent.Worker;

public enum FormatKind { Known, New, NotStored }

// Kind says what happened to the template: recognised from memory, learned and stored now, or not stored (Issues says why).
public sealed record MemoryResult(
    ParseOutcome Outcome,
    ParseReport Report,
    FormatKind Kind,
    StoredFormat? Format,
    string EffectiveCalendar,
    IReadOnlyList<string> Issues);

// Parsing with a memory of transcript templates (Azure SQL, table transcript_formats):
//   known template  -> its notes go to the model as advisory hints, and the counts are updated;
//   unseen template -> the model's description of it is cleaned, checked against the document and stored as UNVERIFIED,
//                      together with an unverified institution row (plan R5b), for staff to confirm once.
// A stored template only ever steers where the model looks. Every value is still checked against the document, and a remembered
// calendar counts only after staff verified the format.
public sealed class FormatMemory(FormatRepository formats, TranscriptParser parser)
{
    public async Task<MemoryResult> ParseAsync(string documentText, string? sha256 = null, CancellationToken ct = default)
    {
        var known = await formats.GetAllAsync(ct);
        var matched = FormatMatcher.Match(known, documentText);

        var outcome = await parser.ParseAsync(documentText, ct, FormatMatcher.ToHints(matched));
        var report = ParseValidator.Validate(outcome.Transcript, documentText);
        var t = outcome.Transcript;

        if (matched is not null)
        {
            await formats.TouchAsync(matched.FormatId, report.NeedsReview, ct);
            return new(outcome, report, FormatKind.Known, matched, FormatMatcher.EffectiveCalendar(t.Calendar, matched), []);
        }

        // Only a document that really is a transcript with courses teaches us a template.
        if (!t.DocumentType.Equals("transcript", StringComparison.OrdinalIgnoreCase) || t.Courses.Count == 0 || string.IsNullOrWhiteSpace(t.Institution))
            return new(outcome, report, FormatKind.NotStored, null, t.Calendar, ["not a readable transcript, so no template was learned from it"]);

        var clean = FormatMatcher.Sanitize(t.Format, t.Institution, documentText);
        if (clean.Signature is null) return new(outcome, report, FormatKind.NotStored, null, t.Calendar, clean.Issues);

        var institution = await formats.FindOrCreateInstitutionAsync(t.Institution, ct);
        var stored = await formats.InsertAsync(institution.Id, FormatMatcher.Fingerprint(institution.Name, clean.Signature), clean.Signature, t.Calendar, sha256, outcome.Usage.Model, ct);
        return new(outcome, report, FormatKind.New, stored, FormatMatcher.EffectiveCalendar(t.Calendar, null), clean.Issues);
    }
}
