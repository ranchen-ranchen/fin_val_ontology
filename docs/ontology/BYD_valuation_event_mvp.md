# BYD 估值 + 事件本体 MVP
## 第一步：本体设计规格 v0.1（Gate 1 评审稿）

**状态：** Draft，供范围与模型评审  
**范围：** 单公司（比亚迪）、A 股为主 + H 股关联证券、2022H1–2026H2、估值 + 事件  
**目标：** 用最小本体闭环回答“估值由什么构成、事件改变了什么、改假设会怎样”  
**非目标：** 工厂/车型/供应链/渠道本体、实时流、多公司、LLM 自动写回、全量权限矩阵

---

## 1. 本步要冻结的决策

Gate 1 只评审以下 8 项，不在本步讨论技术实现细节：

1. 业务范围与验收问题；
2. 10 个对象类型；
3. 10 个链接类型；
4. 3 个动作；
5. 指标注册表；
6. 稳定 ID 规则；
7. 双时间轴规则；
8. 数据映射与 MVP 边界。

评审通过后，第 2 周才进入数据库 schema 和迁移设计。

---

## 2. 范围与决策问题

### 2.1 范围内

- 公司：比亚迪集团 / 比亚迪股份（上市主体）；
- 证券：002594.SZ（主）、01211.HK（关联，用于 A/H 溢价）；
- 期间：2022H1–2026H2；
- 财务：19 份定期报告、4,513 条事实；
- 事件：51 个事件（财报、业绩预告、政策、利率、公司公告）；
- 情景：base / bear / bull；
- 估值：P/E、P/B、EPS、BVPS、市值、A/H 溢价、P/B 隐含 ROE、预期回报；
- 事件影响：1/5/20 日价格、P/E/P/B 跳变、市值变化、价格/股本效应、盈利/估值拆解。

### 2.2 范围外

- 工厂级产能、产量、成本、良率；
- 车型级销量、库存、毛利；
- 渠道库存、终端上牌、经销商折扣；
- 供应链、供应商、客户订单；
- 实时行情/政策流；
- 多公司/多行业；
- LLM 自动修改事实或自动发布；
- 全量对象级权限/多租户；
- 图数据库/知识图谱大屏。

### 2.3 验收问题

MVP 必须能在 3–5 分钟内回答：

1. 当前 A 股 P/E 22.0x 由哪些 TTM 事实、股价、股本构成？
2. 2026-08-29 H1 2026 财报事件，1/5/20 日市值和 P/E 变化多少？价格/股本效应各多少？
3. 2027 销量增速下调 5pp，基准情景估值/市值变化多少？
4. 2025-07-29 拆股为什么价格 -66.9%、市值仅 -0.8%？
5. 谁在何时把 2027 毛利率假设从 A 改成 B？影响多少？

---

## 3. 对象模型（10 个）

| 对象 | 业务定义 | 关键属性 | 主键/ID | 主要来源 |
|---|---|---|---|---|
| `Company` | 集团或上市主体 | 名称、法律名称、行业、报告币种、财年结束日、状态 | `company:BYD` | 年报、公告 |
| `Security` | 上市证券 | 代码、交易所、币种、股份类别、总股本、价格、市值 | `security:002594.SZ`、`security:01211.HK` | 行情、年报股本 |
| `Segment` | 报告分部 | 名称、类型、收入、成本、毛利率 | `segment:BYD:auto`、`segment:BYD:electronics` | 分部附注 |
| `Filing` | 公告/定期报告 | 类型、报告期、公告日、标题、URL、PDF、SHA-256、单位、页码 | `filing:fy2025_annual` | 巨潮目录 |
| `Fact` | 最小事实单元 | 科目、值、单位、期间、列角色、页码、原始标签 | `fact:{filing}:{statement}:{account}:{period}:{column}` | facts 长表 |
| `Metric` | 可计算指标 | 指标键、版本、as-of、值、单位、公式、依赖 | `metric:{key}:{as_of}:{version}` | 计算引擎 |
| `Event` | 事件 | 类型、公告日、生效日、市场反应日、标题、来源、影响方向 | `event:{date}:{type}:{slug}` | 事件 YAML/公告 |
| `Scenario` | 估值情景 | 名称、版本、状态、as-of、owner、币种 | `scenario:base:v1` | 情景 YAML |
| `Assumption` | 情景假设 | 目标对象、指标、期间、值、单位、方法、置信度、owner | `assumption:{scenario}:{target}:{metric}:{period}` | 情景 YAML/人工 |
| `Valuation` | 估值快照 | 证券、情景、as-of、价格、股本、倍数、隐含 ROE、预期回报 | `valuation:{security}:{scenario}:{as_of}` | 估值引擎 |

### 3.1 对象状态

- `Fact.assertion_type`：`observed` / `derived` / `estimated` / `not_disclosed`
- `Metric.assertion_type`：`observed`（价格/股本等外部输入）/ `derived` / `estimated` / `not_disclosed`
- `Event.status`：`draft` / `confirmed` / `archived`
- `Scenario.status`：`draft` / `submitted` / `approved` / `published` / `superseded`
- `Valuation.status`：`draft` / `published` / `superseded`

### 3.2 关键约束

- `Fact` 必须且只能来自一个 `Filing`；
- `Metric` 必须有公式版本、as-of、依赖对象；
- `Event` 必须有来源，且至少影响一个 Company/Security/Segment；
- `Scenario` 必须属于一个 Company，且假设目标可解析；
- `Valuation` 必须引用已批准情景和有效价格快照；
- 机械拆股事件标记 `mechanical=true`，不参与方向统计；
- 未披露数据只能建 `not_disclosed` 或 `estimated`，不能伪装成 `observed`。

---

## 4. 链接模型（10 个）

| 从 | 关系 | 到 | 基数 | 说明 |
|---|---|---|---|---|
| Company | `HAS_SECURITY` | Security | 1:N | A/H 双上市 |
| Company | `HAS_SEGMENT` | Segment | 1:N | 汽车/电子 |
| Fact | `SOURCED_FROM` | Filing | N:1 | 每条事实有页码/哈希 |
| Metric | `DERIVED_FROM` | Fact / Metric | N:M | 指标依赖图 |
| Event | `AFFECTS` | Company / Segment / Security | N:M | 事件影响对象 |
| Event | `HAS_IMPACT` | Metric | 1:N | 1/5/20 日、市值桥 |
| Scenario | `ASSUMES` | Assumption | 1:N | 情景由假设组成 |
| Assumption | `TARGETS` | Metric / Segment | N:1 | 假设作用于哪个指标/分部 |
| Valuation | `USES` | Scenario / Metric / Security | N:M | 估值输入 |
| Valuation | `AS_OF` | Date | N:1 | 估值时点 |

### 4.1 链接属性

- `valid_from` / `valid_to`；
- `known_at`；
- `source_id`；
- `confidence`（用于 estimated 关系）；
- `version`。

---

## 5. 指标注册表（MVP 核心）

### 5.1 估值指标

