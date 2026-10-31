using System.ClientModel;
using Azure.AI.OpenAI;

namespace TransferAgent.Agents;

internal static class OpenAiClients
{
    // Accept the full "…/openai/v1" URL from the Foundry page; the SDK needs only the resource host.
    public static AzureOpenAIClient Create(AzureOpenAiOptions o) =>
        new(new Uri(new Uri(o.Endpoint).GetLeftPart(UriPartial.Authority)), new ApiKeyCredential(o.ApiKey));
}
