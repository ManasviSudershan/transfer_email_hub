using Dapper;

namespace TransferAgent.Data;

public sealed record StatusFolder(string StatusKey, string FolderPath, string? Description, int SortOrder);

// The status -> mailbox folder map lives in Azure SQL (status_folders); edit rows there to rename a folder.
public sealed class StatusFolderRepository(ISqlConnectionFactory factory)
{
    public async Task<IReadOnlyList<StatusFolder>> GetAllAsync(CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<StatusFolder>(new CommandDefinition(
            @"SELECT status_key AS StatusKey, folder_path AS FolderPath, description AS Description, sort_order AS SortOrder
              FROM dbo.status_folders ORDER BY sort_order", cancellationToken: ct))).ToList();
    }
}
