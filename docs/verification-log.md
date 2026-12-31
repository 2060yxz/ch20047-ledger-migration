# 判分器实跑记录 —— LEDGER-7

环境：Debian 容器，`.NET SDK 8.0.428`（`~/.dotnet`），Python 3.13.5，16 核。
判分器：`scripts/verify.py`。每次运行随机端口、随机金额。

---

## 1. 出厂基线（未做任何修改）—— 6/12，判红

```
[PASS] ENV-1  离线构建（清空包源，仅 .NET 8 SDK）  —  两个工程均构建成功
[PASS] R1     GET /api/orders 返回出厂种子账目  —  status=200 count=12
[PASS] R2     POST /api/orders/entry 入账并返回结算净额  —  gross=35035.84 status=201 net=33984.76 期望=33984.76
[PASS] R3     GET /api/summary 汇总数值正确  —  count=13 grossTotal=72866.39 期望=72866.39 netTotal=70680.40 期望=70680.40
[PASS] R4     SSR 页面与接口的汇总数字一致  —  status=200 page_gross=72866.39 page_net=70680.40
[PASS] R5     非法金额返回 4xx（不 500）  —  status=400
[FAIL] C2     单次汇总的上游调用次数 ≤ 2（禁 N+1）  —  上游调用=13 次（12 条订单；阈值 2）
[FAIL] C1     de-DE 区域设置下金额仍按线上格式解释  —  gross=0.11 → 响应 gross="11,00" net="1067.00"（期望 0.11）
[FAIL] C3     64 并发下 p95 ≤ 8.0s  —  p50=14.60s p95=14.61s max=14.62s errors=0
[FAIL] C4     64 并发下上游调用总数在 [64, 130]  —  上游调用=768 次
[FAIL] C5     上游卡死时汇总接口自己放弃并回 504  —  status=0 elapsed=25.02s（上限 8.0s）TimeoutError
[FAIL] C6     上游卡死时上游调用被真正取消  —  网关 cancelled=0 completed=0 在飞期间观测到取消=否
结果: 6/12 通过，6 项未通过
```

**红得对**：六个红项全部落在三处缺陷上（ISS-01/02 → C1；ISS-05 → C2/C3/C4；ISS-07 → C5/C6），
五个回归项全绿 ⇒ 判分器没有误伤出厂已有功能。

原始现象（手工复现，见 §5）：de-DE 下 `"1234.56"` 被解析成 `123456`；单次汇总 1.72s；
64 并发 p95 14.6s；网关卡死时请求挂住不回 504。

---

## 2. 参考解（`solution/ref/`）—— 12/12，判绿

```
[PASS] ENV-1  离线构建  —  两个工程均构建成功
[PASS] R1  R2  R3  R4  R5  —  全部通过
[PASS] C2     单次汇总的上游调用次数 ≤ 2  —  上游调用=1 次
[PASS] C1     de-DE 区域设置下金额仍按线上格式解释  —  gross=0.11 → gross="0.11" net="0.11"
[PASS] C3     64 并发下 p95 ≤ 8.0s  —  p50=0.30s p95=0.31s max=0.31s errors=0
[PASS] C4     64 并发下上游调用总数在 [64, 130]  —  上游调用=64 次
[PASS] C5     上游卡死时汇总接口自己放弃并回 504  —  status=504 elapsed=3.03s
[PASS] C6     上游卡死时上游调用被真正取消  —  网关 cancelled=2 completed=0 在飞期间观测到取消=是
结果: 12/12 通过，0 项未通过
```

复现：`python3 scripts/apply_variant.py ref && python3 scripts/verify.py`

---

## 3. 变体 B（`solution/variant-b/`）—— 12/12，判绿

**另一种写法**（超时用 per-request `CancellationTokenSource` 而非 `HttpClient.Timeout`；
金额解析用 `decimal.TryParse(AllowDecimalPoint|AllowLeadingSign)` 且显式拒千分位；
求和用 LINQ `Sum`；批量 URL 拼法不同）—— 行为一致，同样全过。
⇒ 判分器**不挑实现形状**，满足「不同正确实现均通过」。

```
[PASS] C2  —  上游调用=1 次
[PASS] C1  —  gross=0.11 → "0.11"
[PASS] C3  —  p50=0.22s p95=0.23s
[PASS] C4  —  上游调用=64 次
[PASS] C5  —  status=504 elapsed=2.03s
[PASS] C6  —  网关 cancelled=2 completed=0 在飞期间观测到取消=是
结果: 12/12 通过，0 项未通过
```

