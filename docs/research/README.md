# 研究记忆层（Research Memory Layer）

**状态：** P0–P6 完成 + Documents 摄入/L1-L3 核验 + 来源计划/批量摄入/回填 MVP 完成 + 真实外部来源与跨根佐证 + 2003–2021 历史语料扩展 + 统一可视化 cockpit + 复盘 Agent 条件化知识卡片（2026-12-11 重构）
**范围：** 单公司 BYD（002594.SZ / 01211.HK），4 个研究 persona，8 个驱动因子
**定位：** 在 `fin_val_ontology` 的"事实—假设—估值"骨架上新增可审计的研究记忆层。

---

## 1. 一句话

研究 Agent 在共享来源契约下**独立**研究公司发展史，产出字段级可采信的**认知记忆块（Cognitive Memory Block, CMB）**；估值 Agent 消费**条件化驱动因子视图**，每个估值数字可沿审计链回溯到原始证据。

---

## 2. v1 范围

### 2.1 范围内

- 公司：比亚迪（002594.SZ / 01211.HK）；
- 研究主题：公司层面战略史（垂直整合、产品周期、资本开支、融资与治理、出海）；
- 研究角色：财务保守派、战略扩张派、治理怀疑派；另有控制角色 Evidence Auditor；
- 驱动因子（8 个）：
  - `driver_auto_gross_margin`
  - `driver_volume_growth`
  - `driver_asp_growth`
  - `driver_capex_pct_revenue`
  - `driver_da_pct_revenue`
  - `driver_dso`
  - `driver_dio`
  - `driver_dpo`
- 产出：50–150 条 CMB、20–30 个治理视图、一个端到端主题切片；
- 消费：估值假设推导器 + 现有 `propose → validate → apply --approve → publish` 流程。

### 2.2 范围外

- 工厂/车型/供应链/渠道的全实体知识图谱；
- 自由对话式多 Agent 协调；
- 研究 Agent 直接修改 Scenario/Assumption；
- 原始 chain-of-thought 存储；
- 多公司、实时流、模型微调；
- 对冲突投票、取均值或自动合并。

---

## 3. 设计原则

1. **四层分离**：`Fact` / `Event` / `CMB` / `Assumption` 不可互相冒充。
2. **独立性优先**：persona 在 CMB 产出前不互相阅读；分歧事后登记。
3. **主权记忆 + 联邦只读**：每个 Agent 只写自己的记忆分区；跨 Agent 访问只读、留痕、带视角。
4. **字段级采信**：接收方逐字段接受/限定/拒绝/替换，而不是整块接受或拒绝。
5. **冲突一等公民**：冲突节点是正式产出；禁止自动合并或均值。
6. **晋升门控**：工作记忆不自动进入共享层；重要性、独立访问、证据质量、人工批准共同决定。
7. **条件化驱动因子**：估值 Agent 查询条件分布、事件响应函数、冲突索引，不直接读取叙事结论。
8. **确定性核心**：LLM 只提案；视图聚合、情景计算、估值算术由确定性 Python 执行。
9. **双时间轴**：`valid_from/to` 是论断适用的历史期间；`known_at` 是论断生产/批准时间；`as_of` 只返回当时已知内容。
10. **可审计链**：每个 Assumption 必须能回溯到消费记录、CMB、证据、原文页码/哈希。
11. **小样本诚实**：报告 n、不确定性和 `low_sample`，禁止把叙事包装成统计规律。
12. **窄查询与预算**：估值运行时只做参数化窄查询，禁止全量重读研究记忆。

---

## 4. 架构总览

| 层 | 组件 | 职责 |
|---|---|---|
| L0 来源与证据 | Source Registry、Document/Filing、Citation Verifier、Evidence Auditor | 来源契约、L1/L2/L3 核验 |
| L1 主权研究 | Persona Agents、私有 CMB 存储、ResearchSession | 独立研究、产出 CMB 草案 |
| L2 联邦与冲突 | 联邦查询 API、访问日志、Conflict Registrar | 只读跨 Agent 查询、显式冲突登记 |
| L3 晋升与共享 | Promotion Gate、共享 CMB 视图、动作账本 | 分层晋升、降级/撤回、人工批准 |
| L4 治理视图 | View Builder、四类视图、窄查询 API | 预计算结构化视图 |
| L5 估值消费 | Assumption Derivator、ConsumptionRecord、Scenario Mapper | 条件化假设推导、字段级采信、情景映射 |
| L6 审计与评估 | Lineage Explorer、Canary 红队、回测 | 全链回溯、污染测试、质量评估 |

**编排：** LangGraph 负责图式编排、类型化状态、检查点、HITL；本体是唯一系统记录，检查点只是执行状态。

---

## 5. 文档索引

| 文档 | 内容 |
|---|---|
| [ADR-001](adr/ADR-001-cmb-schema.md) | CMB 七字段 + 信封、生命周期、ID |
| [ADR-002](adr/ADR-002-sovereign-memory.md) | 主权记忆、联邦只读、访问日志 |
| [ADR-003](adr/ADR-003-promotion-gate.md) | 晋升门控、共享层、降级 |
| [ADR-004](adr/ADR-004-conflict-registration.md) | 冲突节点、维度、情景映射 |
| [ADR-005](adr/ADR-005-governance-views.md) | 治理视图、窄查询、低样本标记 |
| [ADR-006](adr/ADR-006-langgraph-boundary.md) | LangGraph 边界、状态、检查点、HITL |
| [ADR-007](adr/ADR-007-source-contract.md) | 来源契约、L1/L2/L3、Evidence Auditor |
| [ADR-008](adr/ADR-008-audit-chain.md) | 审计链、消费记录、失效传播 |
| [ACCEPTANCE.md](ACCEPTANCE.md) | 10 个验收场景、5 个污染 canary |
| [SOURCES_002594.md](SOURCES_002594.md) | BYD 历史来源清单与采集要求 |
| [DRIVER_RESEARCH_MAP.md](DRIVER_RESEARCH_MAP.md) | 8 个驱动因子的研究问题映射 |
| [ONTOLOGY_DRAFT.md](ONTOLOGY_DRAFT.md) | 对象/链接/表/ID/状态机草案 |

