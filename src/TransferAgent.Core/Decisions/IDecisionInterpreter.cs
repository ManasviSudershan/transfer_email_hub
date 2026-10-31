namespace TransferAgent.Core.Decisions;

// Task 6.3, second step: when an evaluator answers in free text ("fine with 112 for the first, the second is just an elective, 4 credits"), a model reads it
// and returns the same lines the regex would have produced. The result goes through the same checks, is marked as interpreted, and is ALWAYS read back for
// confirmation before anything happens.
public interface IDecisionInterpreter
{
    Task<InterpretationResult> InterpretAsync(string replyText, IReadOnlyList<PacketItemInfo> items, CancellationToken ct = default);
}

public sealed record InterpretationResult(IReadOnlyList<ReplyLine> Lines, string? Model = null, int InputTokens = 0, int OutputTokens = 0, int CachedTokens = 0, TimeSpan Elapsed = default);
