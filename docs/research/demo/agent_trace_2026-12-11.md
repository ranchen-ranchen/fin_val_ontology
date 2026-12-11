# BYD Research Memory — Agent Trace

- run_id: `agent-trace-2026-12-11`
- engine: `langgraph`
- status: `awaiting_promotion` → `completed`
- checkpoint: `/tmp/finval_agent_trace/research/runs/agent-trace-2026-12-11/langgraph.sqlite`
- research root: `/tmp/finval_agent_trace/research`
- ontology bundle: `/tmp/finval_agent_trace/bundle`

流程：

```text
intake → persona research (3 roles, independent) → evidence audit (L1/L2/L3)
      → conflict registration → HITL promotion → governance views
      → valuation assumption derivation → apply/approve/publish → archive/PGlite
```

## 1. Intake / 来源契约

- 来源计划条目：23；已摄入：14；pending：5
- 共享来源包条目：28
- 研究问题：
  - BYD 的垂直整合在 2011 年与 2025 年分别覆盖哪些核心环节？
  - 研发投入与刀片电池、DM-i 等技术节点如何相互支撑？
  - 价格战与资本开支对毛利率和现金流的下行风险是什么？
  - 出海、配售与拆股如何影响增长与股东回报？

### 1.1 研究角色

| 角色 | slug | 授权/职责 | 视角 | 先验 | 来源偏好 |
|---|---|---|---|---|---|
| 财务保守派 | `financial_conservative` | 关注毛利率均值回归、资本开支纪律、现金流与下行风险 | conservative | margin_mean_reversion=high; capex_skepticism=high | annual_report, prospectus, announcement |
| 战略扩张派 | `strategic_expansionist` | 关注产品周期、产能扩张、出海与第二曲线 | expansionary | scale_advantage=high; product_cycle=high | annual_report, announcement, website |
| 治理怀疑派 | `governance_skeptic` | 关注资本配置、关联交易、稀释与治理折价 | skeptical | governance_discount=medium; dilution_risk=medium | announcement, annual_report, independent_media |
| 宏观与行业周期研究员 | `macro_cycle_analyst` | 关注宏观经济、政策、利率、汇率与汽车行业周期，把周期位置映射到销量、价格、毛利率与资本开支 | macro_cycle | cycle_sensitivity=high; policy_sensitivity=high | annual_report, independent_media, industry_statistics, regulator |
| 证据审计员 | `evidence_auditor` | 核验引文存在性、支持性与独立性；不产出研究结论 | control |  |  |

### 1.2 共享来源包

| # | source_id | locator | 原文摘录 |
|---:|---|---|---|
| 1 | `filing:fy2025_annual` | p.48 | 市场层面，持续的价格战与高度竞争环境正压缩车企盈利空间 |
| 2 | `filing:fy2025_annual` | p.41 | 存货 138,420,580,000.00 15.66% 116,036,237,000.00 14.81% 0.85% 无 |
| 3 | `filing:fy2025_annual` | p.41 | 在建工程 48,293,781,000.00 5.46% 19,954,343,000.00 2.55% 2.91% 无 |
| 4 | `filing:fy2025_annual` | p.14 | 公司在零部件供应链体系建设上，始终坚持垂直整合的战略方向，牢牢掌控电池、电机、电控及芯片等新能源车全产业链核心产品部件的自主研发和生产 |
| 5 | `doc:people-daily-vertical` | ¶150 | 比亞迪強大競爭力的重要來源，是制造規模效應和垂直整合能力。從電池、電機、電控到汽車電子和部分零部件，比亞迪形成了完整的自研自產鏈條。這種模式能夠壓縮供應鏈成本、提高整車與零部件協同效率，並為不同價位車型快速提供電動化方案。 |
| 6 | `doc:jjckb-tech` | ¶31 | 依托多年垂直整合布局，比亚迪已在电池材料、功率半导体、电机电控、整车制造等核心环节实现自主可控，供应链自主配套率达到75%左右，在全球供应链波动、原材料价格震荡的行业周期中，始终稳住产能底盘，保障产业链供应链安全稳定。 |
| 7 | `doc:fortunechina-byd` | ¶57 | 而掌握“从矿到车”垂直整合能力的比亚迪则是向内且聚焦的。据荣鼎咨询数据，比亚迪核心零部件将近80%为自产，这一数据是特斯拉的两倍以上。除了成本控制，此举为其带来更高自主权，新技术能够直接应用至自身整车业务。 |
| 8 | `filing:fy2025_annual` | p.2 | 二零二五年，比亚迪加快出海，新能源汽车运营足迹已遍布全球119 个国家和地区，出海覆盖范围位居中国车企前列 |
| 9 | `filing:fy2025_annual` | p.2 | 比亚迪汽车全年出口量首次突破百万，同比增长1.4 倍，新能源汽车出口量位居全国首位 |
| 10 | `filing:fy2025_annual` | p.16 | 二零二五年研发投入约人民币634 亿元，同比上升17%，累计研发投入超人民币2,400 亿元。 |
| 11 | `doc:jjckb-tech` | ¶14 | 长期以来，比亚迪秉持“技术为王、创新为本”的发展理念，持续加码硬核研发，累计研发投入超2400亿元，2025年研发投入达到634亿元，研发强度约8.7%。公司将绝大部分研发资源集中布局车规芯片、智能感知、车载大模型、整车智能架构等关键领域，全力打通智能化全产业链条。 |
| 12 | `doc:prospectus-2011-a` | p.347 | 随着我国与世界经济体系越来越紧密的结合，全球宏观经济的走势对本集团的经营活动影响日益加深。同时，由于市场经济的周期性波动规律，国内外市场需求也不断变化，可能会使本集团财务状况及经营业绩产生波动。 |
| 13 | `filing:fy2025_annual` | p.15 | 市场博弈异常激烈，价格竞争加剧，营销过度现象频发，产业盈利空间受到挤压 |
| 14 | `doc:fortunechina-byd` | ¶62 | 比亚迪则连续三日阴跌，A股和H股均跌破100关口，反映出国内价格战对利润的侵蚀和一季度销量疲软带来的持续压力。 |
| 15 | `filing:fy2025_annual` | p.15 | 与此同时，海外市场成为拉动汽车行业增长的重要新引擎。据中国汽车工业协会数据，二零二五年中国汽车出口量连续三年全球第一，实现销量709.8 万辆，同比增长21.1%。 |
| 16 | `doc:jjckb-tech` | ¶25 | 2025年企业海外销量突破104万辆，海外营收占比提升至22%，成为稳定企业增长、对冲国内存量竞争的核心引擎。 |
| 17 | `filing:fy2025_annual` | p.16 | 会议明确稳中求进、提质增效总基调，将坚持内需主导、建设强大国内市场置于重点任务首位，围绕扩大汽车大宗消费、推动产业高质量发展、规范市场竞争秩序、强化科技创新与绿色转型作出系统部署，为汽车行业营造稳定可预期的政策环境，继续指引行业由规模扩张转向质量提升。 |
| 18 | `doc:prospectus-2011-a` | p.25 | 在手机部件及组装业务方面，本集团具备手机外壳、键盘、摄像头、柔性线路板、液晶显示模组等零部件及模组的研发、设计、生产，以及整机设计及组装的垂直整合能力。 |
| 19 | `doc:jingjiribao-wang` | ¶17 | 经过两年的经验积累、产品结构整合，比亚迪的精密结构件业务不断扩展，整合了上下游业务领域。王传福说：“这种不断深入的垂直整合，既形成了比亚迪电子产业的核心竞争力，又促进了比亚迪的高速发展。” |
| 20 | `doc:prospectus-2011-a` | p.23 | 本集团于2003年通过收购原西安秦川汽车有限责任公司开始从事汽车业务，是目前国内销量排名前十名的轿车生产企业中增长速度最快的生产厂商 |
| 21 | `doc:prospectus-2011-a` | p.24 | 全球首款不依赖专业充电站的双模汽车—F3DM已于2008年12月15日上市，并于2010年3月正式开始对个人消费者销售 |
| 22 | `doc:fy2020-annual` | p.13 | 「刀片电池」于年内三月发布，具备超级安全、超级寿命、超级续航、超级强度、超级功率和超级低温性能六大技术创新，其安全性更是重新定义了新能源汽车安全标准 |
| 23 | `doc:people-daily-blade-2020` | ¶6 | 3月29日，比亚迪在线发布新一代动力电池产品“刀片电池”。该公司宣称，通过独特的结构设计，“刀片电池”的空间利用率比传统电池包提升50%，兼具超强安全性以及长寿命、长续航的优势。 |
| 24 | `doc:fy2021-annual` | p.12 | 一月，「DM-i超级混动」车型「秦PLUS DM-i」、「宋PLUS DM-i」和「唐DM-i」三剑齐发，一经发布即迎来订单火爆，供不应求的良好局面 |
| 25 | `doc:cnr-dmi-2021` | ¶20 | 1月11日，比亚迪DM-i超级混动正式发布。DM-i超级混动搭载超级电混系统，是以电为主的混动技术，具备快、省、静、顺、绿等多重优势；亏电油耗低至3.8L/百公里，可油可电综合续航里程突破1200公里，百公里加速时间比同级别燃油车快2-3秒；在提供无限接近纯电动车驾驶体验的同时，更无续航焦虑和充电焦虑；且不受限购限行… |
| 26 | `filing:fy2025_annual` | p.5 | 公司经本次董事会审议通过的利润分配预案为：以9,117,197,565 为基数，向全体股东每10 股派发现金红利3.58 元（含税），送红股0 股（含税），不以公积金转增股本。 |
| 27 | `doc:place-plan-2025` | p.2 | 配售股份 指 本公司将根据配售协议的条款并遵守其中的条件，发行 129,800,000股新H股 |
| 28 | `doc:split-2025` | p.1 | 每10股送红股8股，以资本公积金每10股转增12股 |

