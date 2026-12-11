# ADR-004: 冲突登记与情景映射

- **状态：** Accepted（P0 freeze）
- **日期：** 2026-12-10
- **决策者：** 架构 / 治理 / 估值
- **关联：** [ADR-001](ADR-001-cmb-schema.md)、[ADR-003](ADR-003-promotion-gate.md)、[ADR-005](ADR-005-governance-views.md)

---

## 1. 背景

不同 persona 对同一历史事件给出不同解读，是基本面研究的正常产物，也是估值中"为什么不同假设存在"的来源。自动合并、投票取均值或让 LLM 调和，会抹掉分歧并制造虚假共识。系统需要把冲突登记为一等对象，并在估值消费时显式呈现。

---

## 2. 决策

新增对象类型 **`Conflict`**（`conflict:`），由 Conflict Registrar 在 CMB 产出后、晋升前登记。

### 2.1 冲突维度

| 维度 | 含义 | 处置 |
|---|---|---|
| `factual` | 对发生了什么存在事实分歧 | 必须由一手证据解决；未解决前阻断"既定事实"晋升 |
| `causal` | 对原因/机制解释不同 | 可长期存在；可映射为情景 |
| `magnitude` | 对影响量级估计不同 | 可映射为情景驱动因子区间 |
| `timing` | 对发生时点/响应时滞判断不同 | 可用于预测期/情景设置 |
| `confidence` | 置信度不同 | 不算冲突；双方保留，消费方自行条件化 |
| `scope` | 适用公司/分部/期间不同 | 先检查是否真的同题；不是冲突则拆分主题 |

### 2.2 冲突对象字段

| 字段 | 说明 |
|---|---|
| `conflict_id` | `conflict:{company}:{topic_slug}:{date}:v{n}` |
| `topic` | 冲突主题 |
| `dimension` | 上述维度之一 |
| `party_cmb_ids` | 参与冲突的 CMB |
| `status` | `open` / `evidence-needed` / `scenario-split` / `resolved` / `unresolvable` |
| `materiality` | `high` / `medium` / `low`；仅 high/medium 影响估值 |
| `resolution_policy` | 事实分歧由证据解决；解释/量级/时点分歧可 `scenario-split` |
| `scenario_mapping` | 若为 `scenario-split`，记录各方对应的 bear/base/bull 驱动因子取值建议 |
| `known_at` / `reviewer` / `rationale` | 审计字段 |

### 2.3 登记协议

1. 仅在 CMB 产出后比较，不在研究过程中调和；
2. 先做主题对齐（公司、分部、事件、期间、driver），避免不同问题被误判为冲突；
3. 判定维度与重大性；
4. 事实分歧：检索一手证据；能解决则 `resolved`，不能则 `evidence-needed`；
5. 解释/量级/时点分歧：登记为 `scenario-split`，附情景映射建议；
6. 去重与合并同一主题的重复冲突；低重大性冲突进入观察列表，不进入估值视图。

### 2.4 消费规则

估值 Agent 查询 `conflict_index` 时：

- `scenario-split`：必须把各方映射为情景分支（bear/bull 的驱动因子差异），**禁止取平均**；
- `open` / `evidence-needed`（事实性）：相关假设标记低置信；不得进入已发布估值，除非人工显式覆盖；
- `resolved`：按解决后的结论消费，冲突保留在审计链中；
- `unresolvable`：可作为长期不确定性，进入情景宽度或风险溢价讨论。

### 2.5 冲突不是失败

系统应奖励"发现并登记分歧"：冲突数量、维度覆盖、情景映射质量纳入研究层评估，而不是追求快速一致。

---

## 3. 后果

**正面：**

- 分歧被保留并转化为情景差异；
- 避免虚假共识与均值化；
- 估值假设可以解释"为什么 bear 和 bull 不同"；
- 冲突本身成为研究质量的信号。

**负面：**

- 冲突登记增加研究后处理成本；
- 冲突可能膨胀，淹没治理层；
- 情景映射质量依赖人工/治理判断。

**缓解：**

- 重大性门槛 + 去重；
- 冲突模板与自动主题对齐；
- 情景映射由 Curator 复核，估值 Agent 只执行映射。

---

## 4. 备选方案

| 方案 | 拒绝原因 |
|---|---|
| 自动合并/取均值 | 抹掉分歧，制造虚假共识 |
| LLM 调和后输出单一结论 | 不可审计，易产生平行叙事 |
| 忽略冲突，只保留多数派 | 丢失少数派信息，而少数派常是风险来源 |
| 把冲突塞进 CMB 备注 | 无法查询、无法映射情景、无法审计 |

---

## 5. 开放问题

1. 重大性阈值：是否只登记影响注册 driver 的冲突？
2. 谁有权把冲突标记为 `resolved`：Evidence Auditor、Curator 还是人？
3. `scenario_mapping` 由谁生成：研究 Agent、Curator 还是估值 Agent？
4. 冲突的版本链：同一主题的新冲突是否 `supersedes` 旧冲突？
