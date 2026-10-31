using Microsoft.Extensions.Options;
using OpenAI.Chat;

namespace TransferAgent.Agents;

public sealed record ModelPingResult(string Reply, string Model, int InputTokens, int OutputTokens);

public sealed class ModelPing(IOptions<AzureOpenAiOptions> options)
{
    private readonly AzureOpenAiOptions _o = options.Value;

    public async Task<ModelPingResult> PingAsync(CancellationToken ct = default)
    {
        ChatCompletion r = await OpenAiClients.Create(_o).GetChatClient(_o.ChatDeployment)
            .CompleteChatAsync([new UserChatMessage("Reply with exactly: gpt-4o OK")], cancellationToken: ct);
        return new ModelPingResult(r.Content[0].Text.Trim(), r.Model, r.Usage.InputTokenCount, r.Usage.OutputTokenCount);
    }
}