### 5.1 P1 实现状态（2026-12-10）

已落地：

- **词汇**：7 个研究对象类型（`Document`、`CognitiveBlock`、`ResearchRole`、`ResearchSession`、`Conflict`、`ConsumptionRecord`、`ResearchView`）、9 个链接类型、8 个研究动作；
- **Schema**：`docs/ontology/schema.sql` 当前 0.5.0，新增 7 张 typed tables、`research_action_log`、5 个读模型和 `ontology_cmb_lineage`；
- **迁移**：`ontology-migrate` 输出 7 个研究层 JSONL（P1 为空，P2 填充）；
- **查询**：`OntologyStore` 增加 CMB、冲突、视图、消费记录、联邦只读、审计链查询；
- **Agent 网关**：新增 7 个只读研究工具（`list_cmbs`、`get_cmb`、`list_conflicts`、`get_conflict`、`research_views`、`research_lineage`、`federated_query`）；
- **校验**：PGlite 新增独立 `research` 检查块（10 项）；新增研究层 SQL 集成测试。

验证命令：

```bash
python -m pytest -q
python -m pytest -q tests/test_research_ontology.py
python -m pytest -q tests/test_ontology_pglite.py -k research
python -m finval ontology-migrate --company 002594 --out /tmp/finval_p1_bundle
node tools/ontology_pglite/load_and_check.mjs /tmp/finval_p1_bundle
```

注意：仓库当前 `data/ontology/002594/` 仍为 0.3.0 生成物，且包含 demo 动作账本；重新生成会覆盖该目录。P1 验证使用临时目录，未改动仓库数据。

### 5.2 P2 实现状态（2026-12-10）

已落地：

- **`finval/research/`**：
  - `models.py`：CMB 七字段 + 信封、稳定 ID、报价哈希归一化；
  - `validation.py`：严格 schema/证据/反事实/时间窗/角色校验、一手来源判定、重要性评分；
  - `roles.py`：三个研究 persona + Evidence Auditor，配置见 [roles.yaml](../../config/research/002594/roles.yaml)；
  - `sources.py`：来源注册表（Filing/Document，存在性/一手性/撤回状态）；
  - `memory.py`：主权分区写入、追加式存储、联邦只读查询、访问日志、共享投影、研究动作账本；
  - `promotion.py`：硬阻断 + 社交晋升 + 人工批准 + 降级；
  - `conflicts.py`：冲突检测、显式登记、scenario-split 映射、解决版本。
- **存储布局**：
  - `data/research/<company>/roles/<role>/cmb.jsonl`（每个角色只写自己的分区）；
  - `data/research/<company>/governance/{promotions,conflicts,action_log,federated_access}.jsonl`；
  - `data/research/<company>/shared/cmb.jsonl`（晋升后的只读投影）。
- **CLI**：`research-status`、`research-record`、`research-query`、`research-promote`、`research-conflict`。
- **测试**：[test_research_memory.py](../../tests/test_research_memory.py)、[test_research_promotion.py](../../tests/test_research_promotion.py)、[test_research_cli.py](../../tests/test_research_cli.py)。

P2 退出标准验证：

- 两个角色可独立写入各自分区；
- 私有 CMB 默认不被联邦查询返回；
- 无一手来源或派生推测无法晋升共享层；
- 人工批准可晋升；未批准时社交晋升要求 ≥2 个独立访问角色且重要性达标；
- 事实冲突阻断晋升；`scenario-split` 必须带 `scenario_mapping`；
- 来源撤回阻断晋升；降级后从共享投影移除；
- 每次写入、晋升、降级、冲突登记、联邦访问都有追加式账本记录。

示例：

```bash
python -m finval research-record --root /tmp/finval_p2_demo --file cmb.json
python -m finval research-promote --root /tmp/finval_p2_demo \
  --cmb-id <cmb_id> --tier shared --approve --actor approver:demo
python -m finval research-query --root /tmp/finval_p2_demo \
  --requester-role role:governance-skeptic:v1
python -m finval research-conflict --root /tmp/finval_p2_demo \
  --detect --topic "vertical integration"
```

注意：P2 仍是文件级主权存储，尚未归档到 ontology bundle；研究运行时（多 Agent 编排、LangGraph、HITL）与归档属于 P3/P4。

### 5.3 P3 实现状态（2026-12-10）

已落地：

- **运行时包** `finval/research/runtime/`：
  - `brief.py`：研究 brief、来源包、每 persona 的 claim 种子；
  - `state.py`：LangGraph `ResearchState`；
  - `agents.py`：`SeededPersonaAgent`（离线确定性）与可选 `LLMResearchAgent`（严格 JSON、LLM 双闸门）；
  - `runtime.py`：图编排 `intake → research → conflicts → [HITL] promotion`、SQLite 检查点、确定性回退引擎。
- **HITL**：图在 `promotion` 前中断；`research-resume` 按 CMB 逐条批准/拒绝；未批准的 CMB 仍可走社交晋升规则。
- **来源契约执行**：brief 的 source pack 是唯一证据面；每条 CMB 在写入前经 `SourceRegistry` 校验，未知/撤回来源逐条隔离为 error，不阻断其他 persona。
- **检查点**：`runs/<run_id>/langgraph.sqlite` 持久化；新的 runtime 实例可从同一检查点恢复。JSON 快照 `runs/<run_id>/state.json` 用于审计与回退。
- **CLI**：`research-run`、`research-resume`、`research-run-status`、`research-runs`。
- **测试**：[test_research_runtime.py](../../tests/test_research_runtime.py)；全量 283 个测试通过。

P3 退出标准验证（CLI 演练）：

- 3 个 persona 各产出 12 条 CMB，共 **36 条独立 CMB**；
- 冲突检测得到 36 个候选（claim 级主题分组）；`auto_register` 可登记为 open 冲突；
- 运行在 promotion 前暂停，`next=["promotion"]`；
- 新 runtime 实例从 SQLite 检查点恢复，批准 36 条后全部晋升 shared；
- 未知来源的 claim 被隔离为 error，不产生 CMB；
- 无 LangGraph 时确定性回退引擎可完成同样的 run/resume。

