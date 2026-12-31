using LedgerLite.Components;
using LedgerLite.Services;

// 台账应用（LedgerLite）—— 出厂工程。
// 依赖的唯一外部服务是结算网关 SettlementGateway.Mock（HTTP），地址由 GATEWAY_URL 指定。
var gatewayUrl = Environment.GetEnvironmentVariable("GATEWAY_URL") ?? "http://127.0.0.1:5099";

var builder = WebApplication.CreateBuilder(args);

builder.Services.AddRazorComponents();
builder.Services.AddSingleton<LedgerStore>();
builder.Services.AddScoped<LedgerService>();
builder.Services.AddHttpClient<SettlementClient>(client =>
{
    client.BaseAddress = new Uri(gatewayUrl);
    // 修复 ISS-07：给网关调用设一个有限的超时上限（客户端取消时也会一并中断）。
    client.Timeout = TimeSpan.FromSeconds(5);
});

var app = builder.Build();

app.UseAntiforgery();

// 出厂缺陷 D1/D2（结算网关调用）就发生在这条链路上：先拿到订单列表，
// 再逐单同步调用网关取净额（N+1），最后求和。
app.MapGet("/api/orders", (LedgerService service) => Results.Json(service.Orders()));

app.MapPost("/api/orders/entry", async (LedgerService service, EntryInput input, HttpContext context) =>
{
    if (input?.Gross is null)
    {
        return Results.BadRequest(new { error = "gross_required" });
    }

    Order created;
    try
    {
        created = service.AddEntry(input.Gross);
    }
    catch (FormatException)
    {
        return Results.BadRequest(new { error = "gross_invalid", hint = "金额须为线上格式，如 1234.56" });
    }

    try
    {
        var net = await service.NetOfAsync(created, context.RequestAborted);
        return Results.Created($"/api/orders/{created.Id}", new { created.Id, created.Gross, net });
    }
    catch (GatewayTimeoutException)
    {
        return Results.StatusCode(StatusCodes.Status504GatewayTimeout);
    }
    catch (OperationCanceledException)
    {
        return Results.StatusCode(StatusCodes.Status504GatewayTimeout);
    }
});

app.MapGet("/api/summary", async (LedgerService service, HttpContext context) =>
{
    try
    {
        var summary = await service.SummaryAsync(context.RequestAborted);
        return Results.Json(summary);
    }
    catch (GatewayTimeoutException)
    {
        return Results.StatusCode(StatusCodes.Status504GatewayTimeout);
    }
    catch (OperationCanceledException)
    {
        return Results.StatusCode(StatusCodes.Status504GatewayTimeout);
    }
});

app.MapGet("/api/health", () => Results.Json(new { ok = true }));

app.MapRazorComponents<App>();

app.Run();
