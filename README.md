# LEDGER-7 —— 结算台账迁移（.NET 8 + Blazor · 重构迁移 · 专家）

一道**完整、可复现、可判分**的题包：初始 workspace（含三处迁移遗留缺陷）+ 参考解 + 黑盒判分器 + 来源与授权说明。

* **类型**：重构迁移 · **技术栈**：.NET 8 + Blazor（服务端渲染）· **难度**：专家
* **环境**：只需 **.NET 8 SDK**；**零第三方 NuGet 包**、**完全离线**可还原可构建可判分
* **外部依赖**：仅仓内自带的结算网关 mock 进程（`127.0.0.1`）

## 30 秒上手

```bash
# 1) 造一个隔离的工作区，把初始 workspace 拷进去
mkdir -p /tmp/w && cp -r env /tmp/w/env

# 2) 判它（期望：出厂基线 7/12，失败项集中在三处缺陷上）
python3 scripts/verify.py --workspace /tmp/w

# 3) 看参考解怎么修（期望：12/12 全绿）
python3 scripts/apply_reference.py      # 覆盖到 env/
python3 scripts/verify.py               # 12/12
python3 scripts/apply_reference.py --restore   # 还原
```

手动起环境（应用 `:5180`，网关 `:5099`）：

```bash
./run.sh
curl -s http://127.0.0.1:5180/api/summary
curl -s http://127.0.0.1:5099/stats
```

## 题包内容

| 路径 | 是什么 |
|---|---|
| `task.md` | 题面（10 节）：任务、缺陷现象、验收预算、已有功能、判分口径、目录 |
| `rubric.md` | 判分维表（5 维度）+ Blocking Criteria（12 项）+ 抗规避设计 |
| `env/` | **初始 workspace**（解题者改这里） |
| `env/src/LedgerLite/` | 台账应用：.NET 8 + Blazor SSR，含 ISS-01/02/05/07 四处缺陷 |
| `env/src/SettlementGateway.Mock/` | 结算网关 mock：独立进程，网关侧自己记 `requests`/`cancelled`/`completed` |
| `env/docs/issue.md` | 工单原文（只给现象，不给修法） |
| `solution/ref/` | **参考解**：4 个文件的改动 |
| `scripts/verify.py` | **判分器**：12 项黑盒判据，四组环境 |
| `scripts/apply_reference.py` | 参考解覆盖 / 还原 |
| `scripts/anti_cheat_probe.py` | 反规避探针：假网关、硬编码两种作弊各判一次 |
| `materials/sources-and-license.md` | 来源与授权说明（AC5） |
| `docs/verification-log.md` | 判分器实跑输出（基线 / 参考解 / 两个作弊探针） |

## 三处缺陷（摘要，详见 `task.md`）

| 编号 | 现象 | 验收预算 |
|---|---|---|
| ISS-01/02 | 金额解析与呈现跟着**运行机器的区域设置**走（de-DE 下 `1234.56` → `123456`） | 线上格式恒定；de-DE 下结果一致 |
| ISS-05 | 汇总**逐单同步调用**网关（N+1 + 堵死线程池），64 并发 p95 ≈ 14.6s | 单次汇总 ≤2 次调用；p95 ≤ 8s |
| ISS-07 | 网关调用**无超时**、不联动取消，网关一慢请求就吊死 | 8s 内自己放弃回 504；上游真的被取消 |

## 判分器怎么判

* **只测黑盒**：HTTP 响应体与状态码、**网关侧自己记的计数**、端到端时延。
  不检查源码形状 → 换一种正确写法也过。
* **抗规避**：随机金额（抓硬编码）、网关侧计数（抓假网关与 N+1）、并发 p95（抓表面 async）、
  客户端保持连接下的取消计数（抓假 504）。
* **12 项全过才算过**，任一项不过即判不通过并打印原因。

## 实测

| 场景 | 结果 |
|---|---|
| 出厂基线 | **7/12**（红在 C1/C2/C3/C4/C5/C6） |
| 参考解 | **12/12** |
| 作弊：假网关（本地伪造净额） | 判红，红在 C2/C4/C5/C6 |
| 作弊：硬编码 12 条固定净额 | 判红，红在 R2/R3/R4 |

## 授权

全部代码与文档为本团队原创，不含真实生产数据、凭证、个人隐私或第三方内容；
授权范围与合规声明见 `materials/sources-and-license.md`。
