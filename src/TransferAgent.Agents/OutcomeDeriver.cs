using System.Text.Json;
using Microsoft.Extensions.Options;
using OpenAI.Chat;

namespace TransferAgent.Agents;

public sealed record DerivedOutcomes(IReadOnlyList<string> Outcomes, string Model, int InputTokens, int OutputTokens);

public sealed class OutcomeDeriver(IOptions<AzureOpenAiOptions> options)
{
    private const string System =
        "You write learning outcomes for a university course catalogue entry that is used to compare courses between institutions. " +
        "Use ONLY information stated or directly implied by the course title, description and prerequisites. " +
        "Do not add topics, tools, methods or skills that are not present in that text. " +
        "Write 3 to 5 outcomes, each one sentence starting with a verb such as Explain, Apply, Analyze, Design or Evaluate. " +
        "Return JSON only, in the form {\"outcomes\": [\"...\"]}.";

    public async Task<DerivedOutcomes> DeriveAsync(string code, string title, string description, string? prerequisites, CancellationToken ct = default)
    {
        var o = options.Value;
        var chat = OpenAiClients.Create(o).GetChatClient(o.ChatDeployment);
        var user = $"Course: {code} - {title}\nDescription: {description}\nPrerequisites: {prerequisites ?? "none stated"}";

        ChatCompletion r = await chat.CompleteChatAsync(
            [new SystemChatMessage(System), new UserChatMessage(user)],
            new ChatCompletionOptions { Temperature = 0, ResponseFormat = ChatResponseFormat.CreateJsonObjectFormat() },
            ct);

        using var doc = JsonDocument.Parse(r.Content[0].Text);
        var outcomes = doc.RootElement.GetProperty("outcomes").EnumerateArray()
            .Select(e => e.GetString()!.Trim()).Where(s => s.Length > 0).ToList();
        return new DerivedOutcomes(outcomes, r.Model, r.Usage.InputTokenCount, r.Usage.OutputTokenCount);
    }
}
