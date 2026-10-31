namespace TransferAgent.Mail;

public sealed record MailAttachment(string FileName, string ContentType, byte[] Content);

// Lightweight listing entry: enough to decide whether a message is new without downloading it.
public sealed record MessageRef(string Folder, uint Uid, string MessageId, string Subject);

// Message-ID, In-Reply-To and References are stored without angle brackets.
public sealed record InboundMessage(
    string Folder,
    uint Uid,
    string MessageId,
    string? InReplyTo,
    IReadOnlyList<string> References,
    string FromAddress,
    string? FromName,
    IReadOnlyList<string> To,
    string Subject,
    DateTimeOffset Date,
    string TextBody,
    string? HtmlBody,
    IReadOnlyDictionary<string, string> Headers,
    IReadOnlyList<MailAttachment> Attachments);

public sealed record OutboundMessage(
    string To,
    string Subject,
    string TextBody,
    string? HtmlBody = null,
    string? InReplyTo = null,
    IReadOnlyList<string>? References = null,
    IReadOnlyList<MailAttachment>? Attachments = null,
    IReadOnlyDictionary<string, string>? Headers = null);
