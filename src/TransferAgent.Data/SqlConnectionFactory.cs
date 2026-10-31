using Dapper;
using Microsoft.Data.SqlClient;
using Microsoft.Extensions.Options;

namespace TransferAgent.Data;

public interface ISqlConnectionFactory
{
    Task<SqlConnection> OpenAsync(CancellationToken ct = default);
}

public sealed class SqlConnectionFactory(IOptions<SqlOptions> options) : ISqlConnectionFactory
{
    public async Task<SqlConnection> OpenAsync(CancellationToken ct = default)
    {
        var conn = new SqlConnection(options.Value.ConnectionString);
        await conn.OpenAsync(ct);
        return conn;
    }
}

public sealed class DbPing(ISqlConnectionFactory factory)
{
    public async Task<string> PingAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.ExecuteScalarAsync<string>(
            new CommandDefinition("SELECT DB_NAME() + ' @ ' + @@SERVERNAME", cancellationToken: ct)) ?? "";
    }
}
