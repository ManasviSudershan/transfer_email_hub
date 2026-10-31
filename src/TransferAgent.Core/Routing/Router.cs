namespace TransferAgent.Core.Routing;

public enum SenderRole { Unknown, Student, Evaluator }

// How the case tag in the subject relates to the sender (resolved from Azure SQL by the caller).
public enum CaseTagStatus { None, Unknown, OwnedBySender, OwnedByOther }

// What an agent should do next. Folder moves are decided by StatusKey; actions are carried out by the agents (later tasks).
public enum RouteAction
{
    Ignore, AlertStaff, CaptureDecision, MatchSyllabus, IntakeAndParse,
    ReplyNeedsInfo, ReplyUnknownSender, AnswerStatus, NewInstitution, HumanReview, ClosePosted,
}

// StatusKey is a key of the status_folders table (intake, needs_info, ...). Null means "leave it where it is".
public sealed record RouteDecision(string Rule, string? StatusKey, RouteAction Action, string Reason);

public sealed record InboundFacts(
    AutoMailVerdict Auto,
    bool AuthPassed,
    bool HasUnsafeAttachment,
    bool HasAttachment,
    bool HasReadableDocument,
    SenderRole Sender,
    bool HasDecisionTag,
    bool DecisionTokenValid,
    CaseTagStatus CaseTag,
    bool HasCourseLink = false,    // a web link next to a course code: a syllabus sent as a link (task 4.3)
    bool HasPostedCommand = false, // a line "POSTED <case id>" (task 7.3)
    bool SenderIsStaff = false);   // the sender is a Credit Evaluation staff address

public sealed record ParseFacts(bool InstitutionKnown, bool LowConfidence);

// Plan section 5: the routing rules, checked in order, first match wins. Pure code, no AI, no I/O.
public static class Router
{
    public static RouteDecision RouteInbound(InboundFacts f)
    {
        // R1: auto-reply, bounce, newsletter -> ignore. The system's own mail is filed with the outbound audit copies.
        if (f.Auto.IsAuto)
            return f.Auto.Kind == AutoMailKind.OwnMessage
                ? new("R1", "outbound_log", RouteAction.Ignore, f.Auto.Reason)
                : new("R1", "quarantine", RouteAction.Ignore, $"{f.Auto.Kind}: {f.Auto.Reason}");

        // R2: failed sender authentication, or an executable / macro attachment.
        if (!f.AuthPassed)
            return new("R2", "quarantine", RouteAction.AlertStaff, "sender failed SPF/DKIM/DMARC or Authentication-Results is missing");
        if (f.HasUnsafeAttachment)
            return new("R2", "quarantine", RouteAction.AlertStaff, "executable or macro-enabled attachment");

        // R3: an evaluator decision reply. R3b (added for the forged-reply demo): a decision tag from anyone or anything else.
        if (f.HasDecisionTag)
            return f.Sender == SenderRole.Evaluator && f.DecisionTokenValid
                ? new("R3", "evaluator_replies", RouteAction.CaptureDecision, "evaluator on the allowlist with a valid decision token")
                : new("R3b", "quarantine", RouteAction.AlertStaff,
                    f.Sender != SenderRole.Evaluator ? "decision tag from a sender not on the evaluator allowlist" : "decision tag with an invalid token");

        // R11: Credit Evaluation staff close a case they have posted. The same words from anyone else are a forged close and are quarantined.
        if (f.HasPostedCommand)
            return f.SenderIsStaff
                ? new("R11", "closed", RouteAction.ClosePosted, "POSTED reply from Credit Evaluation staff")
                : new("R11b", "quarantine", RouteAction.AlertStaff, "POSTED command from a sender who is not Credit Evaluation staff");

        if (f.CaseTag != CaseTagStatus.None)
        {
            if (f.CaseTag != CaseTagStatus.OwnedBySender)
                return new("R10", "human_review", RouteAction.HumanReview,
                    f.CaseTag == CaseTagStatus.Unknown ? "case tag does not match any case" : "case tag belongs to a different student");

            // R4: syllabus (or any document) for the sender's own case.
            if (f.HasReadableDocument || f.HasCourseLink)
                return new("R4", "matching", RouteAction.MatchSyllabus, f.HasReadableDocument ? "document received for an open case" : "course link received for an open case");
            // R9: a free-text question about the sender's own case.
            if (!f.HasAttachment)
                return new("R9", null, RouteAction.AnswerStatus, "question about an existing case");
            return new("R6", "needs_info", RouteAction.ReplyNeedsInfo, "attachment could not be read (type or size)");
        }

        // Evaluators only ever send decision replies; anything else from them is for a person.
        if (f.Sender == SenderRole.Evaluator)
            return new("R10", "human_review", RouteAction.HumanReview, "evaluator mail without a decision tag");

        // R6: new email with no usable attachment (the plan checks R6 before R7).
        if (!f.HasReadableDocument)
            return new("R6", "needs_info", RouteAction.ReplyNeedsInfo, f.HasAttachment ? "attachment could not be read (type or size)" : "no attachment");

        // R5 / R7: a readable document from a known student starts a case; from anyone else it gets "use your registered email".
        return f.Sender == SenderRole.Student
            ? new("R5", "intake", RouteAction.IntakeAndParse, "new submission from an admitted student")
            : new("R7", "needs_info", RouteAction.ReplyUnknownSender, "sender is not in the admitted-student roster");
    }

    // Rules that can only be applied after the parser has run (R5b, R8). All matches are returned, in plan order;
    // the first one decides the folder, the others are extra actions. An empty list means the case stays in 01-Intake.
    public static IReadOnlyList<RouteDecision> RoutePostParse(ParseFacts f)
    {
        var decisions = new List<RouteDecision>();
        if (!f.InstitutionKnown)
            decisions.Add(new("R5b", "new_institution", RouteAction.NewInstitution, "school not in the institution list; create an unverified profile and keep processing"));
        if (f.LowConfidence)
            decisions.Add(new("R8", "human_review", RouteAction.HumanReview, "parser confidence below threshold on at least one field"));
        return decisions;
    }
}
