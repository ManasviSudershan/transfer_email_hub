using Scriban;
using Scriban.Runtime;

namespace TransferAgent.Mail;

public sealed record RenderedEmail(string Subject, string Text, string? Html);

// Renders email templates (Scriban) from plain values. Template text comes from the email_templates table.
// Values are inserted as data and never re-parsed as template code, so a hostile file name cannot inject anything.
public static class TemplateRenderer
{
    public static RenderedEmail Render(string subjectTemplate, string textTemplate, string? htmlTemplate, IReadOnlyDictionary<string, object?> model)
    {
        var context = new TemplateContext { StrictVariables = true, EnableRelaxedMemberAccess = false };
        context.PushGlobal(ToScript(model));

        // A subject is one line, whatever the template or the values contain.
        var subject = string.Join(' ', Run(subjectTemplate, context).Split(['\r', '\n'], StringSplitOptions.RemoveEmptyEntries)).Trim();
        return new RenderedEmail(
            subject,
            Run(textTemplate, context).Trim(),
            // the template holds the content; the shared layout (header, card, footer) goes around it
            htmlTemplate is null ? null : EmailLayout.Wrap(Run(htmlTemplate, context).Trim(), subject));
    }

    private static string Run(string text, TemplateContext context)
    {
        var template = Template.Parse(text);
        if (template.HasErrors) throw new InvalidOperationException("Email template error: " + string.Join("; ", template.Messages));
        return template.Render(context);
    }

    private static ScriptObject ToScript(IReadOnlyDictionary<string, object?> values)
    {
        var script = new ScriptObject();
        foreach (var (key, value) in values) script[key] = Convert(value);
        return script;
    }

    private static object? Convert(object? value) => value switch
    {
        IReadOnlyDictionary<string, object?> map => ToScript(map),
        IEnumerable<IReadOnlyDictionary<string, object?>> list => new ScriptArray(list.Select(ToScript)),
        System.Collections.IEnumerable items and not string => new ScriptArray(items.Cast<object?>().Select(Convert)),
        _ => value,
    };
}
