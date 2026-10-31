using MailKit;
using MailKit.Net.Imap;
using MailKit.Net.Smtp;
using MailKit.Search;
using MailKit.Security;
using Microsoft.Extensions.Options;
using MimeKit;
using MimeKit.Utils;

namespace TransferAgent.Mail;

public sealed class ImapMailGateway : IMailGateway
{
    // Headers the routing rules need (R1 auto-reply/bounce, R2 SPF/DKIM). Everything else is ignored.
    private static readonly string[] KeptHeaders =
    [
        "Authentication-Results", "Auto-Submitted", "Precedence", "X-Auto-Response-Suppress",
        "List-Id", "List-Unsubscribe", "Return-Path", "X-Failed-Recipients", "Reply-To",
    ];

    private readonly MailOptions _options;
    private readonly ImapClient _imap = new();

    public ImapMailGateway(IOptions<MailOptions> options) => _options = options.Value;

    private string Password => _options.AppPassword.Replace(" ", "");

    public async Task ConnectAsync(CancellationToken ct = default)
    {
        if (!_imap.IsConnected)
            await _imap.ConnectAsync(_options.ImapHost, _options.ImapPort, SecureSocketOptions.SslOnConnect, ct);
        if (!_imap.IsAuthenticated)
            await _imap.AuthenticateAsync(_options.User, Password, ct);
    }

    public async Task<IReadOnlyList<string>> ListFoldersAsync(CancellationToken ct = default)
    {
        var folders = await _imap.GetFoldersAsync(_imap.PersonalNamespaces[0], cancellationToken: ct);
        return folders.Select(f => f.FullName).ToList();
    }

    public async Task<int> CountMessagesAsync(string folder, CancellationToken ct = default)
    {
        var f = await _imap.GetFolderAsync(folder, ct);
        await f.OpenAsync(FolderAccess.ReadOnly, ct);
        var count = f.Count;
        await f.CloseAsync(false, ct);
        return count;
    }

    public async Task EnsureFoldersAsync(IEnumerable<string> folders, CancellationToken ct = default)
    {
        var existing = new HashSet<string>(await ListFoldersAsync(ct), StringComparer.OrdinalIgnoreCase);
        var root = await _imap.GetFolderAsync(_imap.PersonalNamespaces[0].Path, ct);
        foreach (var name in folders.Where(n => !existing.Contains(n)))
            await CreatePathAsync(root, name, ct);
    }

    // "BU-Transfer/01-Intake" creates the parent first when it is missing.
    private async Task CreatePathAsync(IMailFolder root, string path, CancellationToken ct)
    {
        IMailFolder current = root;
        foreach (var part in path.Split('/', StringSplitOptions.RemoveEmptyEntries))
        {
            var children = await current.GetSubfoldersAsync(false, ct);
            var next = children.FirstOrDefault(c => string.Equals(c.Name, part, StringComparison.OrdinalIgnoreCase));
            current = next ?? (await current.CreateAsync(part, true, ct))!;
        }
    }

    public async Task<IReadOnlyList<MessageRef>> ListMessagesAsync(string folder = "INBOX", CancellationToken ct = default)
    {
        var f = await _imap.GetFolderAsync(folder, ct);
        await f.OpenAsync(FolderAccess.ReadOnly, ct);
        if (f.Count == 0) return [];
        var items = await f.FetchAsync(0, -1, MessageSummaryItems.UniqueId | MessageSummaryItems.Envelope, ct);
        return items.OrderBy(i => i.UniqueId.Id)
            .Select(i => new MessageRef(folder, i.UniqueId.Id,
                Strip(i.Envelope?.MessageId ?? $"missing-{f.UidValidity}-{i.UniqueId.Id}"),
                i.Envelope?.Subject ?? ""))
            .ToList();
    }

    public async Task<InboundMessage> GetMessageAsync(string folder, uint uid, CancellationToken ct = default)
    {
        var f = await _imap.GetFolderAsync(folder, ct);
        await f.OpenAsync(FolderAccess.ReadOnly, ct);
        return Map(folder, uid, await f.GetMessageAsync(new UniqueId(uid), ct));
    }

    public async Task CopyAsync(string folder, uint uid, string destination, CancellationToken ct = default)
    {
        var source = await _imap.GetFolderAsync(folder, ct);
        var target = await _imap.GetFolderAsync(destination, ct);
        await source.OpenAsync(FolderAccess.ReadWrite, ct);
        await source.CopyToAsync(new UniqueId(uid), target, ct);
    }

    public async Task MoveAsync(string folder, uint uid, string destination, CancellationToken ct = default)
    {
        var source = await _imap.GetFolderAsync(folder, ct);
        var target = await _imap.GetFolderAsync(destination, ct);
        await source.OpenAsync(FolderAccess.ReadWrite, ct);
        await source.MoveToAsync(new UniqueId(uid), target, ct);
    }

