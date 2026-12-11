# BYD 估值 + 事件本体：演示脚本

面向 demo / 个人自用。目标是在 20–30 分钟内讲清：
**每个数字从哪来、指标如何依赖、事件如何影响估值、情景假设如何被修改和审计。**

---

## 0. 演示前检查

```bash
cd ~/work/fin_val_ontology
python -m pytest -q
```

预期：`243 passed`。如果跳过 PGlite 测试，先安装一次：

```bash
cd tools/ontology_pglite
npm install
cd ../..
```

确认迁移包和示例动作已存在：

```bash
ls data/ontology/002594
ls data/ontology/002594/actions
```

当前应包含：

- 基础包：6,285 个对象、7,484 条链接、1,163 个指标值、66 个指标定义、378 个 Assumption
- 示例动作账本：1 个新 Scenario、126 个新 Assumption、1 个新 Valuation、3 条动作日志
- 合并后：6,413 个对象、7,741 条链接、504 个 Assumption、4 个 Scenario、4 个 Valuation、3 条动作

---

## 1. 开场：这个系统解决什么问题（2 分钟）

一句话：

> 不是再做一个估值图表，而是把 BYD 的**估值、事件、情景假设和修改动作**做成可追溯、可查询、可版本化的对象网络。

三层结构：

1. **事实层**：Filing / Fact，带页码、PDF 哈希、原始标签、单位；
2. **指标层**：Metric，带公式、as-of、known_at、依赖和 lineage；
3. **决策层**：Event / Scenario / Assumption / Valuation / Action，带版本和审计。

演示重点不是“数字多少”，而是“数字为什么可信、改动如何追溯”。

---

## 2. 基础包：对象、事实和 parity（3 分钟）

```bash
python -m finval ontology-query --question q1
```

先展示 Q1 结果：

- 2026-08-29 H1 2026 财报事件
- 1/5/20 日价格：**-4.46% / -6.29% / -11.16%**
- 1/5/20 日 P/E：**-10.58% / -12.30% / -16.85%**

讲解点：

- Fact 不是“抄一张表”，而是 4,513 条带页码和原始标签的最小事实；
- 每一条 Fact 都能回到 PDF 页码、SHA-256、原始单位；
- 43 份 Filing 中包含 19 份定期报告和 24 份月度产销快报。

可打开：

```bash
python -m finval ontology-query --question q2
```

Q2 是同一事件的市值桥：

- 价格效应 **-375.6 亿元**
- 股本效应约 **0**
- 盈利修正 **+576.0 亿元**
- 估值重估 **-951.7 亿元**

讲解点：两条桥都回到同一个 1 日市值变化 **-375.6 亿元**。

---

## 3. 指标 lineage 和双时间轴（3 分钟）

```bash
python -m finval ontology-query --question q3
```

Q3 是情景冲击：

- 2027 销量增速从 4% 下调到 -1%（-5pp）
- FY2027E 归母净利 **-23.73 亿元**
- 15x 退出价值 **-3.90 元/股**
- FY2030E 归母净利 **-30.73 亿元**
- 15x 退出价值 **-5.06 元/股**

讲解点：

- 这不是拍脑袋的敏感性，而是重新跑三表模型；
- 两套预测的资产负债残差都小于 `1e-5`；
- 情景驱动来自 28 个 driver metrics，最终拆成 378 个 Assumption。

如果时间允许，展示 lineage：

```bash
curl -s "http://127.0.0.1:8001/api/lineage/metric:pe_ttm_a:2026-06-30:v1" | python -m json.tool
```

预期看到 7 个依赖：

- Metric：`market_cap_a`、`net_profit_parent_ttm`、`price_a`、`shares_total`
- Fact：`FY2025`、`H1_2025`、`H1_2026` 的 `net_profit_parent` 事实

讲解点：`pe_ttm_a` 不是孤立数字，它依赖市值、TTM 利润、价格和股本；TTM 利润再向下展开到具体 Fact，Fact 再通过 `SOURCED_FROM` 回到 Filing 页码和哈希。

双时间轴：

- `as_of=2026-06-30` 的价格在 6 月 30 日已知；
- 但 H1 2026 的 TTM 利润要到 **2026-08-29** 半年报公告才已知；
- 迁移把财务指标的 `known_at` 设为公告日，避免把 8 月才公布的数据回填到 6 月 30 日。

---

## 4. 拆股事件：机械跳变（2 分钟）

```bash
python -m finval ontology-query --question q4
```

结果：

- 2025-07-29 三倍拆股
- 价格 **-66.94%**
- 价格效应 **-6,855.5 亿元**
- 股本效应 **+6,772.3 亿元**
- 净市值约 **-83.3 亿元**

讲解点：

- 价格大跌不是价值蒸发，而是机械除权；
- 系统把 `mechanical=true` 单独标记，避免把拆股当成负面事件；
- 这是“事件方向”与“机械跳变”分离的例子。

---

## 5. 动作与审计：Q5（5 分钟）

```bash
python -m finval ontology-query --question q5
```

示例动作（`demo=true`，不是真实分析师操作）：