| 指标 | 公式/依赖 | 单位 | 粒度 |
|---|---|---|---|
| `revenue_ttm` | FY + 本期 − 上年同期 | 亿元 | 公司/期间 |
| `net_profit_parent_ttm` | 同上 | 亿元 | 公司/期间 |
| `parent_equity` | 期末归母权益 | 亿元 | 公司/时点 |
| `shares_outstanding` | 总股本（A 股等价口径） | 亿股 | 证券/时点 |
| `price_a` | A 股收盘/最新价 | 元 | 证券/日 |
| `price_h_cny` | H 股价格 × HKD/CNY | 元 | 证券/日 |
| `market_cap_a` | price_a × shares_outstanding | 亿元 | 证券/日 |
| `market_cap_blended` | A 股市值 + H 股市值 | 亿元 | 公司/日 |
| `eps_ttm` | net_profit_parent_ttm / shares | 元 | 证券/期间 |
| `bvps` | parent_equity / shares | 元 | 证券/时点 |
| `pe_ttm_a` | market_cap_a / net_profit_parent_ttm | x | 证券/日 |
| `pb_a` | market_cap_a / parent_equity | x | 证券/日 |
| `implied_roe_a` | pb_a × (COE − g) + g | % | 证券/日 |
| `ah_premium` | price_a / price_h_cny − 1 | % | 公司/日 |

### 5.2 事件指标

| 指标 | 公式/依赖 | 单位 |
|---|---|---|
| `event_price_1d/5d/20d` | 事件日/后 5/20 日收盘 vs 前一日 | % |
| `event_pe_pre/post` | 事件前/后市值 ÷ 对应 TTM 净利 | x |
| `event_pe_jump_1d` | post / pre − 1 | % |
| `event_pb_jump_1d` | post / pre − 1 | % |
| `event_mc_change_yi` | post 市值 − pre 市值 | 亿元 |
| `event_price_effect_yi` | pre 市值 × 价格收益 | 亿元 |
| `event_share_effect_yi` | ΔMC − price effect | 亿元 |
| `event_fundamental_effect_yi` | pre 市值 × TTM 净利修正 | 亿元 |
| `event_rerating_effect_yi` | pre 市值 × (1+净利修正) × P/E 跳变 | 亿元 |

### 5.3 情景指标

| 指标 | 公式/依赖 | 单位 |
|---|---|---|
| `scenario_revenue` | 销量 × ASP + 电子收入 | 亿元 |
| `scenario_net_profit_parent` | 三表联动 | 亿元 |
| `scenario_eps` | 净利 / 股本 | 元 |
| `scenario_value` | EPS × 退出 P/E / 或 DCF | 元/股 |

### 5.4 指标版本规则

- 每个指标有 `formula_version`；
- 历史报告引用的指标版本不可变；
- 新版本必须通过 parity 测试（与现有报告/仪表盘数值误差 <0.1%）；
- 指标依赖必须形成 DAG，不允许循环；
- 指标变更需要 owner 审批。

---

## 6. 事件模型

### 6.1 事件类型

- `earnings`：年报/半年报/一季报/三季报；
- `guidance`：业绩预告；
- `policy`：购置税、以旧换新、欧盟关税/配额、出口许可；
- `rate`：LPR、10Y 国债收益率里程碑；
- `corporate`：H 股配售、拆股、回购、DoD 名单等。

### 6.2 事件字段

- `event_id`、`type`、`title`、`description`；
- `announce_date`、`effective_date`、`market_reaction_date`；
- `source_url`、`source_type`；
- `expected_direction`（事前判断）、`actual_direction`（事后按 ±2% 判定）；
- `mechanical`（拆股等机械事件）；
- `capital_raise`（融资事件）；
- `affected_company_ids`、`affected_security_ids`、`affected_segment_ids`；
- `window_metrics`（1/5/20 日）；
- `status`。

### 6.3 事件规则

- 事件必须有来源；
- 财报事件必须链接 `Filing` 和报告期；
- 政策/利率事件可以不链接 Filing，但必须有官方来源；
- 拆股必须标记 `mechanical=true`，价格/股本效应单列；
- 融资完成必须标记 `capital_raise=true`，市值增加不能解读为价值重估；
- 事件影响方向只作为展示，不能反向改写事实。

---

## 7. 情景、假设与估值

### 7.1 情景

- `Scenario` 属于一个 Company；
- 每个情景有版本，状态：draft → submitted → approved → published → superseded；
- 批准后假设冻结；修改必须创建新版本；
- 情景之间可比较（base/bear/bull）。

### 7.2 假设

- 目标对象：Company / Segment / Metric；
- 目标指标：销量增速、ASP、汽车毛利率、电子毛利率、费用率、capex/收入、营运资本天数等；
- 字段：值、单位、期间、方法、来源、置信度、owner、valid/known；
- 假设分为 `estimated`（模型假设）和 `observed`（历史事实），不能混用。

### 7.3 估值

- 估值快照不可变；
- 必须引用已批准情景 + 有效价格快照 + 指标版本；
- 字段：证券、as-of、价格、股本、P/E、P/B、EV/EBITDA、隐含 ROE、预期回报；
- 发布后进入审计日志。

---

## 8. 稳定 ID 规则

### 8.1 原则

- 可读、可复现、不可变；
- 显示名称可改，ID 不改；
- 别名单独存；
- 事实/指标/估值等追加型对象使用确定性 ID + 版本；
- 不用自增主键作为业务 ID。

### 8.2 示例

- `company:BYD`
- `security:002594.SZ` / `security:01211.HK`
- `segment:BYD:auto` / `segment:BYD:electronics`
- `filing:fy2025_annual`
- `fact:fy2025_annual:is:revenue:FY2025:current`
- `metric:pe_ttm_a:2026-12-01:v1`
- `event:2026-08-29:earnings:h1_2026`
- `scenario:base:v1`
- `assumption:scenario:base:v1:segment:BYD:auto:auto_gm:2027`
- `valuation:002594.SZ:base:v1:2026-12-01`

### 8.3 别名

- 公司：比亚迪、BYD、比亚迪股份；
- 证券：002594、002594.SZ、1211.HK；
- 报告期：2026H1、H1_2026、2026年半年度；
- 事件：H1 2026 财报、2026年半年度报告。

---

## 9. 双时间轴规则

### 9.1 字段

- `valid_from` / `valid_to`：业务有效时间；
- `known_at`：市场/系统何时知道；
- `recorded_at`：系统写入时间；
- `supersedes_id` / `version`：版本链。

### 9.2 规则

- `Fact`：有效期间 = 财务期间；`known_at` = 公告日（或实际发布时间）；
- `Event`：`effective_date`、`announce_date`、`market_reaction_date` 分开；
- `Security` 股本/价格：按生效日版本化；
- `Scenario`/`Assumption`：按版本和批准时间；
- `Valuation`：按 as-of 和发布时点。

### 9.3 例子

| 事项 | valid/effective | known_at | 说明 |
|---|---|---|---|
| FY2024 财务事实 | 2024-12-31 | 2025-03-25 | 年报公告 |
| H1 2025 比较列 | 2025-06-30 | 2025-08-30 | 半年报公告 |
| H 股配售完成 | 2025-03-11 | 2025-03-12 | 股本增加 |
| 3 倍拆股 | 2025-07-29 | 2025-07-22 | 实施公告 |
| 2026 购置税减半 | 2026-01-01 | 2023-06-21 | 实施日 vs 信息日 |
| DoD 名单 | 2026-06-09 | 2026-06-10 | 公告日 |

