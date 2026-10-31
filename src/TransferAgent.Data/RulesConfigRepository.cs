using Dapper;
using TransferAgent.Core.Rules;

namespace TransferAgent.Data;

public sealed record RuleSettingRow(string Key, string Value, bool Confirmed, string? Source, string? Description);

// The rules engine's settings live in Azure SQL (rule_settings); edit a row there and the next evaluation uses it.
public sealed class RulesConfigRepository(ISqlConnectionFactory factory)
{
    public async Task<IReadOnlyList<RuleSettingRow>> GetAllAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<RuleSettingRow>(new CommandDefinition(
            "SELECT setting_key AS [Key], value AS Value, confirmed AS Confirmed, source AS Source, description AS Description FROM dbo.rule_settings ORDER BY setting_key",
            cancellationToken: ct))).ToList();
    }

    public async Task<RulesConfig> LoadAsync(CancellationToken ct = default) =>
        RulesConfig.FromSettings((await GetAllAsync(ct)).Select(r => (r.Key, r.Value, r.Confirmed)));
}
