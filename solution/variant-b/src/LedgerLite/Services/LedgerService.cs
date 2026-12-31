using System.Globalization;

namespace LedgerLite.Services;

/// <summary>变体 B 的台账业务：行为与参考解一致，实现路径不同。</summary>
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

    public Order AddEntry(string gross)
    {
        var parsed = Money.Parse(gross);
        if (parsed < 0m)
        {
            throw new FormatException("gross must not be negative");
        }
        return _store.Add(Money.Format(parsed));
    }

    public Task<string> NetOfAsync(Order order, CancellationToken cancellationToken) =>
        _gateway.NetOfAsync(order.Gross, cancellationToken);

    /// <summary>
    /// 汇总：与参考解同样是一次批量调用，但净额求和用 LINQ 汇总，
    /// 且毛额合计改成在查询时一次性投影（行为一致）。
    /// </summary>
    public async Task<LedgerSummary> SummaryAsync(CancellationToken cancellationToken)
    {
        var orders = _store.All();

        var grossTotal = orders.Sum(order => Money.Parse(order.Gross));

        var nets = await _gateway.NetsAsync(orders.Select(order => order.Gross).ToArray(), cancellationToken);
        var netTotal = nets.Sum(net => Money.Parse(net));

        return new LedgerSummary
        {
            Count = orders.Count,
            GrossTotal = grossTotal,
            NetTotal = netTotal,
            Currency = "CNY",
        };
    }
}
