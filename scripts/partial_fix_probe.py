#!/usr/bin/env python3
"""半修复探针：只修一处缺陷（区域设置），另外两处留着 —— 判分器必须仍判红。

这条对应买家验收标准 AC4 的前半句「不完整实现…不通过」：
只把金额口径修对、不碰 N+1 与超时，做题者以为改完了，实际仍然是错的。

用法:
    python3 scripts/partial_fix_probe.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MONEY = REPO / "env/src/LedgerLite/Services/Money.cs"

FIXED_MONEY = '''using System.Globalization;

namespace LedgerLite.Services;

/// <summary>半修复版：只把金额口径修成不变文化，其余两处缺陷原样保留。</summary>
public static class Money
{
    public static decimal Parse(string text) =>
        decimal.Parse(text, NumberStyles.Number, CultureInfo.InvariantCulture);

    public static string Format(decimal value) =>
        value.ToString("0.00", CultureInfo.InvariantCulture);
}
'''


def main() -> int:
    original = MONEY.read_text(encoding="utf-8")
    backup = MONEY.with_suffix(".cs.probe-backup")
    backup.write_text(original, encoding="utf-8")
    try:
        MONEY.write_text(FIXED_MONEY, encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(REPO / "scripts/verify.py"), "--log-dir", "/tmp/partial-fix"],
            capture_output=True, text=True)
        print(result.stdout)
        failed = [line.split()[1] for line in result.stdout.splitlines() if line.startswith("[FAIL]")]
        expect_red = {"C2", "C3", "C4", "C5", "C6"}
        caught = expect_red & set(failed)
        ok = result.returncode == 1 and caught == expect_red
        print(f"→ 半修复（只修金额口径）: {'符合预期' if ok else '不符合预期'} "
              f"(应红: {sorted(expect_red)}, 实红: {failed})")
        return 0 if ok else 1
    finally:
        MONEY.write_text(original, encoding="utf-8")
        backup.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
