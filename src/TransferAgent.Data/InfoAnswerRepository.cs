using Dapper;

namespace TransferAgent.Data;

public sealed record InfoAnswer(long CourseId, string? Text, DateTime CreatedAt);

// What the student said in answer to an evaluator's question (the INFO decision), kept with the course.
public sealed class InfoAnswerRepository(ISqlConnectionFactory factory)
{
    public async Task AddAsync(string caseId, long courseId, string messageId, string? text, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(
            "INSERT dbo.info_answers (case_id, course_id, message_id, text) VALUES (@caseId, @courseId, @messageId, @text)",
            new { caseId, courseId, messageId, text = text is { Length: > 4000 } ? text[..4000] : text }, cancellationToken: ct));
    }

    public async Task<IReadOnlyList<InfoAnswer>> GetByCaseAsync(string caseId, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return (await conn.QueryAsync<InfoAnswer>(new CommandDefinition(
            "SELECT course_id AS CourseId, text AS Text, created_at AS CreatedAt FROM dbo.info_answers WHERE case_id = @caseId ORDER BY answer_id", new { caseId }, cancellationToken: ct))).ToList();
    }
}
