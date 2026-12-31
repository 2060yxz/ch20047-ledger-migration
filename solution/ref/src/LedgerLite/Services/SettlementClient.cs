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
/// 结算网关客户端。网关是独立进程，返回每笔订单的结算净额。
///
/// 参考解：
///   * 真正的异步：await 而不是 .GetAwaiter().GetResult()
///   * 批量：一次请求取回整批净额，消除 N+1
///   * 有超时：到点自己放弃，并把取消信号传给上游（上游能观测到连接被取消）
///   * 与调用方的取消信号联动：客户端断开时上游调用一并取消
/// </summary>
public sealed class SettlementClient
{
    private readonly HttpClient _http;
    private readonly TimeSpan _timeout;

    public SettlementClient(HttpClient http)
    {
        _http = http;
        _timeout = TimeSpan.FromSeconds(3);
    }

    /// <summary>取单笔订单的结算净额。</summary>
    public Task<string> NetOfAsync(string gross, CancellationToken cancellationToken) =>
        NetsAsync(new[] { gross }, cancellationToken).ContinueWith(t => t.Result[0], cancellationToken,
            TaskContinuationOptions.ExecuteSynchronously, TaskScheduler.Default);

    /// <summary>批量取回结算净额：一次上游调用，一笔对一笔按顺序返回。</summary>
    public async Task<IReadOnlyList<string>> NetsAsync(IReadOnlyList<string> grosses, CancellationToken cancellationToken)
    {
        using var cts = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        cts.CancelAfter(_timeout);

        var url = "/settle/batch?grosses=" + string.Join(",", grosses.Select(Uri.EscapeDataString));

        HttpResponseMessage response;
        try
        {
            response = await _http.GetAsync(url, cts.Token);
        }
        catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
        {
            // 自己的超时：上游没按时回，自己放弃。
            throw new GatewayTimeoutException(_timeout);
        }

        using (response)
        {
            response.EnsureSuccessStatusCode();
            var payload = await response.Content.ReadAsStringAsync(cts.Token);
            using var document = JsonDocument.Parse(payload);
            return document.RootElement.GetProperty("nets")
                .EnumerateArray()
                .Select(element => element.GetString() ?? "0.00")
                .ToArray();
        }
    }
}
