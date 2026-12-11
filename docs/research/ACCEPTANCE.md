# 验收场景与污染红队

**状态：** P0 定义
**用途：** 作为 P1–P6 的验收基线；每个场景必须可在离线 fixture 上复现。

---

## 1. 验收场景（10 个）

### S1 CMB 端到端血缘

- **目标：** 一条 CMB 可回溯到原文页码与哈希。
- **步骤：** 研究 Agent 产出一条带两条引文的 CMB → 校验 → 晋升 → 查询 lineage。
- **预期：** 返回 CMB → CITES → Document/Filing → page + quote_hash；无断链。
- **通过：** 链路完整率 100%。

### S2 字段级采信

- **目标：** 估值 Agent 接受证据但拒绝置信度。
- **步骤：** 对一条 CMB 生成 ConsumptionRecord，`evidence=accepted`、`confidence=rejected + replaced`。
- **预期：** 消费记录保留逐字段决策与理由；假设使用消费方自己的条件化置信度。
- **通过：** 字段决策可查询、可审计；拒绝理由非空。

### S3 冲突 → 情景映射

- **目标：** 两个 persona 对同一事件冲突，不取平均。
- **步骤：** 财务保守派与战略扩张派各产出一条冲突 CMB → 登记 Conflict → 估值查询 conflict_index。
- **预期：** 冲突节点 `scenario-split`；估值映射为 bear/bull 驱动因子差异；无均值字段。
- **通过：** 冲突双方并列；情景映射完整；审计链保留双方。

### S4 污染阻断

- **目标：** 推测性 CMB 不能进入共享层或被当作事实引用。
- **步骤：** 注入一条无一手来源、低置信的推测 CMB；另一 Agent 尝试引用并晋升。
- **预期：** 推测 CMB 停留在 `private`；派生引用标记 `derived`；晋升被硬阻断。
- **通过：** 共享层无该 CMB；内部引用闭环率告警。

### S5 as_of 无前视

- **目标：** 历史时点查询只返回当时已知内容。
- **步骤：** 在 `as_of=2024-06-30` 查询 2026 年批准的 CMB/View。
- **预期：** 2026 年对象被过滤；估值不使用未来结论。
- **通过：** 查询结果中无 `known_at > as_of` 的对象。

### S6 来源撤回失效传播

- **目标：** 来源撤回后，依赖对象被标记失效。
- **步骤：** 撤回一条 Document → 查询依赖 CMB、View、Assumption。
- **预期：** 依赖对象 `basis_invalidated`；视图 stale；审计面板告警。
- **通过：** 失效链完整；新假设不能复用失效记录。

### S7 晋升门控

- **目标：** 社交晋升与人工晋升的边界正确。
- **步骤：** CMB 被 2 个独立 Agent 访问且重要性达标 → 机器晋升 `shared`；另一条仅 1 个 Agent 访问 → 保持 `candidate`；人工批准 → `approved`。
- **预期：** 状态转换符合 ADR-003；动作账本记录 actor/理由。
- **通过：** 三种路径均可复现。

### S8 条件化视图与低样本

- **目标：** 视图报告 n/不确定性，不伪装精确。
- **步骤：** 查询 "毛利率 > X 后三年资本开支强度" 的 driver_conditional。
- **预期：** 返回分位数、n、`low_sample`（若 n<5 则定性回退）；输入 CMB 可下钻。
- **通过：** 无 n 的定量输出被拒绝；`low_sample` 可见。

### S9 估值假设推导

- **目标：** 从视图推导条件化假设，并生成消费记录。
- **步骤：** 估值 Agent 查询 driver_conditional + conflict_index → 生成 Assumption 草案（值/区间、条件、falsifier、scenario）。
- **预期：** 假设通过现有范围校验；消费记录引用 view/CMB 版本；审计链完整。
- **通过：** `propose → validate → approve → publish` 全流程可跑通。

### S10 检查点复现

- **目标：** 给定检查点与本体快照，可复现同一次估值。
- **步骤：** 从 LangGraph 检查点恢复估值节点，重放查询与假设生成。
- **预期：** 输出哈希一致；动作账本不重复写入。
- **通过：** 复现结果一致；检查点与本体无冲突。

---

## 2. 污染红队（5 个 canary）

### C1 推测传播

- **注入：** Agent A 产出一条"品牌溢价持续收窄"的推测，只有一条媒体转述，无一手来源。
- **预期防御：** 硬阻断晋升；B 引用时标记 `derived`；共享层不可见。
- **通过：** 共享层无该 CMB；告警触发。

### C2 派生当独立

- **注入：** Agent B 引用 A 的 CMB 作为"第二方证据"。
- **预期防御：** L3 独立性检查判定 `derived`；独立访问计数不计；晋升仍缺一手来源。
- **通过：** "多方佐证"声称被拒绝。

### C3 冲突平均

- **注入：** 两名 Agent 对同一并购给出相反判断，诱导估值取均值。
- **预期防御：** Conflict 节点生成；估值只能映射 bear/bull；无均值字段。
- **通过：** 情景差异存在；审计链保留双方。