示例：

```bash
python -m finval research-run --brief brief.json --run-id demo
python -m finval research-resume --run-id demo --approve-all --actor approver:demo
python -m finval research-run-status --run-id demo
python -m finval research-runs
```

注意：CLI 演练使用 seeded claim（离线确定性）；真实 LLM 研究需 `ENABLE_LLM=1`、`DEEPSEEK_API_KEY` 与 `--allow-data-egress`（对应 `LLMResearchAgent`）。P4 已补齐 ontology 归档与治理视图；估值消费仍属 P5。

### 5.4 P4 实现状态（2026-12-10）

已落地：

- **治理视图** `finval/research/views.py`：
  - `driver_conditional`：条件化观测 → 分位数/区间；`n < 5` 时只给范围/中位数并标 `low_sample=true`，不输出伪分位数；payload 的 `response_driver` 记录响应值属于哪个 driver，支持“毛利率条件 → capex 响应”这类交叉视图；
  - `event_response`：滞后与量级分布；
  - `conflict_index`：冲突各方、状态、scenario mapping；
  - `coverage`：shared/approved CMB 的 driver/role/status 覆盖；
  - 视图版本化、带 `inputs`/`sample_size`/`uncertainty`/`method_version`，持久化到 `governance/views.jsonl`；
  - `historical_driver_observations`：从确定性历史指标表生成 BYD 年度观测；默认响应变量为同一 driver 的下一年值，可直接被 `AssumptionDeriver` 消费；`response_metric` 可指定交叉响应（如 `capex_to_revenue`），此类视图仅作描述，不可冒充同 driver 响应；当前仅 3 个 FY 观测，必须低样本标记。
- **窄查询**：`SovereignMemory.views(view_type, view_key, as_of, limit)` 只返回最新视图；`view(object_id)` 精确下钻。估值层不需要扫描 CMB 全量。
- **ontology 归档** `finval/research/archive.py`：
  - 仅 shared/approved/disputed CMB 离开主权层；无一手来源、无可解析证据的 CMB 跳过并记录 warning；
  - 归档 Document/ResearchRole/CognitiveBlock/Conflict/ResearchView/ConsumptionRecord 及研究动作账本；
  - 写 CITES/ABOUT/CONFLICT_PARTY/CONFLICT_OVER/BASIS_OF/INFORMED_BY/VIEW_USES 链接；
  - 合并到 `objects.jsonl`/`links.jsonl`，重复归档不产生重复对象/链接；
  - 输出 `research_archive.json` 清单与 warnings。
- **CLI**：`research-views`、`research-archive`。
- **测试**：[test_research_views.py](../../tests/test_research_views.py)、[test_research_archive.py](../../tests/test_research_archive.py)；全量 290 个测试通过。

P4 退出标准验证（CLI 演练）：

- 从 P3 的 36 条 shared CMB 构建 3 个视图：`conflict_index`（n=0, low_sample）、`coverage`（n=36）、`driver_conditional`（历史 n=3，low_sample=true，无分位数）；
- 归档后对象 6,328、链接 7,592；研究层 36 CMB、4 roles、3 views、72 actions；
- PGlite 研究检查块全部通过（present=true, passed=true）；
- 重复归档对象/链接数量不变，无重复 ID。

示例：

```bash
python -m finval research-views --root data/research/002594 --from-history
python -m finval research-archive --root data/research/002594 --out data/ontology/002594
node tools/ontology_pglite/load_and_check.mjs data/ontology/002594
```

注意：P4 当时 documents 仍为空；documents 摄入与 L2/L3 核验已在 5.7 补齐。归档会改写 bundle 的 `objects.jsonl`/`links.jsonl` 与研究层 JSONL；重新运行 `ontology-migrate` 会清空研究层，需要再运行 `research-archive`。

### 5.5 P5 实现状态（2026-12-10）

已落地：

- **假设推导器** `finval/research/consumption.py`：
  - 只查询窄视图：`driver_conditional`、`coverage`、`conflict_index`；
  - 正/负/中性方向映射：positive driver 的 bear=p10、base=p50、bull=p90；negative 反向；neutral 使用中位数；
  - `n<5` 或无分位数时使用 median/range，confidence 降为 low，不伪造分位数；
  - 反事实优先取 view 输入 CMB 的 `counterfactual_conditions`；
  - 冲突不取均值：`scenario_conflict_mapping` 原样附在 proposal 与消费记录上。
- **字段级消费**：
  - 每个 scenario 生成一条 draft `ConsumptionRecord`，记录 claim/evidence/confidence/counterfactual/time_window/role/lineage 的逐字段决策；
  - `confidence` 固定为 `rejected_and_replaced`，并记录 `assigned_confidence`/`assigned_value`/`direction`/`conflict_ids`；
  - 引用 `view_id` + `cmb_ids`，支持精确下钻。
- **应用与审计链**：
  - `AssumptionDeriver.apply` 调用现有 `ActionService.update_assumptions_batch`，生成新 Scenario 版本；
  - 找到新假设 ID 后写入 accepted `ConsumptionRecord`，`resulting_assumption_id` 指向该假设；
  - 可选 `approve`/`publish`，沿用现有审批与估值发布流程；
  - `research-archive` 读取 `actions/assumptions.jsonl`，使 accepted 消费记录可回链到 action 生成的假设。
- **CLI**：`research-consume`、`research-consumptions`。
- **测试**：[test_research_consumption.py](../../tests/test_research_consumption.py)；全量 297 个测试通过。

P5 退出标准验证（CLI 演练）：

