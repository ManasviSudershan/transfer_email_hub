namespace TransferAgent.Core.Rules;

// Ranked from least to most decisive: when several rules speak, the highest rank is the outcome.
public enum Eligibility
{
    Eligible = 1,           // meets the rules; goes on to matching
    NeedsReview = 2,        // a rule cannot be applied safely (unknown scale, unconfirmed ratio): a person decides
    NotEligible = 3,        // fails a rule (grade below C, deadline passed); still shown to an evaluator to confirm
    NoCredit = 4,           // audit, non-credit or remedial: no transfer credit at all
    PendingFinalGrade = 5,  // in progress or not yet graded: wait for the final transcript
}

// TransferredIn: the issuing school accepted it from another school; ExamCredit: AP, IB, CLEP and the like. BU judges those from the original record.
public enum CourseKind { Regular, Remedial, NonCredit, TransferredIn, ExamCredit }

public sealed record CourseInput(
    string? Code,
    string? Title,
    decimal? Credits,          // the course's credit value (attempted), as printed
    decimal? CreditsEarned,
    string? Grade,
    string? Result,
    string Calendar,           // semester | quarter | trimester | other | unknown (already resolved through FormatMatcher.EffectiveCalendar)
    CourseKind Kind = CourseKind.Regular);

public sealed record StudentInput(string? StartTerm);

// Reasons are plain English for the student and evaluator emails. Notes are statements that always apply (the Hub note).
public sealed record CourseRuleResult(
    Eligibility Eligibility,
    decimal? BuCredits,
    IReadOnlyList<string> Reasons,
    IReadOnlyList<string> Notes,
    bool EvaluatorConfirms,    // NotEligible outcomes are still sent to an evaluator to confirm (plan section 5)
    DeadlineStatus? Deadline);

// Section 6.3: deterministic rules, no AI. Program-specific rules (Group C BU-only courses, the Economics cap, Biology residency) need the
// matched BU course and come with task 3.4.
public static class RulesEngine
{
    public static CourseRuleResult Evaluate(CourseInput course, StudentInput student, DateOnly today, RulesConfig config)
    {
        var outcomes = new List<Eligibility>();
        var reasons = new List<string>();
        var notes = new List<string>();

        if (course.Kind is CourseKind.Remedial or CourseKind.NonCredit)
        {
            outcomes.Add(Eligibility.NoCredit);
            reasons.Add(course.Kind == CourseKind.Remedial ? "Remedial and developmental courses do not earn transfer credit." : "Non-credit courses do not earn transfer credit.");
        }

        if (course.Kind == CourseKind.TransferredIn)
        {
            outcomes.Add(Eligibility.NeedsReview);
            reasons.Add("This course is listed as transfer credit the school accepted from another school; BU evaluates it from the original school's transcript, so a person will check it.");
        }
        else if (course.Kind == CourseKind.ExamCredit)
        {
            outcomes.Add(Eligibility.NeedsReview);
            reasons.Add("This is credit by examination (for example AP, IB or CLEP); BU applies its own exam-credit policy from the official score report, so a person will check it.");
        }

        var grade = GradeAssessor.Assess(course.Grade, course.Result, course.CreditsEarned, config);
        reasons.Add(grade.Reason);
        outcomes.Add(grade.Meaning switch
        {
            GradeMeaning.MeetsMinimum => Eligibility.Eligible,
            GradeMeaning.BelowMinimum => Eligibility.NotEligible,
            GradeMeaning.InProgress or GradeMeaning.NotGraded => Eligibility.PendingFinalGrade,
            GradeMeaning.Audit => Eligibility.NoCredit,
            _ => Eligibility.NeedsReview,   // pass/fail, transferred-in, unmapped scale
        });

        var conversion = CreditConverter.Convert(course.Credits, course.Calendar, config);
        reasons.Add(conversion.Reason);
        if (conversion.NeedsReview) outcomes.Add(Eligibility.NeedsReview);

        var deadline = DeadlinePolicy.Status(student.StartTerm, today, config);
        if (deadline is null)
            reasons.Add("The student's start term is not on file, so the one-year deadline could not be checked.");
        else if (deadline.Passed)
        {
            outcomes.Add(Eligibility.NotEligible);
            reasons.Add($"The one-year deadline for transfer credit passed on {deadline.Deadline:MMMM d, yyyy}{(deadline.Approximate ? " (approximately: the term start date is not confirmed)" : "")}.");
        }
        else
            reasons.Add($"The one-year deadline for transfer credit is {deadline.Deadline:MMMM d, yyyy}{(deadline.Approximate ? " (approximately)" : "")}, {deadline.DaysRemaining} days away.");

        var result = outcomes.Count == 0 ? Eligibility.Eligible : outcomes.Max();
        if (result != Eligibility.NoCredit) notes.Add(config.HubNote);   // every transferred course, so the student is never surprised

        return new CourseRuleResult(result, result is Eligibility.Eligible or Eligibility.NeedsReview ? conversion.BuCredits : null, reasons, notes,
            EvaluatorConfirms: result == Eligibility.NotEligible, deadline);
    }
}
