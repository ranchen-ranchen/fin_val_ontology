# 研究层本体草案（P1 实现依据）

**状态：** P1 已实现（schema 0.5.0，含 Document 摄入字段与 L1/L2/L3 核验，2026-12-10）；本文保留为设计依据
**目标：** 在不破坏现有 `fin_val_ontology` 词汇与测试的前提下，增加研究记忆层。
**原则：** 复用优先、类型显式、版本链、双时间轴、追加式审计。

---

## 1. 复用与扩展

### 1.1 直接复用

`Company`、`Segment`、`Security`、`Filing`、`Fact`、`Metric`、`Event`、`Scenario`、`Assumption`、`Valuation`，以及 replay 四类对象。

### 1.2 扩展现有类型

| 类型 | 扩展 |
|---|---|
| `Event` | `event_type` 增加 `product`、`capacity`、`financing`、`governance`、`partnership`、`crisis`、`market_entry` |
| `Filing` | `doc_type` 增加 `prospectus`、`announcement`（仍在巨潮目录内时） |
| `Assumption` | 增加研究依据字段：`research_confidence`、`condition`、`falsifier`、`basis_status` |
| `Metric` | 可选增加 driver 映射标签，供视图聚合 |

---

## 2. 新增对象

| 对象 | 前缀 | 关键字段 | 生命周期 |
|---|---|---|---|
| `Document` | `doc:` | source_type、publisher、published_at、url、sha256、independence_class、quality_tier、license_flag | active / retracted |
| `CognitiveBlock` | `cmb:` | 七字段 + 信封（见 ADR-001） | private / candidate / shared / approved / disputed / superseded / retracted |
| `ResearchRole` | `role:` | 名称、职责、视角、来源偏好、先验、版本 | active / retired |
| `ResearchSession` | `research:` | 问题、计划、来源、证据、备选、反证、结论、未决问题、模型/prompt 版本、轨迹引用 | draft / completed / reviewed |
| `Conflict` | `conflict:` | topic、dimension、parties、status、materiality、scenario_mapping | open / evidence-needed / scenario-split / resolved / unresolvable |
| `ConsumptionRecord` | `consume:` | consumer、cmb/view、字段决策、resulting_assumption、conditions、as_of | draft / accepted / overridden / rejected |
| `ResearchView` | `view:` | view_type、key、as_of、version、inputs、sample_size、low_sample、payload | fresh / stale / invalidated |
| `Thesis`（二期） | `thesis:` | topic、as_of、claim 集、叙事、状态 | draft / approved / superseded |
| `Entity`（二期） | `entity:` | entity_type（person/product/plant/technology/subsidiary）、名称 | active / historical |

---

## 3. 新增链接

| 链接 | 从 → 到 | 基数 | 说明 |
|---|---|---|---|
| `CITES` | CMB → Filing / Document | N:1 | 属性含 page/paragraph、quote、L1/L2/L3、support、independence |
| `ABOUT` | CMB → Company / Segment / Event / Metric | N:M | 主题与 driver 关联 |
| `DERIVED_FROM` | CMB → CMB / Fact / Event | N:M | 谱系、污染传播 |
| `PRODUCED_BY` | CMB → ResearchSession | N:1 | 研究过程 |
| `CONFLICT_PARTY` | Conflict → CMB | 1:N | 冲突各方 |
| `CONFLICT_OVER` | Conflict → Company / Segment / Event / Metric | N:M | 冲突主题 |
| `BASIS_OF` | ConsumptionRecord → Assumption / CMB / View | N:1 | 假设依据 |
| `INFORMED_BY` | Assumption → ConsumptionRecord / CMB | N:1 | 估值消费 |
| `VIEW_USES` | ResearchView → CMB / Fact / Metric / Event | N:M | 视图输入 |
| `INVALIDATES` | Document / CMB → CMB / View | N:M | 撤回/失效传播 |
| `SUPPORTS` / `CONTRADICTS`（二期） | CMB → CMB | N:M | 直接证据关系 |
| `PART_OF`（二期） | CMB → Thesis | N:1 | 主题聚合 |
| `PRECEDES`（二期） | Event → Event | 1:N | 发展历程时间线 |

**端点约束**沿用现有 `LINK_ENDPOINTS` 机制，新增类型必须同时更新代码常量与 SQL 触发器。

---

## 4. ID 规则

| 对象 | 格式 |
|---|---|
| Document | `doc:{doc_id}` |
| CMB | `cmb:{company}:{role}:{topic_slug}:{date}:v{n}` |
| Role | `role:{slug}:v{n}` |
| Session | `research:{company}:{role}:{topic_slug}:{date}:v{n}` |
| Conflict | `conflict:{company}:{topic_slug}:{date}:v{n}` |
| Consumption | `consume:{assumption_id}:{cmb_id}:v{n}` |
| View | `view:{company}:{view_type}:{key}:{as_of}:v{n}` |

规则：

- 稳定、可读、可版本化；
- 重跑不覆盖，追加 `v{n}` 并设 `supersedes_id`；
- 中文主题使用现有 `_slug` 规则（非 ASCII 走哈希后缀，避免碰撞）。

---

## 5. 状态机

### 5.1 CMB