### 9.4 As-of 查询

任何对象查询都必须支持“在某个 `known_at` 时点，系统知道什么”。默认查询使用最新 `known_at`，研究/回测必须显式传入 as-of。

---

## 10. 动作与状态机（MVP 只做 3 个）

### 10.1 `UpdateAssumption`

- 输入：scenario_id、assumption 目标、旧值、新值、单位、理由；
- 前置：情景为 draft；
- 结果：生成新的 scenario 版本（不覆盖旧版本），记录审计；
- 权限：analyst；
- 校验：单位、范围、目标指标存在、假设不冲突。

### 10.2 `ApproveScenario`

- 输入：scenario_id/version；
- 前置：所有必填假设完整、指标计算通过、无未解决数据质量异常；
- 结果：状态 approved，假设冻结；
- 权限：approver；
- 审计：审批人、时间、版本、变更摘要。

### 10.3 `PublishValuation`

- 输入：valuation_id、scenario_id、as-of、价格快照；
- 前置：情景 approved、价格/股本有效；
- 结果：估值快照 published、不可变；
- 权限：approver；
- 审计：发布人、时间、输入版本、输出指标。

### 10.4 状态机

- Scenario：draft → submitted → approved → published → superseded；
- Valuation：draft → published → superseded；
- 任何修改已批准对象都必须创建新版本，不能原地修改。

---

## 11. 函数（6 个）

| 函数 | 输入 | 输出 | 说明 |
|---|---|---|---|
| `ttm` | metric、period | 值 | FY+本期−上年同期 |
| `valuation` | security、scenario、as-of | 倍数/目标价/预期回报 | 复用现有估值引擎 |
| `event_impact` | event_id、window | 收益/P/E/市值桥 | 复用事件研究 |
| `scenario_rollforward` | scenario_id | 三表/估值 | 复用预测引擎 |
| `lineage` | object_id | 依赖图 | 指标→事实→文件 |
| `as_of` | query、known_at | 对象快照 | 双时间轴查询 |

所有函数必须：

- 版本化；
- 确定性；
- 可复现；
- 输入/输出可审计；
- 不依赖 UI 或 LLM。

---

## 12. 最小权限与审计

- 角色：viewer / analyst / approver；
- viewer：只读；
- analyst：创建/修改 draft 情景，提交审批；
- approver：批准情景、发布估值；
- 所有动作记录：谁、何时、对象、旧值/新值、理由、影响；
- MVP 不做对象级/行级权限；接入内部数据后再扩展；
- 公开数据仍需记录来源与许可。

---

## 13. 与现有项目的数据映射

| 现有资产 | 本体对象 | 处理 |
|---|---|---|
| `data/catalog/002594_filings.json` | Filing | 迁移 URL/公告日/哈希/页码 |
| `facts.csv` | Fact | 迁移科目/值/单位/页码；当前/上期列区分 |
| `statements_wide.json` | Metric 输入 | 保留为计算输入，不直接作为对象 |
| `valuation_history_semi/events.csv` | Event / EventImpact | 事件、窗口、市值桥 |
| `event_market_cap.csv` | EventImpact | 价格/股本/盈利/估值拆解 |
| `config/scenarios/*.yaml` | Scenario / Assumption | 迁移为版本化假设 |
| `valuation_*` | Valuation | 迁移为快照 |
| `valuation_dashboard.html` | 只读 UI | 作为第一版 cockpit 基础 |

**原则：现有 Python 引擎仍是计算源；本体存储对象、关系、版本和结果，不重写算术。**

---

## 14. 验收标准

### 14.1 功能验收

- 5 个验收问题全部可回答；
- 估值指标 100% 可追溯到 Fact → Filing 页码；
- 51 个事件 100% 链接到公司/证券/事件影响；
- 情景可创建、提交、批准、发布；
- 动作审计 100%；
- as-of 查询可用。

### 14.2 数值验收

- 与现有报告/仪表盘 parity 误差 <0.1%；
- 事件 1/5/20 日指标与现有事件研究一致；
- 市值桥：price effect + share effect = ΔMC；fundamental + rerating = ΔMC；
- 拆股日市值变化与现有结果一致（约 -0.8%）。

### 14.3 体验验收

- 关键问题回答 <5 分钟；
- 情景重算 <10 分钟；
- 3 名分析师试点 2 周；
- 无需阅读原始 PDF 即可看到来源页码（需要时可下钻）。

---

## 15. Gate 1 评审清单

- [ ] 范围与非目标确认；
- [ ] 10 个对象确认；
- [ ] 10 个链接确认；
- [ ] 3 个动作确认；
- [ ] 指标注册表确认；
- [ ] ID 规则确认；
- [ ] 双时间轴规则确认；
- [ ] 数据映射确认；
- [ ] 5 个验收问题确认；
- [ ] 团队/周期/owner 确认。

### 15.1 需要拍板的开放问题

1. **A/H 范围**：A 股为主，H 股仅作为 Security + A/H 溢价，是否足够？
2. **事件打标**：MVP 事件只读（推荐），还是增加 `TagEvent` 动作？
3. **存储**：Postgres（推荐）还是 SQLite 起步？
4. **ID**：业务确定性 ID（推荐）+ 追加型对象 UUID，是否接受？
5. **双时间轴**：只对 Fact/Event/Scenario/Valuation 做版本（推荐），是否足够？
6. **UI**：扩展现有仪表盘（推荐）还是新建独立应用？
7. **权限**：MVP 只做三角色（推荐），是否接受？
8. **部署**：本地 Docker Compose（推荐）还是先单机脚本？

---

## 16. 主要风险

| 风险 | 对策 |
|---|---|
| 本体过度设计 | 10 对象/10 链接/3 动作封顶 |
| 数据颗粒度不足 | `not_disclosed`/`estimated` 一等公民，不伪造 |
| 双时间轴复杂 | 只对四类对象版本化；先覆盖重述/拆股/配售 |
| 动作写坏数据 | 审批 + 审计 + 版本 + 回滚；先做一个闭环 |
| 与现有报告不一致 | Gate 2 parity <0.1% |
| 用户不用 | 用 5 个验收问题驱动；3 名分析师试点 |
| 性能 | 单公司 5k facts/51 events，Postgres 足够 |

---

## 17. 本步产出与下一步

**本步产出：**

- 本规格文档；
- 对象/链接/动作/指标/ID/时间规则清单；
- 5 个验收问题；
- Gate 1 评审清单。

**下一步（Gate 1 通过后）：**

- 第 2 周：数据库 schema、指标注册表、ID 映射；
- 第 3 周：Filing/Fact/Event/Scenario/Valuation 迁移；
- 第 4 周：计算 API 与 parity 测试。

**Gate 1 的目标不是“设计一个完美的本体”，而是冻结一个足够小、可评审、可交付的切片。**

---

## 18. Step 2 落地记录（2026-12-01）

### 18.1 交付物

