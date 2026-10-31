namespace TransferAgent.Mail;

// One implementation per mail provider (ImapMailGateway now, GraphMailGateway if Outlook is ever used).
// Not thread-safe: one worker loop owns one gateway.
public interface IMailGateway : IAsyncDisposable
{
    // Safe to call repeatedly: logs in again only if the connection was lost.
    Task ConnectAsync(CancellationToken ct = default);
    Task<IReadOnlyList<string>> ListFoldersAsync(CancellationToken ct = default);
    Task<int> CountMessagesAsync(string folder, CancellationToken ct = default);

    // Creates any folder in the list that does not exist yet (Gmail shows them as labels).
    Task EnsureFoldersAsync(IEnumerable<string> folders, CancellationToken ct = default);

    // Every message in the folder, oldest first, headers only. Read/unread is ignored on purpose: a person opening a
    // message in Outlook must not hide it from the worker. The caller skips Message-IDs it has already processed.
    Task<IReadOnlyList<MessageRef>> ListMessagesAsync(string folder = "INBOX", CancellationToken ct = default);

    Task<InboundMessage> GetMessageAsync(string folder, uint uid, CancellationToken ct = default);

    // Adds the message to another folder (a Gmail label) without removing it from this one.
    Task CopyAsync(string folder, uint uid, string destination, CancellationToken ct = default);

    Task MoveAsync(string folder, uint uid, string destination, CancellationToken ct = default);

    // Files a copy of a message in one of our own folders without sending it. Gateways that cannot do this simply skip it.
    Task AppendAsync(string folder, OutboundMessage message, CancellationToken ct = default) => Task.CompletedTask;

    // Returns the Message-ID (no angle brackets) of the message as sent, for threading.
    Task<string> SendAsync(OutboundMessage message, CancellationToken ct = default);

    // Waits (IMAP IDLE) until the INBOX grows or the timeout passes. True if new mail arrived.
    Task<bool> WaitForNewMailAsync(TimeSpan timeout, CancellationToken ct = default);
}
