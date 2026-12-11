# ADR-007: 共享来源契约

- **状态：** Accepted（P0 freeze）
- **日期：** 2026-12-10
- **决策者：** 架构 / 研究 / 审计
- **关联：** [ADR-001](ADR-001-cmb-schema.md)、[ADR-002](ADR-002-sovereign-memory.md)、[ADR-008](ADR-008-audit-chain.md)

---

## 1. 背景

现有证据链面向巨潮定期报告：`Fact → Filing`，带页码、原始标签、SHA-256；[citations.py](finval/llm/citations.py) 已能核对引文是否出现在指定 PDF 页。历史研究需要更广语料（招股书、公告、官网、访谈、新闻、行业资料），且需要区分：

- **来源完整性**：证据是否真实、可定位、未篡改；
- **来源正确性**：证据是否真的支持该论断；
- **来源独立性**：多条证据是否只是同一来源的派生。

没有统一契约，各 persona 会各自定义来源格式，导致冲突登记、晋升与审计无法工作。

---

## 2. 决策

建立**版本化共享来源契约**，所有研究 Agent 必须遵守。

### 2.1 来源注册

新增 `Document` 对象（`doc:`），与 `Filing` 并列；`Filing` 继续承载巨潮官方披露。统一字段：

| 字段 | 说明 |
|---|---|
| `source_id` / `doc_id` | 稳定 ID |
| `source_type` | annual_report / prospectus / announcement / website / interview / media / industry_report / book / patent / market_data |
| `publisher` | 发布者 |
| `published_at` / `retrieved_at` | 发布与获取时间 |
| `url` / `local_path` | 来源地址与本地副本 |
| `sha256` | 文件哈希 |
| `language` | 语言 |
| `independence_class` | `company_primary` / `regulator_primary` / `independent_media` / `sell_side` / `derivative` |
| `quality_tier` | A/B/C，由治理层维护 |
| `license_flag` | 是否允许本地保存/是否可再分发 |

### 2.2 引文记录

每条引用必须包含：

- `source_id`；
- `locator_type`：page / paragraph / table / figure / timestamp；
- `locator_value`；
- `quote`（原文短句，不改写）；
- `quote_hash`；
- `retrieval_method`：pdf_text / html / ocr / manual；
- `verification_level`：L1 / L2 / L3；
- `support`：yes / partial / no；
- `independence`：independent / derived / same_source。

### 2.3 三级核验

| 级别 | 含义 | 执行者 | 要求 |
|---|---|---|---|
| **L1 存在性** | 文件、定位、引文可找到且哈希一致 | 自动校验器 | 所有引用必须通过 |
| **L2 支持性** | 引文确实支持该论断（不是"提到"而是"支持"） | Evidence Auditor + 人工抽检 | 共享层至少一条关键引文通过 |
| **L3 独立性** | 不是另一条引文的派生/转述 | 自动 + 人工 | 声称"多方佐证"时必须通过 |

现有 [citations.py](finval/llm/citations.py) 的 PDF 页码/原文匹配是 L1 的实现基础，需泛化为 `DocumentRegistry`，支持 HTML/文本/OCR 来源。

### 2.4 Evidence Auditor

新增控制角色（不是研究 persona）：

- 检查引文与论断的支持关系（L2）；
- 标记"引文存在但不支持"的情况；
- 检查独立性（L3）；
- 对共享层 CMB 抽检；
- 记录 verdict、理由、时间、模型/人工来源。

Evidence Auditor 不产出研究结论，只做证据质量控制。

### 2.5 来源使用纪律

- 研究 Agent 不得直接使用未注册来源；
- 不得用搜索结果摘要替代原文；
- 不得把媒体转述当作一手来源；
- 不得伪造 URL、页码或引文；
- 来源撤回时必须触发失效传播。

---

## 3. 后果

**正面：**

- 所有 persona 使用同一证据标准；
- L1/L2/L3 让"证据存在"与"证据支持"分离；
- 冲突与晋升有可靠输入；
- 审计链可以落到原文。

**负面：**

- 来源注册与 L2 审计增加前期成本；
- 旧文档 OCR 质量不稳定；
- 外部来源许可限制可能影响可用性。

**缓解：**

- P0 先做 10–20 份核心来源；
- OCR 结果人工抽检；
- 来源注册表标记许可，默认本地只读。

---

## 4. 备选方案

| 方案 | 拒绝原因 |
|---|---|
| 各 Agent 自定义来源格式 | 无法统一核验、冲突与审计 |
| 直接信任 LLM 引用 | 幻觉引文风险高；无法定位原文 |
| 用网页摘要替代原文 | 不可审计、易失真 |
| 只支持 PDF | 官网/访谈/HTML 来源无法覆盖 |

---

## 5. 开放问题

1. OCR 来源的 L1 标准：字符级匹配还是人工确认？
2. `quality_tier` 的评定规则与维护者；
3. 外部媒体/访谈的再分发许可如何记录与执行；
4. 是否需要来源快照（防止网页变化）？建议保存本地副本 + 哈希。
