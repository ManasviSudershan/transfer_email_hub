namespace TransferAgent.Worker;

// The secret key that signs evaluator decision tokens (task 6.2). Kept in user-secrets (Decision:HmacKey), never in the repository.
public sealed class DecisionOptions
{
    public string HmacKey { get; set; } = "";

    public byte[] Key() => string.IsNullOrWhiteSpace(HmacKey) || HmacKey.Length < 16
        ? throw new InvalidOperationException("Decision:HmacKey is not set. Run: dotnet user-secrets set \"Decision:HmacKey\" \"<random 32+ characters>\" --project src/TransferAgent.Worker")
        : System.Text.Encoding.UTF8.GetBytes(HmacKey);
}
