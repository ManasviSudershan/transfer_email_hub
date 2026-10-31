using Microsoft.Extensions.Options;
using TransferAgent.Core.Routing;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

public sealed record SendOutcome(bool Sent, string? MessageId, string? BlockedReason);

// The only way agents send mail. Applies the outbound circuit breaker, then records the result in outbound_log.
public sealed class GuardedMailSender(IMailGateway mail, OutboundLogRepository log, IOptions<MailOptions> options, ILogger<GuardedMailSender> logger)
{
    public async Task<SendOutcome> SendAsync(OutboundMessage message, string kind, string? caseId = null, CancellationToken ct = default)
    {
        var recent = TransferAgent.Core.Routing.OutboundRules.MaxPerRecipientPerHour > 0 ? await log.CountSentLastHourAsync(message.To, ct) : 0;
        var decision = OutboundRules.Check(message.To, options.Value.User, recent);
        if (!decision.Allowed)
        {
            logger.LogWarning("Send blocked to {To}: {Reason}", message.To, decision.Reason);
            await log.RecordAsync(message.To, message.Subject, null, kind, true, decision.Reason, caseId, ct);
            return new SendOutcome(false, null, decision.Reason);
        }

        var id = await mail.SendAsync(message, ct);
        await log.RecordAsync(message.To, message.Subject, id, kind, false, null, caseId, ct);
        return new SendOutcome(true, id, null);
    }
}
