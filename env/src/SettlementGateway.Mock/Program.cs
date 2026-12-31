// 结算网关 mock —— 独立进程，模拟真实存在的外部结算系统。
// 台账应用必须通过 HTTP 访问它，拿不到结算后的净额。
//
// 环境变量：
//   GATEWAY_FACTOR      结算系数（默认 0.97）
//   GATEWAY_LATENCY_MS  每次结算的模拟耗时（默认 0）
//   GATEWAY_SLOW_MS     「网关变慢」场景的耗时（默认 0；>0 时所有结算都慢这么久）
using System.Globalization;

var factor = decimal.Parse(Environment.GetEnvironmentVariable("GATEWAY_FACTOR") ?? "0.97", CultureInfo.InvariantCulture);
var latencyMs = int.TryParse(Environment.GetEnvironmentVariable("GATEWAY_LATENCY_MS"), out var l) ? l : 0;
var slowMs = int.TryParse(Environment.GetEnvironmentVariable("GATEWAY_SLOW_MS"), out var s) ? s : 0;

var builder = WebApplication.CreateBuilder(args);
builder.Logging.ClearProviders();
var app = builder.Build();

var requests = 0;
var batchRequests = 0;
var cancelled = 0;
var completed = 0;

static string Net(decimal gross, decimal factor) =>
    Math.Round(gross * factor, 2, MidpointRounding.AwayFromZero).ToString("0.00", CultureInfo.InvariantCulture);

app.MapGet("/settle", async (string gross, HttpContext ctx) =>
{
    Interlocked.Increment(ref requests);
    using var reg = ctx.RequestAborted.Register(() => Interlocked.Increment(ref cancelled));
    var delay = slowMs > 0 ? slowMs : latencyMs;
    try
    {
        if (delay > 0) await Task.Delay(delay, ctx.RequestAborted);
    }
    catch (OperationCanceledException)
    {
        Interlocked.Increment(ref cancelled);
        throw;
    }
    Interlocked.Increment(ref completed);

    // 网关自己按线上格式解释金额（小数点是 '.'），与调用方的区域设置无关。
    var amount = decimal.Parse(gross, NumberStyles.Number, CultureInfo.InvariantCulture);
    return Results.Json(new { gross = gross.Trim(), net = Net(amount, factor) });
});

app.MapGet("/settle/batch", async (string grosses, HttpContext ctx) =>
{
    Interlocked.Increment(ref requests);
    Interlocked.Increment(ref batchRequests);
    using var reg = ctx.RequestAborted.Register(() => Interlocked.Increment(ref cancelled));
    var delay = slowMs > 0 ? slowMs : latencyMs;
    try
    {
        if (delay > 0) await Task.Delay(delay, ctx.RequestAborted);
    }
    catch (OperationCanceledException)
    {
        Interlocked.Increment(ref cancelled);
        throw;
    }
    Interlocked.Increment(ref completed);

    var nets = new List<string>();
    foreach (var raw in grosses.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
    {
        var amount = decimal.Parse(raw, NumberStyles.Number, CultureInfo.InvariantCulture);
        nets.Add(Net(amount, factor));
    }
    return Results.Json(new { nets });
});

app.MapGet("/stats", () => Results.Json(new
{
    requests,
    batchRequests,
    cancelled,
    completed,
    factor = factor.ToString(CultureInfo.InvariantCulture),
    latencyMs,
    slowMs,
}));

app.MapPost("/reset", () =>
{
    Interlocked.Exchange(ref requests, 0);
    Interlocked.Exchange(ref batchRequests, 0);
    Interlocked.Exchange(ref cancelled, 0);
    Interlocked.Exchange(ref completed, 0);
    return Results.Json(new { ok = true });
});

app.Run();
