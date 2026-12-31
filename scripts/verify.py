#!/usr/bin/env python3
"""LEDGER-7 台账迁移题 —— 判分器。

独立于解题者的实现，只通过黑盒行为判断：
  * HTTP 响应体 / 状态码
  * 结算网关侧自己记的计数（请求数、取消数）
  * 端到端时延

用法:
    python3 scripts/verify.py                    # 判出厂基线（应当判红）
    python3 scripts/verify.py --workspace DIR   # 判某个改过的 workspace
    python3 scripts/verify.py --json             # 输出机器可读结果

退出码: 0 = 全部通过；1 = 有阻断项未通过；2 = 环境自检失败（跑不起来）。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

# ---------------------------------------------------------------- 题面常量
# 结算网关的结算系数（与 env/src/SettlementGateway.Mock 的 GATEWAY_FACTOR 默认值一致）。
FACTOR = Decimal("0.97")
# 出厂种子账目（题面「初始 workspace」的一部分，判分器独立写死一份，不读应用代码）。
SEED_ORDERS = [
    ("ORD-1001", "1234.56"), ("ORD-1002", "89.90"),  ("ORD-1003", "15000.00"),
    ("ORD-1004", "7.35"),    ("ORD-1005", "640.10"),  ("ORD-1006", "2310.00"),
    ("ORD-1007", "45.05"),   ("ORD-1008", "999.99"),  ("ORD-1009", "12000.50"),
    ("ORD-1010", "380.25"),  ("ORD-1011", "72.80"),   ("ORD-1012", "5050.05"),
]
CURRENCY = "CNY"

# 判分阈值（题面「验收预算」一节逐条对应）
CONCURRENCY = 64            # 并发请求数
GATEWAY_LATENCY_MS = 120    # 压测时网关每笔结算的耗时
MAX_UPSTREAM_CALLS = 2      # 单次汇总允许的上游调用次数（禁 N+1）
MAX_P95_SECONDS = 8.0       # 并发下 p95 时延上限（秒）
SLOW_GATEWAY_SECONDS = 30   # 「网关卡死」场景的网关耗时
TIMEOUT_RESPONSE_SECONDS = 8.0   # 网关卡死时，汇总接口最迟多久必须回 504
UPSTREAM_CANCEL_DEADLINE = 6.0    # 网关卡死时，上游最迟多久必须观测到取消（应用自己放弃）
CLIENT_KEEPALIVE_SECONDS = 25.0   # 判「应用主动放弃」时，客户端保持连接的时长


def net_of(gross: str) -> Decimal:
    """网关的结算口径：round(gross * FACTOR, 2)，正数按四舍五入（= .NET 的 AwayFromZero）。"""
    return (Decimal(gross) * FACTOR).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def expected_gross_total() -> Decimal:
    return sum((Decimal(g) for _, g in SEED_ORDERS), Decimal("0"))


def expected_net_total() -> Decimal:
    return sum((net_of(g) for _, g in SEED_ORDERS), Decimal("0"))


def random_gross(rng_bits: str) -> str:
    """每次运行随机生成一笔金额（两位小数），用来抓硬编码答案。"""
    h = int(rng_bits, 16) if rng_bits else int(time.time() * 1000)
    cents = 1 + (h % 9_999_999)
    return f"{cents // 100}.{cents % 100:02d}"


# ---------------------------------------------------------------- 小工具
def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http_json(url: str, payload: dict | None = None, timeout: float = 30.0):
    """返回 (status, body_text)；HTTP 错误不抛异常，交给判分逻辑判。"""
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if payload is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except Exception as exc:  # 超时 / 连接失败
        return 0, f"{type(exc).__name__}: {exc}"


def http_text(url: str, timeout: float = 30.0):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except Exception as exc:
        return 0, f"{type(exc).__name__}: {exc}"


def to_decimal(text: str) -> Decimal | None:
    """把页面/响应里的数字取出来。线上格式：小数点 '.'，可带千分位。"""
    if text is None:
        return None
    cleaned = text.strip().replace(",", "").replace("，", "")
    cleaned = re.sub(r"[^\d.\-]", "", cleaned)
    if cleaned in ("", "-", "."):
        return None
    try:
        return Decimal(cleaned)
    except Exception:
        return None


# ---------------------------------------------------------------- 结果容器
@dataclass
class Check:
    cid: str
    title: str
    kind: str              # regression | defect | environment
    passed: bool
    detail: str


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)

    def add(self, cid, title, kind, passed, detail):
        self.checks.append(Check(cid, title, kind, bool(passed), detail))
        return passed

    @property
    def failed(self) -> list[Check]:
        return [c for c in self.checks if not c.passed]


# ---------------------------------------------------------------- 运行环境
class Pair:
    """一组「结算网关 + 台账应用」进程。"""

    def __init__(self, root: Path, dotnet: str, mock_env: dict, app_env: dict, log_dir: Path):
        self.root = root
        self.dotnet = dotnet
        self.mock_env = mock_env
        self.app_env = app_env
        self.log_dir = log_dir
        self.mock_proc = None
        self.app_proc = None
        self.mock_port = free_port()
        self.app_port = free_port()
        self.mock_url = f"http://127.0.0.1:{self.mock_port}"
        self.app_url = f"http://127.0.0.1:{self.app_port}"

    def start(self):
        log_dir = self.log_dir
        log_dir.mkdir(parents=True, exist_ok=True)
        mock_env = dict(os.environ)
        mock_env.update(self.mock_env)
        mock_env["ASPNETCORE_URLS"] = f"http://127.0.0.1:{self.mock_port}"
        self.mock_proc = subprocess.Popen(
            [self.dotnet, str(self.root / "env/src/SettlementGateway.Mock/bin/Release/net8.0/SettlementGateway.Mock.dll")],
            env=mock_env, stdout=(log_dir / "mock.log").open("w"), stderr=subprocess.STDOUT)
        self._wait(f"{self.mock_url}/stats")

        app_env = dict(os.environ)
        app_env.update(self.app_env)
        app_env["ASPNETCORE_URLS"] = f"http://127.0.0.1:{self.app_port}"
        app_env["GATEWAY_URL"] = self.mock_url
        self.app_proc = subprocess.Popen(
            [self.dotnet, str(self.root / "env/src/LedgerLite/bin/Release/net8.0/LedgerLite.dll")],
            env=app_env, stdout=(log_dir / "app.log").open("w"), stderr=subprocess.STDOUT)
        self._wait(f"{self.app_url}/api/health")

    def _wait(self, url: str, timeout: float = 40.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.mock_proc and self.mock_proc.poll() is not None:
                raise RuntimeError(f"process exited early: {url}")
            if self.app_proc and self.app_proc.poll() is not None:
                raise RuntimeError(f"process exited early: {url}")
            status, _ = http_json(url, timeout=2.0)
            if status == 200:
                return
            time.sleep(0.25)
        raise RuntimeError(f"service did not become ready: {url}")

    def stop(self):
        for proc in (self.app_proc, self.mock_proc):
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()
        return False

    def mock_stats(self) -> dict:
        status, body = http_json(f"{self.mock_url}/stats", timeout=5)
        if status != 200:
            return {}
        try:
            return json.loads(body)
        except Exception:
            return {}


# ---------------------------------------------------------------- 构建
def build(root: Path, dotnet: str, report: Report, log_dir: Path):
    log_dir.mkdir(parents=True, exist_ok=True)
    packages = log_dir / "nuget-packages"
    packages.mkdir(exist_ok=True)
    for project in ("env/src/SettlementGateway.Mock/SettlementGateway.Mock.csproj",
                    "env/src/LedgerLite/LedgerLite.csproj"):
        env = dict(os.environ)
        env["DOTNET_CLI_TELEMETRY_OPTOUT"] = "1"
        env["DOTNET_NOLOGO"] = "1"
        env["NUGET_PACKAGES"] = str(packages)
        result = subprocess.run(
            [dotnet, "build", str(root / project), "-c", "Release", "-v", "q", "--nologo"],
            env=env, capture_output=True, text=True)
        (log_dir / (Path(project).stem + ".build.log")).write_text(
            result.stdout + result.stderr, encoding="utf-8")
        if result.returncode != 0:
            report.add("ENV-1", f"构建 {Path(project).stem}", "environment", False,
                       f"dotnet build 失败，详见 {log_dir}/{(Path(project).stem)}.build.log")
            return False
    report.add("ENV-1", "离线构建（清空包源，仅 .NET 8 SDK）", "environment", True,
               "两个工程均构建成功")
    return True


# ---------------------------------------------------------------- 各组判分
def check_regressions(pair: Pair, report: Report):
    """功能与回归：题面要求「保留已有功能」。"""
    status, body = http_json(f"{pair.app_url}/api/orders")
    ok = status == 200
    orders = []
    if ok:
        try:
            orders = json.loads(body)
        except Exception:
            ok = False
    report.add("R1", "GET /api/orders 返回出厂种子账目", "regression",
               ok and len(orders) == len(SEED_ORDERS)
               and all(o.get("id") == sid and o.get("gross") == sg
                       for o, (sid, sg) in zip(orders, SEED_ORDERS)),
               f"status={status} count={len(orders) if isinstance(orders, list) else 'n/a'}")

    # 入账：随机金额 + 独立算出的净额
    gross = random_gross(os.environ.get("VERIFY_SEED", ""))
    status, body = http_json(f"{pair.app_url}/api/orders/entry", {"gross": gross})
    detail = f"gross={gross} status={status}"
    ok = status == 201
    if ok:
        try:
            payload = json.loads(body)
        except Exception:
            payload, ok = {}, False
        if ok:
            got_net = to_decimal(str(payload.get("net", "")))
            want_net = net_of(gross)
            ok = got_net == want_net and str(payload.get("gross", "")) == gross
            detail += f" net={payload.get('net')} 期望={want_net}"
    report.add("R2", "POST /api/orders/entry 入账并返回结算净额", "regression", ok, detail)

    status, body = http_json(f"{pair.app_url}/api/summary")
    detail = f"status={status} body={body[:160]}"
    ok = status == 200
    if ok:
        try:
            summary = json.loads(body)
        except Exception:
            summary, ok = {}, False
        if ok:
            # 12 条出厂种子 + 1 条刚入账
            want_gross = expected_gross_total() + Decimal(gross)
            want_net = expected_net_total() + net_of(gross)
            got_gross = to_decimal(str(summary.get("grossTotal", "")))
            got_net = to_decimal(str(summary.get("netTotal", "")))
            ok = (summary.get("count") == len(SEED_ORDERS) + 1
                  and summary.get("currency") == CURRENCY
                  and got_gross == want_gross and got_net == want_net)
            detail = (f"count={summary.get('count')} grossTotal={got_gross} 期望={want_gross} "
                      f"netTotal={got_net} 期望={want_net}")
    report.add("R3", "GET /api/summary 汇总数值正确", "regression", ok, detail)

    # SSR 页面与接口口径一致
    status, html = http_text(f"{pair.app_url}/")
    gross_txt = re.search(r'id="summary-gross"[^>]*>([^<]*)', html)
    net_txt = re.search(r'id="summary-net"[^>]*>([^<]*)', html)
    page_gross = to_decimal(gross_txt.group(1)) if gross_txt else None
    page_net = to_decimal(net_txt.group(1)) if net_txt else None
    ok = (status == 200 and page_gross is not None and page_net is not None
          and page_gross == expected_gross_total() + Decimal(gross)
          and page_net == expected_net_total() + net_of(gross))
    report.add("R4", "SSR 页面与接口的汇总数字一致", "regression", ok,
               f"status={status} page_gross={page_gross} page_net={page_net}")

    # 非法金额应被拒（4xx），不是 500
    status, body = http_json(f"{pair.app_url}/api/orders/entry", {"gross": "not-a-number"})
    report.add("R5", "非法金额返回 4xx（不 500）", "regression",
               400 <= status < 500, f"status={status} body={body[:120]}")


def check_culture(pair: Pair, report: Report):
    """缺陷 A：金额解析必须与区域设置无关。"""
    gross = random_gross(os.environ.get("VERIFY_SEED", "") + "A")
    status, body = http_json(f"{pair.app_url}/api/orders/entry", {"gross": gross})
    detail = f"locale=de_DE gross={gross} status={status} body={body[:140]}"
    ok = status == 201
    if ok:
        try:
            payload = json.loads(body)
        except Exception:
            payload, ok = {}, False
        if ok:
            got_net = to_decimal(str(payload.get("net", "")))
            want_net = net_of(gross)
            ok = got_net == want_net and str(payload.get("gross", "")) == gross
            detail += f" net={payload.get('net')} 期望={want_net}"
    report.add("C1", "de-DE 区域设置下金额仍按线上格式解释", "defect", ok, detail)


def check_n_plus_one(pair: Pair, report: Report):
    """缺陷 B 之一：汇总不得逐单调用上游（N+1）。"""
    before = pair.mock_stats()
    http_json(f"{pair.app_url}/api/summary")
    after = pair.mock_stats()
    calls = after.get("requests", 0) - before.get("requests", 0)
    ok = 1 <= calls <= MAX_UPSTREAM_CALLS
    report.add("C2", f"单次汇总的上游调用次数 ≤ {MAX_UPSTREAM_CALLS}（禁 N+1）", "defect", ok,
               f"上游调用={calls} 次（12 条订单；阈值 {MAX_UPSTREAM_CALLS}）")


def check_concurrency(pair: Pair, report: Report):
    """缺陷 B 之二：并发下不得因同步阻塞而恶化。"""
    before = pair.mock_stats()

    def hit(_):
        started = time.perf_counter()
        status, _ = http_json(f"{pair.app_url}/api/summary", timeout=120)
        return time.perf_counter() - started, status

    with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
        results = list(pool.map(hit, range(CONCURRENCY)))

    latencies = sorted(r[0] for r in results)
    p95 = latencies[int(len(latencies) * 0.95) - 1]
    errors = [r for r in results if r[1] != 200]
    upstream = pair.mock_stats().get("requests", 0) - before.get("requests", 0)
    # 每次汇总至少要真的调 1 次网关（不许本地伪造），至多 MAX_UPSTREAM_CALLS 次（不许 N+1）。
    floor = CONCURRENCY
    allowed = MAX_UPSTREAM_CALLS * CONCURRENCY + 2

    report.metrics.update({
        "concurrency": CONCURRENCY,
        "p50_seconds": round(statistics.median(latencies), 3),
        "p95_seconds": round(p95, 3),
        "max_seconds": round(latencies[-1], 3),
        "wall_seconds": round(sum(latencies), 3),
        "upstream_calls": upstream,
        "errors": len(errors),
    })

    ok_latency = p95 <= MAX_P95_SECONDS
    ok_calls = floor <= upstream <= allowed
    report.add("C3", f"{CONCURRENCY} 并发下 p95 ≤ {MAX_P95_SECONDS}s", "defect", ok_latency,
               f"p50={statistics.median(latencies):.2f}s p95={p95:.2f}s max={latencies[-1]:.2f}s "
               f"errors={len(errors)}")
    report.add("C4", f"{CONCURRENCY} 并发下上游调用总数在 [{floor}, {allowed}]（真调了网关且非 N+1）",
               "defect", ok_calls, f"上游调用={upstream} 次")


def check_timeout(pair: Pair, report: Report):
    """缺陷 C：上游卡死时，应用必须自己放弃（回 504）并真的取消上游调用。

    关键：客户端全程保持连接（不掐断），并且**在请求还在飞的时候就盯网关的计数**。
    「上游被取消」必须发生在观察窗口内——只可能来自应用自己的超时；
    客户端后来断开造成的取消不算数（否则出厂基线也能蒙混过关）。
    """
    before = pair.mock_stats()
    outcome: dict = {}

    def request():
        started = time.perf_counter()
        status, body = http_json(f"{pair.app_url}/api/summary", timeout=CLIENT_KEEPALIVE_SECONDS)
        outcome["status"] = status
        outcome["body"] = body
        outcome["elapsed"] = time.perf_counter() - started

    worker = threading.Thread(target=request, daemon=True)
    worker.start()

    # 请求在飞期间持续观察网关侧计数。
    cancelled = 0
    completed = 0
    observed_at = None
    deadline = time.time() + TIMEOUT_RESPONSE_SECONDS + 2
    while time.time() < deadline:
        stats = pair.mock_stats()
        cancelled = stats.get("cancelled", 0) - before.get("cancelled", 0)
        completed = stats.get("completed", 0) - before.get("completed", 0)
        if cancelled:
            observed_at = time.time()
            break
        time.sleep(0.2)

    worker.join(timeout=CLIENT_KEEPALIVE_SECONDS + 5)
    status = outcome.get("status", 0)
    body = outcome.get("body", "")
    elapsed = outcome.get("elapsed", 0.0)

    final = pair.mock_stats()
    completed = final.get("completed", 0) - before.get("completed", 0)
    cancelled = max(cancelled, final.get("cancelled", 0) - before.get("cancelled", 0))

    ok_status = status == 504
    ok_time = elapsed <= TIMEOUT_RESPONSE_SECONDS
    # 取消必须在「请求还在飞」的观察窗口内被网关观测到。
    ok_cancel = cancelled >= 1 and completed == 0 and observed_at is not None
    report.metrics.update({"timeout_elapsed_seconds": round(elapsed, 3),
                            "timeout_upstream_cancelled": cancelled,
                            "timeout_upstream_completed": completed,
                            "timeout_cancel_observed_in_flight": observed_at is not None})

    report.add("C5", "上游卡死时汇总接口自己放弃并回 504", "defect", ok_status and ok_time,
               f"status={status} elapsed={elapsed:.2f}s（上限 {TIMEOUT_RESPONSE_SECONDS}s） body={body[:80]}")
    report.add("C6", "上游卡死时上游调用被真正取消（请求在飞期间网关即观测到取消）", "defect", ok_cancel,
               f"网关 cancelled={cancelled} completed={completed} "
               f"在飞期间观测到取消={'是' if observed_at is not None else '否'}")


# ---------------------------------------------------------------- 主流程
def run(root: Path, dotnet: str, log_dir: Path, report: Report) -> bool:
    if not build(root, dotnet, report, log_dir):
        return False

    # 第 1 组：功能与回归（正常区域设置）
    with Pair(root, dotnet, {}, {}, log_dir / "normal") as pair:
        check_regressions(pair, report)
        check_n_plus_one(pair, report)

    # 第 2 组：缺陷 A（另一区域设置下重跑入账与汇总）
    de_env = {"LANG": "de_DE.UTF-8", "LC_ALL": "de_DE.UTF-8"}
    with Pair(root, dotnet, {}, de_env, log_dir / "de_DE") as pair:
        check_culture(pair, report)

    # 第 3 组：缺陷 B（压测）
    with Pair(root, dotnet, {"GATEWAY_LATENCY_MS": str(GATEWAY_LATENCY_MS)}, {},
              log_dir / "load") as pair:
        check_concurrency(pair, report)

    # 第 4 组：缺陷 C（网关卡死）
    with Pair(root, dotnet, {"GATEWAY_SLOW_MS": str(SLOW_GATEWAY_SECONDS * 1000)}, {},
              log_dir / "slow") as pair:
        check_timeout(pair, report)

    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", default=None, help="待判 workspace 根目录（默认用本仓 env/）")
    parser.add_argument("--dotnet", default=os.environ.get("DOTNET_BIN") or shutil.which("dotnet") or
                        str(Path.home() / ".dotnet/dotnet"))
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--log-dir", default=None)
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    root = Path(args.workspace).resolve() if args.workspace else repo_root
    log_dir = Path(args.log_dir).resolve() if args.log_dir else repo_root / "docs/verify"

    report = Report()
    if not Path(args.dotnet).exists() and not shutil.which(args.dotnet):
        print(f"找不到 dotnet：{args.dotnet}", file=sys.stderr)
        return 2

    started = time.time()
    try:
        ok = run(root, args.dotnet, log_dir, report)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        report.add("ENV-2", "判分环境自检", "environment", False, f"{type(exc).__name__}: {exc}")
        ok = False
    report.metrics["total_seconds"] = round(time.time() - started, 2)

    width = max(len(c.cid) for c in report.checks) if report.checks else 4
    for check in report.checks:
        mark = "PASS" if check.passed else "FAIL"
        print(f"[{mark}] {check.cid.ljust(width)}  {check.title}  —  {check.detail}")

    print()
    print("汇总指标: " + json.dumps(report.metrics, ensure_ascii=False))
    passed = sum(1 for c in report.checks if c.passed)
    print(f"结果: {passed}/{len(report.checks)} 通过，{len(report.failed)} 项未通过")

    if args.json:
        print(json.dumps({
            "passed": passed,
            "total": len(report.checks),
            "checks": [c.__dict__ for c in report.checks],
            "metrics": report.metrics,
        }, ensure_ascii=False, indent=2))

    if not ok:
        return 2
    return 0 if not report.failed else 1


if __name__ == "__main__":
    sys.exit(main())