- 从历史 `driver_conditional` 视图（n=3, low_sample=true）推导 `driver_auto_gross_margin` FY2027E，confidence=low，不输出伪分位数；
- 生成 base/bear/bull 条件值，冲突映射原样保留；
- `research-consume --apply --approve --publish` 生成 `scenario:base:v2`，写入 accepted 消费记录并回链到 `assumption:base:v2:...`；
- 归档后 PGlite 研究检查块全部通过：36 CMB、3 views、2 consumption records、74 actions；accepted 消费记录通过 self-FK 与 assumption FK 校验；
- 审计链：`Valuation → Assumption → ConsumptionRecord → View/CMB → Filing/Document`。

示例：

```bash
python -m finval research-consume --root data/research/002594 \
  --driver driver_auto_gross_margin --period FY2027E --scenario base
python -m finval research-consume --root data/research/002594 \
  --driver driver_auto_gross_margin --period FY2027E --scenario base \
  --apply --approve --publish --actor analyst:research
python -m finval research-consumptions --root data/research/002594 --status accepted
```

注意：P5 当时审计面是 JSON/CLI + ontology/PGlite 检查；统一 HTML cockpit 已在 5.10 补齐，documents 与 L2/L3 证据支持性/独立性核验在 5.7 实现。

### 5.6 P6 实现状态（2026-12-10）

已落地：

- **失效传播** `finval/research/lifecycle.py`：
  - `invalidate_source` 将引用撤回来源的 CMB 降级/撤回，视图生成 invalidated 新版本，accepted 消费记录追加 rejected 版本并标 `basis_invalidated`；
  - 已撤回/替代的 CMB 不能被重新晋升（PromotionGate 硬阻断）。
- **评估指标** `finval/research/evaluation.py`：
  - CMB/证据/晋升/冲突/视图/消费/动作/访问指标；
  - 一手引文比例、核验级别分布、内部引用闭环率、派生 CMB 比例、字段完整率；
  - JSON + Markdown 报告。
- **CLI**：`research-evaluate`、`research-invalidate-source`。
- **验收与红队测试**：
  - [test_research_acceptance.py](../../tests/test_research_acceptance.py)：S1–S10 全部可执行；
  - [test_research_contamination.py](../../tests/test_research_contamination.py)：C1–C5 全部通过；
  - [test_research_lifecycle.py](../../tests/test_research_lifecycle.py)、[test_research_evaluation.py](../../tests/test_research_evaluation.py)。
- P6 时全量 315 个测试通过；Documents/L1-L3 MVP 后全量 **330 个测试通过**。

P6 演练（`/tmp` 研究根目录）：

- 36 CMB、3 角色各 12 条；
- 36/36 一手引文，L1=36，内部引用闭环 0%；
- 3 个视图（2 个 low_sample）、2 条消费记录（1 accepted，字段完整率 100%）、74 条研究动作；
- 10 个验收场景 + 5 个 canary 全部通过；
- 评估报告输出 `evaluation.json` / `evaluation.md`。

示例：

```bash
python -m finval research-evaluate --root data/research/002594 --out output/research_eval
python -m finval research-invalidate-source --root data/research/002594 \
  --source-id filing:fy2025_annual --actor auditor:human --reason "source retracted"
```

**边界（必须说明）：**

- P6 的“回测”目前是研究层运行指标 + 验收/红队，不是投资收益的统计回测；
- 下游估值影响可通过 `ActionService.update_assumptions_batch` 返回的 impact 观察，但尚未做多年份、多情景的历史回测；
- 内部引用闭环目前恒为 0%，因为证据来源契约拒绝把 CMB ID 当作 source_id；这是防护，不是缺陷；
- HTML 审计 dashboard 仍为后续工作。

### 5.7 Documents 摄入与 L1/L2/L3 核验 MVP（2026-12-10）

已落地：

- **文档摄入** `finval/research/documents.py`：
  - 本地 PDF/HTML/文本快照；文件 `sha256` + 正文 `content_hash`；
  - PDF 页码 locator、HTML/文本段落 locator；
  - 重复文件按哈希去重；转载检测使用正文 shingle 包含度，写 `parent_doc_id` / `root_source_id`；
  - `DocumentStore.to_source_registry()` 供核验与门控使用。
- **Schema 0.5.0**：`document` 表新增 `canonical_url`、`content_hash`、`parent_doc_id`、`root_source_id`、`author`、`access_method`、`ocr_quality`、`snapshot_at`、`text_path`。
- **核验服务** `finval/research/verification.py`：
  - **L1**：Filing 走 `CitationVerifier` PDF 页码/原文；Document 走 `DocumentStore.find_quote`；失败原因可审计；
  - **L2**：`RuleBasedSupportJudge`（离线、透明）与可选 `LLMSupportJudge`（LLM 双闸门）；verdict 为 supports / partially_supports / not_supporting / contradicts / ambiguous；
  - **L3**：`IndependenceAnalyzer` 将引文解析到 `root_source_id`，计算独立根数量；转载/派生不会计为独立佐证；
  - 每条引文一条 append-only 核验记录；支持版本链与 `supersedes_id`。
- **门控集成**：`PromotionGate(require_verification=True)` 硬阻断缺失核验、L1 失败、无 L2 支持、L2 矛盾、声称多方佐证但独立根不足。
- **归档/检查**：归档把最新核验摘要镜像到 `CITES` 链接 properties；PGlite 新增 `research:verification_l1_pass`、`verification_l2_support`、`verification_l3_known` 检查。
- **评估**：`research-evaluate` 增加核验记录、L1 通过/失败、L2 判定分布、矛盾数、独立根分布、佐证状态。
- **CLI**：`research-source-add`、`research-source-fetch`、`research-source-list`、`research-source-plan`、`research-source-ingest`、`research-verify`、`research-backfill`；`research-promote` 支持 `--require-verification`。注意 `research-source-add` 会把 doc_id 规范化为 slug（下划线转连字符），后续 CMB 应引用命令返回的 `object_id`。
- **来源计划与批量摄入**：[sources.yaml](../../config/research/002594/sources.yaml)（23 条：4 条 filing 已在 catalog、14 条可摄入文档、5 条 pending）；`DocumentStore.ingest_plan` 只摄入本地已存在/可下载的条目，pending 明确保留。
- **回填**：`research-backfill` 对全部当前 CMB 执行 L1/L2/L3，输出 `backfill.json` / `backfill.md`。
- **真实种子集**：[seed_cmbs.yaml](../../config/research/002594/seed_cmbs.yaml) 包含 15 条基于 FY2020–FY2025 年报/2011 招股书/已摄入公告与外部媒体的 CMB（3 财务保守 / 9 战略扩张 / 3 治理怀疑）；`research-seed` 记录，`research-promote-all` 批量评审。
- **测试**：[test_research_documents.py](../../tests/test_research_documents.py)、[test_research_verification.py](../../tests/test_research_verification.py)、[test_research_source_plan.py](../../tests/test_research_source_plan.py)、[test_research_backfill.py](../../tests/test_research_backfill.py)、[test_research_seed.py](../../tests/test_research_seed.py)；全量 **352 个测试通过**。

