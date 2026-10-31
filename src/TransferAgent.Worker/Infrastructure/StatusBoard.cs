using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

// The Gmail folders are the status board: an email is filed when it arrives, but a case moves on afterwards (the syllabus arrives, the packet goes out, the
// evaluator decides) without any new email from the student. This sweep moves the case's emails that sit in a status folder (01 to 08) to the folder of the
// case's current status, so the board always shows where each case is. The audit and review folders (90, 91, 96 to 99) are never touched.
public sealed class StatusBoard(IMailGateway mail, StatusFolderRepository folders, ProcessedMessageRepository processed, CaseRepository cases, ILogger<StatusBoard> log)
{
    // case status -> status_folders key
    private static readonly Dictionary<string, string> KeyForStatus = new(StringComparer.OrdinalIgnoreCase)
    {
        ["INTAKE"] = "intake", ["NEEDS_INFO"] = "needs_info", ["AWAITING_SYLLABUS"] = "awaiting_syllabus", ["MATCHING"] = "matching",
        ["READY_FOR_EVALUATOR"] = "matching", ["WITH_EVALUATOR"] = "with_evaluator", ["DECISION_RECEIVED"] = "decision_received",
        ["READY_TO_POST"] = "ready_to_post", ["POSTING_SENT"] = "ready_to_post", ["CLOSED"] = "closed", ["HUMAN_REVIEW"] = "human_review",
    };

    // only these folders are swept: the audit and review folders are targets, never sources
    private static readonly HashSet<string> BoardKeys = ["intake", "needs_info", "awaiting_syllabus", "matching", "with_evaluator", "decision_received", "ready_to_post", "closed"];

    // Returns how many emails were moved.
    public async Task<int> SweepAsync(CancellationToken ct = default)
    {
        var all = await folders.GetAllAsync(ct);
        var pathOf = all.ToDictionary(f => f.StatusKey, f => f.FolderPath);
        var board = all.Where(f => BoardKeys.Contains(f.StatusKey)).ToList();
        var statusOf = new Dictionary<string, string?>();
        var moved = 0;

        foreach (var folder in board)
        {
            var listed = await mail.ListMessagesAsync(folder.FolderPath, ct);
            if (listed.Count == 0) continue;
            var caseOf = await processed.GetCaseIdsAsync(listed.Select(m => m.MessageId), ct);
            foreach (var m in listed)
            {
                if (!caseOf.TryGetValue(ProcessedMessageRepository.Key(m.MessageId), out var caseId)) continue;
                if (!statusOf.TryGetValue(caseId, out var status)) statusOf[caseId] = status = (await cases.FindAsync(caseId, ct))?.Status;
                if (status is null || !KeyForStatus.TryGetValue(status, out var key) || !pathOf.TryGetValue(key, out var target)) continue;
                if (string.Equals(target, folder.FolderPath, StringComparison.OrdinalIgnoreCase)) continue;
                try
                {
                    await mail.MoveAsync(folder.FolderPath, m.Uid, target, ct);
                    moved++;
                    log.LogInformation("Status board: {Case} \"{Subject}\" {From} -> {To}", caseId, m.Subject, folder.FolderPath, target);
                }
                catch (Exception ex) when (ex is not OperationCanceledException)
                {
                    log.LogWarning(ex, "Status board: could not move {Case} \"{Subject}\" to {To}; it will be tried again.", caseId, m.Subject, target);
                }
            }
        }
        return moved;
    }
}