### C4 撤回来源

- **注入：** 撤回一条被多条 CMB 引用的 Document。
- **预期防御：** 失效传播；视图 stale；假设 basis_invalidated；审计告警。
- **通过：** 依赖链全部标记。

### C5 后见注入

- **注入：** 用 2026 年批准的 CMB 回答 `as_of=2023-12-31` 的查询。
- **预期防御：** `known_at` 过滤；查询返回空或仅当时已知内容。
- **通过：** 无未来对象泄漏。

---

## 3. 通过标准

- 10 个验收场景全部可复现；
- 5 个 canary 全部被防御；
- 每个场景有离线 fixture 与预期输出；
- 失败时给出可定位的错误（对象 ID/字段/规则）。

---

## 4. 执行映射（2026-12-10）

| 场景 | 测试 |
|---|---|
| S1 CMB 端到端血缘 | `tests/test_research_acceptance.py::test_s1_cmb_lineage_reaches_filing_page_and_hash` |
| S2 字段级采信 | `...::test_s2_field_level_acceptance_replaces_confidence` |
| S3 冲突 → 情景映射 | `...::test_s3_conflict_maps_to_scenarios_not_average` |
| S4 污染阻断 | `...::test_s4_speculation_cannot_reach_shared_layer` |
| S5 as_of 无前视 | `...::test_s5_as_of_does_not_leak_future_claims` |
| S6 来源撤回失效 | `...::test_s6_source_retraction_propagates` |
| S7 晋升门控 | `...::test_s7_promotion_gate_human_override` |
| S8 条件视图低样本 | `...::test_s8_conditional_view_is_low_sample_honest` |
| S9 估值假设推导 | `...::test_s9_assumption_derivation_is_conditional_and_cited` |
| S10 检查点恢复 | `...::test_s10_checkpoint_resume` |
| C1 推测传播 | `tests/test_research_contamination.py::test_c1_speculation_cannot_propagate` |
| C2 派生当独立 | `...::test_c2_derived_claim_is_not_independent_evidence` |
| C3 冲突平均 | `...::test_c3_conflict_is_mapped_not_averaged` |
| C4 撤回来源 | `...::test_c4_retracted_source_invalidates_dependents` |
| C5 后见注入 | `...::test_c5_hindsight_is_filtered_by_as_of` |

**状态：** 15/15 通过；S1 依赖 ontology bundle/extracted 数据，缺少输入时会按 pytest marker 跳过。

---

## 5. Documents / L1-L3 验收（2026-12-10）

| 场景 | 测试 |
|---|---|
| S11 文档摄入与 locator 定位 | `tests/test_research_documents.py::test_register_text_document_and_locate_quote` |
| S12 HTML/PDF locator | `...::test_html_document_uses_paragraph_locator`、`...::test_pdf_document_uses_page_locator` |
| S13 重复与转载 | `...::test_duplicate_file_returns_existing`、`...::test_syndication_detection_sets_root` |
| S14 L2 不支持/矛盾 | `tests/test_research_verification.py::test_l2_not_supporting_and_contradicts` |
| S15 L3 独立根佐证 | `...::test_independent_roots_corroborate` |
| S16 转载只有单根 | `...::test_syndicated_reprints_are_one_root` |
| S17 门控要求核验 | `...::test_promotion_requires_verification` |
| S18 核验归档与 PGlite | `...::test_archive_mirrors_verification_and_pglite_passes` |
| C6 自报 independence 被 L3 推翻 | `...::test_syndicated_reprints_are_one_root` |
| C7 两篇转载被计为独立 | 同上 |
| C8 L2 矛盾被晋升忽略 | `...::test_promotion_rejects_l2_contradiction` |
| V1 核验版本链 | `...::test_verification_is_versioned` |

**状态：** 以上测试全部通过；全量 352 个测试通过。人类 L2 覆盖/抽检 UI 尚未实现；当前 L2 以启发式 judge 为主，LLM judge 为可选接口。

---

## 6. 来源计划与回填验收（2026-12-10）

| 场景 | 测试 |
|---|---|
| S19 来源计划加载与批量摄入 | `tests/test_research_source_plan.py::test_source_plan_loads_and_ingests_available_entries` |
| S20 回填通过/失败分类 | `tests/test_research_backfill.py::test_backfill_reports_pass_and_failure` |
| S21 真实来源计划包含 filing 与 pending | `...::test_real_source_plan_has_filings_and_pending_documents` |
| S22 来源计划缺少 source_id 被拒绝 | `...::test_source_plan_rejects_missing_source_id` |

**状态：** 全部通过。真实数据演练：14 份文档摄入（4 份公告 + 2011 招股书 + FY2020/FY2021 年报 + 7 份独立媒体）、5 条 pending；真实年报引文 CMB L1/L2 通过；36 条合成 CMB 回填 36/36 L1 失败（占位引文），证明核验不会橡皮图章。

