namespace TransferAgent.Agents;

public sealed class AzureOpenAiOptions
{
    public string Endpoint { get; set; } = "";
    public string ApiKey { get; set; } = "";
    public string ChatDeployment { get; set; } = "gpt-4o";
    public string? EmbeddingDeployment { get; set; }
    public string? Region { get; set; }
    public int? TokensPerMinuteQuota { get; set; }
    public string? RetirementDate { get; set; }
}