| 交付物 | 路径 | 说明 |
|---|---|---|
| PostgreSQL DDL | `docs/ontology/schema.sql` | 18 张表、5 个读模型、4 个触发器函数、2 个查询函数；10 对象/10 链接词表已 seed |
| 指标注册表 | `config/ontology/metric_registry.yaml` | v2，38 个指标（Step 2 初始 v1/31；Step 3 为验收 Q2 增加 5/20 日事件指标和事件 P/B 跳变） |
| 词表与常量 | `finval/ontology/models.py` | 对象/链接/动作/函数/状态枚举 |
| 确定性 ID | `finval/ontology/ids.py` | 公司、证券、分部、文件、事实、指标、事件、情景、假设、估值 |
| 注册表加载器 | `finval/ontology/registry.py` | 必填字段、唯一键、断言类型、依赖存在性、DAG 无环校验 |
| 测试 | `tests/test_ontology_ids.py`、`tests/test_ontology_registry.py`、`tests/test_ontology_schema.py` | 31 个本体测试；全量 76 个测试通过 |

### 18.2 在 Step 2 中做出的实现决策

1. **通用对象 + 版本表 + 类型化投影**：`ontology_object` 保存身份，`ontology_object_version` 保存双时间轴状态；Filing/Fact/Metric/Event/Scenario/Assumption/Valuation 另有类型化表，用于外键与查询性能。Company/Security/Segment 先以 JSONB 属性保存，避免为 10 个对象各写一套冗余历史表。
2. **Fact 不可变**：重述来自新 Filing，因此生成新 Fact ID；不覆盖旧事实。Event 修正用 `supersedes_id` + 新版本。
3. **`AS_OF` 不落链接行**：估值时点是 `valuation.as_of` 属性；`ontology_link_type` 中保留 `AS_OF` 且 `materialized=false`，避免为 Date 发明第 11 个对象类型。
4. **Metric 允许 `observed`**：价格、股本等是外部观测输入，不能强行归为 `derived`；该调整已同步到 §3.1。
5. **数据库层守卫**：对象 ID 前缀、链接两端类型、类型化表与对象类型一致、假设目标只能是 Metric/Segment、`not_disclosed` 值为空、非 `not_disclosed` 值非空、情景批准人、估值发布时间。
6. **中文标题 ID 使用短哈希**：混合标题（如“2026年半年度报告”）若只保留 ASCII 会退化为“2026”，因此含非 ASCII 字符时对完整标题做 SHA-1 前 8 位，保证稳定性与可区分性。

### 18.3 校验状态

- 指标注册表：38 个指标加载通过，依赖 DAG 无环；依赖指标均存在。
- 本体测试：`pytest -q tests/test_ontology_ids.py tests/test_ontology_registry.py tests/test_ontology_schema.py` → 31 passed。
- 全量测试：`pytest -q` → 76 passed。
- SQL 语法：用 `pglast` 解析 `schema.sql` 通过（71 条语句）；**尚未在真实 PostgreSQL 上执行**，因为当前环境没有 `psql`/Postgres 服务。执行 DDL 与迁移验证放在 Step 3 的环境准备中。

### 18.4 下一步（Step 3：迁移映射）

1. 从 `data/extracted/002594`、事件 YAML、情景 YAML、估值/仪表盘结果生成对象与链接映射表；
2. 迁移顺序：词表 → 对象/版本 → 类型化对象 → 链接 → 指标定义/值 → 情景/假设 → 估值；
3. 建立 parity 检查：迁移后的核心数值与现有报告/仪表盘误差 <0.1%；
4. 建立 5 个验收问题的 SQL 查询样例；
5. 在真实 Postgres（本地 Docker 或本机服务）执行 DDL，修正语义错误。

---

## 19. Step 3 落地记录：迁移映射与 parity（2026-12-01）

### 19.1 交付物

| 交付物 | 路径 | 说明 |
|---|---|---|
| 映射构建器 | `finval/ontology/mapping.py` | 从 catalog、facts、估值历史、事件、情景 YAML、行情快照生成对象/链接/指标 |
| 导出器 | `finval/ontology/migrate.py` | 写 JSONL、`manifest.json`、`parity.json`、`MIGRATION.md` |
| CLI | `python -m finval ontology-migrate --company 002594` | 默认输出到 `data/ontology/002594/` |
| 迁移包 | `data/ontology/002594/` | 5,757 对象、6,593 链接、1,139 个指标值、38 个指标定义 |
| 测试 | `tests/test_ontology_mapping.py`、`tests/test_ontology_migrate.py` | 21 个迁移测试；本体测试合计 52 个；全量 97 个测试通过 |

### 19.2 迁移计数

| 对象 | 数量 | 链接 | 数量 |
|---|---:|---|---:|
| Company | 1 | HAS_SECURITY | 2 |
| Security | 2 | HAS_SEGMENT | 2 |
| Segment | 2 | SOURCED_FROM | 4,513 |
| Filing | 43 | AFFECTS | 102 |
| Fact | 4,513 | HAS_IMPACT | 714 |
| Metric | 1,139 | DERIVED_FROM | 1,245 |
| Event | 51 | USES | 15 |
| Scenario | 3 |  |  |
| Valuation | 3 |  |  |

指标定义 38 个；指标值 1,139 个：半年度历史 9 个时点 × 11 指标 + 当前时点 20 指标 + 51 个事件 × 20 指标。

### 19.3 Parity 结果

`data/ontology/002594/parity.json` 共 29 项检查，全部通过：

- 4,513 条 Fact 的 `value × unit_multiplier` 对 `value_kyuan` 最大绝对误差 **9.97e-17 千元**；
- 半年度历史指标、当前指标、事件指标、情景估值与源表的 parity 最大绝对误差为 **0**；
- 对象 ID、链接键、Fact 业务键、事件业务键、Metric `(key, as_of)` 均无重复；
- 所有链接端点存在、类型符合 10 类链接定义、无自环；
- 43 份 Filing、51 个 Event、3 个 Scenario、3 个 Valuation 均通过类型化对象类型检查。

### 19.4 关键实现决策与口径

1. **当前时点用盘中快照，历史时点用收盘价**：当前指标来自 `data/market/002594_quote.json`（2026-12-01 13:15，A 股 76.14 元），历史半年度指标来自估值历史的收盘价。仪表盘最新一行是 76.37 元收盘价；两者差约 0.3%，是同一交易日的不同市场时点，不是迁移错误。
2. **财务指标的 `known_at` 晚于 `as_of`**：H1_2026 的 TTM 利润在 2026-06-30 尚不可知，迁移把 `known_at` 设为半年报公告日 2026-08-29；FY2025 的 TTM 指标 `known_at` 设为 2026-03-28。价格/股本指标仍按 `as_of`。这使 as-of 查询不会把后来公布的财报回填到历史时点。
3. **事件时点指标**：每个事件生成 20 个 Metric 值（价格、股本、市值、P/E、P/B、TTM 利润、14 个事件指标，含 1/5/20 日价格、P/E 和市值变化），并建立 `HAS_IMPACT` 链接；事件源 URL 与 filing 目录匹配时写入 `source_filing_id`（19 个财报事件全部匹配）。
4. **情景快照**：base/bear/bull 三个 Scenario 以 `approved` 状态迁移，审批人 `system:migration`；Valuation 暂为 `draft`，等待 Step 4 的 `PublishValuation` 动作。`pe` 为 A 股价格 / FY2027E EPS，`implied_roe`/`expected_return` 存小数。
5. **百分比指标存百分点**：`implied_roe_a = 21.2643` 表示 21.2643%，`event_price_1d = -1.2579` 表示 -1.2579%；P/E、P/B 存倍数。