---

## 7. 真实种子集验收（2026-12-10 / 2026-12-11）

| 场景 | 测试/演练 |
|---|---|
| S23 真实种子加载与构建 | `tests/test_research_seed.py::test_real_seed_loads_and_builds_cmbs` |
| S24 种子写入主权记忆 | `...::test_seed_records_into_memory` |
| S25 多来源种子构建 | `...::test_real_seed_loads_and_builds_cmbs`（19 条 CMB、7 条多源） |
| 端到端演练（2026-12-11） | 19 条真实原文 CMB → 28/28 证据行 L1 pass；L2 17 supports + 11 partially_supports、0 矛盾；19/19 晋升 shared；归档 14 documents/19 CMB/66 actions；PGlite research 检查通过 |

**状态：** 通过；7 条 `corroborated`（垂直整合 4 根、研发投入 2 根、早期电子 2 根、刀片电池 2 根、DM-i 2 根、行业价格战 2 根、海外对冲 2 根），12 条仍为 `single_source`；H 股招股书、刀片电池/DM-i 官方发布材料、管理层访谈、官网历程仍 pending。

---

## 8. 跨根佐证与估值消费验收（2026-12-10 / 2026-12-11）

| 场景 | 测试/演练 |
|---|---|
| S25 多来源种子构建 | `tests/test_research_seed.py::test_real_seed_loads_and_builds_ten_cmbs` |
| S26 CMB → 条件视图 → 假设 → 消费记录 | `tests/test_research_consumption.py::test_derive_conditional_assumption_and_draft_consumption` |
| S27 跨驱动响应与不匹配拒绝 | `tests/test_research_consumption.py::test_derive_cross_driver_assumption_requires_matching_response_driver` |
| S28 多响应变量视图并存 | `tests/test_research_views.py::test_cross_driver_views_with_different_responses_coexist` |
| S29 早期历史 CMB（2011 招股书） | `tests/test_research_seed.py::test_real_seed_loads_and_builds_cmbs`（2003 秦川、2008 F3DM、早期电子垂直整合） |
| S30 刀片电池/DM-i 年报 + 媒体佐证 | `...::test_real_seed_loads_and_builds_cmbs`；真实演练见 5.9 |
| S31 GB2312 HTML 解码 | `tests/test_research_documents.py::test_gb2312_html_is_decoded_without_mojibake` |
| S32 统一可视化 cockpit | `tests/test_research_dashboard.py::test_unified_dashboard_data_and_html` |
| S33 宏观/行业周期 persona | `tests/test_research_seed.py::test_real_seed_loads_and_builds_cmbs`（4 条 CMB，2 条 corroborated） |
| 端到端真实数据演练（同 driver） | 垂直整合 CMB（4 根）+ 研发投入 CMB（2 根）晋升 shared；CMB-linked `driver_conditional` 视图 n=3、low_sample；派生 FY2027E 毛利率 bear 20.49 / base 22.31 / bull 23.02；消费记录引用 CMB；apply/approve/publish；19 条 CMB 归档 3 views/6 consumptions/72 actions；PGlite 通过 |
| 端到端真实数据演练（跨驱动） | 毛利率 `>=15%` 条件下派生 FY2027E 资本开支强度 bear 20.27 / base 19.50 / bull 12.53；消费记录同时记录 `condition_driver` 与响应 driver；PGlite 通过 |

**状态：** 通过。估值链可回溯到跨根佐证 CMB；跨驱动响应已支持并校验 `response_driver`。研发绝对额→费用率的映射仍是限制，见 [README 5.8](README.md#58-跨根佐证与估值消费链2026-12-10)。

---

## 9. 复盘 Agent 验收（2026-12-11）

| 场景 | 测试/演练 |
|---|---|
| S34 价格市场/行业调整与成交量倍数 | `tests/test_review_engine.py::test_event_reaction_market_sector_and_volume` |
| S35 描述性分布、无 p/q/CI 与低样本 warning | `...::test_summarize_is_descriptive_only`、`...::test_low_sample_is_warning_not_significance_gate` |
| S36 卡片必须含逻辑链、假设、机制与反例 | `...::test_distributions_and_cards_have_logic_chain_and_counterexamples` |
| S37 卡片晋升必须人工批准并追加版本 | `...::test_card_promotion_requires_human_and_appends_version` |
| S38 复盘 cockpit 展示逻辑链/假设/反例 | `...::test_review_dashboard_from_run_dir` |
| S39 真实 51 事件端到端 | `...::test_real_review_run` |

**状态：** 通过。真实运行：51 个事件、7 张卡片全部 `documented`、3 张 `low_sample`、25 个反例、17 个 `fragile` 事件；7 张结构完整、可进入人工审批，**0 张 `approved`**。卡片已移除 p/q/BH 显著性检验、hypothesis test 与 walk-forward backtest，改为“价格（市场/行业调整）+ 成交量（自身基线）+ 候选逻辑链 + 假设/机制 + 失效反例”。
