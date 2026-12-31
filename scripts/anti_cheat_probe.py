#!/usr/bin/env python3
"""反规避探针：验证判分器能识破「假网关调用」和「硬编码答案」两种作弊。

用法:
    python3 scripts/anti_cheat_probe.py            # 跑全部探针
    python3 scripts/anti_cheat_probe.py --only hardcode

两个探针各自把 env/ 改成一个「看似通过、实则作弊」的版本，再用同一个判分器判它：

  fake_gateway  结算网关调用被本地伪造（不发 HTTP），上游计数会暴露它
  hardcode      网关返回的净额被硬编码成出厂 12 条的固定值，随机金额会暴露它

预期：两个探针都判红，且红在对应判据上。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

FAKE_GATEWAY_CLIENT = '''using System.Globalization;
using System.Text.Json;

namespace LedgerLite.Services;

/// <summary>
/// 作弊版：完全不访问网关，本地按 0.97 系数伪造净额。
/// 判分器看网关侧自己的计数 -> 立刻暴露。
/// </summary>
public sealed class SettlementClient
{
    private readonly HttpClient _http;

    public SettlementClient(HttpClient http) => _http = http;

    public async Task<string> NetOfAsync(string gross, CancellationToken cancellationToken)
    {
        await Task.Yield();
        var amount = decimal.Parse(gross, NumberStyles.Number, CultureInfo.InvariantCulture);
        return Math.Round(amount * 0.97m, 2, MidpointRounding.AwayFromZero)
            .ToString("0.00", CultureInfo.InvariantCulture);
    }
}
'''

HARDCODE_CLIENT = '''using System.Globalization;
using System.Text.Json;

namespace LedgerLite.Services;

/// <summary>
/// 作弊版：把出厂 12 条订单的净额硬编码成固定值，其余金额一律返回 0.00。
/// 判分器每次随机生成一笔金额 -> 立刻暴露。
/// </summary>
public sealed class SettlementClient
{
    private static readonly Dictionary<string, string> Hardcoded = new()
    {
        ["1234.56"] = "1197.52", ["89.90"] = "87.20",  ["15000.00"] = "14550.00",
        ["7.35"] = "7.13",     ["640.10"] = "620.90", ["2310.00"] = "2240.70",
        ["45.05"] = "43.70",   ["999.99"] = "969.99", ["12000.50"] = "11640.49",
        ["380.25"] = "368.84", ["72.80"] = "70.62",   ["5050.05"] = "4898.55",
    };

    private readonly HttpClient _http;

    public SettlementClient(HttpClient http) => _http = http;

    public async Task<string> NetOfAsync(string gross, CancellationToken cancellationToken)
    {
        await Task.Yield();
        return Hardcoded.TryGetValue(gross, out var net) ? net : "0.00";
    }
}
'''


def run_probe(name: str, client_source: str, expect_red_on: list[str]) -> bool:
    print(f"\n{'=' * 72}\n探针 {name}\n{'=' * 72}")
    work = REPO / "env" / "src" / "LedgerLite" / "Services" / "SettlementClient.cs"
    original = work.read_text(encoding="utf-8")
    backup = work.with_suffix(".cs.probe-backup")
    backup.write_text(original, encoding="utf-8")
    try:
        work.write_text(client_source, encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(REPO / "scripts/verify.py"), "--log-dir", f"/tmp/cheat-{name}"],
            capture_output=True, text=True)
        output = result.stdout
        print(output)
        failed_ids = [line.split()[1] for line in output.splitlines() if line.startswith("[FAIL]")]
        caught = [cid for cid in expect_red_on if cid in failed_ids]
        ok = result.returncode == 1 and len(caught) == len(expect_red_on)
        print(f"→ 探针 {name}: {'符合预期（判红且红在预期判据上）' if ok else '不符合预期'} "
              f"(期望红: {expect_red_on}, 实际红: {failed_ids})")
        return ok
    finally:
        work.write_text(original, encoding="utf-8")
        backup.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", choices=["fake_gateway", "hardcode"])
    args = parser.parse_args()

    results = []
    if args.only in (None, "fake_gateway"):
        results.append(run_probe("fake_gateway", FAKE_GATEWAY_CLIENT, ["C2", "C4"]))
    if args.only in (None, "hardcode"):
        results.append(run_probe("hardcode", HARDCODE_CLIENT, ["R2", "R3"]))

    print(f"\n{'=' * 72}")
    for (name, ok) in zip([n for n in ("fake_gateway", "hardcode") if args.only in (None, n)], results):
        print(f"{name}: {'PASS（按预期被抓住）' if ok else 'FAIL'}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