### 19.5 暂缓项与已知缺口

1. **Assumption 对象暂缓**：情景驱动仍完整保存在 `Scenario.drivers`（及 typed `scenario.drivers`），尚未拆成 Assumption 对象。原因是 driver metric 尚未注册为独立 Metric，且 schema 触发器要求带 `metric_key` 的假设必须指向 Metric。
2. **情景输出指标暂缓**：`scenario_revenue`、`scenario_net_profit_parent`、`scenario_eps`、`scenario_value` 目前放在 `Valuation.inputs`；现有 `metric:{key}:{as_of}:v1` ID 不含 scenario 维度，直接落 Metric 会冲突。Step 4 需要决定是否给 Metric ID 增加 scenario 维度，或把情景输出作为 Scenario/Valuation 的属性。
3. **TTM 指标到 Fact 的逐项血缘未展开**：当前是 Metric → Metric 依赖图；Fact 级血缘留给计算 API 阶段。
4. **政策/利率事件生效日未拆分**：`event.effective_date` 暂等于事件 `date`；事件配置尚未维护单独生效日，Step 4 可补充。
5. **验收问题 5 暂不可完整回答**：没有 Assumption 对象和历史审计，当前只能读 `Scenario.drivers` 的当前版本；需要 Step 4/5 的假设版本与动作日志。
6. **尚未在真实 PostgreSQL 执行**：迁移包是 JSONL；Step 4 才做 DDL 执行、COPY/INSERT、数据库内 parity 和 5 个验收查询。

### 19.6 下一步（Step 4：数据库加载 + 计算 API）

1. 准备本地 Postgres（Docker 或本机服务），执行 `schema.sql`；
2. 按 `MIGRATION.md` 的加载顺序导入 JSONL，并在数据库内重跑 29 项 parity；
3. 实现 `ttm`、`valuation`、`event_impact`、`lineage`、`as_of` 五个查询函数的最小 SQL 版本；
4. 用 5 个验收问题做端到端查询；
5. 再实现 `UpdateAssumption` / `ApproveScenario` / `PublishValuation` 三个动作与审计日志。

---

## 20. Step 4 落地记录：数据库执行 + 计算 API（2026-12-01）

### 20.1 交付物

| 交付物 | 路径 | 说明 |
|---|---|---|
| PGlite 执行器 | `tools/ontology_pglite/load_and_check.mjs` | 在 PostgreSQL-compatible WASM 中执行 DDL、加载 JSONL、跑 SQL parity 和验收查询 |
| PGlite 结果 | `data/ontology/002594/pglite_check.json` | 31 项检查：30 通过 + 1 个明确标记的 known gap（Q5） |
| SQL 函数 | `docs/ontology/schema.sql` | 新增 `ontology_ttm`、`ontology_event_impact`、`ontology_valuation`；已有 `ontology_objects_as_of`、`ontology_metric_lineage` |
| Python API | `finval/ontology/api.py` | `as_of`、`ttm`、`lineage`、`event_impact`、`valuation`、`scenario_rollforward`、`acceptance` |
| CLI | `python -m finval ontology-query --question q1..q5/all` | 输出 JSON 验收结果 |
| 测试 | `tests/test_ontology_api.py`、`tests/test_ontology_pglite.py` | 10 个 API 测试 + 1 个 PGlite 集成测试；全量 109 个测试通过 |

### 20.2 数据库执行结果

PGlite 实际执行了完整 `schema.sql`，包括：

- 18 张表、5 个视图、9 个函数（4 个触发器函数 + 5 个查询函数）；
- JSONB、`text[]`、递归 CTE、`distinct on`、PL/pgSQL 触发器；
- 加载 5,757 个对象、5,757 个对象版本、6,593 条链接、4,513 条 Fact、1,139 个 Metric 值；
- 外键、链接端点类型、类型化对象类型、Metric 定义引用全部通过；
- Fact 的 `value × unit_multiplier` 与 `properties->>'value_kyuan'` 最大误差 **1e-16 千元**；
- `ontology_ttm('H1_2026','net_profit_parent')` = **29,433,897 千元**；
- `ontology_ttm('FY2025','net_profit_parent')` = **32,619,022 千元**；
- 在 `known_at=2026-07-01` 查询 H1_2026 TTM 返回 **NULL**，验证无前视；
- `ontology_event_impact` 对 H1_2026 财报事件返回 14 个指标；
- `ontology_valuation` 对 base 情景返回 1 条记录。

注意：PGlite 是 PostgreSQL-compatible WASM，不是生产数据库。它足以验证 DDL、触发器、函数和查询语义；生产部署仍应在本地 Docker/Postgres 上重跑同一脚本。

### 20.3 五个验收问题

| 问题 | 当前结果 |
|---|---|
| Q1 H1_2026 财报 1/5/20 日价格与 P/E | 价格 **-4.46% / -6.29% / -11.16%**；P/E **-10.58% / -12.30% / -16.85%** |
| Q2 H1_2026 财报市值桥 | 1/5/20 日市值变化 **-375.6 / -529.7 / -939.1 亿元**；价格效应 -375.6 亿、股本效应约 0、盈利修正 +576.0 亿、重估 -951.7 亿 |
| Q3 2027 销量增速 -5pp | FY2027E 归母净利 **-23.73 亿元**，15x 退出价值 **-3.90 元/股**；FY2030E **-30.73 亿元 / -5.06 元/股** |
| Q4 2025-07-29 拆股 | 价格 **-66.94%**；价格效应 **-6,855.5 亿元**、股本效应 **+6,772.3 亿元**，净市值 -83.3 亿元 |
| Q5 谁在何时改了 2027 毛利率假设 | Step 4 时暂不可用；Step 5 已通过 Assumption + 动作账本解决（见 §21） |

Q3 的敏感性结果来自现有三表引擎：基准 2027 销量增速 4% 下调到 -1%，其他驱动不变；两套预测的资产负债表残差均 <1e-5。

### 20.4 已知缺口

1. Q5 的假设版本链和动作审计仍缺失；这是 Step 5 的核心（已在 §21 解决）。
2. 情景输出指标仍存放在 `Valuation.inputs`，Metric ID 尚未增加 scenario 维度。
3. 政策/利率事件的 `effective_date` 仍等于事件日期。
4. TTM 指标到 Fact 的逐项血缘尚未展开。
5. 尚未在真实 Postgres 服务上执行；PGlite 已覆盖 DDL/函数语义，但生产部署仍需 Docker/Postgres 复跑。
6. 尚未提供 HTTP API；当前是 SQL 函数 + Python API + `ontology-query` CLI，HTTP 层留给 Step 5/6。

### 20.5 下一步（Step 5：动作、审计与生产化）

1. 把情景驱动拆成 Assumption 对象，注册 driver metrics，保留 `A → B` 的版本链；
2. 实现 `UpdateAssumption` / `ApproveScenario` / `PublishValuation` 三个动作，写 `ontology_action_log`；
3. 让 Q5 可以按 `known_at` 查询“谁在何时改了哪个假设、影响多少”；
4. 在真实 Postgres 上执行 schema、导入 JSONL、重跑 PGlite 的 31 项检查；
5. 把 `ontology-query` 接入现有仪表盘或独立只读页面。