    public async Task<string> SendAsync(OutboundMessage message, CancellationToken ct = default)
    {
        // ".invalid" is a reserved name that never exists: the tests and the demo use it for their made-up students and evaluators, so even if the live
        // worker meets such a case it can never send a real email (or a bounce) to anyone.
        if (message.To.Trim().EndsWith(".invalid", StringComparison.OrdinalIgnoreCase)) return $"not-sent-{Guid.NewGuid():N}@test.invalid";

        var mime = BuildMime(message);
        using var smtp = new SmtpClient();
        await smtp.ConnectAsync(_options.SmtpHost, _options.SmtpPort,
            _options.SmtpPort == 465 ? SecureSocketOptions.SslOnConnect : SecureSocketOptions.StartTls, ct);
        await smtp.AuthenticateAsync(_options.User, Password, ct);
        await smtp.SendAsync(mime, ct);
        await smtp.DisconnectAsync(true, ct);
        return mime.MessageId;
    }

    // Files a copy of a message in one of our own folders without sending it (used for the staff alerts in 97-Escalations).
    public async Task AppendAsync(string folder, OutboundMessage message, CancellationToken ct = default)
    {
        var target = await _imap.GetFolderAsync(folder, ct);
        await target.AppendAsync(BuildMime(message), MessageFlags.Seen, ct);
    }

    private MimeMessage BuildMime(OutboundMessage message)
    {
        var mime = new MimeMessage();
        mime.From.Add(MailboxAddress.Parse(_options.User));
        mime.To.Add(MailboxAddress.Parse(message.To));
        mime.Subject = message.Subject;
        mime.MessageId = MimeUtils.GenerateMessageId(_options.User.Split('@').Last());
        if (!string.IsNullOrWhiteSpace(message.InReplyTo)) mime.InReplyTo = Strip(message.InReplyTo);
        foreach (var r in message.References ?? []) mime.References.Add(Strip(r));

        // Marks our own mail so that auto-reply and loop protection (task 2.4) can recognise it.
        mime.Headers.Add("Auto-Submitted", "auto-generated");
        foreach (var (k, v) in message.Headers ?? new Dictionary<string, string>())
        {
            mime.Headers.Remove(k);
            mime.Headers.Add(k, v);
        }

        var body = new BodyBuilder { TextBody = message.TextBody, HtmlBody = message.HtmlBody };
        foreach (var a in message.Attachments ?? [])
            body.Attachments.Add(a.FileName, a.Content, ContentType.Parse(a.ContentType));
        mime.Body = body.ToMessageBody();
        return mime;
    }

    // IMAP IDLE (the server pushes a notification when the INBOX grows). On Gmail the push can lag delivery by ~25 s
    // (measured in task 2.1), which is acceptable here. Falls back to a NOOP poll if the server has no IDLE.
    // Callers should pass a timeout well under 29 minutes: servers drop idle connections after that.
    public async Task<bool> WaitForNewMailAsync(TimeSpan timeout, CancellationToken ct = default)
    {
        var inbox = _imap.Inbox;
        if (!inbox.IsOpen) await inbox.OpenAsync(FolderAccess.ReadOnly, ct);
        var before = inbox.Count;

        using var done = new CancellationTokenSource(timeout);
        void OnCountChanged(object? s, EventArgs e)
        {
            if (inbox.Count > before) done.Cancel();
        }

        inbox.CountChanged += OnCountChanged;
        try
        {
            if (_imap.Capabilities.HasFlag(ImapCapabilities.Idle))
                await _imap.IdleAsync(done.Token, ct);
            else
                while (!done.IsCancellationRequested && inbox.Count <= before)
                {
                    await _imap.NoOpAsync(ct);
                    await Task.Delay(TimeSpan.FromSeconds(3), done.Token);
                }
        }
        catch (OperationCanceledException) when (!ct.IsCancellationRequested) { }
        finally { inbox.CountChanged -= OnCountChanged; }
        return inbox.Count > before;
    }

    public async ValueTask DisposeAsync()
    {
        if (_imap.IsConnected) await _imap.DisconnectAsync(true);
        _imap.Dispose();
    }

    private static InboundMessage Map(string folder, uint uid, MimeMessage m)
    {
        var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (var name in KeptHeaders)
        {
            var value = m.Headers[name];
            if (!string.IsNullOrWhiteSpace(value)) headers[name] = string.Join(' ', value.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
        }

        var from = m.From.Mailboxes.FirstOrDefault();
        return new InboundMessage(
            folder, uid,
            Strip(m.MessageId ?? $"missing-{folder}-{uid}"),
            m.InReplyTo is null ? null : Strip(m.InReplyTo),
            m.References.Select(Strip).ToList(),
            (from?.Address ?? "").ToLowerInvariant(),
            string.IsNullOrWhiteSpace(from?.Name) ? null : from!.Name,
            m.To.Mailboxes.Select(x => x.Address.ToLowerInvariant()).ToList(),
            m.Subject ?? "",
            m.Date,
            m.TextBody ?? "",
            m.HtmlBody,
            headers,
            m.Attachments.Select(ToAttachment).ToList());
    }

    private static MailAttachment ToAttachment(MimeEntity entity)
    {
        using var ms = new MemoryStream();
        if (entity is MimePart part)
        {
            part.Content?.DecodeTo(ms);
            return new MailAttachment(part.FileName ?? "attachment", part.ContentType.MimeType, ms.ToArray());
        }
        entity.WriteTo(ms);
        return new MailAttachment("message.eml", entity.ContentType.MimeType, ms.ToArray());
    }

    private static string Strip(string id) => id.Trim().Trim('<', '>');
}