```
private → candidate → shared → approved → superseded / retracted
                  ↘ disputed ↗
```

### 5.2 Conflict

```
open → evidence-needed → resolved
  ↘ scenario-split → resolved / unresolvable
```

### 5.3 ResearchView

```
fresh → stale → invalidated
  ↖___________ 重算
```

### 5.4 Document

```
active → retracted
```

---

## 6. 概念表设计（P1 DDL 依据，不是最终 SQL）

### 6.1 `document`

- object_id, version, company_id, doc_id, source_type, publisher, published_at, retrieved_at, url, local_path, sha256, language, independence_class, quality_tier, license_flag, status, supersedes_id
- FK: object_id/version → ontology_object_version

### 6.2 `cognitive_block`

- object_id, version, company_id, scope, claim_type, claim_json, evidence_json, confidence, confidence_basis, counterfactual_json, valid_from, valid_to, regime_conditions, producer_role_id, lineage_json, status, known_at, promotion_tier, importance_score, supersedes_id, source_contract_version, schema_version
- 索引：status、producer_role、known_at、valid_from/to、GIN(claim_json)

### 6.3 `research_role`

- object_id, version, slug, name, mandate, perspective, source_preferences, priors, status, supersedes_id

### 6.4 `research_session`

- object_id, version, company_id, role_id, topic, questions_json, plan_json, sources_json, evidence_json, alternatives_json, counter_evidence_json, conclusion_json, open_questions_json, model, prompt_version, transcript_path, status, known_at, supersedes_id

### 6.5 `conflict`

- object_id, version, company_id, topic, dimension, materiality, status, resolution_policy, scenario_mapping_json, rationale, known_at, reviewer, supersedes_id

### 6.6 `consumption_record`

- object_id, version, consumer_role, cmb_id, view_id, field_decisions_json, resulting_assumption_id, conditions, rationale, as_of, known_at, status, supersedes_id

### 6.7 `research_view`

- object_id, version, company_id, view_type, key, as_of, known_at, method_version, inputs_json, sample_size, low_sample, uncertainty, payload_json, status, supersedes_id

### 6.8 链接表

沿用现有 `ontology_link`；新增链接类型需更新 `ontology_link_type` 与端点触发器。

---

## 7. 不变量

1. CMB 必须至少一条 `CITES`；
2. 共享层 CMB 至少一条一手来源且 L1 通过；
3. 派生 CMB 不能独立满足一手来源门槛；
4. Conflict 至少两个 party；`scenario-split` 必须有 scenario_mapping；
5. ConsumptionRecord 必须引用存在的 CMB/View，并指向一个 Assumption；
6. ResearchView 必须记录 inputs、sample_size、method_version；
7. 已发布估值的所有研究假设必须有 `accepted` 消费记录；
8. 所有对象带 `valid_from/to` 与 `known_at`，`known_at` 不得早于来源发布时间；
9. 失效对象不得被新假设引用；
10. 任何状态变更必须写动作账本。

---

## 8. 需要触动的现有模块

| 模块 | 改动 |
|---|---|
| [models.py](finval/ontology/models.py) | 新对象/链接/动作常量 |
| [schema.sql](docs/ontology/schema.sql) | 新 typed tables、触发器、视图 |
| [ids.py](finval/ontology/ids.py) | 新 ID 函数 |
| [mapping.py](finval/ontology/mapping.py) | 新对象构建器、parity 检查 |
| [api.py](finval/ontology/api.py) | 联邦查询、视图查询、审计链 |
| [actions.py](finval/ontology/actions.py) | 新动作类型与状态转换 |
| [tools.py](finval/agent/tools.py) | 研究/视图窄查询工具 |
| [validation.py](finval/llm/validation.py) | CMB/研究假设校验器 |
| [citations.py](finval/llm/citations.py) | DocumentRegistry、L1/L2/L3 |
| [load_and_check.mjs](tools/ontology_pglite/load_and_check.mjs) | 新检查块 |

---

## 9. PGlite 检查计划

- 新对象 ID 前缀与类型匹配；
- 链接端点合法；
- CMB 至少一条 CITES；
- 共享层一手来源与 L1 覆盖；
- Conflict 至少两个 party；
- ConsumptionRecord → Assumption 链完整；
- View 的 inputs 存在且版本有效；
- as_of 无前视；
- 失效传播无遗漏；
- 动作账本与状态转换一致。

---

## 10. 推迟项

| 项 | 原因 |
|---|---|
| `Thesis` | 先用 CMB + 视图跑通；≥50 条 CMB 后再聚合 |
| `Entity`（人/产品/工厂/技术） | 避免 v1 滑向全实体知识图谱 |
| `SUPPORTS`/`CONTRADICTS` 直接链接 | 先用 Conflict 节点承载 |
| 跨公司 Pattern | 多公司阶段再做 |

---

## 11. 开放问题

1. `claim_json` 的结构化程度与 schema；
2. `research_view.payload_json` 的版本兼容策略；
3. `Assumption` 新字段是否会影响现有 parity 检查；
4. 逻辑隔离的 ACL 如何在 JSONL/SQLite 存储层实现；
5. 现有 243 个测试的兼容性回归范围。
