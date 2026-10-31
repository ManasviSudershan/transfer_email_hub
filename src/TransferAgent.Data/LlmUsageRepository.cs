using Dapper;

namespace TransferAgent.Data;

public sealed record LlmUsageRow(string? CaseId, string Agent, string? Model, int InputTokens, int OutputTokens, int CachedTokens, int? ElapsedMs, string? Note);

// Task 8.1: every model call is recorded with its case, agent and tokens, so the cost of a case can be measured instead of estimated.
public sealed class LlmUsageRepository(ISqlConnectionFactory factory)
{
    public async Task RecordAsync(LlmUsageRow r, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            @"INSERT dbo.llm_usage (case_id, agent, model, input_tokens, output_tokens, cached_tokens, elapsed_ms, note)
              VALUES (@CaseId, @Agent, @Model, @InputTokens, @OutputTokens, @CachedTokens, @ElapsedMs, @Note)", r, cancellationToken: ct));
    }
}
