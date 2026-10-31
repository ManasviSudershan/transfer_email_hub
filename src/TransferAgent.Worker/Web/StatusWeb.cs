using System.Reflection;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Options;
using TransferAgent.Data;

namespace TransferAgent.Worker;

// What the mail loop is doing, for the health check. Written by the loops, read by the web endpoint.
public sealed class LoopHealth
{
    public DateTime StartedAt { get; } = DateTime.UtcNow;
    public bool MailLoopEnabled { get; set; }
    public DateTime? LastPassAt { get; set; }
    public string? LastError { get; set; }
    public int Passes { get; set; }
}

public sealed record LoginBody(string? Role, string? Id, string? Code);

// The web face of a deployed worker. The system is email-first; the web adds two signed-in views: the staff dashboard (where every case and course stands, and what the AI work
// used and cost) and the student portal (a student's own courses and results). Both sign in with an emailed one-time code (AuthService). Without a sign-in the only things
// served are the page itself and "/health" for the host and the pipeline. Off unless Web:Enabled is true (local runs and the tests never start it).
// The URL comes from ASPNETCORE_URLS or PORT (what App Service sets) or Web:Url.
public sealed class StatusWebHost(IConfiguration configuration, ISqlConnectionFactory sql, LoopHealth health, DashboardService dashboard, AuthService auth, StudentPortalService portal,
    ILogger<StatusWebHost> log) : BackgroundService
{
    private const string Cookie = "bu_session", PortalHeader = "bu-portal";
    private static readonly string Version = Assembly.GetExecutingAssembly().GetName().Version?.ToString() ?? "1.0";
    private readonly RateLimiter _requests = new(8, TimeSpan.FromMinutes(10)), _verifies = new(20, TimeSpan.FromMinutes(10));

    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        var url = configuration["ASPNETCORE_URLS"] ?? (configuration["PORT"] is { Length: > 0 } p ? $"http://0.0.0.0:{p}" : null) ?? configuration["Web:Url"] ?? "http://0.0.0.0:8080";
        var builder = WebApplication.CreateSlimBuilder();
        builder.WebHost.UseUrls(url);
        builder.Logging.ClearProviders();
        var app = builder.Build();

        app.Use(async (ctx, next) =>
        {
            ctx.Response.Headers["Cache-Control"] = "no-store";
            ctx.Response.Headers["X-Content-Type-Options"] = "nosniff";
            ctx.Response.Headers["X-Frame-Options"] = "DENY";
            ctx.Response.Headers["Referrer-Policy"] = "no-referrer";
            await next();
        });

        async Task<(bool Ok, string Detail)> DatabaseAsync()
        {
            try
            {
                await using var conn = await sql.OpenAsync(CancellationToken.None);
                await using var cmd = conn.CreateCommand();
                cmd.CommandText = "SELECT DB_NAME()";
                var name = (string?)await cmd.ExecuteScalarAsync(CancellationToken.None);
                return (true, $"connected to {name}");
            }
            catch (Exception ex) { return (false, ex.GetType().Name); }
        }

        async Task<IResult> Health()
        {
            var (ok, detail) = await DatabaseAsync();
            return Results.Json(new
            {
                application = "BUCreditTransfer",
                status = ok ? "healthy" : "degraded",
                version = Version,
                environment = configuration["ASPNETCORE_ENVIRONMENT"] ?? configuration["DOTNET_ENVIRONMENT"] ?? "Production",
                startedUtc = health.StartedAt,
                uptimeMinutes = (int)(DateTime.UtcNow - health.StartedAt).TotalMinutes,
                database = new { ok, detail },
                mailLoop = new { enabled = health.MailLoopEnabled, passes = health.Passes, lastPassUtc = health.LastPassAt, lastError = health.LastError },
            }, statusCode: ok ? 200 : 503);
        }
        app.MapGet("/health", Health);
        app.MapGet("/BUCreditTransfer/health", Health);

        IResult Page() => Results.Content(PortalPage.Html, "text/html; charset=utf-8");
        app.MapGet("/", Page);
        app.MapGet("/BUCreditTransfer", Page);

        Session? Who(HttpContext ctx) => auth.ReadToken(ctx.Request.Cookies[Cookie]);
        static string Ip(HttpContext ctx) => ctx.Request.Headers["X-Forwarded-For"].FirstOrDefault()?.Split(',')[0].Trim() is { Length: > 0 } f ? f : ctx.Connection.RemoteIpAddress?.ToString() ?? "?";
        // a request that changes anything must come from our own page (a form on another site cannot add this header)
        static bool FromPortal(HttpContext ctx) => ctx.Request.Headers["X-Requested-With"] == PortalHeader;
        IResult Unauthorized() => Results.Json(new { error = "Please sign in." }, statusCode: 401);

        // a failure shows a plain message, and the cause stays in the log
        async Task<IResult> Guard(Func<Task<IResult>> run)
        {
            try { return await run(); }
            catch (Exception ex) when (ex is not OperationCanceledException)
            {
                log.LogError(ex, "Web request failed.");
                return Results.Json(new { error = "The service could not read the database right now." }, statusCode: 503);
            }
        }

        // ---- sign in and out
        app.MapPost("/BUCreditTransfer/auth/request", async (HttpContext ctx, LoginBody body) =>
        {
            if (!FromPortal(ctx)) return Results.StatusCode(400);
            if (!_requests.Allow(Ip(ctx))) return Results.Json(new { error = "Too many requests. Please wait a few minutes and try again." }, statusCode: 429);
            await auth.RequestCodeAsync(body.Role ?? "", body.Id ?? "", ctx.RequestAborted);
            return Results.Json(new { ok = true });   // the same answer whether or not the address is registered
        });
        app.MapPost("/BUCreditTransfer/auth/verify", async (HttpContext ctx, LoginBody body) =>
        {
            if (!FromPortal(ctx)) return Results.StatusCode(400);
            if (!_verifies.Allow(Ip(ctx))) return Results.Json(new { error = "Too many attempts. Please wait a few minutes and try again." }, statusCode: 429);
            var session = await auth.VerifyAsync(body.Role ?? "", body.Id ?? "", body.Code ?? "", ctx.RequestAborted);
            if (session is null) return Results.Json(new { error = "That code is not right, or it has expired. Please request a new one." }, statusCode: 401);
            var local = ctx.Request.Host.Host is "localhost" or "127.0.0.1";
            ctx.Response.Cookies.Append(Cookie, auth.CreateToken(session), new CookieOptions { HttpOnly = true, Secure = !local, SameSite = SameSiteMode.Lax, Path = "/BUCreditTransfer", Expires = session.Expires });
            return Results.Json(new { ok = true, role = session.Role, name = session.Name });
        });
        app.MapPost("/BUCreditTransfer/auth/logout", (HttpContext ctx) =>
        {
            if (!FromPortal(ctx)) return Results.StatusCode(400);
            ctx.Response.Cookies.Delete(Cookie, new CookieOptions { Path = "/BUCreditTransfer" });
            return Results.Json(new { ok = true });
        });
        app.MapGet("/BUCreditTransfer/auth/me", (HttpContext ctx) => Who(ctx) is { } s ? Results.Json(new { role = s.Role, name = s.Name }) : Results.Json(new { role = (string?)null, name = "" }));

        // ---- staff only: the dashboard and the AI metrics
        IResult? NotStaff(HttpContext ctx) => Who(ctx) is { Role: AuthService.Admin } ? null : Unauthorized();
        app.MapGet("/BUCreditTransfer/dashboard/data", async (HttpContext ctx) => NotStaff(ctx) ?? await Guard(async () => Results.Json(await dashboard.DataAsync())));
        app.MapGet("/BUCreditTransfer/dashboard/metrics", async (HttpContext ctx) => NotStaff(ctx) ?? await Guard(async () => Results.Json(await dashboard.MetricsAsync())));
        app.MapGet("/BUCreditTransfer/dashboard/list", async (HttpContext ctx, string? kind, string? bucket) => NotStaff(ctx) ?? await Guard(async () =>
            await dashboard.ListAsync(kind ?? "", bucket ?? "") is { } list ? Results.Json(list) : Results.NotFound()));

        // ---- a student: only their own courses (the student is taken from the signed cookie, never from the request)
        app.MapGet("/BUCreditTransfer/student/data", async (HttpContext ctx) => Who(ctx) is { Role: AuthService.Student } s
            ? await Guard(async () => await portal.DataAsync(s.Subject) is { } data ? Results.Json(data) : Unauthorized())
            : Unauthorized());

        log.LogInformation("Web portal listening on {Url} (/BUCreditTransfer, /health).", url);
        try { await app.RunAsync(ct); }
        catch (OperationCanceledException) { }
    }
}