## 2. Persona Agents：独立研究

每个 persona 在共享来源契约下独立产出 CMB；不在研究阶段调和分歧。

### 2.1 财务保守派（`financial_conservative`）

- mandate：关注毛利率均值回归、资本开支纪律、现金流与下行风险
- perspective：`conservative`
- priors：`{"margin_mean_reversion": "high", "capex_skepticism": "high"}`
- 产出 CMB：3

| CMB | topic | claim | confidence | driver | 证据数 |
|---|---|---|---|---|---|
| `capex-expansion` | capex expansion | 二零二五年末在建工程为48,293,781,000.00元，上年末为19,954,343,000.00元。 | medium | `driver_capex_pct_revenue` | 1 |
| `inventory-build` | inventory build | 二零二五年末存货为138,420,580,000.00元，上年末为116,036,237,000.00元。 | medium | `driver_dio` | 1 |
| `margin-pressure` | margin pressure | 持续的价格战与高度竞争环境正在压缩车企的盈利空间。 | medium | `driver_auto_gross_margin` | 1 |

#### `cmb:002594:financial-conservative:capex-expansion:2026-12-10:v1`

- **claim**：二零二五年末在建工程为48,293,781,000.00元，上年末为19,954,343,000.00元。
- **claim_type**：`observation`；**confidence**：`medium`（2025年年度报告资产构成表）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2011-01-01", "valid_to": null}`
- **反事实条件**：`[{"metric": "construction_in_progress", "threshold": 19954343000, "window": "next annual report"}]`
- **lineage**：`{"derived_from": [], "driver_keys": ["driver_capex_pct_revenue"], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `filing:fy2025_annual` @ p.41：“在建工程 48,293,781,000.00 5.46% 19,954,343,000.00 2.55% 2.91% 无”

#### `cmb:002594:financial-conservative:inventory-build:2026-12-10:v1`

- **claim**：二零二五年末存货为138,420,580,000.00元，上年末为116,036,237,000.00元。
- **claim_type**：`observation`；**confidence**：`medium`（2025年年度报告资产构成表）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2011-01-01", "valid_to": null}`
- **反事实条件**：`[{"metric": "inventory", "threshold": 116036237000, "window": "next annual report"}]`
- **lineage**：`{"derived_from": [], "driver_keys": ["driver_dio"], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `filing:fy2025_annual` @ p.41：“存货 138,420,580,000.00 15.66% 116,036,237,000.00 14.81% 0.85% 无”

#### `cmb:002594:financial-conservative:margin-pressure:2026-12-10:v1`

- **claim**：持续的价格战与高度竞争环境正在压缩车企的盈利空间。
- **claim_type**：`risk`；**confidence**：`medium`（2025年年度报告管理层讨论）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2011-01-01", "valid_to": null}`
- **反事实条件**：`[{"metric": "gross_margin", "threshold": 20, "window": "4Q"}]`
- **lineage**：`{"derived_from": [], "driver_keys": ["driver_auto_gross_margin"], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `filing:fy2025_annual` @ p.48：“市场层面，持续的价格战与高度竞争环境正压缩车企盈利空间”

### 2.2 战略扩张派（`strategic_expansionist`）

- mandate：关注产品周期、产能扩张、出海与第二曲线
- perspective：`expansionary`
- priors：`{"scale_advantage": "high", "product_cycle": "high"}`
- 产出 CMB：9

| CMB | topic | claim | confidence | driver | 证据数 |
|---|---|---|---|---|---|
| `blade-battery-launch` | blade battery launch | 比亚迪于2020年3月发布刀片电池，具备超级安全、长续航等特性，电池包空间利用率较传统电池包提升50%。 | high | `-` | 2 |
| `dm-i-launch` | DM-i launch | 比亚迪于2021年1月发布DM-i超级混动，并推出秦PLUS、宋PLUS、唐三款车型。 | high | `-` | 2 |
| `early-automobile-entry` | early automobile entry | 比亚迪于2003年通过收购原西安秦川汽车有限责任公司进入汽车业务。 | high | `-` | 1 |
| `early-electronics-vertical-integration` | early electronics vertical integration | 比亚迪早期在手机部件及组装业务中具备垂直整合能力。 | high | `-` | 2 |
| `early-hybrid-launch` | early hybrid launch | 比亚迪于2008年12月15日上市全球首款不依赖专业充电站的双模汽车F3DM。 | high | `-` | 1 |
| `export-growth` | export growth | 二零二五年公司汽车全年出口量首次突破百万，同比增长1.4倍。 | high | `driver_volume_growth` | 1 |
| `overseas-expansion` | overseas expansion | 二零二五年公司加快出海，新能源汽车运营足迹已遍布全球119个国家和地区。 | high | `driver_volume_growth` | 1 |
| `r-d-investment` | r&d investment | 二零二五年公司研发投入约634亿元，同比上升17%。 | high | `-` | 2 |
| `vertical-integration` | vertical integration | 比亚迪通过垂直整合形成了电池、电机、电控等核心零部件的自研自产链条，从而压缩供应链成本。 | high | `driver_auto_gross_margin` | 4 |

#### `cmb:002594:strategic-expansionist:blade-battery-launch:2026-12-10:v1`

- **claim**：比亚迪于2020年3月发布刀片电池，具备超级安全、长续航等特性，电池包空间利用率较传统电池包提升50%。
- **claim_type**：`observation`；**confidence**：`high`（2020年年度报告 + 人民网/科技日报报道）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2020-03-29", "valid_to": null}`
- **反事实条件**：`[{"condition": "blade battery withdrawn or fails safety certification", "observable": "blade_battery_deployment", "window": "next annual report"}]`
- **lineage**：`{"derived_from": [], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `doc:fy2020-annual` @ p.13：“「刀片电池」于年内三月发布，具备超级安全、超级寿命、超级续航、超级强度、超级功率和超级低温性能六大技术创新，其安全性更是重新定义了新能源汽车安全标准”
  - `doc:people-daily-blade-2020` @ ¶6：“3月29日，比亚迪在线发布新一代动力电池产品“刀片电池”。该公司宣称，通过独特的结构设计，“刀片电池”的空间利用率比传统电池包提升50%，兼具超强安全性以及长寿命、长续航的优势。”

#### `cmb:002594:strategic-expansionist:dm-i-launch:2026-12-10:v1`

- **claim**：比亚迪于2021年1月发布DM-i超级混动，并推出秦PLUS、宋PLUS、唐三款车型。
- **claim_type**：`observation`；**confidence**：`high`（2021年年度报告 + 央广网报道）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2021-01-11", "valid_to": null}`
- **反事实条件**：`[{"condition": "DM-i lineup discontinued without successor", "observable": "DM-i_model_sales", "window": "FY2022"}]`
- **lineage**：`{"derived_from": [], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `doc:fy2021-annual` @ p.12：“一月，「DM-i超级混动」车型「秦PLUS DM-i」、「宋PLUS DM-i」和「唐DM-i」三剑齐发，一经发布即迎来订单火爆，供不应求的良好局面”
  - `doc:cnr-dmi-2021` @ ¶20：“1月11日，比亚迪DM-i超级混动正式发布。DM-i超级混动搭载超级电混系统，是以电为主的混动技术，具备快、省、静、顺、绿等多重优势；亏电油耗低至3.8L/百公里，可油可电综合续航里程突破1200公里，百公里加速时间比同级别燃油车快2-3秒；在提供无限接近纯电动车驾驶体验的同时，更无续航焦虑和充电焦虑；且不受限购限行制约。”

#### `cmb:002594:strategic-expansionist:early-automobile-entry:2026-12-10:v1`

- **claim**：比亚迪于2003年通过收购原西安秦川汽车有限责任公司进入汽车业务。
- **claim_type**：`observation`；**confidence**：`high`（2011年A股招股说明书“汽车业务”章节）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2003-01-01", "valid_to": null}`
- **反事实条件**：`[{"condition": "company exits automobile manufacturing", "observable": "automobile_segment_disclosure", "window": "next annual report"}]`
- **lineage**：`{"derived_from": [], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `doc:prospectus-2011-a` @ p.23：“本集团于2003年通过收购原西安秦川汽车有限责任公司开始从事汽车业务，是目前国内销量排名前十名的轿车生产企业中增长速度最快的生产厂商”

#### `cmb:002594:strategic-expansionist:early-electronics-vertical-integration:2026-12-10:v1`

- **claim**：比亚迪早期在手机部件及组装业务中具备垂直整合能力。
- **claim_type**：`observation`；**confidence**：`high`（2011年A股招股说明书 + 经济日报王传福人物报道）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2011-01-01", "valid_to": null}`
- **反事实条件**：`[{"condition": "mobile components business divested or no longer vertically integrated", "observable": "electronics_segment_disclosure", "window": "next annual report"}]`
- **lineage**：`{"derived_from": [], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `doc:prospectus-2011-a` @ p.25：“在手机部件及组装业务方面，本集团具备手机外壳、键盘、摄像头、柔性线路板、液晶显示模组等零部件及模组的研发、设计、生产，以及整机设计及组装的垂直整合能力。”
  - `doc:jingjiribao-wang` @ ¶17：“经过两年的经验积累、产品结构整合，比亚迪的精密结构件业务不断扩展，整合了上下游业务领域。王传福说：“这种不断深入的垂直整合，既形成了比亚迪电子产业的核心竞争力，又促进了比亚迪的高速发展。””

#### `cmb:002594:strategic-expansionist:early-hybrid-launch:2026-12-10:v1`

- **claim**：比亚迪于2008年12月15日上市全球首款不依赖专业充电站的双模汽车F3DM。
- **claim_type**：`observation`；**confidence**：`high`（2011年A股招股说明书“汽车业务”章节）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2008-12-15", "valid_to": null}`
- **反事实条件**：`[{"condition": "model discontinued without successor", "observable": "F3DM_production_status", "window": "FY2012"}]`
- **lineage**：`{"derived_from": [], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `doc:prospectus-2011-a` @ p.24：“全球首款不依赖专业充电站的双模汽车—F3DM已于2008年12月15日上市，并于2010年3月正式开始对个人消费者销售”

#### `cmb:002594:strategic-expansionist:export-growth:2026-12-10:v1`

- **claim**：二零二五年公司汽车全年出口量首次突破百万，同比增长1.4倍。
- **claim_type**：`observation`；**confidence**：`high`（2025年年度报告董事长致辞）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2011-01-01", "valid_to": null}`
- **反事实条件**：`[{"metric": "export_volume", "threshold": 1000000, "window": "FY2026"}]`
- **lineage**：`{"derived_from": [], "driver_keys": ["driver_volume_growth"], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `filing:fy2025_annual` @ p.2：“比亚迪汽车全年出口量首次突破百万，同比增长1.4 倍，新能源汽车出口量位居全国首位”

#### `cmb:002594:strategic-expansionist:overseas-expansion:2026-12-10:v1`

- **claim**：二零二五年公司加快出海，新能源汽车运营足迹已遍布全球119个国家和地区。
- **claim_type**：`strategic`；**confidence**：`high`（2025年年度报告董事长致辞）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2011-01-01", "valid_to": null}`
- **反事实条件**：`[{"metric": "overseas_volume_growth", "threshold": 0, "window": "FY2026"}]`
- **lineage**：`{"derived_from": [], "driver_keys": ["driver_volume_growth"], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `filing:fy2025_annual` @ p.2：“二零二五年，比亚迪加快出海，新能源汽车运营足迹已遍布全球119 个国家和地区，出海覆盖范围位居中国车企前列”

#### `cmb:002594:strategic-expansionist:r-d-investment:2026-12-10:v1`

- **claim**：二零二五年公司研发投入约634亿元，同比上升17%。
- **claim_type**：`observation`；**confidence**：`high`（2025年年度报告研发投入披露 + 经济参考报独立报道）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2011-01-01", "valid_to": null}`
- **反事实条件**：`[{"metric": "r&d_expense", "threshold": 634, "window": "FY2026"}]`
- **lineage**：`{"derived_from": [], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `filing:fy2025_annual` @ p.16：“二零二五年研发投入约人民币634 亿元，同比上升17%，累计研发投入超人民币2,400 亿元。”
  - `doc:jjckb-tech` @ ¶14：“长期以来，比亚迪秉持“技术为王、创新为本”的发展理念，持续加码硬核研发，累计研发投入超2400亿元，2025年研发投入达到634亿元，研发强度约8.7%。公司将绝大部分研发资源集中布局车规芯片、智能感知、车载大模型、整车智能架构等关键领域，全力打通智能化全产业链条。”

#### `cmb:002594:strategic-expansionist:vertical-integration:2026-12-10:v1`

- **claim**：比亚迪通过垂直整合形成了电池、电机、电控等核心零部件的自研自产链条，从而压缩供应链成本。
- **claim_type**：`strategic`；**confidence**：`high`（2025年年度报告 + 人民网、经济参考报、财富中文网独立报道）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2011-01-01", "valid_to": null}`
- **反事实条件**：`[{"metric": "gross_margin", "threshold": 15, "window": "4Q"}]`
- **lineage**：`{"derived_from": [], "driver_keys": ["driver_auto_gross_margin"], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `filing:fy2025_annual` @ p.14：“公司在零部件供应链体系建设上，始终坚持垂直整合的战略方向，牢牢掌控电池、电机、电控及芯片等新能源车全产业链核心产品部件的自主研发和生产”
  - `doc:people-daily-vertical` @ ¶150：“比亞迪強大競爭力的重要來源，是制造規模效應和垂直整合能力。從電池、電機、電控到汽車電子和部分零部件，比亞迪形成了完整的自研自產鏈條。這種模式能夠壓縮供應鏈成本、提高整車與零部件協同效率，並為不同價位車型快速提供電動化方案。”
  - `doc:jjckb-tech` @ ¶31：“依托多年垂直整合布局，比亚迪已在电池材料、功率半导体、电机电控、整车制造等核心环节实现自主可控，供应链自主配套率达到75%左右，在全球供应链波动、原材料价格震荡的行业周期中，始终稳住产能底盘，保障产业链供应链安全稳定。”
  - `doc:fortunechina-byd` @ ¶57：“而掌握“从矿到车”垂直整合能力的比亚迪则是向内且聚焦的。据荣鼎咨询数据，比亚迪核心零部件将近80%为自产，这一数据是特斯拉的两倍以上。除了成本控制，此举为其带来更高自主权，新技术能够直接应用至自身整车业务。”

### 2.3 治理怀疑派（`governance_skeptic`）

- mandate：关注资本配置、关联交易、稀释与治理折价
- perspective：`skeptical`
- priors：`{"governance_discount": "medium", "dilution_risk": "medium"}`
- 产出 CMB：3

| CMB | topic | claim | confidence | driver | 证据数 |
|---|---|---|---|---|---|
| `share-dilution` | share dilution | 公司根据配售协议发行129,800,000股新H股。 | high | `-` | 1 |
| `share-split` | share split | 公司2024年度权益分派每10股送红股8股，并以资本公积金每10股转增12股。 | high | `-` | 1 |
| `shareholder-returns` | shareholder returns | 公司2025年度利润分配预案为每10股派发现金红利3.58元（含税），不送红股、不转增。 | high | `driver_dividend_payout` | 1 |

#### `cmb:002594:governance-skeptic:share-dilution:2026-12-10:v1`

- **claim**：公司根据配售协议发行129,800,000股新H股。
- **claim_type**：`risk`；**confidence**：`high`（2025年H股配售公告）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2011-01-01", "valid_to": null}`
- **反事实条件**：`[{"metric": "shares_total", "threshold": 3039065855, "window": "post-placement"}]`
- **lineage**：`{"derived_from": [], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `doc:place-plan-2025` @ p.2：“配售股份 指 本公司将根据配售协议的条款并遵守其中的条件，发行 129,800,000股新H股”

#### `cmb:002594:governance-skeptic:share-split:2026-12-10:v1`

- **claim**：公司2024年度权益分派每10股送红股8股，并以资本公积金每10股转增12股。
- **claim_type**：`observation`；**confidence**：`high`（2025年权益分派实施公告）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2011-01-01", "valid_to": null}`
- **反事实条件**：`[{"metric": "shares_total", "threshold": 9117197565, "window": "post-split"}]`
- **lineage**：`{"derived_from": [], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `doc:split-2025` @ p.1：“每10股送红股8股，以资本公积金每10股转增12股”

#### `cmb:002594:governance-skeptic:shareholder-returns:2026-12-10:v1`

- **claim**：公司2025年度利润分配预案为每10股派发现金红利3.58元（含税），不送红股、不转增。
- **claim_type**：`observation`；**confidence**：`high`（2025年年度报告利润分配预案）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2011-01-01", "valid_to": null}`
- **反事实条件**：`[{"metric": "dividend_per_10_shares", "threshold": 3.58, "window": "FY2026"}]`
- **lineage**：`{"derived_from": [], "driver_keys": ["driver_dividend_payout"], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `filing:fy2025_annual` @ p.5：“公司经本次董事会审议通过的利润分配预案为：以9,117,197,565 为基数，向全体股东每10 股派发现金红利3.58 元（含税），送红股0 股（含税），不以公积金转增股本。”

### 2.4 宏观与行业周期研究员（`macro_cycle_analyst`）

- mandate：关注宏观经济、政策、利率、汇率与汽车行业周期，把周期位置映射到销量、价格、毛利率与资本开支
- perspective：`macro_cycle`
- priors：`{"cycle_sensitivity": "high", "policy_sensitivity": "high"}`
- 产出 CMB：4

| CMB | topic | claim | confidence | driver | 证据数 |
|---|---|---|---|---|---|
| `industry-price-war` | industry price war | 国内汽车行业价格竞争加剧，价格战侵蚀利润。 | medium | `-` | 2 |
| `macro-cycle-sensitivity` | macro cycle sensitivity | 全球宏观经济走势与市场周期性波动会影响公司经营业绩。 | high | `-` | 1 |
| `macro-policy-support` | macro policy support | 宏观政策通过扩大汽车大宗消费、以旧换新等对行业需求形成阶段性支撑。 | medium | `-` | 1 |
| `overseas-cycle-hedge` | overseas cycle hedge | 海外市场成为拉动汽车行业增长、对冲国内存量竞争的新引擎。 | high | `-` | 2 |

#### `cmb:002594:macro-cycle-analyst:industry-price-war:2026-12-10:v1`

- **claim**：国内汽车行业价格竞争加剧，价格战侵蚀利润。
- **claim_type**：`risk`；**confidence**：`medium`（2025年年度报告行业章节 + 财富中文网独立报道）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2025-01-01", "valid_to": null}`
- **反事实条件**：`[{"metric": "gross_margin", "threshold": 15, "window": "4Q"}]`
- **lineage**：`{"derived_from": [], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `filing:fy2025_annual` @ p.15：“市场博弈异常激烈，价格竞争加剧，营销过度现象频发，产业盈利空间受到挤压”
  - `doc:fortunechina-byd` @ ¶62：“比亚迪则连续三日阴跌，A股和H股均跌破100关口，反映出国内价格战对利润的侵蚀和一季度销量疲软带来的持续压力。”

#### `cmb:002594:macro-cycle-analyst:macro-cycle-sensitivity:2026-12-10:v1`

- **claim**：全球宏观经济走势与市场周期性波动会影响公司经营业绩。
- **claim_type**：`risk`；**confidence**：`high`（2011年A股招股说明书“管理层讨论与分析”）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2011-01-01", "valid_to": null}`
- **反事实条件**：`[{"condition": "global growth and domestic demand stabilize for four quarters without earnings volatility", "observable": "macro_demand_indicator", "window": "4Q"}]`
- **lineage**：`{"derived_from": [], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `doc:prospectus-2011-a` @ p.347：“随着我国与世界经济体系越来越紧密的结合，全球宏观经济的走势对本集团的经营活动影响日益加深。同时，由于市场经济的周期性波动规律，国内外市场需求也不断变化，可能会使本集团财务状况及经营业绩产生波动。”

#### `cmb:002594:macro-cycle-analyst:macro-policy-support:2026-12-10:v1`

- **claim**：宏观政策通过扩大汽车大宗消费、以旧换新等对行业需求形成阶段性支撑。
- **claim_type**：`strategic`；**confidence**：`medium`（2025年年度报告行业政策回顾）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2025-01-01", "valid_to": null}`
- **反事实条件**：`[{"condition": "policy incentives expire without demand recovery", "observable": "auto_retail_sales", "window": "4Q"}]`
- **lineage**：`{"derived_from": [], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `filing:fy2025_annual` @ p.16：“会议明确稳中求进、提质增效总基调，将坚持内需主导、建设强大国内市场置于重点任务首位，围绕扩大汽车大宗消费、推动产业高质量发展、规范市场竞争秩序、强化科技创新与绿色转型作出系统部署，为汽车行业营造稳定可预期的政策环境，继续指引行业由规模扩张转向质量提升。”

#### `cmb:002594:macro-cycle-analyst:overseas-cycle-hedge:2026-12-10:v1`

- **claim**：海外市场成为拉动汽车行业增长、对冲国内存量竞争的新引擎。
- **claim_type**：`strategic`；**confidence**：`high`（2025年年度报告行业章节 + 经济参考报独立报道）
- **适用窗口**：`{"regime_conditions": [], "valid_from": "2025-01-01", "valid_to": null}`
- **反事实条件**：`[{"metric": "overseas_volume_growth", "threshold": 0, "window": "FY2026"}]`
- **lineage**：`{"derived_from": [], "evidence_depth": 1, "independence_flags": [], "method": "agent_research", "taint": []}`
- **证据（agent 自报）**：
  - `filing:fy2025_annual` @ p.15：“与此同时，海外市场成为拉动汽车行业增长的重要新引擎。据中国汽车工业协会数据，二零二五年中国汽车出口量连续三年全球第一，实现销量709.8 万辆，同比增长21.1%。”
  - `doc:jjckb-tech` @ ¶25：“2025年企业海外销量突破104万辆，海外营收占比提升至22%，成为稳定企业增长、对冲国内存量竞争的核心引擎。”

## 3. Evidence Auditor：L1/L2/L3

### 3.1 汇总

- CMB：19；证据行：28
- L1 通过：28 / 28
- L2 判定：`{"supports": 17, "partially_supports": 11}`
- L2 矛盾：0
- 独立根分布：
  - `{1: 12, 2: 6, 4: 1}`
- 佐证状态（按 CMB）：`{"single_source": 12, "corroborated": 7}`

### 3.2 每条 CMB 的审计结果

| CMB | 证据数 | L1 | L2 | 独立根 | 佐证状态 | 结论 |
|---|---:|---|---|---:|---|---|
| `cmb:002594:financial-conservative:capex-expansion:2026-12-10:v1` | 1 | 1/1 | `{"supports": 1}` | 1 | `single_source` | verified |
| `cmb:002594:financial-conservative:inventory-build:2026-12-10:v1` | 1 | 1/1 | `{"supports": 1}` | 1 | `single_source` | verified |
| `cmb:002594:financial-conservative:margin-pressure:2026-12-10:v1` | 1 | 1/1 | `{"supports": 1}` | 1 | `single_source` | verified |
| `cmb:002594:governance-skeptic:share-dilution:2026-12-10:v1` | 1 | 1/1 | `{"supports": 1}` | 1 | `single_source` | verified |
| `cmb:002594:governance-skeptic:share-split:2026-12-10:v1` | 1 | 1/1 | `{"supports": 1}` | 1 | `single_source` | verified |
| `cmb:002594:governance-skeptic:shareholder-returns:2026-12-10:v1` | 1 | 1/1 | `{"supports": 1}` | 1 | `single_source` | verified |
| `cmb:002594:macro-cycle-analyst:industry-price-war:2026-12-10:v1` | 2 | 2/2 | `{"partially_supports": 2}` | 2 | `corroborated` | verified |
| `cmb:002594:macro-cycle-analyst:macro-cycle-sensitivity:2026-12-10:v1` | 1 | 1/1 | `{"supports": 1}` | 1 | `single_source` | verified |
| `cmb:002594:macro-cycle-analyst:macro-policy-support:2026-12-10:v1` | 1 | 1/1 | `{"partially_supports": 1}` | 1 | `single_source` | verified |
| `cmb:002594:macro-cycle-analyst:overseas-cycle-hedge:2026-12-10:v1` | 2 | 2/2 | `{"supports": 2}` | 2 | `corroborated` | verified |
| `cmb:002594:strategic-expansionist:blade-battery-launch:2026-12-10:v1` | 2 | 2/2 | `{"partially_supports": 1, "supports": 1}` | 2 | `corroborated` | verified |
| `cmb:002594:strategic-expansionist:dm-i-launch:2026-12-10:v1` | 2 | 2/2 | `{"supports": 1, "partially_supports": 1}` | 2 | `corroborated` | verified |
| `cmb:002594:strategic-expansionist:early-automobile-entry:2026-12-10:v1` | 1 | 1/1 | `{"supports": 1}` | 1 | `single_source` | verified |
| `cmb:002594:strategic-expansionist:early-electronics-vertical-integration:2026-12-10:v1` | 2 | 2/2 | `{"supports": 1, "partially_supports": 1}` | 2 | `corroborated` | verified |
| `cmb:002594:strategic-expansionist:early-hybrid-launch:2026-12-10:v1` | 1 | 1/1 | `{"supports": 1}` | 1 | `single_source` | verified |
| `cmb:002594:strategic-expansionist:export-growth:2026-12-10:v1` | 1 | 1/1 | `{"supports": 1}` | 1 | `single_source` | verified |
| `cmb:002594:strategic-expansionist:overseas-expansion:2026-12-10:v1` | 1 | 1/1 | `{"supports": 1}` | 1 | `single_source` | verified |
| `cmb:002594:strategic-expansionist:r-d-investment:2026-12-10:v1` | 2 | 2/2 | `{"supports": 1, "partially_supports": 1}` | 2 | `corroborated` | verified |
| `cmb:002594:strategic-expansionist:vertical-integration:2026-12-10:v1` | 4 | 4/4 | `{"partially_supports": 4}` | 4 | `corroborated` | verified |

### 3.3 逐条引文判定

| CMB topic | source | locator | L1 | L2 verdict | L2 rationale | L3 class | root |
|---|---|---|---|---|---|---|---|
| capex expansion | `filing:fy2025_annual` | p.41 | pass | `supports` | all claim numbers appear in the quote/context | `independent` | `filing:fy2025_annual` |
| inventory build | `filing:fy2025_annual` | p.41 | pass | `supports` | all claim numbers appear in the quote/context | `independent` | `filing:fy2025_annual` |
| margin pressure | `filing:fy2025_annual` | p.48 | pass | `supports` | token overlap 0.83 | `independent` | `filing:fy2025_annual` |
| share dilution | `doc:place-plan-2025` | p.2 | pass | `supports` | all claim numbers appear in the quote/context | `independent` | `doc:place-plan-2025` |
| share split | `doc:split-2025` | p.1 | pass | `supports` | all claim numbers appear in the quote/context | `independent` | `doc:split-2025` |
| shareholder returns | `filing:fy2025_annual` | p.5 | pass | `supports` | token overlap 0.75 | `independent` | `filing:fy2025_annual` |
| industry price war | `filing:fy2025_annual` | p.15 | pass | `partially_supports` | token overlap 0.29 | `independent` | `filing:fy2025_annual` |
| industry price war | `doc:fortunechina-byd` | ¶62 | pass | `partially_supports` | token overlap 0.29 | `independent` | `doc:fortunechina-byd` |
| macro cycle sensitivity | `doc:prospectus-2011-a` | p.347 | pass | `supports` | token overlap 0.67 | `independent` | `doc:prospectus-2011-a` |
| macro policy support | `filing:fy2025_annual` | p.16 | pass | `partially_supports` | token overlap 0.30 | `independent` | `filing:fy2025_annual` |
| overseas cycle hedge | `filing:fy2025_annual` | p.15 | pass | `supports` | token overlap 0.60 | `independent` | `filing:fy2025_annual` |
| overseas cycle hedge | `doc:jjckb-tech` | ¶25 | pass | `supports` | token overlap 0.64 | `independent` | `doc:jjckb-tech` |
| blade battery launch | `doc:fy2020-annual` | p.13 | pass | `partially_supports` | token overlap 0.46 | `independent` | `doc:fy2020-annual` |
| blade battery launch | `doc:people-daily-blade-2020` | ¶6 | pass | `supports` | token overlap 0.51 | `independent` | `doc:people-daily-blade-2020` |
| DM-i launch | `doc:fy2021-annual` | p.12 | pass | `supports` | token overlap 0.62 | `independent` | `doc:fy2021-annual` |
| DM-i launch | `doc:cnr-dmi-2021` | ¶20 | pass | `partially_supports` | token overlap 0.38 | `independent` | `doc:cnr-dmi-2021` |
| early automobile entry | `doc:prospectus-2011-a` | p.23 | pass | `supports` | all claim numbers appear in the quote/context | `independent` | `doc:prospectus-2011-a` |
| early electronics vertical integration | `doc:prospectus-2011-a` | p.25 | pass | `supports` | token overlap 0.74 | `independent` | `doc:prospectus-2011-a` |
| early electronics vertical integration | `doc:jingjiribao-wang` | ¶17 | pass | `partially_supports` | token overlap 0.26 | `independent` | `doc:jingjiribao-wang` |
| early hybrid launch | `doc:prospectus-2011-a` | p.24 | pass | `supports` | all claim numbers appear in the quote/context | `independent` | `doc:prospectus-2011-a` |
| export growth | `filing:fy2025_annual` | p.2 | pass | `supports` | all claim numbers appear in the quote/context | `independent` | `filing:fy2025_annual` |
| overseas expansion | `filing:fy2025_annual` | p.2 | pass | `supports` | all claim numbers appear in the quote/context | `independent` | `filing:fy2025_annual` |
| r&d investment | `filing:fy2025_annual` | p.16 | pass | `supports` | all claim numbers appear in the quote/context | `independent` | `filing:fy2025_annual` |
| r&d investment | `doc:jjckb-tech` | ¶14 | pass | `partially_supports` | token overlap 0.32 | `independent` | `doc:jjckb-tech` |
| vertical integration | `filing:fy2025_annual` | p.14 | pass | `partially_supports` | token overlap 0.38 | `independent` | `filing:fy2025_annual` |
| vertical integration | `doc:people-daily-vertical` | ¶150 | pass | `partially_supports` | token overlap 0.28 | `independent` | `doc:people-daily-vertical` |
| vertical integration | `doc:jjckb-tech` | ¶31 | pass | `partially_supports` | token overlap 0.33 | `independent` | `doc:jjckb-tech` |
| vertical integration | `doc:fortunechina-byd` | ¶57 | pass | `partially_supports` | token overlap 0.28 | `independent` | `doc:fortunechina-byd` |

**审计员说明：** L1 是确定性原文定位；L2 是启发式支持性判断，不判断事实真假；L3 按 `root_source_id`/`parent_doc_id` 计独立根，转载不计为独立。

## 4. Conflict Registrar：真实集与 canary

### 4.1 真实 19 条 CMB

- 检测候选：0
- 已登记冲突：0
- 原因：真实种子的 topic 彼此不同；registrar 只比较同一 topic 下的不同 claim，因此没有可登记的分歧。

### 4.2 控制 canary（单独目录，不污染真实集）

- 候选：1
- 登记：`conflict:002594:gross-margin-outlook:2026-12-10:v1`，状态 `scenario-split`
- 情景映射：`{"bear": "role:financial-conservative:v1", "bull": "role:strategic-expansionist:v1"}`
- 冲突双方：
  - `cmb:002594:financial-conservative:gross-margin-outlook:2026-12-10:v1`
  - `cmb:002594:strategic-expansionist:gross-margin-outlook:2026-12-10:v1`
- 结论：不取均值，映射为 bear/bull；`conflict_index` 视图 n=1。

```json
{
  "count": 1,
  "counts_by_status": {
    "scenario-split": 1
  },
  "drivers": [
    "driver_auto_gross_margin"
  ],
  "conflicts": [
    {
      "object_id": "conflict:002594:gross-margin-outlook:2026-12-10:v1",
      "topic": "gross margin outlook",
      "dimension": "causal",
      "materiality": "high",
      "status": "scenario-split",
      "scenario_mapping": {
        "bear": "role:financial-conservative:v1",
        "bull": "role:strategic-expansionist:v1"
      },
      "party_object_ids": [
        "cmb:002594:financial-conservative:gross-margin-outlook:2026-12-10:v1",
        "cmb:002594:strategic-expansionist:gross-margin-outlook:2026-12-10:v1"
      ],
      "drivers": [
        "driver_auto_gross_margin"
      ]
    }
  ]
}
```

## 5. Promotion Gate：人工批准 + 核验硬门控

| CMB | primary | importance | access | L1 all pass | L2 support | roots | decision |
|---|---:|---:|---:|---|---|---:|---|
| `cmb:002594:financial-conservative:capex-expansion:2026-12-10:v1` | 1 | 0.72 | 3 | True | 1 | 1 | `promoted` |
| `cmb:002594:financial-conservative:inventory-build:2026-12-10:v1` | 1 | 0.70 | 3 | True | 1 | 1 | `promoted` |
| `cmb:002594:financial-conservative:margin-pressure:2026-12-10:v1` | 1 | 0.78 | 3 | True | 1 | 1 | `promoted` |
| `cmb:002594:governance-skeptic:share-dilution:2026-12-10:v1` | 1 | 0.72 | 3 | True | 1 | 1 | `promoted` |
| `cmb:002594:governance-skeptic:share-split:2026-12-10:v1` | 1 | 0.65 | 3 | True | 1 | 1 | `promoted` |
| `cmb:002594:governance-skeptic:shareholder-returns:2026-12-10:v1` | 1 | 0.68 | 3 | True | 1 | 1 | `promoted` |
| `cmb:002594:macro-cycle-analyst:industry-price-war:2026-12-10:v1` | 1 | 0.72 | 3 | True | 2 | 2 | `promoted` |
| `cmb:002594:macro-cycle-analyst:macro-cycle-sensitivity:2026-12-10:v1` | 1 | 0.65 | 3 | True | 1 | 1 | `promoted` |
| `cmb:002594:macro-cycle-analyst:macro-policy-support:2026-12-10:v1` | 1 | 0.62 | 3 | True | 1 | 1 | `promoted` |
| `cmb:002594:macro-cycle-analyst:overseas-cycle-hedge:2026-12-10:v1` | 1 | 0.75 | 3 | True | 2 | 2 | `promoted` |
| `cmb:002594:strategic-expansionist:blade-battery-launch:2026-12-10:v1` | 1 | 0.72 | 3 | True | 2 | 2 | `promoted` |
| `cmb:002594:strategic-expansionist:dm-i-launch:2026-12-10:v1` | 1 | 0.72 | 3 | True | 2 | 2 | `promoted` |
| `cmb:002594:strategic-expansionist:early-automobile-entry:2026-12-10:v1` | 1 | 0.72 | 3 | True | 1 | 1 | `promoted` |
| `cmb:002594:strategic-expansionist:early-electronics-vertical-integration:2026-12-10:v1` | 1 | 0.70 | 3 | True | 2 | 2 | `promoted` |
| `cmb:002594:strategic-expansionist:early-hybrid-launch:2026-12-10:v1` | 1 | 0.68 | 3 | True | 1 | 1 | `promoted` |
| `cmb:002594:strategic-expansionist:export-growth:2026-12-10:v1` | 1 | 0.75 | 3 | True | 1 | 1 | `promoted` |
| `cmb:002594:strategic-expansionist:overseas-expansion:2026-12-10:v1` | 1 | 0.80 | 3 | True | 1 | 1 | `promoted` |
| `cmb:002594:strategic-expansionist:r-d-investment:2026-12-10:v1` | 1 | 0.65 | 3 | True | 2 | 2 | `promoted` |
| `cmb:002594:strategic-expansionist:vertical-integration:2026-12-10:v1` | 1 | 0.85 | 3 | True | 4 | 4 | `promoted` |

**合计：** 19/19 promoted；所有决定记录 actor/理由/verification summary。

## 6. Governance Views：预计算，不让估值 agent 全量重读 CMB

### 6.1 Coverage

- view：`view:002594:coverage:all:2026-12-10:v1`，sample_size=19，low_sample=False
- payload：`{"total": 19, "by_driver": {"driver_auto_gross_margin": 2, "driver_capex_pct_revenue": 1, "driver_dio": 1, "driver_dividend_payout": 1, "driver_volume_growth": 2, "unmapped": 12}, "by_status": {"shared": 19}, "by_role": {"role:financial-conservative:v1": 3, "role:governance-skeptic:v1": 3, "role:macro-cycle-analyst:v1": 4, "role:strategic-expansionist:v1": 9}, "cmb_ids": ["cmb:002594:financial-conservative:capex-expansion:2026-12-10:v1", "cmb:002594:financial-conservative:inventory-build:2026-12-10:v1", "cmb:002594:financial-conservative:margin-pressure:2026-12-10:v1", "cmb:002594:governance-skeptic:share-dilution:2026-12-10:v1", "cmb:002594:governance-skeptic:share-split:2026-12-10:v1", "cmb:002594:governance-skeptic:shareholder-returns:2026-12-10:v1", "cmb:002594:macro-cycle-analyst:industry-price-war:2026-12-10:v1", "cmb:002594:macro-cycle-analyst:macro-cycle-sensitivity:2026-12-10:v1", "cmb:002594:macro-cycle-analyst:macro-policy-support:2026-12-10:v1", "cmb:002594:macro-cycle-analyst:overseas-cycle-hedge:2026-12-10:v1", "cmb:002594:strategic-expansionist:blade-battery-launch:2026-12-10:v1", "cmb:002594:strategic-expansionist:dm-i-launch:2026-12-10:v1", "cmb:002594:strategic-expansionist:early-automobile-entry:2026-12-10:v1", "cmb:002594:strategic-expansionist:early-electronics-vertical-integration:2026-12-10:v1", "cmb:002594:strategic-expansionist:early-hybrid-launch:2026-12-10:v1", "cmb:002594:strategic-expansionist:export-growth:2026-12-10:v1", "cmb:002594:strategic-expansionist:overseas-expansion:2026-12-10:v1", "cmb:002594:strategic-expansionist:r-d-investment:2026-12-10:v1", "cmb:002594:strategic-expansionist:vertical-integration:2026-12-10:v1"]}`

### 6.2 Driver-conditional

- view：`view:002594:driver-conditional:driver-auto-gross-margin:2026-12-10:v1`
- condition：`{"metric": "driver_auto_gross_margin", "op": ">=", "threshold": 15.0}`
- response_driver：`driver_auto_gross_margin`
- n=3，low_sample=True，note=n=3 < min_sample=5; qualitative range only
- median=22.31，range=[20.49, 23.02]
- inputs：`["cmb:002594:strategic-expansionist:vertical-integration:2026-12-10:v1", "metric:historical:driver_auto_gross_margin:FY2022", "metric:historical:driver_auto_gross_margin:FY2023", "metric:historical:driver_auto_gross_margin:FY2024"]`
- observations：

| period | value | response |
|---|---:|---:|
| FY2022 | 20.3852 | 23.0200 |
| FY2023 | 23.0200 | 22.3100 |
| FY2024 | 22.3100 | 20.4900 |

### 6.3 Conflict index

- 真实集：`view:002594:conflict-index:all:2026-12-10:v1`，n=0，payload=`{"count": 0, "counts_by_status": {}, "drivers": [], "conflicts": []}`
- canary：n=1，见第 4 节。

## 7. Valuation Agent：条件化假设与字段级消费

- driver：`driver_auto_gross_margin`；condition_driver：`driver_auto_gross_margin`；period：`FY2027E`
- view：`view:002594:driver-conditional:driver-auto-gross-margin:2026-12-10:v1`；coverage_count=2；conflicts=[]
- values：`{"bear": 20.49, "base": 22.31, "bull": 23.02}`

| scenario | value | confidence | sample | low_sample | falsifier | cited CMBs |
|---|---:|---|---:|---|---|---|
| bear | 20.4900 | low | 3 | True | gross_margin crosses 15 within 4Q | `["cmb:002594:strategic-expansionist:vertical-integration:2026-12-10:v1"]` |
| base | 22.3100 | low | 3 | True | gross_margin crosses 15 within 4Q | `["cmb:002594:strategic-expansionist:vertical-integration:2026-12-10:v1"]` |
| bull | 23.0200 | low | 3 | True | gross_margin crosses 15 within 4Q | `["cmb:002594:strategic-expansionist:vertical-integration:2026-12-10:v1"]` |

### 7.1 字段级消费记录

| object | status | scenario | assigned_value | confidence | resulting_assumption |
|---|---|---|---:|---|---|
| `consume:proposal-driver-auto-gross-margin-fy2027e-bear:view-002594-driver-conditional-driver-auto-gross-margin-2026-12-10-v1:v1` | draft | bear | 20.49 | low | `-` |
| `consume:proposal-driver-auto-gross-margin-fy2027e-base:view-002594-driver-conditional-driver-auto-gross-margin-2026-12-10-v1:v1` | draft | base | 22.31 | low | `-` |
| `consume:proposal-driver-auto-gross-margin-fy2027e-bull:view-002594-driver-conditional-driver-auto-gross-margin-2026-12-10-v1:v1` | draft | bull | 23.02 | low | `-` |
| `consume:bear-v2-driver-driver-auto-gross-margin-fy2027e:view-002594-driver-conditional-driver-auto-gross-margin-2026-12-10-v1:v1` | accepted | bear | 20.49 | low | `assumption:bear:v2:driver:driver_auto_gross_margin:FY2027E` |
| `consume:base-v3-driver-driver-auto-gross-margin-fy2027e:view-002594-driver-conditional-driver-auto-gross-margin-2026-12-10-v1:v1` | accepted | base | 22.31 | low | `assumption:base:v3:driver:driver_auto_gross_margin:FY2027E` |
| `consume:bull-v2-driver-driver-auto-gross-margin-fy2027e:view-002594-driver-conditional-driver-auto-gross-margin-2026-12-10-v1:v1` | accepted | bull | 23.02 | low | `assumption:bull:v2:driver:driver_auto_gross_margin:FY2027E` |

### 7.2 Apply / approve / publish

- `bear`：scenario:bear:v1 → `scenario:bear:v2`；assumption `assumption:bear:v2:driver:driver_auto_gross_margin:FY2027E`；approved=True，published=True；FY2027E EPS=1.62, gross_margin=17.09%
- `base`：scenario:base:v2 → `scenario:base:v3`；assumption `assumption:base:v3:driver:driver_auto_gross_margin:FY2027E`；approved=True，published=True；FY2027E EPS=4.60, gross_margin=18.99%
- `bull`：scenario:bull:v1 → `scenario:bull:v2`；assumption `assumption:bull:v2:driver:driver_auto_gross_margin:FY2027E`；approved=True，published=True；FY2027E EPS=6.57, gross_margin=19.75%

审计链：`Valuation → Assumption → ConsumptionRecord → View/CMB → Document/Filing`。

## 8. Archive / PGlite

- archive counts：`{"documents": 14, "roles": 5, "cmbs": 19, "conflicts": 0, "views": 3, "consumptions": 6, "actions": 72, "objects": 6332, "links": 7569, "objects_added": 47, "links_added": 85, "cmbs_by_status": {"shared": 19}}`
- PGlite passed：True
- research present/passed：True / True
- research counts：`{"documents": 14, "roles": 5, "sessions": 0, "cmbs": 19, "views": 3, "conflicts": 0, "consumptions": 6, "actions": 72}`
- research failed：`None`

## 9. Agent 分工与关键决策

| Agent | 输入 | 输出 | 关键决策 |
|---|---|---|---|
| Source intake / registry | sources.yaml、本地快照 | 14 份文档、28 条共享证据 | 未注册来源不得引用；pending 不冒充可用 |
| 财务保守派 | 共享来源包、研究问题 | 3 条 CMB（capex expansion、inventory build、margin pressure） | 自报 confidence，不写他人分区 |
| 治理怀疑派 | 共享来源包、研究问题 | 3 条 CMB（share dilution、share split、shareholder returns） | 自报 confidence，不写他人分区 |
| 宏观与行业周期研究员 | 共享来源包、研究问题 | 4 条 CMB（industry price war、macro cycle sensitivity、macro policy support、overseas cycle hedge） | 自报 confidence，不写他人分区 |
| 战略扩张派 | 共享来源包、研究问题 | 9 条 CMB（DM-i launch、blade battery launch、early automobile entry、early electronics vertical integration、early hybrid launch、export growth、overseas expansion、r&d investment、vertical integration） | 自报 confidence，不写他人分区 |
| Evidence auditor | 28 条引文 | 28/28 L1 pass、17 supports + 11 partial、7 条 corroborated | 不判断事实真假；L2 启发式；L3 按独立根 |
| Conflict registrar | 19 条 CMB | 真实集 0 冲突；canary 1 条 scenario-split | 同 topic 不同 claim 才登记；不取均值 |
| Promotion gate | 核验摘要、人工批准 | 19/19 shared | 硬门控 L1/L2/独立根；人工可越过社交阈值 |
| Governance views | 19 条 shared CMB、历史指标 | coverage / conflict_index / driver_conditional | n<5 不输出伪分位数 |
| Valuation agent | driver_conditional + conflict_index | 3 个 scenario 假设、6 条消费记录 | 条件化、字段级采信、falsifier、可回溯 |
| Archive / PGlite | 研究层 + ontology bundle | 14 docs/19 CMB/3 views/6 consumptions/72 actions | 归档后核心、replay、research 检查全通过 |

## 10. 边界

- 四位 persona 是 **SeededPersonaAgent**（确定性），不是 LLM 实时推理；LLMResearchAgent 是可选接口，本次未开启数据外发。
- L2 是启发式 judge，存在中文习语/否定误判风险；真实结论仍需人工复核或 LLM judge。
- 真实种子集没有同 topic 冲突；第 4 节的 conflict canary 是单独控制演示。
- driver_conditional n=3、low_sample=true，只给条件区间，不声称统计显著或因果。
- 12 条 CMB 仍为单源；本次展示的是治理流程，不是投资结论。

