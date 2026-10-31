using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

public static class FolderSetup
{
    // Creates every folder listed in status_folders that the mailbox does not have yet. Safe to run repeatedly.
    public static async Task<bool> RunAsync(IMailGateway mail, SchemaMigrator schema, StatusFolderRepository repo, CancellationToken ct = default)
    {
        await schema.ApplyAsync(ct);
        var wanted = await repo.GetAllAsync(ct);
        await mail.ConnectAsync(ct);

        var before = new HashSet<string>(await mail.ListFoldersAsync(ct), StringComparer.OrdinalIgnoreCase);
        await mail.EnsureFoldersAsync(wanted.Select(f => f.FolderPath), ct);
        var after = new HashSet<string>(await mail.ListFoldersAsync(ct), StringComparer.OrdinalIgnoreCase);

        foreach (var f in wanted)
            Console.WriteLine($"{(after.Contains(f.FolderPath) ? (before.Contains(f.FolderPath) ? "exists " : "created") : "MISSING")}  {f.FolderPath}");

        var missing = wanted.Count(f => !after.Contains(f.FolderPath));
        var created = wanted.Count(f => !before.Contains(f.FolderPath) && after.Contains(f.FolderPath));
        Console.WriteLine($"{wanted.Count} folders in status_folders: {created} created, {wanted.Count - created - missing} already existed, {missing} missing");
        return missing == 0;
    }
}
