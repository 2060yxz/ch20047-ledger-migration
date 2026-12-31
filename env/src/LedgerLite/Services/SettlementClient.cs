using System.Globalization;
using System.Text.Json;

namespace LedgerLite.Services;

/// <summary>
/// 结算网关客户端。网关是独立进程，返回每笔订单的结算净额。
/// </summary>
public sealed class SettlementClient
{
    private readonly HttpClient _http;

    public SettlementClient(HttpClient http) => _http = http;

    /// <summary>
    /// 取单笔订单的结算净额。
    /// 出厂缺陷（ISS-05）：同步阻塞等待异步调用，且逐单调用网关（N+1）。
    /// </summary>
    public async Task<string> NetOfAsync(string gross, CancellationToken cancellationToken)
    {
        var url = $"/settle?gross={Uri.EscapeDataString(gross)}";
        using var response = _http.GetAsync(url, cancellationToken).GetAwaiter().GetResult();
        response.EnsureSuccessStatusCode();
        var payload = response.Content.ReadAsStringAsync().GetAwaiter().GetResult();
        using var document = JsonDocument.Parse(payload);
        var net = document.RootElement.GetProperty("net").GetString()
            ?? throw new InvalidOperationException("settlement gateway returned no net");
        return net;
    }
}
