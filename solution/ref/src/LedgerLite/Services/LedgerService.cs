using System.Globalization;

namespace LedgerLite.Services;

/// <summary>台账业务：订单列表、汇总、入账。</summary>
public sealed class LedgerService
{
    private readonly LedgerStore _store;
    private readonly SettlementClient _gateway;

    public LedgerService(LedgerStore store, SettlementClient gateway)
    {
        _store = store;
        _gateway = gateway;
    }

    public IReadOnlyList<Order> Orders() => _store.All();

    /// <summary>登记一条新订单（金额为线上格式字符串）。</summary>
    public Order AddEntry(string gross)
    {
        // 修复 ISS-02：金额按线上格式（不变文化）解析，与服务器区域设置无关。
        var parsed = Money.Parse(gross);
        if (parsed < 0m)
        {
            throw new FormatException("gross must not be negative");
        }
        return _store.Add(Money.Format(parsed));
    }

    /// <summary>取单笔订单的结算净额。</summary>
    public Task<string> NetOfAsync(Order order, CancellationToken cancellationToken) =>
        _gateway.NetOfAsync(order.Gross, cancellationToken);

    /// <summary>
    /// 汇总：订单笔数、毛额合计、结算净额合计。
    ///
    /// 修复 ISS-05：不再逐单同步调用网关，改为一次批量异步调用；
    /// 汇总过程全程 await，网关调用带超时并传递取消。
    /// </summary>
    public async Task<LedgerSummary> SummaryAsync(CancellationToken cancellationToken)
    {
        var orders = _store.All();

        decimal grossTotal = 0m;
        foreach (var order in orders)
        {
            grossTotal += Money.Parse(order.Gross);
        }

        var nets = await _gateway.NetsAsync(orders.Select(o => o.Gross).ToArray(), cancellationToken);

        decimal netTotal = 0m;
        foreach (var net in nets)
        {
            netTotal += Money.Parse(net);
        }

        return new LedgerSummary
        {
            Count = orders.Count,
            GrossTotal = grossTotal,
            NetTotal = netTotal,
            Currency = "CNY",
        };
    }
}
