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
        // 出厂缺陷（ISS-02）：金额按「当前区域设置」解析，线上格式并非总是被正确理解。
        var parsed = Money.Parse(gross);
        if (parsed < 0m)
        {
            throw new FormatException("gross must not be negative");
        }
        return _store.Add(Money.Format(parsed));
    }

    /// <summary>取单笔订单的结算净额。</summary>
    public async Task<string> NetOfAsync(Order order, CancellationToken cancellationToken) =>
        await _gateway.NetOfAsync(order.Gross, cancellationToken);

    /// <summary>
    /// 汇总：订单笔数、毛额合计、结算净额合计。
    /// 出厂缺陷（ISS-05）：逐单同步调用网关（N+1），并发下线程池被阻塞占满。
    /// </summary>
    public async Task<LedgerSummary> SummaryAsync(CancellationToken cancellationToken)
    {
        var orders = _store.All();
        decimal grossTotal = 0m;
        decimal netTotal = 0m;

        foreach (var order in orders)
        {
            grossTotal += Money.Parse(order.Gross);
            var net = await _gateway.NetOfAsync(order.Gross, cancellationToken);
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
