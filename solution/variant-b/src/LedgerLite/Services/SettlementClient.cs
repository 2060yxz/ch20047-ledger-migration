using System.Globalization;
using System.Text.Json;

namespace LedgerLite.Services;

/// <summary>网关调用超时（应用自己放弃等待上游）。</summary>
public sealed class GatewayTimeoutException : Exception
{
    public GatewayTimeoutException(TimeSpan timeout)
        : base($"settlement gateway did not answer within {timeout.TotalSeconds:0.#}s") { }
}

/// <summary>
/// 变体 B 的网关客户端：与参考解行为等价、实现路径不同。
/// 差异点：
///   * 超时不用 HttpClient.Timeout，改用每请求一个 linked CancellationTokenSource；
///   * 批量调用自己拼 URL 并逐个 Uri.EscapeDataString；
///   * JSON 用 JsonDocument 之外的手工读取路径（GetRawText + decimal.Parse）。
/// </summary>
public sealed class SettlementClient
{
    private static readonly TimeSpan UpstreamBudget = TimeSpan.FromSeconds(2);

    private readonly HttpClient _http;

    public SettlementClient(HttpClient http) => _http = http;

    public Task<string> NetOfAsync(string gross, CancellationToken cancellationToken) =>
        NetsAsync(new[] { gross }, cancellationToken).ContinueWith(t => t.Result[0], cancellationToken,
            TaskContinuationOptions.ExecuteSynchronously, TaskScheduler.Default);

    public async Task<IReadOnlyList<string>> NetsAsync(IReadOnlyList<string> grosses, CancellationToken cancellationToken)
    {
        using var budget = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        budget.CancelAfter(UpstreamBudget);

        var escaped = string.Join("&grosses=", grosses.Select(Uri.EscapeDataString));
        var url = "/settle/batch?grosses=" + escaped;

        string payload;
        try
        {
            using var response = await _http.GetAsync(url, budget.Token);
            response.EnsureSuccessStatusCode();
            payload = await response.Content.ReadAsStringAsync(budget.Token);
        }
        catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
        {
            throw new GatewayTimeoutException(UpstreamBudget);
        }

        using var document = JsonDocument.Parse(payload);
        var nets = new List<string>();
        foreach (var element in document.RootElement.GetProperty("nets").EnumerateArray())
        {
            nets.Add(decimal.Parse(element.GetRawText().Trim('"'), CultureInfo.InvariantCulture)
                .ToString("0.00", CultureInfo.InvariantCulture));
        }
        return nets;
    }
}