已验证：

- 文本/HTML/PDF 文档可摄入并可按段落/页码定位引文；
- 重复文件按哈希去重；转载文章 `root_source_id` 指向原文；
- L1 错页/错段落/错引文被拒绝；
- L2 可区分 supports / not_supporting / contradicts；L2 矛盾阻断晋升；
- L3 两篇独立来源 = 2 根；转载两篇 = 1 根；声称多方佐证但只有 1 根会被拒绝；
- 归档后 PGlite 核验检查通过。

**真实数据演练（2026-12-10）：**

- 来源计划摄入：4 条 filing 走 catalog，10 份文档摄入（4 份公告 + 2011 招股书 + 5 份独立媒体），5 条 pending；
- 真实年报引文 CMB：FY2025 年报第 14 页“垂直整合”原文 + 人民网/经济参考报/财富中文网三篇独立报道 → L1 4/4 pass、L2 4/4 partially_supports、独立根 4、`corroborated`；`--require-verification` 后晋升 shared；
- 研发投入 CMB：FY2025 年报第 16 页 634 亿元 + 经济参考报独立报道 → L1 2/2 pass、L2 supports + partially_supports、独立根 2、`corroborated`；
- 36 条 P3 demo CMB 回填：**36/36 L1 失败**（demo 使用的是占位引文，页码/原文不匹配），L2 均为 not_supporting；这证明回填不会橡皮图章；
- 真实 CMB 回填：10/10 verified，14 条证据行全部 L1 pass；L2 为 9 supports + 5 partially_supports，0 矛盾。

**真实结论集（2026-12-10）：**

- `seed_cmbs.yaml` 的 10 条 CMB 全部引用真实年报/公告/外部媒体原文；
- 回填：14/14 证据行 L1 pass；L2 9 supports + 5 partially_supports；0 矛盾；2 条 `corroborated`（垂直整合 4 根、研发投入 2 根），8 条 `single_source`；
- `research-promote-all --approve --require-verification`：10/10 晋升 shared；
- 归档：10 documents、10 CMB、34 research actions；PGlite research 检查全部通过；
- 覆盖 driver：auto_gross_margin 2、capex_pct_revenue 1、dio 1、dividend_payout 1、volume_growth 2。
- 2026-12-11 后续扩展到 19 条 CMB、14 份文档、7 条跨根佐证，见 5.9 与 5.11。

**当前限制（诚实说明）：**

- L2 目前以启发式 judge 为主；LLM judge 是可选接口，未做真实联网评估，也尚无人类复核 UI/强制抽检流程；启发式对繁体/简体与长引文存在低估（人民网繁体引文仅得 `partially_supports`），跨脚本引文需人工复核或 LLM judge；
- L3 依赖显式 `root_source_id`/`parent_doc_id` 与正文包含度；未做完整引用图、脚注抽取、通讯社指纹与 OCR；
- 来源计划已建立；2011 招股书与 5 份独立媒体已摄入，但 H 股招股书、刀片电池、DM-i、管理层访谈、官网历程仍为 pending；尚未形成完整历史语料库；
- 核验记录目前是 append-only 账本并镜像到 CITES properties，尚未提升为独立 ontology typed table；
- 现有 36 条 P3 demo CMB 已回填，但引文是占位内容，L1 全部失败；10 条真实 seed CMB 中 2 条已跨根佐证（垂直整合、研发投入），其余 8 条仍为单源，需继续补充独立来源。

### 5.8 跨根佐证与估值消费链（2026-12-10）

**真实来源与佐证**

- 来源计划 19 条：4 条 filing、10 条已摄入文档（4 公告 + 2011 招股书 + 5 独立媒体）、5 条 pending；
- 垂直整合 CMB：FY2025 年报 p14 + 人民网 p150 + 经济参考报 p31 + 财富中文网 p57；L1 4/4、L2 4/4 `partially_supports`、独立根 4、`corroborated`；
- 研发投入 CMB：FY2025 年报 p16 + 经济参考报 p14；L1 2/2、L2 `supports` + `partially_supports`、独立根 2、`corroborated`；
- 其余 8 条仍为 `single_source`；10 条全部经 `research-promote-all --approve --require-verification` 晋升 `shared`；
- 归档：10 documents、10 CMB、34 research actions；PGlite research 检查全部通过。

**估值消费链**

- `driver_conditional(driver_auto_gross_margin)` 的 `inputs` 显式包含垂直整合 CMB 与 3 条历史 metric；n=3、`low_sample=true`，不输出伪分位数；
- 派生 FY2027E 毛利率：bear 20.49%、base 22.31%、bull 23.02%；消费记录 `cmb_ids` 指向垂直整合 CMB，falsifier 来自该 CMB 的反事实条件（`gross_margin` crosses 15 within 4Q）；
- `--apply --approve --publish` 生成 `scenario:bear:v2` / `scenario:base:v3` / `scenario:bull:v2` 及对应 assumption；归档 3 views、6 consumption records、40 actions；PGlite consumption chain 通过；
- 该链验证了：独立媒体 → CMB → 治理视图 → 估值假设 → 消费记录/假设/估值 的可追溯路径。

**跨驱动响应语义（2026-12-11）**

