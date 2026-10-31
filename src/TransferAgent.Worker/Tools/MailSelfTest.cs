using System.Text;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

// Task 2.1 integration test: the intake mailbox sends itself a message and the gateway reads, inspects and moves it.
// Leaves one message in the BU-Transfer/zz-selftest label per run; delete that label in Gmail when finished.
public static class MailSelfTest
{
    private const string TestFolder = "BU-Transfer/zz-selftest";

    public static async Task<bool> RunAsync(IMailGateway mail, string selfAddress, CancellationToken ct = default)
    {
        var failures = 0;
        void Check(bool ok, string what, string? detail = null)
        {
            Console.WriteLine($"{(ok ? "PASS" : "FAIL")}  {what}{(detail is null ? "" : $" ({detail})")}");
            if (!ok) failures++;
        }

        await mail.ConnectAsync(ct);
        Check(true, "connect (IMAP login)");

        await mail.EnsureFoldersAsync([TestFolder], ct);
        var folders = await mail.ListFoldersAsync(ct);
        Check(folders.Contains(TestFolder, StringComparer.OrdinalIgnoreCase), "EnsureFolders created a nested folder", TestFolder);
        await mail.EnsureFoldersAsync([TestFolder], ct);
        folders = await mail.ListFoldersAsync(ct);
        Check(folders.Count(f => f.Equals(TestFolder, StringComparison.OrdinalIgnoreCase)) == 1, "EnsureFolders is idempotent");

        var tag = Guid.NewGuid().ToString("N")[..8];
        var subject = $"[selftest {tag}] gateway round trip";
        var payload = $"selftest-payload-{tag}";
        // Start waiting first (IMAP connection), then send over SMTP (separate connection), so delivery cannot beat the wait.
        var started = DateTime.UtcNow;
        var waiting = mail.WaitForNewMailAsync(TimeSpan.FromSeconds(60), ct);
        await Task.Delay(2000, ct);
        var sendStart = DateTime.UtcNow;
        var sentId = await mail.SendAsync(new OutboundMessage(
            selfAddress, subject, "Plain text body.", "<p>HTML body.</p>",
            Attachments: [new MailAttachment("hello.txt", "text/plain", Encoding.UTF8.GetBytes(payload))]), ct);
        var sendSeconds = (DateTime.UtcNow - sendStart).TotalSeconds;
        Check(!string.IsNullOrWhiteSpace(sentId), "SendAsync (SMTP) returned a Message-ID", $"{sendSeconds:0.0}s");

        var woke = await waiting;
        Check(woke, "WaitForNewMail (IDLE) woke when the message arrived", $"{(DateTime.UtcNow - started).TotalSeconds:0.0}s after start, {(DateTime.UtcNow - sendStart).TotalSeconds - sendSeconds:0.0}s after send finished");

        InboundMessage? got = null;
        var deadline = DateTime.UtcNow.AddSeconds(90);
        while (got is null && DateTime.UtcNow < deadline)
        {
            var found = (await mail.ListMessagesAsync("INBOX", ct)).FirstOrDefault(m => m.Subject == subject);
            if (found is not null) got = await mail.GetMessageAsync("INBOX", found.Uid, ct);
            if (got is null) await mail.WaitForNewMailAsync(TimeSpan.FromSeconds(10), ct);
        }
        Check(got is not null, "message arrived and ListMessages + GetMessage found it");
        if (got is null) return false;

        Check(got.FromAddress.Equals(selfAddress, StringComparison.OrdinalIgnoreCase), "From parsed", got.FromAddress);
        Check(got.TextBody.Contains("Plain text body."), "text body parsed");
        Check(got.HtmlBody?.Contains("HTML body.") == true, "HTML body parsed");
        Check(got.Attachments.Count == 1 && got.Attachments[0].FileName == "hello.txt"
              && Encoding.UTF8.GetString(got.Attachments[0].Content) == payload, "attachment name and bytes intact");
        Check(got.Headers.TryGetValue("Auto-Submitted", out var auto) && auto == "auto-generated", "Auto-Submitted header present");
        Console.WriteLine($"INFO  Message-ID sent={sentId} received={got.MessageId} (same: {sentId == got.MessageId})");
        Console.WriteLine($"INFO  Authentication-Results: {(got.Headers.TryGetValue("Authentication-Results", out var ar) ? ar[..Math.Min(120, ar.Length)] : "(none: normal for mail sent to itself)")}");

        await mail.MoveAsync("INBOX", got.Uid, TestFolder, ct);
        var stillThere = (await mail.ListMessagesAsync("INBOX", ct)).Any(m => m.Subject == subject);
        Check(!stillThere, "MoveAsync removed it from INBOX");
        Check(await mail.CountMessagesAsync(TestFolder, ct) >= 1, "message is in the destination folder");

        Console.WriteLine(failures == 0 ? "ALL PASS" : $"{failures} FAILED");
        return failures == 0;
    }
}
