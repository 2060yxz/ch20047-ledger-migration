using System.Globalization;

namespace LedgerLite.Services;

/// <summary>
/// 变体 B 的金额处理：写法与参考解不同，但行为等价。
/// 差异点：不用 decimal.Parse 的 NumberStyles.Number，改用 AllowDecimalPoint|AllowLeadingSign
/// 且显式拒绝千分位；格式化用 string.Create + InvariantCulture。
/// </summary>
public static class Money
{
    private const NumberStyles Wire = NumberStyles.AllowDecimalPoint | NumberStyles.AllowLeadingSign;

    public static decimal Parse(string text)
    {
        if (!decimal.TryParse(text, Wire, CultureInfo.InvariantCulture, out var value))
        {
            throw new FormatException($"'{text}' is not a wire-format amount");
        }
        return value;
    }

    public static string Format(decimal value) =>
        string.Create(CultureInfo.InvariantCulture, $"{value:F2}");
}
