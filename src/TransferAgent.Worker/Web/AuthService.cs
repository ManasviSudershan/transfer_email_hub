using System.Collections.Concurrent;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.Extensions.Options;
using TransferAgent.Data;
using TransferAgent.Mail;

namespace TransferAgent.Worker;

public sealed record Session(string Role, string Subject, string Name, DateTime Expires);

// Sign-in for the web portal, for staff ("admin") and students, without passwords: a six-digit code is emailed to the address on record, works once for a few minutes and
// allows five wrong tries. Whether an address is registered is never revealed. Only a keyed hash of a code is stored. A sign-in is a signed, expiring cookie value (no server state).
// Staff are the addresses in rule_settings 'admin.emails' (and 'staff.posting_email'); students are found in the roster by BU id or email, and the code goes to the address
// on record, never to one typed in.
public sealed class AuthService(
    LoginRepository logins,
    IdentityRepository identities,
    RulesConfigRepository rules,
    EmailTemplateRepository templates,
    GuardedMailSender sender,
    IOptions<DecisionOptions> options,
    TimeProvider clock,
    ILogger<AuthService> log)
{
    public const string Student = "student", Admin = "admin";
    private const int MaxAttempts = 5, MaxCodesPerHour = 5;

    private sealed record Account(string Subject, string Name, string Email);

    private async Task<Account?> ResolveAsync(string role, string identifier, CancellationToken ct)
    {
        var id = (identifier ?? "").Trim();
        if (id.Length is 0 or > 254) return null;
        if (role == Admin)
        {
            var settings = (await rules.GetAllAsync(ct)).ToDictionary(r => r.Key, r => r.Value);
            var allowed = $"{settings.GetValueOrDefault("admin.emails")},{settings.GetValueOrDefault("staff.posting_email")}"
                .Split([',', ';'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries).Select(a => a.ToLowerInvariant()).ToHashSet();
            var email = id.ToLowerInvariant();
            return allowed.Contains(email) ? new(email, email, email) : null;
        }
        if (role == Student)
        {
            var found = id.Contains('@') ? await identities.FindAsync(id, ct) : await identities.FindByBuIdAsync(id, ct);
            return found is { IsStudent: true, BuId: not null, Email: not null } ? new(found.BuId, found.Name ?? found.BuId, found.Email) : null;
        }
        return null;
    }

    private byte[] Key() => options.Value.Key();
    private string Hash(string role, string subject, string code) => Convert.ToHexString(HMACSHA256.HashData(Key(), Encoding.UTF8.GetBytes($"login|{role}|{subject}|{code}"))).ToLowerInvariant();

    private async Task<(int Minutes, int Hours)> TimesAsync(CancellationToken ct)
    {
        var s = (await rules.GetAllAsync(ct)).ToDictionary(r => r.Key, r => r.Value);
        return (int.TryParse(s.GetValueOrDefault("web.login_code_minutes"), out var m) && m is > 0 and <= 60 ? m : 10, int.TryParse(s.GetValueOrDefault("web.session_hours"), out var h) && h is > 0 and <= 24 ? h : 8);
    }

    // Always completes the same way, whether or not the address is registered, so the page cannot be used to find out who is.
    public async Task RequestCodeAsync(string role, string identifier, CancellationToken ct = default)
    {
        try
        {
            var account = await ResolveAsync(role, identifier, ct);
            if (account is null) return;
            var now = clock.GetUtcNow().UtcDateTime;
            if (await logins.CountSinceAsync(role, account.Subject, now.AddHours(-1), ct) >= MaxCodesPerHour) { log.LogWarning("Too many sign-in codes for a {Role} account; not sending another.", role); return; }

            var (minutes, _) = await TimesAsync(ct);
            var code = RandomNumberGenerator.GetInt32(0, 1_000_000).ToString("D6");
            await logins.CreateAsync(role, account.Subject, Hash(role, account.Subject, code), now.AddMinutes(minutes), ct);
            var template = await templates.GetAsync("login_code", ct);
            var rendered = TemplateRenderer.Render(template.SubjectTemplate, template.TextTemplate, template.HtmlTemplate, new Dictionary<string, object?> { ["code"] = code, ["minutes"] = minutes });
            var result = await sender.SendAsync(new OutboundMessage(account.Email, rendered.Subject, rendered.Text, rendered.Html), "login_code", null, ct);
            if (!result.Sent) log.LogWarning("Sign-in code not sent: {Reason}", result.BlockedReason);
        }
        catch (Exception ex) when (ex is not OperationCanceledException) { log.LogError(ex, "Sign-in code request failed."); }
    }

    public async Task<Session?> VerifyAsync(string role, string identifier, string code, CancellationToken ct = default)
    {
        var digits = new string((code ?? "").Where(char.IsDigit).ToArray());
        if (digits.Length != 6) return null;
        var account = await ResolveAsync(role, identifier, ct);
        if (account is null) return null;
        var latest = await logins.GetLatestAsync(role, account.Subject, ct);
        var now = clock.GetUtcNow().UtcDateTime;
        if (latest is null || latest.UsedAt is not null || latest.ExpiresAt < now || latest.Attempts >= MaxAttempts) return null;

        await logins.AddAttemptAsync(latest.CodeId, ct);   // counted before the comparison, so a wrong guess always uses up a try
        var given = Encoding.ASCII.GetBytes(Hash(role, account.Subject, digits));
        var stored = Encoding.ASCII.GetBytes(latest.CodeHash.Trim());
        if (!CryptographicOperations.FixedTimeEquals(given, stored)) return null;

        await logins.MarkUsedAsync(latest.CodeId, ct);
        var (_, hours) = await TimesAsync(ct);
        return new Session(role, account.Subject, account.Name, now.AddHours(hours));
    }

    // ---- the signed cookie value: base64url(json).base64url(HMAC-SHA256)
    private static string B64(byte[] b) => Convert.ToBase64String(b).TrimEnd('=').Replace('+', '-').Replace('/', '_');
    private static byte[] FromB64(string s) => Convert.FromBase64String(s.Replace('-', '+').Replace('_', '/').PadRight(s.Length + (4 - s.Length % 4) % 4, '='));

    public string CreateToken(Session s)
    {
        var payload = B64(JsonSerializer.SerializeToUtf8Bytes(new { r = s.Role, s = s.Subject, n = s.Name, e = new DateTimeOffset(DateTime.SpecifyKind(s.Expires, DateTimeKind.Utc)).ToUnixTimeSeconds() }));
        return payload + "." + B64(HMACSHA256.HashData(Key(), Encoding.UTF8.GetBytes("session|" + payload)));
    }

    public Session? ReadToken(string? token)
    {
        try
        {
            if (string.IsNullOrEmpty(token) || token.Length > 1500) return null;
            var parts = token.Split('.');
            if (parts.Length != 2) return null;
            var expected = HMACSHA256.HashData(Key(), Encoding.UTF8.GetBytes("session|" + parts[0]));
            if (!CryptographicOperations.FixedTimeEquals(expected, FromB64(parts[1]))) return null;
            using var doc = JsonDocument.Parse(FromB64(parts[0]));
            var root = doc.RootElement;
            var expires = DateTimeOffset.FromUnixTimeSeconds(root.GetProperty("e").GetInt64()).UtcDateTime;
            if (expires < clock.GetUtcNow().UtcDateTime) return null;
            var role = root.GetProperty("r").GetString();
            return role is Student or Admin ? new Session(role, root.GetProperty("s").GetString() ?? "", root.GetProperty("n").GetString() ?? "", expires) : null;
        }
        catch (Exception ex) when (ex is FormatException or JsonException or KeyNotFoundException or InvalidOperationException) { return null; }
    }
}

// A small per-address limit on how often the sign-in endpoints may be called (kept in memory: it only slows guessing and mail bombing, it does not replace the code limits above).
public sealed class RateLimiter(int max, TimeSpan window)
{
    private readonly ConcurrentDictionary<string, Queue<DateTime>> _hits = new();

    public bool Allow(string key)
    {
        var now = DateTime.UtcNow;
        var q = _hits.GetOrAdd(key, _ => new Queue<DateTime>());
        lock (q)
        {
            while (q.Count > 0 && now - q.Peek() > window) q.Dequeue();
            if (q.Count >= max) return false;
            q.Enqueue(now);
            return true;
        }
    }
}