---

## 21. Step 5 落地记录：Assumption、动作与审计（2026-12-01）

### 21.1 交付物

| 交付物 | 路径 | 说明 |
|---|---|---|
| 情景驱动注册表 | `config/ontology/scenario_driver_registry.yaml` | v1，28 个 driver metric（销量、ASP、毛利率、费用率、周转天数、税率等） |
| Assumption 迁移 | `finval/ontology/mapping.py` | 378 个 Assumption，覆盖 3 个情景 × (Q4 2026 26 个 + 4 年 × 25 个) 驱动 |
| 动作服务 | `finval/ontology/actions.py` | `UpdateAssumption` / `ApproveScenario` / `PublishValuation`；写入动作账本 |
| 动作账本 | `data/ontology/002594/actions/` | `action_log.jsonl`、新对象/链接、typed scenario/assumption、`status.json` |
| CLI | `python -m finval ontology-action --demo` | 生成示例动作：FY2027 汽车毛利率 21.5%→22.5% |
| CLI | `python -m finval ontology-query --question q5` | 返回谁、何时、旧值/新值、影响 |
| 测试 | `tests/test_ontology_actions.py` | 4 个动作测试；全量 114 个测试通过 |

### 21.2 计数变化

| 阶段 | 对象 | 链接 | Assumption | Scenario | 动作日志 |
|---|---:|---:|---:|---:|---:|
| Step 4 基础包 | 5,757 | 6,593 | 0 | 3 | 0 |
| Step 5 基础包（含 Assumption） | 6,261 | 7,349 | 378 | 3 | 0 |
| Step 5 基础包 + 示例动作 | 6,388 | 7,601 | 504 | 4 | 3 |

指标定义从 38 增至 **66**（38 个估值/事件指标 + 28 个情景驱动指标）。

### 21.3 Q5 示例结果

`ontology-action --demo` 生成一条明确标注 `demo=true` 的示例动作：

- **谁**：`analyst:demo`（角色 analyst）
- **何时**：2026-12-01（以 `action_log.jsonl` 的 `created_at` 为准）
- **改了什么**：`scenario:base:v1` 的 `driver_auto_gross_margin`，FY2027E
- **A → B**：**21.5% → 22.5%**
- **结果**：生成 `scenario:base:v2`，126 个新 Assumption，每个 `supersedes_id` 指向 v1 对应假设
- **影响**：FY2027E 归母净利 **+56.35 亿元**，15x 退出价值 **+9.27 元/股**；FY2030E **+0.70 亿元 / +0.11 元/股**
- **审批与发布**：`approver:demo` 批准 v2，并把 base 估值快照状态改为 published（均有动作日志）

Q5 现在返回 `available=true`，并区分 `demo=true` 与真实操作。

### 21.4 动作语义

1. **`UpdateAssumption` 是完整版本化动作**：创建新的 Scenario 版本、完整 126 个 Assumption、`ASSUMES`/`TARGETS` 链接、`supersedes_id` 链；基础迁移包不被覆盖。
2. **`ApproveScenario` / `PublishValuation` 是审计状态转换**：写 `ontology_action_log` 和 `status.json`，PGlite 加载后执行 `UPDATE` 状态字段；它们不创建新的不可变对象版本。
3. **动作账本可重放**：`actions/objects.jsonl`、`links.jsonl`、`scenarios.jsonl`、`assumptions.jsonl` 可叠加到基础包；`status.json` 单独应用。
4. **权限**：动作服务要求显式 `actor` 和 `role`；示例中 analyst 只能改假设，approver 才能批准/发布。

### 21.5 PGlite 验证

加载基础包 + 动作账本后：

- 6,388 个对象、7,601 条链接、4 个 Scenario、3 条动作日志；
- **32 项检查全部通过，无 known gap**；
- Q5 SQL 返回 1 条 `UpdateAssumption` 记录；
- v2 Scenario 状态为 approved，base 估值状态为 published；
- `ontology_ttm`、`ontology_event_impact`、`ontology_valuation` 仍全部通过。

### 21.6 已知限制

1. 示例动作是 **demo**，不是真实分析师操作；真实使用需明确 actor/role。
2. `ApproveScenario` / `PublishValuation` 目前是状态覆盖 + 审计日志，不是新的不可变版本；若要严格不可变，需要再建 Scenario/Valuation 版本对象。
3. 情景输出指标仍缺 scenario 维度 ID；Q5 的“影响多少”由动作记录中的三表重算结果给出，不是独立 Metric 对象。
4. 没有回滚命令；回滚可通过新增一个反向 `UpdateAssumption` 动作实现，但尚未封装。
5. 尚未在真实 Postgres 服务上执行；PGlite 覆盖 DDL/动作账本/查询语义。
6. 尚无 HTTP API 或只读页面。

### 21.7 下一步（Step 6：生产化与界面）

1. 在真实 Postgres 上执行 schema，导入基础包与动作账本，重跑 32 项检查；
2. 把 `ApproveScenario` / `PublishValuation` 改成不可变版本对象，补齐回滚；
3. 增加 HTTP API 或只读页面：对象搜索、事件影响、情景假设、动作历史；
4. 接入真实用户权限（analyst / approver / viewer）和审批流；
5. 解决情景输出指标的 scenario 维度 ID，形成完整的情景指标时间序列。

---

## 22. Step 6 落地记录：权限、回滚与只读浏览器（2026-12-01）

### 22.1 交付物

| 交付物 | 路径 | 说明 |
|---|---|---|
| 角色校验 | `finval/ontology/actions.py` | analyst/approver 才能改假设；只有 approver 能批准/发布 |
| 回滚动作 | `finval/ontology/actions.py` | `rollback_last_update` 生成反向 UpdateAssumption，形成新的 Scenario 版本 |
| 只读浏览器 | `finval/ontology/dashboard.py` | 自包含 HTML，内嵌 JSON，无 CDN/服务端依赖 |
| 页面 | `data/ontology/002594/ontology_dashboard.html` | 259 KB；5 个验收问题、51 个事件、504 条假设、3 条动作、32 项 PGlite 检查 |
| CLI | `python -m finval ontology-dashboard` | 生成只读页面 |
| 测试 | `tests/test_ontology_actions.py`、`tests/test_ontology_dashboard.py` | 新增权限/回滚/页面测试；全量 118 个测试通过 |

### 22.2 权限规则

| 动作 | analyst | approver | viewer |
|---|---|---|---|
| `UpdateAssumption` | 允许 | 允许 | 拒绝 |
| `ApproveScenario` | 拒绝 | 允许 | 拒绝 |
| `PublishValuation` | 拒绝 | 允许 | 拒绝 |

动作服务要求非空 `actor`，并写入 `ontology_action_log` 的 `actor`/`actor_role`。

### 22.3 回滚

`rollback_last_update(actor, reason)`：

1. 找到最后一条 `UpdateAssumption`；
2. 读取该动作的 `new_scenario_id`、`metric_key`、`period`、`old_value`；
3. 在**新版本**上执行反向 `UpdateAssumption`，生成下一个 Scenario 版本；
4. 旧版本不被删除，Q5 能看到“变更 + 回滚”两条审计记录。

回滚目前只在测试中验证，示例动作账本仍保持 3 条动作（1 条更新、1 条批准、1 条发布），避免改变 PGlite 计数。

