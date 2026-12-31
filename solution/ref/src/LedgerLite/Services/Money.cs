using System.Globalization;

namespace LedgerLite.Services;

/// <summary>
/// 金额解析与格式化。题面要求：请求体里的金额一律按「线上格式」解释
/// （小数点为 '.'，不带千分位），与服务器当前区域设置无关。
///
/// 参考解：解析与格式化都固定用不变文化（InvariantCulture），与运行环境无关。
/// </summary>
public static class Money
{
    /// <summary>把线上金额字符串解析成金额（不变文化）。</summary>
    public static decimal Parse(string text) =>
        decimal.Parse(text, NumberStyles.Number, CultureInfo.InvariantCulture);

    /// <summary>把金额格式化成线上金额字符串（不变文化）。</summary>
    public static string Format(decimal value) =>
        value.ToString("0.00", CultureInfo.InvariantCulture);
}