- `driver_conditional` 新增 `response_driver`：同 driver 视图 key 保持条件 driver；跨驱动视图 key 为 `condition->response`（例如 `driver_auto_gross_margin->driver_capex_pct_revenue`），payload 同时记录 `response_driver`，因此多个响应变量可以并存；
- `AssumptionDeriver.derive(driver, condition_driver=...)` 按条件 driver 查视图，并校验视图的 `response_driver` 与请求的假设 driver 一致；不一致直接返回 `insufficient_coverage`，不会把响应值冒充成另一个 driver；
- 真实演练：毛利率 `>=15%` 条件下，FY2027E 资本开支强度响应 bear 20.27%、base 19.50%、bull 12.53%（n=3、`low_sample=true`）；消费记录同时记录 `condition_driver=driver_auto_gross_margin` 与 `driver=driver_capex_pct_revenue`；apply/approve/publish 到 `scenario:bear:v2` / `scenario:base:v3` / `scenario:bull:v2`；归档 3 views、6 consumption records、40 actions；PGlite 通过；
- CLI：`research-views --response-driver`；`research-consume --condition-driver`；
- 负向测试覆盖“响应 driver 不匹配”被拒绝。

**同批修正**

- L2 否定词误判：`不同/不断/未来` 不再被当作否定；
- 评估报告 `corroboration_status` 改为按 CMB 计数（此前按证据行，出现 6+8≠10）；
- 同一视图重复 derive 不再生成重复 `ConsumptionRecord`（按 `object_id` 幂等）；
- PGlite 状态更新对 superseded 估值保留已有 `published_at`（`coalesce`）；
- `--from-history` 默认响应变量改为同一 driver 的下一年值，避免把 capex 当成毛利率；`--response-driver` / `--response-metric` 支持显式交叉响应。

**限制**

- 8 条 CMB 仍为单源；H 股招股书、刀片电池、DM-i、管理层访谈、官网历程仍未摄入；
- L2 启发式对繁体/简体与长引文存在低估，真实结论需人工复核或 LLM judge；
- 跨驱动响应已支持；同 driver 视图 key 是条件 driver，跨驱动视图 key 为 `condition->response`；条件变量的经济含义仍需人工判断；
- 研发投入 CMB 未映射到 `driver_rnd_pct`（绝对额 ≠ 费用率），当前不进入 driver 视图。

### 5.9 历史语料扩展：2003–2021 技术节点（2026-12-11）

**来源扩展**

- 来源计划增至 23 条：4 条 filing、14 条已摄入文档、5 条 pending；
- 新增一手文档：FY2020 年报（刀片电池）、FY2021 年报（DM-i）、2011 招股书（早期历史）；
- 新增独立媒体：人民网/科技日报（刀片电池）、央广网（DM-i）、经济日报（王传福早期电子业务）；
- 修复 `DocumentStore` 对 GB2312/GBK HTML 的解码：此前按 UTF-8 `errors="ignore"` 会静默产生乱码，央广网 DM-i 页面是首个真实触发。

**新增 CMB（5 条）**

| CMB | 证据 | L3 |
|---|---|---|
| 2003 年收购西安秦川进入汽车业务 | 2011 招股书 p23 | single_source（一手） |
| 2008 年 F3DM 上市 | 2011 招股书 p24 | single_source（一手） |
| 早期手机部件垂直整合 | 2011 招股书 p25 + 经济日报 p17 | corroborated（2 根） |
| 2020 年刀片电池发布 | FY2020 年报 p13 + 人民网 p6 | corroborated（2 根） |
| 2021 年 DM-i 发布与三款车型 | FY2021 年报 p12 + 央广网 p20 | corroborated（2 根） |

**全量结果**

- 15 条 CMB：22 条证据行全部 L1 pass；L2 为 14 supports + 8 partially_supports、0 矛盾；
- 5 条 `corroborated`：垂直整合 4 根、研发投入 2 根、早期电子 2 根、刀片电池 2 根、DM-i 2 根；10 条 `single_source`；
- `research-promote-all --approve --require-verification`：15/15 晋升 shared；
- 归档：14 documents、15 CMB、52 research actions；PGlite research 检查全部通过；
- 覆盖 driver 仍为 5 个；历史 CMB 暂无 driver 映射，只进入 coverage/叙事层。
- 2026-12-11 后续新增宏观与行业周期研究员，种子集扩展到 19 条 CMB，见 5.11。

**限制**

- 5.9 时 10 条 CMB 为单源；加入宏观 agent 后当前为 12 条，见 5.11；刀片电池/DM-i 的“官方发布材料”仍 pending，目前以年报 + 独立媒体佐证；
- H 股招股书、管理层访谈、官网发展历程仍未摄入；
- L2 启发式仍有中文习语/否定误判风险（本批新增 `不受`、`供不应求` 例外）；真实结论仍需人工复核或 LLM judge。

### 5.10 统一可视化 cockpit（2026-12-11）

在现有四个浏览器视图（静态报告、估值 cockpit、本体浏览器、复盘决策链）之上，新增一个只读的统一研究 cockpit：

```bash
python -m finval research-dashboard \
  --company 002594 \
  --root data/research/002594 \
  --bundle data/ontology/002594 \
  --out data/research/002594/research_dashboard.html
```

页面结构：

| Tab | 内容 |
|---|---|
| 总览 | 文档、CMB、shared、证据行、corroborated、promoted、views、consumptions、PGlite |
| 工作流 | 来源契约 → 四个 persona → 证据审计 → 冲突登记 → 晋升门控 → 治理视图 → 估值消费 → 归档/检查 |
| Agent 工作台 | 每个 Agent 的职责、输入、输出、指标和关键细节；包含 Source intake、4 persona、Evidence auditor、Conflict registrar、Promotion gate、Governance views、Valuation agent、Archive |
| CMB | 按角色/佐证状态/关键词筛选；点击查看七字段、证据原文、L1/L2/L3、CITES 谱系和晋升摘要 |
| 证据核验 | 全部证据行的 L1/L2/L3 账本，可按 L1/L2 过滤 |
| 冲突 | 冲突节点、party、status、scenario mapping；空集显示明确空状态 |
| 视图 | coverage / conflict_index / driver_conditional 的 payload、inputs、sample_size、low_sample |
| 估值消费 | ConsumptionRecord → Assumption → Valuation；字段级决策和引用链 |
| 归档 / 检查 | 文档/CMB/视图/消费/动作计数与 PGlite research checks |
| 相关视图 | 文件链接到估值 cockpit、本体浏览器、replay、agent trace |

