# ADR-008: 审计链与消费记录

- **状态：** Accepted（P0 freeze）
- **日期：** 2026-12-10
- **决策者：** 架构 / 审计 / 估值
- **关联：** [ADR-001](ADR-001-cmb-schema.md)、[ADR-003](ADR-003-promotion-gate.md)、[ADR-005](ADR-005-governance-views.md)、[ADR-007](ADR-007-source-contract.md)

---

## 1. 背景

现有系统已经能把 Metric 回溯到 Fact、Filing 页码与哈希（见 [lineage.py](finval/replay/lineage.py)、[api.py](finval/ontology/api.py)）。研究层引入后，审计链需要延长：

```
Valuation → Assumption → ConsumptionRecord → CMB → CITES → Document/Filing → 页码 + quote hash
```

如果估值 Agent 直接读取叙事结论、或消费记录缺失，链条会在"研究 → 假设"处断裂，系统无法回答"这个数字为什么是这个值"。

---

## 2. 决策

### 2.1 强制审计链

每个研究相关的 `Assumption` 必须满足：

1. 至少一条 `ConsumptionRecord`；
2. 消费记录引用具体 CMB 或 ResearchView 版本；
3. CMB 为 `approved`（或有人工覆盖说明）；
4. CMB 的引文 L1 通过，关键引文 L2 通过；
5. `as_of` 查询不包含 `known_at` 晚于估值日期的 CMB/View。

### 2.2 ConsumptionRecord

追加式对象，记录字段级采信：

| 字段 | 说明 |
|---|---|
| `consume_id` | `consume:{assumption_id}:{cmb_id}:v{n}` |
| `consumer_role` | 估值 Agent/版本 |
| `cmb_id` / `view_id` | 被消费对象及版本 |
| `field_decisions` | claim/evidence/confidence/counterfactual/time_window/role/lineage 的逐字段决策 |
| `resulting_assumption_id` | 生成的假设 |
| `conditions` / `rationale` | 条件与理由 |
| `as_of` / `known_at` | 时点 |
| `status` | draft / accepted / overridden / rejected |

字段决策示例：

- `claim`: accepted / qualified（收窄范围）/ rejected；
- `evidence`: 接受哪些引文，哪些未采信及原因；
- `confidence`: rejected，替换为消费方自己的条件化置信度；
- `counterfactual`: 接受为证伪触发器；
- `time_window`: 收窄/延展；
- `producer_role`: 作为视角记录，不作为权威；
- `lineage`: 是否穿透到一手来源，是否存在派生跳数。

### 2.3 失效传播

- CMB 降级/撤回 → 依赖它的 CMB、View、ConsumptionRecord、Assumption 标记 `basis_invalidated`；
- 已发布估值不自动重算，但审计面板显示告警；
- 新假设必须使用新的消费记录，不能复用失效记录；
- 失效传播通过 `DERIVED_FROM`、`VIEW_USES`、`BASIS_OF`、`INFORMED_BY` 图查询实现。

### 2.4 审计检查

建议在 PGlite/SQL 检查块中增加：

- 每个 `approved` 假设至少一条 `accepted` 消费记录；
- 消费记录引用的 CMB 存在且状态合法；
- CMB 的引文 L1 记录存在；
- `as_of` 视图不包含未来 `known_at`；
- 已发布估值的所有研究假设链完整；
- 失效对象没有被新假设引用。

### 2.5 审计 UI

在现有 dashboard 基础上增加：

- 假设 → 消费记录 → CMB → 原文的链式视图；
- 冲突面板：并列展示各方、状态、情景映射；
- 失效告警：哪些估值的依据已失效；
- 研究覆盖：8 个 driver 的证据覆盖与新鲜度。

---

## 3. 后果

**正面：**

- 每个数字可解释、可复核；
- 字段级采信可审计，防止"选择性采信"；
- 失效传播保证旧结论不会静默污染新估值；
- 与现有 lineage 体系一致。

**负面：**

- 消费记录增加写作与存储成本；
- 失效传播可能产生大量告警；
- UI 复杂度上升。

**缓解：**

- 消费记录模板化；
- 告警分级（阻断/提醒）；
- 先做单链视图，再做全局面板。

---

## 4. 备选方案

| 方案 | 拒绝原因 |
|---|---|
| 只记录"使用了哪些 CMB" | 无法审计字段级采信与拒绝理由 |
| 审计链可选 | 关键路径会退化为不可解释 |
| 用日志文件代替结构化记录 | 不可查询、不可校验、不可失效传播 |
| 估值结果只存最终数字 | 无法回答"为什么" |

---

## 5. 开放问题

1. 消费记录由估值 Agent 自动生成还是 Curator 复核？
2. `basis_invalidated` 后已发布估值是否要求重新发布？默认只告警，重大失效需人工决定。
3. 审计链是否需要包含 LLM prompt/response 哈希？建议包含 prompt 版本与输出哈希。
4. 多公司扩展后，审计链的跨公司引用如何隔离？
