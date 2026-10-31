using MailKit.Security;
using Microsoft.Extensions.Options;
using TransferAgent.Agents;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

// Phase 0 startup checks. The real poll loop replaces this in Phase 2.
public sealed class MailWorker(
    IMailGateway mail,
    ModelPing model,
    DbPing db,
    IOptions<SqlOptions> sql,
    IOptions<AzureOpenAiOptions> ai,
    IHostApplicationLifetime lifetime,
    ILogger<MailWorker> log) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        try
        {
            await CheckImap(ct);
            await CheckModel(ct);
            await CheckSql(ct);
        }
        finally
        {
            lifetime.StopApplication();
        }
    }

    private async Task CheckImap(CancellationToken ct)
    {
        try
        {
            await mail.ConnectAsync(ct);
            log.LogInformation("PASS  IMAP login OK");
            var folders = await mail.ListFoldersAsync(ct);
            log.LogInformation("PASS  Listed {Count} folders: {Folders}", folders.Count, string.Join(", ", folders));
            log.LogInformation("PASS  INBOX has {Count} messages", await mail.CountMessagesAsync("INBOX", ct));
        }
        catch (AuthenticationException ex)
        {
            log.LogError("FAIL  IMAP login rejected: {Message}. Check 2-Step Verification, App Password (not the Gmail password), IMAP enabled.", ex.Message);
        }
        catch (Exception ex)
        {
            log.LogError(ex, "FAIL  IMAP check");
        }
    }

    private async Task CheckSql(CancellationToken ct)
    {
        if (string.IsNullOrWhiteSpace(sql.Value.ConnectionString))
        {
            log.LogWarning("SKIP  Azure SQL: set Sql:ConnectionString with user-secrets (task 0.5).");
            return;
        }
        try
        {
            log.LogInformation("PASS  Azure SQL connected: {Db}", await db.PingAsync(ct));
        }
        catch (Exception ex)
        {
            log.LogError("FAIL  Azure SQL: {Type}: {Message}. Check the firewall rule for your IP and the connection string.", ex.GetType().Name, ex.Message);
        }
    }

    private async Task CheckModel(CancellationToken ct)
    {
        var o = ai.Value;
        if (string.IsNullOrWhiteSpace(o.ApiKey))
        {
            log.LogWarning("SKIP  gpt-4o: set AzureOpenAI:ApiKey with user-secrets.");
            return;
        }
        try
        {
            var r = await model.PingAsync(ct);
            log.LogInformation("PASS  gpt-4o replied \"{Reply}\" (model {Model}, deployment {Deployment}, tokens in/out {In}/{Out})",
                r.Reply, r.Model, o.ChatDeployment, r.InputTokens, r.OutputTokens);
            log.LogInformation("INFO  Config notes: region={Region} quotaTPM={Quota} retires={Retire} embeddings={Emb}",
                o.Region, o.TokensPerMinuteQuota?.ToString() ?? "(not set)", o.RetirementDate ?? "(not set)", o.EmbeddingDeployment ?? "none -> BM25");
        }
        catch (Exception ex)
        {
            log.LogError("FAIL  gpt-4o: {Type}: {Message}. Check endpoint, key, and that ChatDeployment is the deployment NAME.", ex.GetType().Name, ex.Message);
        }
    }
}