### 22.4 只读浏览器

`ontology-dashboard` 生成的页面包含：

- **验收问题**：Q1 1/5/20 日价格与 P/E；Q2 市值桥；Q3 销量 -5pp 情景冲击；Q4 拆股价格/股本效应；Q5 假设变更时间线。
- **事件浏览**：51 个事件，按类型筛选；点击行查看该事件全部指标。
- **情景假设**：按 Scenario 和期间筛选 504 条 Assumption，显示 `supersedes_id`。
- **动作审计**：3 条动作，demo 记录明确标注。
- **数据库检查**：PGlite 32 项检查结果。

页面无外部脚本/样式/字体依赖；可直接双击打开，也可通过本地 HTTP 服务访问：

`http://localhost:8000/data/ontology/002594/ontology_dashboard.html`

### 22.5 已知限制

1. `ApproveScenario` / `PublishValuation` 仍是状态覆盖 + 审计日志，不是新的不可变版本对象。
2. 情景输出指标仍缺 scenario 维度 ID；Q5 的影响来自动作记录中的三表重算。
3. 尚未在真实 Postgres 服务上执行；PGlite 覆盖 DDL、动作账本、查询语义。
4. 只读页面是静态 HTML，不提供 HTTP JSON API、对象搜索服务或登录。
5. 回滚只封装了“最后一条 UpdateAssumption”，尚未做任意 action 回滚。

### 22.6 下一步（Step 7：API 与不可变版本）

1. 在真实 Postgres 上执行 schema，导入基础包 + 动作账本，重跑 32 项检查；
2. 为 `ApproveScenario` / `PublishValuation` 建不可变版本对象，替代状态覆盖；
3. 增加只读 HTTP JSON API（对象、事件、假设、动作、lineage）；
4. 给情景输出 Metric 增加 scenario 维度 ID，落完整情景指标时间序列；
5. 接入登录/权限和审批 UI。

---

## 23. Step 7 落地记录：本地只读 JSON API（2026-12-01）

### 23.1 范围调整

本项目定位为 **demo 演示 + 个人自用**，因此本步明确不做登录、权限界面和审批 UI。动作服务中的 analyst/approver 角色校验保留为代码级保护，但不做用户体系。HTTP 服务只监听 `127.0.0.1`，无认证，不允许暴露到局域网或公网。

### 23.2 交付物

| 交付物 | 路径 | 说明 |
|---|---|---|
| 只读 API | `finval/ontology/serve.py` | 标准库 `http.server`，本地 127.0.0.1，无外部依赖 |
| CLI | `python -m finval ontology-serve --port 8001` | 启动 API；根路径 `/` 返回仪表盘 |
| 测试 | `tests/test_ontology_server.py` | 7 个 HTTP API 测试；全量 125 个测试通过 |

### 23.3 API 端点

| 端点 | 说明 |
|---|---|
| `GET /` | 返回 `ontology_dashboard.html`；文件不存在时返回 summary JSON |
| `GET /api/summary` | 对象/链接/Fact/Event/Assumption/动作计数、PGlite 状态 |
| `GET /api/health` | `{"ok": true}` |
| `GET /api/acceptance?question=all|q1..q5` | 5 个验收问题；结果在进程内缓存 |
| `GET /api/events?type=earnings` | 事件列表，可按类型筛选 |
| `GET /api/events/<event_id>` | 单事件全部指标 |
| `GET /api/scenarios` | Scenario 列表；`?drivers=1` 返回完整驱动 |
| `GET /api/scenarios/<id>/rollforward?exit_pe=15` | 对指定 Scenario 跑三表滚动 |
| `GET /api/assumptions?scenario_id=&period=&metric_key=` | 筛选 Assumption |
| `GET /api/actions` | 动作审计日志 |
| `GET /api/ttm?period=&account_key=&statement=&known_at=` | 从 Fact 计算 TTM |
| `GET /api/valuation?security_id=&scenario_id=&as_of=` | 估值快照 |
| `GET /api/objects/<object_id>` | 对象 + 入边/出边 |
| `GET /api/search?q=&limit=` | 按 ID/显示名/类型搜索对象 |
| `GET /api/lineage/<metric_id>` | 指标依赖 lineage |
| `GET /api/checks` | PGlite 32 项检查结果 |

### 23.4 使用方式

```bash
python -m finval ontology-dashboard --company 002594
python -m finval ontology-serve --port 8001
```

- 浏览器：`http://127.0.0.1:8001/`
- 示例：`http://127.0.0.1:8001/api/acceptance?question=q1`
- 示例：`http://127.0.0.1:8001/api/events?type=earnings`
- 示例：`http://127.0.0.1:8001/api/scenarios/scenario:base:v1/rollforward`

API 是只读的；动作仍通过 `ontology-action` CLI 执行并写入动作账本。

### 23.5 验证

- 7 个 API 测试覆盖 summary、health、acceptance、events、assumptions、actions、checks、objects、search、lineage、TTM、valuation、rollforward、404 和仪表盘根路径；
- 全量 **125 passed**；
- PGlite 32 项检查保持全部通过。

### 23.6 已知限制

1. 仍未在真实 Postgres 服务上执行；PGlite 覆盖 DDL、动作账本和查询语义。
2. `ApproveScenario` / `PublishValuation` 仍是状态覆盖 + 审计，不是不可变版本。
3. 情景输出指标仍缺 scenario 维度 ID。
4. API 无认证、无 CORS、无写接口；仅适合本机 demo/个人使用。
5. 页面为静态只读；对象搜索和事件详情在 API 中可用，但页面只覆盖主要视角。

### 23.7 可选后续

1. 给情景输出 Metric 增加 scenario 维度，补齐情景时间序列；
2. 让批准/发布生成不可变版本对象；
3. 在真实 Docker/Postgres 上复跑迁移包和 32 项检查；
4. 若未来多人使用，再增加登录、权限和审批 UI（当前明确不做）。

---

## 24. Step 8 修复记录：P0-1 / P0-2 / P0-3（2026-12-02）

### 24.1 P0-1：目录迁移后的路径可移植性

- `finval/filings/catalog.py` 现在把 PDF 路径存为相对项目根目录的路径；`load_catalog()` 会解析相对路径，并在遇到旧绝对路径时按 `data/raw/<code>/` 后缀或文件名重定位到当前目录。
- `save_catalog()` 统一写回相对路径，避免再次产生随目录迁移而失效的 catalog。
- `finval/analysis/lagged.py` 增加 `_fmt`/`_pct` 安全格式化；缺失附注或缺失摊销额时输出 `n/a`，不再因 `NoneType.__format__` 崩溃。
- `data/catalog/002594_filings.json` 已重写为相对路径；43/43 份 PDF 路径可解析。

### 24.2 P0-2：事件窗口的双时间轴与截断标记

- `valuation_history` 为每个事件输出 `window_5d_end`、`window_20d_end`。
- `event_price_5d/20d`、`event_pe_jump_5d/20d`、`event_mc_change_5d/20d_yi` 的 `known_at` 改为窗口结束日，而不是事件反应日，避免 as-of 查询前视。H1 2026 事件的 20 日窗口 `known_at` 从 2026-08-31 修正为 2026-09-29。
- 源表的 `truncated_5d`、`truncated_20d`、`days_after` 现在进入 Event 属性、Metric `inputs` 和 `HAS_IMPACT` 链接属性；Python API 与仪表盘会返回 `truncated`/`window_end`。
- 2026-11-24 事件的 20 日指标被标记为 `truncated=true`（实际只有 4 个交易日），不再伪装成完整窗口。