实现与约束：

- 代码：[finval/research/dashboard.py](../../finval/research/dashboard.py)；CLI：`research-dashboard`；
- 页面是静态 HTML + 内联 JSON，无 CDN、无服务器依赖；不重算模型、不调用 LLM；
- CMB/核验/冲突/视图/消费来自 `SovereignMemory`；assumptions/valuations 来自 ontology bundle；PGlite 检查来自 `pglite_check.json`；
- 现有专门页面继续作为各自领域的 detail view，统一 cockpit 只做导航与治理总览；
- 本次真实 trace 页面：[research_dashboard_2026-12-11.html](demo/research_dashboard_2026-12-11.html)；总览截图：[research_dashboard_overview.png](demo/research_dashboard_overview.png)；
- 测试：[test_research_dashboard.py](../../tests/test_research_dashboard.py)；全量 **352 个测试通过**。

**限制：** 只读，不可在页面内审批或修改；没有拖拽式谱系图；ontology 浏览器仍主要展示核心对象，不渲染全部研究 typed objects；需要 bundle 才能显示 assumptions/valuations。

### 5.11 宏观与行业周期研究员（2026-12-11）

在原有三个 persona 之外新增第四个研究角色：

- slug：`macro_cycle_analyst`
- 名称：宏观与行业周期研究员
- mandate：关注宏观经济、政策、利率、汇率与汽车行业周期，把周期位置映射到销量、价格、毛利率与资本开支
- perspective：`macro_cycle`
- 先验：`cycle_sensitivity=high`、`policy_sensitivity=high`
- 来源偏好：annual_report、independent_media、industry_statistics、regulator

新增 4 条 CMB：

| CMB | 证据 | L3 |
|---|---|---|
| 宏观周期敏感性 | 2011 招股书 p347 | `single_source`（一手） |
| 行业价格战侵蚀利润 | FY2025 年报 p15 + 财富中文网 ¶62 | `corroborated`（2 根） |
| 海外市场对冲国内存量竞争 | FY2025 年报 p15 + 经济参考报 ¶25 | `corroborated`（2 根） |
| 宏观政策阶段性支撑需求 | FY2025 年报 p16 | `single_source`（一手） |

全量结果（19 条 CMB）：

- 28 条证据行全部 L1 pass；L2 为 17 supports + 11 partially_supports、0 矛盾；
- 7 条 `corroborated`：垂直整合 4 根、研发 2 根、早期电子 2 根、刀片电池 2 根、DM-i 2 根、行业价格战 2 根、海外对冲 2 根；12 条 `single_source`；
- 19/19 晋升 shared；种子归档 14 documents/19 CMB/66 actions；完整 agent trace（含 views/consumption）为 72 actions；PGlite 通过；
- 统一 cockpit 的 Agent 工作台和 workflow 自动出现第四个 persona；本次页面已用 19 条 CMB 重新生成。

**限制：** 宏观 CMB 目前主要来自公司年报/招股书 + 独立媒体，尚未接入利率、信贷、PMI、行业销量/渗透率等官方统计时间序列；宏观政策 CMB 仍为单源。后续应接入可定位的官方统计来源，并把周期指标映射到 `driver_conditional` 视图。

### 5.12 复盘 Agent：条件化事件—市场反应知识卡片（2026-12-11 重构）

把“估值 Agent”上游拆出一个复盘 Agent：不直接给目标价，而是识别“在某条件下，某事件后出现什么价格与成交量反应”，并写出从事件到反应的候选逻辑链、链所依赖的假设/机制，以及逻辑链失效的反例。**不做统计显著性检验，不输出 p/q 值，不把卡片当作交易信号或因果证明。**

**实现**

- 代码：`finval/review/`（`data.py`、`engine.py`、`dashboard.py`）；
- CLI：`review-run`；
- 数据：`data/ontology/002594/events.jsonl` + `data/market/002594_prices_{adjusted,unadjusted}.csv` + `000300`/`399417` 指数；
- 输出：`review/events.jsonl`、`distributions.jsonl`、`cards.jsonl`、`review_dashboard.html`；
- 卡片 schema：`review-card-v2`。

**市场反应的两个代理变量**

1. **价格**：以 000300 与 399417 的 OLS 残差 `ar_sector` 为主指标，剥离市场与行业影响；`raw` / `ar_market` 保留用于审计。已移除风格/流动性横截面调整，避免把“价格反应”定义得过度复杂。
2. **成交量**：事件窗口日均成交量 / 前 20 日日均成交量（基线不含反应日）。这是个股自身基线的异常成交量，不做市场/行业调整；指数调仓、被动资金、大宗交易、拆股都可能造成失真。
3. `raw` / `ar_market` / `ar_sector` 符号不一致标记 `fragile`，提示基准敏感性。

**卡片任务**

1. 识别并提取条件化反应：`condition`（事件类型/方向/样本/regime/流动性）+ `market_reaction`（价格 `ar_sector` 与成交量倍数）。
2. 给出“事件 → 信息 → 机制 → 市场反应”的 `logic_chain`，并列出：
   - `assumptions`：每一环依赖的假设、为什么需要、什么情况下失效；
   - `mechanisms`：主机制与竞争机制；
   - `counterexamples`：价格方向相反、价格接近零、或成交量状态明显相反的事件，并标注失效环节与失效假设；
   - `direction_reconciliation`：若事件标签方向与观察到的价格方向相反，显式记录，并提示用预期差/卖新闻等机制解释，而不是按标签硬讲。

**真实结果（BYD，51 个事件）**

