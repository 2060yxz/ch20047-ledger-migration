namespace LedgerLite.Services;

/// <summary>一条台账订单。金额一律用「线上格式」字符串传递（小数点为 '.'）。</summary>
public sealed class Order
{
    public required string Id { get; init; }
    public required string Gross { get; init; }
}

/// <summary>入账请求体。金额刻意用字符串承载，避免客户端的 JSON 数字格式参与计算。</summary>
public sealed class EntryInput
{
    public string? Gross { get; set; }
}

/// <summary>台账汇总结果。</summary>
public sealed class LedgerSummary
{
    public required int Count { get; init; }
    public required decimal GrossTotal { get; init; }
    public required decimal NetTotal { get; init; }
    public required string Currency { get; init; }
}

/// <summary>内存台账（出厂工程用内存实现，题面不要求换存储）。</summary>
public sealed class LedgerStore
{
    private readonly List<Order> _orders = new();
    private readonly object _gate = new();
    private int _sequence = 1012;

    public LedgerStore()
    {
        // 出厂种子数据：12 条订单，金额与结算网关 mock 中的账目一致。
        foreach (var (id, gross) in new[]
        {
            ("ORD-1001", "1234.56"), ("ORD-1002", "89.90"),  ("ORD-1003", "15000.00"),
            ("ORD-1004", "7.35"),    ("ORD-1005", "640.10"),  ("ORD-1006", "2310.00"),
            ("ORD-1007", "45.05"),   ("ORD-1008", "999.99"),  ("ORD-1009", "12000.50"),
            ("ORD-1010", "380.25"),  ("ORD-1011", "72.80"),   ("ORD-1012", "5050.05"),
        })
        {
            _orders.Add(new Order { Id = id, Gross = gross });
        }
    }

    public IReadOnlyList<Order> All()
    {
        lock (_gate)
        {
            return _orders.ToArray();
        }
    }

    public Order Add(string gross)
    {
        lock (_gate)
        {
            var order = new Order { Id = $"ORD-{_sequence++:0000}", Gross = gross };
            _orders.Add(order);
            return order;
        }
    }
}
