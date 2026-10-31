using System.Reflection;
using System.Text.RegularExpressions;
using Dapper;

namespace TransferAgent.Data;

public sealed class SchemaMigrator(ISqlConnectionFactory factory)
{
    public async Task ApplyAsync(CancellationToken ct = default)
    {
        var asm = Assembly.GetExecutingAssembly();
        var name = asm.GetManifestResourceNames().Single(n => n.EndsWith("Schema.sql", StringComparison.Ordinal));
        using var reader = new StreamReader(asm.GetManifestResourceStream(name)!);
        var script = await reader.ReadToEndAsync(ct);

        await using var conn = await factory.OpenAsync(ct);
        foreach (var batch in Regex.Split(script, @"^\s*GO\s*$", RegexOptions.Multiline | RegexOptions.IgnoreCase))
            if (!string.IsNullOrWhiteSpace(batch))
                await conn.ExecuteAsync(new CommandDefinition(batch, cancellationToken: ct));
    }
}