### 24.3 P0-3：情景版本与发布状态机

- `UpdateAssumption` 生成新 Scenario 版本时，旧版本标记为 `superseded`；旧版本关联的已发布估值也标记为 `superseded`。
- `ApproveScenario` 只允许 `draft/submitted` 状态；批准新版本时会防御性地把同名旧 approved 版本置为 `superseded`。
- `PublishValuation` 只允许发布 `draft` 估值，且其关联 Scenario 必须为 `approved`。
- 新增 `publish_scenario_valuation()`：基于已批准情景重算 EPS/目标价/预期回报，生成新的不可变估值快照并写入动作账本。
- 示例动作现在生成 `scenario:base:v2`、批准 v2、发布 `valuation:002594.SZ:base:v2:2026-12-01`；`scenario:base:v1` 为 `superseded`，不再出现两个同时 approved 的 base 版本。
- 动作账本新增 `valuations.jsonl`；PGlite 加载器同步加载 action valuations。

### 24.4 验证

- 全量测试：**138 passed**（新增 10 个回归测试，覆盖路径重定位、缺失附注降级、事件窗口 known_at/截断、情景状态机与发布前置条件）。
- 基础迁移包：6,261 objects / 7,349 links，parity 29/29 通过。
- 合并动作账本：**6,389 objects / 7,606 links / 4 Scenario / 4 Valuation / 3 actions**。
- PGlite：**32/32 检查通过**，`known_gaps=[]`。
- Q3 验收改为选取 `scenario_version` 最大的 base 估值，避免 v1/v2 两个快照造成多行，且不依赖示例动作是否加载。

---

## 25. Step 9 修复记录：P1（2026-12-02）

### 25.1 指标 ID 增加 scope，消除同日期冲突

- `metric_id()` 新增可选 `scope`：未 scoped 指标保持原 ID；事件指标使用 `event:{event_key}`，情景输出使用 `scenario:{scenario_id}`。
- 例：`metric:event_price_1d:2026-08-29:event:18b57aa0:v1`。
- `metric_value.scope` 列加入 schema（版本升至 **0.2.0**）；唯一索引改为 `(metric_key, definition_version, as_of, coalesce(scope,''), coalesce(period,''))`。
- 同一天出现两个事件、或三个情景在同一 as-of 日期输出时，不再产生重复 ID/主键冲突。

### 25.2 情景输出指标物化

- 新增 `_build_scenario_metric_values()`：把 `scenario_revenue`、`scenario_net_profit_parent`、`scenario_eps`、`scenario_value` 从 `Valuation.inputs` 提升为 24 个 scoped Metric（3 情景 × 2 期间 × 4 指标）。
- 新增 `DERIVED_FROM` 链：revenue ← net profit ← EPS ← value，并把 EPS 连到 `shares_total`。
- `Valuation` 通过 `USES` 链接到对应情景的 net profit / EPS 指标。
- `scenario_metric_parity` 校验 24 个值对 `valuation_scenarios.csv` 的误差为 0。

### 25.3 Metric → Fact 逐项 lineage

- 新增 `_build_fact_lineage_links()`：`revenue_ttm`、`net_profit_parent_ttm`、`parent_equity` 指标通过 `DERIVED_FROM` 链接到具体 Fact。
- TTM 指标按“前一年 FY + 本期累计 − 上年同期累计”展开，并按 metric 的 `known_at` 选择当时可见的最新公告事实。
- 例：`pe_ttm_a:2026-06-30` 的 lineage 现在返回 4 个 Metric + 3 个 Fact，`depth` 到 2。
- Fact → Filing 的 `SOURCED_FROM` 已有，因此 `Metric → Fact → Filing(page/hash)` 全链路可导航。

### 25.4 测试隔离

- PGlite 集成测试改为在 `tmp_path` 内生成基础包 + 动作账本，再以 `node load_and_check.mjs <bundle> <out>` 执行；不再读写 `data/ontology/002594/actions`，重复运行 demo 不会破坏测试。
- `load_and_check.mjs` 支持 `--bundle-dir`/`--out` 位置参数。
- Dashboard/Server 测试改为校验分项和与总数一致，并使用下界而非固定计数，容忍 demo 账本继续追加。

### 25.5 验证

- 全量测试：**140 passed**。
- 基础迁移包：**6,285 objects / 7,484 links / 1,163 metric values**，parity 30/30 通过（新增 `scenario_metric_parity`）。
- 合并动作账本：**6,413 objects / 7,741 links / 4 Scenario / 4 Valuation / 3 actions**。
- PGlite：**32/32 检查通过**，`known_gaps=[]`。
- Schema 版本：**0.2.0**。

---

## 26. Phase 2 落地记录：批量动作、审批链与监控（2026-12-02）

### 26.1 批量动作

- 新增 `ActionService.update_assumptions_batch()`：一次接收多个
  `{metric_key, period, value, proposal_id, citations, rationale, falsifier}`，
  在写入前完成全部校验，只生成一个新的 Scenario 版本和一条
  `UpdateAssumptions` 动作。
- 每个被修改的 Assumption 仍通过 `supersedes_id` 指向旧版本；126 条假设
  整体重建，三表只重算一次。
- `rollback_last_update()` 支持批量动作：按原 changes 的旧值生成一个新版本，
  一次回滚整批。
- Q5 会展开批量动作的每条 change，返回 `batch_id`、`agent`、`proposal_id`、
  `citations`、`falsifier` 和整批 `impact`。

### 26.2 动作元数据与审批链

- `UpdateAssumption(s)`、`ApproveScenario`、`PublishValuation` 的 action input
  支持 `agent` 元数据（agent_id / model / prompt_version / source_file /
  generated_at）和 `batch_id`。
- 审批链示例：`UpdateAssumptions(batch:X)` → `ApproveScenario(batch:X)` →
  `PublishValuation(batch:X)`。
- Schema 升至 **0.3.0**，`ontology_action_log.action_type` 允许
  `UpdateAssumptions`；PGlite Q5 查询同时接受单条和批量动作。

### 26.3 监控

- 新增 `finval/agent/monitor.py`：
  `python -m finval.agent.monitor check --company 002594 --scenario ...`
- 检查累计销量同比、存货/应收/合同负债天数、资本开支/收入、研发费用率、
  汽车分部毛利率和 FCF。
- 触发阈值后生成低置信度候选提案，并立即执行 Phase 1 schema + PDF 引用核验；
  监控本身只读，候选提案仍需人工 `--approve` 才能写回。

### 26.4 验证

- 全量测试：**213 passed**。
- 新增 `tests/test_ontology_actions_batch.py`、`tests/test_monitor.py`；
  `tests/test_assumptions_cli.py` 改为验证单条批量动作、单一版本和审批元数据。
- 基础迁移包 manifest 仍是 0.2.0 快照；下次运行
  `python -m finval ontology-migrate` 会写入 0.3.0。
