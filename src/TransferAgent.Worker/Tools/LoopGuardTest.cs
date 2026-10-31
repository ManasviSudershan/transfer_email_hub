using Dapper;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

// Task 2.4 integration test: GuardedMailSender + outbound_log against Azure SQL, with a stub gateway so no real mail is sent.
public static class LoopGuardTest
{
    private sealed class CountingGateway : IMailGateway
    {
        public int Sent;
        public Task<string> SendAsync(OutboundMessage message, CancellationToken ct = default) => Task.FromResult($"stub-{++Sent}@test.invalid");
        public Task ConnectAsync(CancellationToken ct = default) => throw new NotSupportedException();
        public Task<IReadOnlyList<string>> ListFoldersAsync(CancellationToken ct = default) => throw new NotSupportedException();
        public Task<int> CountMessagesAsync(string folder, CancellationToken ct = default) => throw new NotSupportedException();
        public Task EnsureFoldersAsync(IEnumerable<string> folders, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<IReadOnlyList<MessageRef>> ListMessagesAsync(string folder = "INBOX", CancellationToken ct = default) => throw new NotSupportedException();
        public Task<InboundMessage> GetMessageAsync(string folder, uint uid, CancellationToken ct = default) => throw new NotSupportedException();
        public Task CopyAsync(string folder, uint uid, string destination, CancellationToken ct = default) => throw new NotSupportedException();
        public Task MoveAsync(string folder, uint uid, string destination, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<bool> WaitForNewMailAsync(TimeSpan timeout, CancellationToken ct = default) => throw new NotSupportedException();
        public ValueTask DisposeAsync() => ValueTask.CompletedTask;
    }

    public static async Task<bool> RunAsync(ISqlConnectionFactory factory, SchemaMigrator schema, CancellationToken ct = default)
    {
        var failures = 0;
        void Check(bool ok, string what)
        {
            Console.WriteLine($"{(ok ? "PASS" : "FAIL")}  {what}");
            if (!ok) failures++;
        }

        await schema.ApplyAsync(ct);
        const string own = "bu.transfer.intake@gmail.com";
        const string daemon = "mailer-daemon@googlemail.com";
        var gateway = new CountingGateway();
        var log = new OutboundLogRepository(factory);
        var sender = new GuardedMailSender(gateway, log, Options.Create(new MailOptions { User = own }), NullLogger<GuardedMailSender>.Instance);
        var tag = Guid.NewGuid().ToString("N")[..8];
        var student = $"looptest-{tag}@test.invalid";
        var other = $"looptest-{tag}-b@test.invalid";
        var marker = $"looptest-{tag}";

        try
        {
            // The per-recipient rate limit is switched off (OutboundRules.MaxPerRecipientPerHour = 0): repeated mail to one address is delivered.
            var attempts = 40;
            var outcomes = new List<SendOutcome>();
            for (var i = 0; i < attempts; i++)
                outcomes.Add(await sender.SendAsync(new OutboundMessage(student, "Re: status " + marker, "body"), "status", ct: ct));
            Check(outcomes.All(o => o.Sent) && gateway.Sent == attempts, $"no rate limit: all {attempts} messages to one recipient were sent (sent {outcomes.Count(o => o.Sent)}, gateway {gateway.Sent})");
            Check((await sender.SendAsync(new OutboundMessage(other, "Receipt " + marker, "body"), "receipt", ct: ct)).Sent, "a different recipient is delivered to as well");

            // the other safeguards are still on
            var self = await sender.SendAsync(new OutboundMessage(own, "to self " + marker, "body"), "status", ct: ct);
            Check(!self.Sent && gateway.Sent == attempts + 1, "sending to the system's own mailbox is still blocked");
            var bounce = await sender.SendAsync(new OutboundMessage(daemon, "reply to bounce " + marker, "body"), "status", ct: ct);
            Check(!bounce.Sent && gateway.Sent == attempts + 1, "replying to mailer-daemon is still blocked");

            await using var conn = await factory.OpenAsync(ct);
            var blocked = await conn.ExecuteScalarAsync<int>(
                "SELECT COUNT(*) FROM dbo.outbound_log WHERE subject LIKE @like AND blocked = 1 AND block_reason IS NOT NULL", new { like = "%" + marker });
            Check(blocked == 2, $"the 2 blocked attempts are recorded in outbound_log with reasons ({blocked} rows)");
        }
        finally
        {
            await using var conn = await factory.OpenAsync(ct);
            await conn.ExecuteAsync("DELETE FROM dbo.outbound_log WHERE subject LIKE @like", new { like = "%" + marker });
        }

        Console.WriteLine(failures == 0 ? "ALL PASS" : $"{failures} FAILED");
        return failures == 0;
    }
}
