using Dapper;

namespace TransferAgent.Data;

public sealed record EmailTemplate(string Key, string SubjectTemplate, string TextTemplate, string? HtmlTemplate);

// Email templates live in Azure SQL (email_templates); edit them there, no redeploy needed.
public class EmailTemplateRepository(ISqlConnectionFactory factory)
{
    public virtual async Task<EmailTemplate> GetAsync(string key, CancellationToken ct = default)
    {
        await using var conn = await factory.OpenAsync(ct);
        return await conn.QuerySingleOrDefaultAsync<EmailTemplate>(new CommandDefinition(
            @"SELECT template_key AS [Key], subject_template AS SubjectTemplate, text_template AS TextTemplate, html_template AS HtmlTemplate
              FROM dbo.email_templates WHERE template_key = @key", new { key }, cancellationToken: ct))
            ?? throw new InvalidOperationException($"Email template '{key}' not found in email_templates.");
    }
}