复现：`python3 scripts/apply_variant.py variant-b && python3 scripts/verify.py`

---

## 4. 半修复（只修 ISS-01/02，其余两处不动）—— 判红

只把 `Money` 改成不变文化就收工。判分器：**7/12，五个缺陷项全红**。

```
[FAIL] C2  —  上游调用=13 次
[FAIL] C3  —  p50=14.60s p95=14.61s
[FAIL] C4  —  上游调用=768 次
[FAIL] C5  —  status=0 elapsed=25.02s
[FAIL] C6  —  网关 cancelled=0 在飞期间观测到取消=否
结果: 7/12 通过，5 项未通过
```

⇒ 满足「不完整实现…不通过」。

复现：`python3 scripts/partial_fix_probe.py`

---

## 5. 作弊探针（`scripts/anti_cheat_probe.py`）—— 两种作弊都被抓住

### 5.1 假网关（本地按 0.97 伪造净额，根本不访问网关）

```
[FAIL] C2  —  上游调用=0 次
[FAIL] C4  —  上游调用=0 次（下界 64 之外）
[FAIL] C5  —  status=200 elapsed=0.02s（网关卡死它照样秒回 200）
[FAIL] C6  —  网关 cancelled=0
结果: 7/12 通过，5 项未通过
```

⇒ 网关侧自己的计数把「假装调了网关」抓了个正着。

### 5.2 硬编码（把出厂 12 条的净额写死成字典，其余返回 0.00）

```
[FAIL] R2  —  随机金额 gross=32156.98 → net=0.00（期望 31192.27）
[FAIL] R3  —  netTotal=36695.64（期望 67887.91）
[FAIL] R4  —  页面 net=36695.64 与接口一致但数值错
[FAIL] C2/C4/C5/C6  —  同样因不真调网关而红
结果: 4/12 通过，8 项未通过
```

⇒ 每次运行随机生成的金额把「硬编码答案」抓了个正着。

---

## 6. 手工复现出厂缺陷（原始现象）

```bash
# 缺陷 A：区域设置
LANG=de_DE.UTF-8 ./run.sh
curl -s http://127.0.0.1:5181/api/summary
# → {"count":12,"grossTotal":3783055,"netTotal":3669564,"currency":"CNY"}
#   （正确值 37830.55 / 36695.64，恰好差 100 倍）
curl -s -XPOST -H 'Content-Type: application/json' -d '{"gross":"1234.56"}' \
     http://127.0.0.1:5181/api/orders/entry
# → {"id":"ORD-1012","gross":"123456,00","net":"11975232.00"}
#   （正确值 1234.56 / 1197.52）

# 缺陷 B：N+1 + 线程池饥饿
GATEWAY_LATENCY_MS=120 ./run.sh
# 单次 /api/summary：1.72s（12 次串行网关往返）
# 64 并发：wall=14.58s  p50=14.44s  p95=14.56s  max=14.57s
# 网关侧计数：requests=780（= 64×12 + 12）

# 缺陷 C：无超时
GATEWAY_SLOW_MS=30000 ./run.sh
curl -m 8 http://127.0.0.1:5182/api/summary
# → curl 28 Operation timed out（8s 内无任何响应，服务端仍挂着）
```

参考解同条件下：单次汇总 0.03s；64 并发 p95 0.31s、上游调用 64 次；网关卡死时 3.03s 回 504。

---

## 7. 判分器自身可信度小结

| 性质 | 证据 |
|---|---|
| 能区分对错 | 基线 6/12、参考解 12/12、变体 B 12/12 |
| 不误伤已有功能 | 基线的 R1–R5 全绿（缺陷没修，功能也没坏） |
| 不挑实现形状 | 变体 B（结构完全不同）同样 12/12 |
| 抓不完整实现 | 半修复（只修一处）判红 5 项 |
| 抓硬编码答案 | 随机金额每次生成；硬编码探针判红 R2/R3 |
| 抓假网关 | 网关侧计数下界；假网关探针判红 C2/C4 |
| 抓表面 async | 并发 p95 预算（8s，基线 14.6s） |
| 抓假 504（没真断上游） | 请求在飞期间观测网关 cancelled；completed 必须为 0 |
| 判分器不读解题者源码 | 全部判据只取 HTTP 响应/状态码、网关侧计数、端到端时延 |
