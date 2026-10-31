using TransferAgent.Core.Routing;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

// Prints the routing decision for every message in the INBOX. Read-only: nothing is claimed, moved, sent or marked.
public static class RouteDryRun
{
    public static async Task RunAsync(IMailGateway mail, FactsBuilder builder, StatusFolderRepository folders, SchemaMigrator schema, CancellationToken ct = default)
    {
        await schema.ApplyAsync(ct);
        var map = (await folders.GetAllAsync(ct)).ToDictionary(f => f.StatusKey, f => f.FolderPath);
        await mail.ConnectAsync(ct);

        var refs = await mail.ListMessagesAsync("INBOX", ct);
        Console.WriteLine($"INBOX has {refs.Count} message(s). Dry run: nothing will be moved.");
        foreach (var r in refs)
        {
            var m = await mail.GetMessageAsync("INBOX", r.Uid, ct);
            var d = Router.RouteInbound(await builder.BuildAsync(m, ct));
            var target = d.StatusKey is null ? "(stay)" : map.TryGetValue(d.StatusKey, out var p) ? p : $"?? {d.StatusKey} not in status_folders";
            Console.WriteLine();
            Console.WriteLine($"From: {m.FromAddress}   Subject: {m.Subject}");
            Console.WriteLine($"  -> {d.Rule}  {target}  [{d.Action}]  {d.Reason}");
        }
    }
}