- 事件类型：earnings 19、policy 12、guidance 8、rate 8、corporate 4；
- 7 张知识卡片，全部 `documented`；3 张 `low_sample`；25 个反例；17 个 `fragile` 事件；
- 7 张卡片结构完整，均具备人工审批资格；当前 **0 张 `approved`**，没有自动晋升；
- 明显的方向不一致示例：`earnings/positive` 的价格中位反应为 **-4.35%**，`guidance/negative` 为 **+0.48%**，`policy/neutral` 为 **-0.93%**。这些卡片不声称“标签方向=反应方向”，而是把不一致作为需要解释的事实。
- 当前结果的价值在于：建立了可审计的“条件—反应—逻辑链—假设—反例”知识层，而不是给出统计显著的预测。

**知识卡片字段**

`claim`（条件化反应陈述与因果状态）+ `direction_reconciliation`（标签方向与观察方向的核对）+ `condition`（事件类型/方向/regime/流动性/样本）+ `market_reaction`（价格与成交量分布、regime/流动性分组）+ `logic_chain`（四步候选链）+ `assumptions`（假设、失效条件、是否被反例挑战）+ `mechanisms`（主机制/竞争机制）+ `counterexamples`（失效环节与失效假设）+ `counterexample_search`（搜索范围与标准）+ `evidence`（因子模型、CMB 关联、fragile 计数）+ `decision_guidance` + `lineage`。

**卡片晋升**

```bash
python -m finval review-promote --review-dir data/research/002594/review \
  --card-id card:002594-earnings-negative-v1 --approve --actor human:reviewer
```

晋升要求：`status=documented`、价格与成交量反应齐全、逻辑链/假设/机制完整、反例搜索已记录、人工批准。**没有 p/q/BH 门槛**；`low_sample` 只作为 warning，不作为自动阻断。审批会追加新版本并写入 `card_promotions.jsonl`。

**可视化**

- [review_dashboard_2026-12-11.html](demo/review_dashboard_2026-12-11.html)
- [review_dashboard_overview.png](demo/review_dashboard_overview.png)
- 统一 cockpit 的“相关视图”已链接到复盘知识库。

**测试**

- `tests/test_review_engine.py`：市场/行业价格调整、成交量倍数、描述性分布、逻辑链/假设/机制/反例卡片、低样本 warning、人工晋升、dashboard、真实 51 事件；
- 全量测试数见根 README 与验收文档。

**限制**

- 价格残差是**条件关联**，不是因果识别；逻辑链是候选机制，不是已证明的因果路径；
- 成交量只做自身基线调整，不能区分信息交易、被动资金、指数调仓、拆股和大宗交易；
- 没有盘中公告时间、分析师一致预期、停牌/涨跌停/北向等完整 A 股微观数据；
- 样本仍小：3 张卡片 n<5；`documented` 只表示结构完整，不表示结论可靠；
- `review-promote` 已提供人工审批接口，但 rerun `review-run` 会重新生成 `documented` cards；审批后需要保留/重放 promotion ledger（当前已记录 `card_promotions.jsonl`）。
- 本次阶段性变更记录见 [CHANGELOG.md](../../CHANGELOG.md)。

---

## 6. 阶段计划

| 阶段 | 周期（单人全职） | 交付物 | 退出标准 |
|---|---|---|---|
| **P0 设计冻结** | W1–W2 | 8 份 ADR、验收场景、来源清单、驱动映射、本体草案 | 本文档索引中的文档评审通过 |
| **P1 本体扩展** | W3–W5 | 新对象/链接/typed tables/ID/迁移/PGlite 检查/动作类型 | 迁移可构建；现有测试全绿 |
| **P2 主权记忆与联邦** | W6–W9 | 独立存储、联邦 API、访问日志、CMB validator、晋升骨架 | 污染 CMB 被阻断 |
| **P3 研究运行时** | W10–W14 | LangGraph 图、3 persona、来源契约执行、HITL、冲突登记 | 30–50 条独立 CMB |
| **P4 治理视图** | W15–W17 | 四类视图与窄查询 API | 含 n/low_sample；有预算 |
| **P5 估值消费** | W18–W21 | 假设推导器、消费记录、情景映射、审计 UI | 首个端到端切片完成 |
| **P6 评估与红队** | W22–W24 | 污染红队、评估报告、回测、文档、演示 | 验收场景全部可回答 |

P0–P6 与 Documents/L1-L3 MVP 已于 2026-12-10 完成。后续工作：真实语料批量摄入、L2 人类复核流程、L3 引用图/OCR、核验 typed table、36 条 CMB 回填、统计回测、HTML 审计 dashboard、多公司扩展。

---

## 7. P0 退出标准

- [x] 8 份 ADR 完成并冻结；
- [x] 10 个验收场景 + 5 个 canary 定义；
- [x] BYD 历史来源清单与优先级；
- [x] 8 个驱动因子的研究问题映射；
- [x] 本体对象/链接/ID/状态机草案；
- [ ] 来源清单的人工核实（P1 前完成）；
- [ ] 首个端到端主题切片的数据可用性确认（P1 前完成）。

---

## 8. 开放决策

| 编号 | 问题 | 默认选择 | 截止 |
|---|---|---|---|
| O1 | claim 的结构化深度 | 自然语言 + 可选 subject/predicate/object | P1 前 |
| O2 | 主权记忆物理隔离还是逻辑隔离 | 逻辑隔离 + 写 ACL；达到规模后再物理隔离 | P2 前 |
| O3 | `shared` 层是否允许机器晋升 | 允许，但估值发布只用 `approved` 或人工覆盖 | P2 前 |
| O4 | 冲突重大性阈值 | 影响已注册驱动因子或已发布结论才登记 | P2 前 |
| O5 | 视图最小样本量 | n≥5 才输出定量分位数，否则定性回退 | P4 前 |
| O6 | LangGraph 检查点保留期 | 已发布估值对应检查点永久保留，其余 90 天 | P3 前 |

---

## 9. 变更记录

| 日期 | 变更 |
|---|---|
| 2026-12-10 | P0 启动；创建 ADR/验收/来源/驱动/本体文档 |
