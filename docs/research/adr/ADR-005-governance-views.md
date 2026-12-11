# ADR-005: 治理视图与窄查询

- **状态：** Accepted（P0 freeze）
- **日期：** 2026-12-10
- **决策者：** 架构 / 估值
- **关联：** [ADR-003](ADR-003-promotion-gate.md)、[ADR-004](ADR-004-conflict-registration.md)、[ADR-008](ADR-008-audit-chain.md)

---

## 1. 背景

最容易被做错的一环是让估值 Agent 在每次估值时全量重读研究认知块。后果：

- token 成本与延迟随研究深度线性甚至超线性增长；
- 估值 Agent 的注意力被大量不相关历史细节稀释；
- 检索结果不可复现，估值难以审计。

研究层的产出应由治理层**预计算**为可查询的结构化视图，估值 Agent 按需发起窄查询。

---

## 2. 决策

新增对象类型 **`ResearchView`**（`view:`），由确定性聚合任务生成，版本化、带 `as_of`、带输入溯源。

### 2.1 视图类型（v1）

| 视图 | 输入 | 输出 | 用途 |
|---|---|---|---|
| `driver_conditional` | 驱动因子历史序列、Event 窗口、CMB 条件、regime 标签 | 条件分布/分位数、n、`low_sample`、`response_driver`、输入 CMB | "当毛利率 > X 时，后续三年资本开支强度中位数" |
| `event_response` | 事件类、触发条件、响应变量、CMB 时滞标注 | 触发条件、响应时滞分布、量级分布、n | 战略转向的先行指标与滞后效应 |
| `conflict_index` | Conflict 节点、CMB、driver 映射 | 冲突各方、状态、情景映射建议 | 假设分歧 → bear/bull |
| `coverage` | CMB 覆盖、来源时效、driver 映射 | 覆盖度、新鲜度、缺口 | 估值前检查研究是否足够 |
| `assumption_prior` | 上述视图 + 已批准 CMB + 现有 driver 注册表 | 建议区间、条件、情景拆分、falsifier | 假设推导的直接输入 |

### 2.2 视图字段（共性）

- `view_id`、`view_type`、`company`、`key`（driver/event/topic）；
- `as_of`、`known_at`、`version`、`method_version`；
- `inputs`（CMB/Fact/Metric/Event IDs + 版本）；
- `response_driver`（仅 `driver_conditional`）：响应值所属的已注册 driver；同 driver 视图的 `view_key` 是条件 driver，跨驱动视图的 `view_key` 为 `condition->response`，两者可以不同；
- `sample_size`、`low_sample`、`uncertainty`；
- `payload`（分位数、时滞、冲突映射等）；
- `status`（fresh/stale/invalidated）。

### 2.3 聚合纪律

- **确定性聚合**：分位数、中位数、滞后分布由 Python 计算，LLM 不参与算术；
- **样本诚实**：`n < 5` 时不输出定量分位数，返回定性条件 + 区间 + `low_sample=true`；
- **条件化不是因果**：视图命名与说明使用"条件化历史规律"，不宣称因果效应；
- **条件与响应分离**：`driver_conditional` 的同 driver 视图 `view_key` 是条件 driver，跨驱动视图为 `condition->response`；`payload.response_driver` 是响应值所属 driver；消费层必须校验两者与请求一致，禁止把响应值当作条件 driver 的值；
- **版本化**：视图每次重算生成新版本，旧版本保留；估值消费记录引用具体版本；
- **失效传播**：CMB 降级/撤回、Event 更新、driver 数据更新触发视图失效重算。

### 2.4 刷新触发

- 晋升/降级/撤回；
- 新 Event 或财报入库；
- 驱动因子历史数据更新；
- 定期（如每周）复核；
- 人工触发。

### 2.5 窄查询契约

估值 Agent 只允许：

1. `driver_conditional(driver, condition, horizon, as_of)`；
2. `event_response(event_class, trigger, response_var, as_of)`；
3. `conflict_index(topic_or_driver, as_of)`；
4. `coverage(driver_or_topic, as_of)`；
5. `drill_down(cmb_id / view_id / assumption_id)`：按显式 ID 下钻。

**禁止：**

- 按主题模糊检索所有 CMB；
- 全量读取 role 分区；
- 把视图 payload 之外的叙事文本拼进提示词；
- 单次估值超过查询/token 预算（建议：≤20 次窄查询，≤30k tokens 研究上下文）。

### 2.6 预算与缓存

- 每次估值运行记录查询数、token、延迟；
- 视图结果可缓存，但必须带 `view_version` 与失效规则；
- 超预算告警并降级为 `coverage` 检查，不静默扩大检索。

---

## 3. 后果

**正面：**

- token/延迟可控；
- 估值输入可复现、可审计；
- 条件化驱动因子成为一等查询对象；
- 低样本问题被显式暴露。

**负面：**

- 视图设计需要领域知识；
- 预计算有延迟，可能滞后于最新研究；
- 视图粒度过粗会丢失细节，过细会碎片化。

**缓解：**

- 先做 8 个 driver 的最小视图集；
- 视图版本与失效机制保证新鲜度；
- 下钻到 CMB 作为细节补充。

---

## 4. 备选方案

| 方案 | 拒绝原因 |
|---|---|
| 估值时实时 RAG 全量检索 | 成本不可控、不可复现、注意力稀释 |
| 让 LLM 直接总结所有 CMB | 算术与统计不可审计；易产生伪精度 |
| 只提供原始时间序列 | 缺少条件化与冲突信息，估值仍需自行推导 |
| 用向量库替代结构化视图 | 丢失类型、版本、样本量与审计链 |

---

## 5. 开放问题

1. 最小样本量 n=5 是否适合所有 driver？资本开支等低频变量可能需要更宽松规则。
2. 是否需要同业/行业数据扩展样本来支撑条件分布？v2 考虑。
3. 视图的 `method_version` 如何管理：代码版本还是独立语义版本？
4. `assumption_prior` 由谁生成：治理任务还是估值 Agent？建议治理任务预计算，估值 Agent 只选择与调整。
