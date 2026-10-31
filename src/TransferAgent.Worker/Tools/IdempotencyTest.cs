using Dapper;
using TransferAgent.Data;

namespace TransferAgent.Worker;

// Task 2.3 integration test against the real Azure SQL table. Cleans up its own rows.
public static class IdempotencyTest
{
    public static async Task<bool> RunAsync(ISqlConnectionFactory factory, SchemaMigrator schema, CancellationToken ct = default)
    {
        var failures = 0;
        void Check(bool ok, string what)
        {
            Console.WriteLine($"{(ok ? "PASS" : "FAIL")}  {what}");
            if (!ok) failures++;
        }

        await schema.ApplyAsync(ct);
        var repo = new ProcessedMessageRepository(factory);
        var run = Guid.NewGuid().ToString("N")[..8];
        var id = $"idemtest-{run}-a@test.invalid";
        var stuckId = $"idemtest-{run}-b@test.invalid";
        var longId = $"idemtest-{run}-" + new string('x', 600) + "@test.invalid";
        var keys = new[] { id, stuckId, longId }.Select(ProcessedMessageRepository.Key).ToArray();

        try
        {
            Check(!await repo.IsKnownAsync(id, ct), "a new Message-ID is unknown");
            Check(await repo.TryClaimAsync(id, "student@test.invalid", "Transcript", ct), "first claim succeeds");
            Check(!await repo.TryClaimAsync(id, "student@test.invalid", "Transcript", ct), "second claim of the same Message-ID is refused (duplicate)");
            Check(!await repo.TryClaimAsync($"<{id}>", null, null, ct), "angle brackets do not defeat the check");

            await repo.CompleteAsync(id, "BU-Transfer/01-Intake", "receipt sent", ct: ct);
            Check(!await repo.TryClaimAsync(id, null, null, ct), "still refused after the message is completed");

            var restarted = new ProcessedMessageRepository(factory); // a fresh instance, as after a worker restart
            Check(await restarted.IsKnownAsync(id, ct), "a restarted worker still knows the message (state is in Azure SQL)");
            Check(!await restarted.TryClaimAsync(id, null, null, ct), "a restarted worker cannot claim it again");

            var results = await Task.WhenAll(Enumerable.Range(0, 8).Select(_ => repo.TryClaimAsync(stuckId, "s@test.invalid", "Race", ct)));
            Check(results.Count(r => r) == 1, $"8 simultaneous claims: exactly one wins (winners: {results.Count(r => r)})");

            var stuck = await repo.GetStuckAsync(TimeSpan.Zero, ct);
            Check(stuck.Any(s => s.MessageId == ProcessedMessageRepository.Key(stuckId)), "claimed-but-not-completed message is reported as stuck");
            Check(stuck.All(s => s.MessageId != ProcessedMessageRepository.Key(id)), "completed message is not reported as stuck");

            Check(await repo.TryClaimAsync(longId, null, null, ct) && !await repo.TryClaimAsync(longId, null, null, ct), "a 600-character Message-ID is handled (hashed key)");
        }
        finally
        {
            await using var conn = await factory.OpenAsync(ct);
            await conn.ExecuteAsync("DELETE FROM dbo.processed_messages WHERE message_id IN @keys", new { keys });
        }

        Console.WriteLine(failures == 0 ? "ALL PASS" : $"{failures} FAILED");
        return failures == 0;
    }
}
