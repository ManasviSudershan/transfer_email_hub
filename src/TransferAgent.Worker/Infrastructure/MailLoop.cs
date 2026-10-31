using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

// The live loop (plan section 3): fetch -> skip what is known -> route and act -> file -> wait for new mail.
public sealed class MailLoop(
    IMailGateway mail,
    MessageProcessor processor,
    ProcessedMessageRepository processed,
    StatusFolderRepository folders,
    StatusBoard board,
    SchemaMigrator schema,
    LoopHealth health,
    ILogger<MailLoop> log) : BackgroundService
{
    private static readonly TimeSpan IdleTimeout = TimeSpan.FromSeconds(60);
    private static readonly TimeSpan RetryDelay = TimeSpan.FromSeconds(15);

    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        health.MailLoopEnabled = true;
        // A failure to start (network down, Gmail unreachable, database asleep) is retried instead of leaving a running worker that does nothing.
        while (!ct.IsCancellationRequested)
        {
            try
            {
                await schema.ApplyAsync(ct);
                await mail.ConnectAsync(ct);
                await mail.EnsureFoldersAsync((await folders.GetAllAsync(ct)).Select(f => f.FolderPath), ct);
                log.LogInformation("Mail loop started: status folders ready, waiting for mail.");

                foreach (var s in await processed.GetStuckAsync(TimeSpan.FromMinutes(10), ct))
                    log.LogWarning("Stuck message (claimed, never completed): {MessageId} from {Sender} \"{Subject}\" since {Since:u}. " +
                                   "Check what happened, then delete its row from processed_messages to let the worker retry it.", s.MessageId, s.Sender, s.Subject, s.ClaimedAt);
                break;
            }
            catch (OperationCanceledException) when (ct.IsCancellationRequested)
            {
                return;
            }
            catch (Exception ex)
            {
                log.LogError(ex, "Mail loop could not start; retrying in {Seconds}s.", RetryDelay.TotalSeconds);
                try { await Task.Delay(RetryDelay, ct); } catch (OperationCanceledException) { return; }
            }
        }

        var notBuilt = new HashSet<string>(); // messages waiting for an agent that does not exist yet: do not re-download them every pass
        while (!ct.IsCancellationRequested)
        {
            try
            {
                await mail.ConnectAsync(ct); // no-op while connected, reconnects after a dropped connection
                // Pass again while a pass finds work: mail that arrived during a pass would otherwise sit until the next
                // timeout, because the wait only notices messages that arrive after it starts.
                while (await PassAsync(notBuilt, ct) > 0) { }
                // cases move on without a new email: keep every case's emails in the folder of its current status
                try { await board.SweepAsync(ct); }
                catch (Exception ex) when (ex is not OperationCanceledException) { log.LogWarning(ex, "Status board sweep failed; it will run again after the next wait."); }
                health.LastPassAt = DateTime.UtcNow; health.Passes++; health.LastError = null;
                await mail.WaitForNewMailAsync(IdleTimeout, ct);
            }
            catch (OperationCanceledException) when (ct.IsCancellationRequested)
            {
                break;
            }
            catch (Exception ex)
            {
                health.LastError = ex.GetType().Name;
                log.LogError(ex, "Mail loop pass failed; retrying in {Seconds}s.", RetryDelay.TotalSeconds);
                try { await Task.Delay(RetryDelay, ct); } catch (OperationCanceledException) { break; }
            }
        }
        log.LogInformation("Mail loop stopped.");
    }

    // Returns how many messages this pass processed successfully. Failures are not counted, so a message that keeps
    // failing cannot make the loop spin: it is retried after the next wait instead.
    private async Task<int> PassAsync(HashSet<string> notBuilt, CancellationToken ct)
    {
        var seen = 0;
        foreach (var r in await mail.ListMessagesAsync("INBOX", ct))
        {
            if (notBuilt.Contains(r.MessageId) || await processed.IsKnownAsync(r.MessageId, ct)) continue;
            try
            {
                var result = await processor.ProcessAsync(await mail.GetMessageAsync("INBOX", r.Uid, ct), ct);
                if (result.Status == ProcessStatus.Processed) seen++;
                if (result.Status == ProcessStatus.NotBuiltYet)
                {
                    notBuilt.Add(r.MessageId);
                    log.LogInformation("Left in the INBOX: \"{Subject}\" ({Detail})", r.Subject, result.Detail);
                }
            }
            catch (Exception ex) when (ex is not OperationCanceledException)
            {
                // The claim stays in 'processing', so the message is reported as stuck instead of being retried blindly.
                log.LogError(ex, "Failed while processing \"{Subject}\" ({MessageId}); it is marked stuck.", r.Subject, r.MessageId);
            }
        }
        return seen;
    }
}