- **谁**：`analyst:demo`
- **何时**：2026-12-01（以 `action_log.jsonl` 的 `created_at` 为准）
- **改了什么**：`scenario:base:v1` 的 `driver_auto_gross_margin`，FY2027E
- **A → B**：**21.5% → 22.5%**
- **新版本**：`scenario:base:v2`
- **新假设**：126 个 Assumption，`supersedes_id` 指向 v1 对应假设
- **影响**：FY2027E 归母净利 **+56.35 亿元**，15x 价值 **+9.27 元/股**；FY2030E **+0.70 亿元 / +0.11 元/股**
- **审批/发布**：`approver:demo` 批准 v2，并基于 v2 重算、发布新的估值快照 `valuation:002594.SZ:base:v2:2026-12-01`；旧 v1 变为 superseded

动作账本位置：

```bash
ls data/ontology/002594/actions
sed -n '1,2p' data/ontology/002594/actions/action_log.jsonl
```

讲解点：

- `UpdateAssumption` 不是覆盖旧值，而是创建新 Scenario 版本 + 完整假设集；
- 旧版本保留，`supersedes_id` 形成版本链；
- `ApproveScenario` / `PublishValuation` 目前是审计状态转换，不是新的不可变版本对象（这一点要主动说明）。

---

## 6. PGlite：真正执行 schema（3 分钟）

```bash
node tools/ontology_pglite/load_and_check.mjs
```

预期输出：

- `passed: true`
- 6,413 个对象、7,741 条链接、4 个 Scenario、4 个 Valuation、3 条动作日志
- **32 / 32 项检查通过**
- 包括：
  - DDL、触发器、JSONB、数组、PL/pgSQL
  - 外键、链接端点类型、类型化对象类型
  - `ontology_ttm` 无前视
  - `ontology_event_impact`
  - `ontology_valuation`
  - Q5 动作审计

讲解点：

- 这不是静态 JSON 检查，而是在 PostgreSQL-compatible 引擎里真正执行；
- 生产环境仍建议在 Docker/Postgres 上复跑，但 PGlite 已覆盖语义。

---

## 7. 只读浏览器与 API（5 分钟）

生成页面（如果还没有）：

```bash
python -m finval ontology-dashboard --company 002594
```

启动本地 API：

```bash
python -m finval ontology-serve --port 8001
```

浏览器打开：

`http://127.0.0.1:8001/`

页面演示顺序：

1. 顶部统计：6,413 对象、7,741 链接、504 Assumption、3 动作；
2. Q1/Q2：H1 2026 财报窗口和市值桥；
3. Q3：销量 -5pp 情景冲击；
4. Q4：拆股价格/股本效应；
5. Q5：假设变更时间线；
6. 事件浏览：按类型筛选，点击行看完整指标；
7. 情景假设：切换 Scenario 和期间，查看 504 条假设；
8. 动作审计：3 条动作，demo 标注；
9. 数据库检查：32 项 PGlite 结果。

API 示例：

```bash
curl -s http://127.0.0.1:8001/api/summary | python -m json.tool
curl -s "http://127.0.0.1:8001/api/events?type=earnings" | python -m json.tool
curl -s "http://127.0.0.1:8001/api/assumptions?scenario_id=scenario:base:v1&period=FY2027E" | python -m json.tool
curl -s "http://127.0.0.1:8001/api/ttm?period=H1_2026&account_key=net_profit_parent" | python -m json.tool
curl -s "http://127.0.0.1:8001/api/valuation?security_id=security:002594.SZ&scenario_id=scenario:base:v1&as_of=2026-12-01" | python -m json.tool
```

讲解点：

- 只读、仅 `127.0.0.1`、无登录；
- 适合 demo/个人自用，不要把端口暴露到局域网或公网；
- 动作仍然通过 CLI 执行并写入账本。

---

## 8. 演示收尾：边界与下一步（2 分钟）

主动说明：

1. 示例动作是 **demo**，不是真实分析师操作；
2. `ApproveScenario` 仍是 Scenario 状态的审计转换；`PublishValuation` 已改为按已批准情景生成新的不可变估值快照；
3. 情景输出指标仍缺 scenario 维度 ID；
4. 尚未在真实 Postgres 服务执行；PGlite 覆盖 DDL/查询语义；
5. 无登录、无 CORS、无写接口，只是本机只读 demo。

可选后续：

1. 给情景输出 Metric 增加 scenario 维度；
2. 让批准/发布生成不可变版本对象；
3. 在真实 Docker/Postgres 上复跑 32 项检查；
4. 若未来多人使用，再考虑登录与审批 UI。

---

## 9. 常用命令速查

```bash
# 基础迁移包
python -m finval ontology-migrate --company 002594

# 示例动作（会追加到现有 action ledger）
python -m finval ontology-action --demo

# 5 个验收问题
python -m finval ontology-query --question all

# 静态浏览器
python -m finval ontology-dashboard --company 002594

# 本地 API
python -m finval ontology-serve --port 8001

# PGlite 32 项检查（含 replay 检查块）
node tools/ontology_pglite/load_and_check.mjs

# Replay 本体扩展
python -m finval mvp-archive --run-dir output/002594/mvp/<run_id>
python -m finval mvp-timeline --company 002594 --as-of 2026-09-04

# 全量测试
python -m pytest -q
```

注意：`ontology-action --demo` 会**追加**动作；重复运行会产生新的 Scenario 版本和更多动作日志，这是审计账本的预期行为，不是幂等重置。
