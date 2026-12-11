# ADR-001: CMB 认知记忆块 schema

- **状态：** Accepted（P0 freeze）
- **日期：** 2026-12-10
- **决策者：** 架构 / 研究 / 估值
- **关联：** [ADR-002](ADR-002-sovereign-memory.md)、[ADR-003](ADR-003-promotion-gate.md)、[ADR-004](ADR-004-conflict-registration.md)

---

## 1. 背景

研究 Agent 的输出不应是"一份报告"。报告无法字段级采信、无法保留生产者视角、无法在冲突时并列展示、无法逐条晋升或降级。系统需要一种**最小认知单元**，满足：

- 每条论断独立可追溯、可版本化；
- 证据、置信度、反事实、时间窗、生产者角色、谱系各自可被消费方单独判断；
- 能表达"同一历史事实的不同解读"，而不强迫提前调和。

早期分析中提出的 `Claim` 对象由本 ADR 的 `CognitiveBlock` 取代；`Claim` 不再单独建型。

---

## 2. 决策

新增对象类型 **`CognitiveBlock`**（`cmb:`），采用 **七字段业务载荷 + 治理信封** 的两层结构。

### 2.1 七字段业务载荷（MMP/CAT7）

| # | 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| 1 | `claim` | object/text | 是 | 论断本体。建议结构：`subject`、`predicate`、`object`、`qualifiers`；允许纯自然语言 + 可选结构化字段 |
| 2 | `evidence_sources` | array | 是 | 每条含 `source_id`、`locator`（页码/段落/表格/时间戳）、`quote`、`quote_hash`、`verification_level`（L1/L2/L3）、`support`（yes/partial/no）、`independence` |
| 3 | `confidence` | enum + text | 是 | `low` / `medium` / `high` + `basis`（证据强度、样本量、判断依据），禁止裸数字 |
| 4 | `counterfactual_conditions` | array | 是 | 可观测的证伪条件：指标、阈值、观察窗口、触发后的预期 |
| 5 | `applicable_time_window` | object | 是 | `valid_from`、`valid_to`、`regime_conditions`；描述论断适用的历史期间/情境 |
| 6 | `producer_role` | object | 是 | `role_id`、`role_version`、`perspective`；保留"谁在看" |
| 7 | `lineage` | object | 是 | `derived_from`（CMB/Fact/Event）、`method`、`evidence_depth`、`independence_flags`、`taint` |

**约束：**

- 至少一条证据来源；
- 共享层 CMB 至少一条**一手来源**且 L1 通过；
- `counterfactual_conditions` 必须可观测（有指标/阈值/窗口）；
- `known_at` 不得早于其引用的来源发布时间；
- 派生 CMB 不能独立满足一手来源门槛。

### 2.2 治理信封

| 字段 | 说明 |
|---|---|
| `cmb_id` | `cmb:{company}:{role}:{topic_slug}:{date}:v{n}` |
| `company` / `scope` | 公司、范围（公司/分部/主题/driver） |
| `claim_type` | `observation` / `causal` / `strategic` / `risk` / `constraint` |
| `status` | `private` / `candidate` / `shared` / `approved` / `disputed` / `superseded` / `retracted` |
| `created_at` / `known_at` | 生产时间 / 可知时间（审批或发布时点） |
| `recorded_by` | 生产者 Agent 或人 |
| `schema_version` / `source_contract_version` | 版本锁定 |
| `promotion_tier` / `importance_score` | 晋升元数据 |
| `supersedes_id` | 版本链 |
| `conflict_refs` | 冲突节点引用 |

### 2.3 生命周期

```
private → candidate → shared → approved → superseded / retracted
                  ↘ disputed ↗
```

- 修订不覆盖旧 CMB，创建新版本并设置 `supersedes_id`；
- `disputed` 表示存在未决冲突，不得作为既定事实；
- `retracted` 表示来源撤回或结论作废，必须触发失效传播。

### 2.4 研究过程记录

原始思维链**不入库**。`ResearchSession`（`research:`）保存结构化过程：问题、计划、来源清单、证据摘录、备选解释、反证、结论、未决问题、模型/prompt 版本、原始轨迹文件引用。CMB 引用 session，session 不进入估值消费层。

---

## 3. 后果

**正面：**

- 字段级采信与冲突并列成为可能；
- 生产者视角、时间窗、谱系不再丢失；
- 与现有本体版本链、`known_at`、动作账本天然兼容；
- 可支持"接受证据、拒绝置信度"的估值行为。

**负面：**

- 比自由文本报告复杂，需要 schema 校验与 UI；
- 七字段仍不足以表达生命周期/冲突/消费，需要信封；
- 研究 Agent 的产出成本上升，需要模板与工具支持。

**缓解：**

- 提供 CMB 模板与自动填充工具；
- 校验器给出字段级错误；
- 先在 3 个 persona、8 个 driver 上试点，再扩展。

---

## 4. 备选方案

| 方案 | 拒绝原因 |
|---|---|
| 纯报告/长文本 | 无法字段级采信、无法版本化、无法冲突并列 |
| 早期 `Claim` 单对象 | 缺少角色/时间窗/七字段，无法保留视角与条件 |
| 把研究结论塞进 `Fact` | 破坏事实不可变性与类型约束 |
| 存原始 chain-of-thought | 冗长、不可审计、易事后合理化 |
| 每条结论一个向量块 | 丢失类型、谱系、版本与审批语义 |

---

## 5. 校验要求

- schema：七字段与信封完整、类型正确、ID 规则正确；
- 来源：至少一条已注册来源；L1 通过；共享层需一手来源；
- 反事实：可观测、有阈值/窗口；
- 时间：`known_at` 与 `valid_from/to` 不冲突；
- 谱系：派生标记、证据深度、污染标记；
- 引用独立性：派生引用不计为独立佐证。

---

## 6. 开放问题

1. `claim` 的结构化深度：纯自然语言 vs 强制 subject/predicate/object？默认自然语言 + 可选结构。
2. `claim_type` 分类是否需要更细（如 `mechanism`、`counterfactual`）？P1 前定稿。
3. 是否允许"纯推断、无一手来源"的 CMB 存在？允许存在于 `private`，不得晋升 `shared`。
4. `ResearchSession` 的轨迹保留期与脱敏策略。
