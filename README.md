# fin_val_ontology

基于**公司官方公告和定期报告**的 A 股基本面分析系统。首个案例为比亚迪（002594.SZ）。

系统做三件事：

1. **官方数据 → 可审计的三表事实**：从巨潮资讯网下载年报/半年报/季报和月度产销快报，按坐标解析合并资产负债表、利润表、现金流量表，所有数字保留 PDF 页码、原始科目、原始单位和金额。
2. **单位经济模型**：整车、汽车分部、合并三个口径的单车收入/成本/毛利/利润/资本开支/D&A/营运资本；销量与价格的量价拆解；分部利润桥；代表性工厂回收期。
3. **三表模型**：FY2022–FY2025 历史三表规范化 + FY2026E–FY2030E 基准/悲观/乐观三情景联动预测。2026E 采用“9M 实际 + Q4 预测”拼接，债务作为融资平衡项，每个期间校验资产负债平衡和现金流勾稽。
4. **时滞项专题**：把“已经启动、尚未到账”的项目按物理时滞和合约时滞拆开——在建工程/存货/预付款/开发支出（现金已投入、未进损益）、应收账款/合同资产（收入已确认、现金未收）、合同负债/递延收益（现金已收到、收入未确认）、应付账款/保修/资本承诺/租赁/一年内到期债务（义务已发生、现金未付）。
5. **倍数估值与市场隐含观点**：A/H 股价、市值、P/E、P/B、EV/EBITDA、EV/EBIT、EV/Sales、P/OCF、股息率、PEG；用 P/B 反推隐含 ROE、用退出 P/E 反推预期回报，并分析 A/H 溢价、市场观点何时会错、应跟踪的指标。
6. **历史估值与事件研究**：2022H1-2026H2 每半年一次的 P/E/P/B 序列；财报、业绩预告、政策、利率、公司公告落地后的价格和倍数跳变，区分 EPS 修正与价格反应。
7. **事件驱动的市值桥**：市值 = 价格×股本 = TTM盈利×P/E；把事件日市值变化拆成价格效应/股本效应，以及盈利修正/估值重估，识别融资、拆股等“市值假动作”。
8. **制造业运营**：产量/销量/出口、存货与周转天数、汽车/电子分部毛利率、资本开支/FCF/ROIC、ROE 杜邦分解；只使用官方“总量、分部、月度、类别”数据，不伪造产能利用率或工厂级数据。

目前仍**不做 DCF**；估值层使用倍数法和市场隐含预期，历史估值用于判断当前倍数在样本中的位置。

本体论 / 事件 / 假设审计 demo 的完整演示脚本见 [docs/ontology/DEMO.md](docs/ontology/DEMO.md)。

## 快速开始

```bash
cd ~/work/fin_val_ontology

# 1. 下载/登记官方报告（联网一次；之后可离线）
python -m finval fetch --company 002594

# 2. 解析三表、附注和月度销量
python -m finval extract --company 002594

# 2b. 可选：刷新历史股价（历史估值/事件研究需要）
python -m finval fetch-prices --company 002594 --start 2021-12-01

# 3. 校验会计恒等式
python -m finval validate --company 002594

# 4. 历史指标和诊断
python -m finval analyze --company 002594

# 5. 单情景三表预测
python -m finval forecast --company 002594 --scenario base

# 6. 生成时滞项专题（可选；report 也会自动生成）
python -m finval lagged --company 002594

# 7. 生成估值与市场隐含观点（可选；report 也会自动生成）
python -m finval valuation --company 002594

# 8. 生成历史估值与事件研究（可选；report 也会自动生成）
python -m finval valuation-history --company 002594

# 8b. 生成离线交互式可视化仪表盘（Python + Plotly，单文件，无 CDN）
python -m finval dashboard --company 002594

# 8c. 导出本体迁移包（JSONL；供 Postgres schema 加载）
python -m finval ontology-migrate --company 002594

# 8d. 生成示例动作账本（UpdateAssumption / ApproveScenario / PublishValuation）
python -m finval ontology-action --demo

# 8e. 用本体包回答 5 个验收问题（q1..q5 或 all）
python -m finval ontology-query --question all

# 8f. 可选：在 PGlite（Postgres-compatible WASM）中执行 DDL、加载 JSONL、跑 SQL 验收
cd tools/ontology_pglite && npm install && node load_and_check.mjs && cd ../..

# 8g. 生成本体只读浏览器（静态 HTML，无 CDN/服务端）
python -m finval ontology-dashboard --company 002594

# 8h. 启动本地只读 JSON API（仅 127.0.0.1，无登录；demo/个人使用）
python -m finval ontology-serve --port 8001

# 9. 生成中文报告、Excel、CSV 和审计底稿
python -m finval report --company 002594
```

`dashboard` 生成一个**离线单文件网页**：Plotly 运行时、CJK 字体子集都内嵌，不依赖 CDN 或本地服务器，直接双击 `valuation_dashboard.html` 即可打开；页面包含半年度 P/E/P/B、事件 P/E 跳变、事件市值桥（价格/股本、盈利/估值）、P/B×ROE、制造业运营（产销/存货/毛利/资本开支/ROE）和结论，支持悬停、事件类型筛选、深浅色切换。

`ontology-migrate` 输出到 `data/ontology/002594/`，包含 objects/links/typed JSONL、`manifest.json`、`parity.json` 和 `MIGRATION.md`；当前导出 6,285 个对象、7,484 条链接、1,163 个指标值、66 个指标定义（含 28 个情景驱动指标）和 378 个 Assumption，30 项 parity 全部通过。事件指标和情景输出指标使用带 scope 的 Metric ID（`event:{event_key}` / `scenario:{scenario_id}`），TTM/权益指标通过 `DERIVED_FROM` 链接到具体 Fact。`ontology-action --demo` 会生成审计动作账本 `data/ontology/002594/actions/`（新的 Scenario v2、126 个新 Assumption、3 条动作日志，并为 v2 生成和发布估值快照）；`ontology-query --question q5` 可查看“谁在何时把 FY2027 汽车毛利率从 21.5% 改到 22.5%、影响多少”。`tools/ontology_pglite/` 会在 PGlite 里执行 `schema.sql`、加载基础包和动作账本（合并后 6,413 个对象、7,741 条链接、4 个 Scenario、4 个 Valuation），并运行 SQL 函数与 32 项检查；结果写入 `pglite_check.json`。`ontology-dashboard` 生成 `data/ontology/002594/ontology_dashboard.html`：内嵌 JSON，包含 5 个验收问题、51 个事件筛选/详情、504 条情景假设、3 条动作审计和 PGlite 检查，可直接双击打开，也可通过本地 HTTP 服务访问。`ontology-serve` 在 `127.0.0.1` 上提供只读 JSON API：`/api/summary`、`/api/acceptance?question=q1..q5`、`/api/events`、`/api/assumptions`、`/api/actions`、`/api/ttm`、`/api/valuation`、`/api/scenarios/<id>/rollforward`、`/api/objects/<id>`、`/api/search`、`/api/lineage/<metric_id>`、`/api/checks`；根路径 `/` 直接返回仪表盘。无登录、仅本机监听，不要把端口暴露到局域网或公网。

输出在 `output/002594/<run_id>/`：

- `report_zh.html`：自包含中文报告（图片以 base64 内嵌，无外部请求）
- `report_zh.md`：Markdown 版本
- `lagged_pipeline_zh.html` / `.md`：已启动、尚未到账的时滞项专题
- `lagged_items.csv`、`lagged_cip.csv`、`lagged_liquidity.csv`：时滞项明细
- `valuation_zh.html` / `.md`：估值水平与市场隐含观点专题
- `valuation_history_zh.html` / `.md`：历史估值与事件驱动倍数跳变专题
- `valuation_dashboard.html`：离线交互式仪表盘（Plotly 运行时和 CJK 字体子集内嵌，无 CDN）
- `valuation_history_semi.csv`、`valuation_history_quarterly.csv`、`valuation_history_events.csv`、`valuation_history_event_summary.csv`：半年度估值、季度 TTM、事件明细与汇总
- `event_market_cap.csv`、`event_market_cap_summary.csv`：事件日市值变化、价格/股本效应、盈利/估值拆解
- `manufacturing_zh.html` / `.md`：制造业运营专题（产量/销量、存货、分部毛利、资本开支、ROE）
- `manufacturing_volumes.csv`、`manufacturing_inventory.csv`、`manufacturing_segments.csv`、`manufacturing_capex.csv`、`manufacturing_roe.csv`：制造业运营明细
- `valuation_multiples.csv`、`valuation_implied.csv`、`valuation_scenarios.csv`、`valuation_expected_returns.csv`：估值明细
- `model.xlsx`：历史三表、单位经济、月度销量、三情景预测、估值、市值事件、制造业运营、诊断、审计
- `metrics_history.csv`、`unit_economics.csv`、`monthly_sales.csv`
- `forecast_{base,bear,bull}_{is,bs,cf,checks}.csv`
- `audit.json`：运行配置、诊断、预测校验、数据来源清单
- `charts/`：PNG 图表

## 数据来源

财务数据来自巨潮资讯网（cninfo）官方披露：

- 年报：FY2022、FY2023、FY2024、FY2025（含 FY2021/FY2022 比较列，用于 TTM）。
- 半年报：2022H1、2023H1、2024H1、2025H1、2026H1。
- 一季报：2022Q1、2023Q1、2024Q1、2025Q1、2026Q1。
- 三季报：2022Q3、2023Q3、2024Q3、2025Q3、2026Q3。
- 月度产销快报：2024-11 至 2026-10（24 份）。
- 业绩预告、H 股配售、拆股、美国国防部名单等临时公告：用于事件研究，来源见 `config/events/002594_events.yaml`。

`data/catalog/002594_filings.json` 记录每份 PDF 的 URL、公告日、SHA-256、字节数、报告期和本地路径。`data/extracted/002594/facts.csv` 是长表事实库（约 4,513 条），每条含 `source_url`、`pdf_page`、`label_raw`、`unit_original` 和 `value_kyuan`。`data/extracted/002594/lagged_notes.json` 保存时滞项附注抽取结果。

历史估值还使用：

- `data/market/002594_prices_unadjusted.csv`：东方财富 A 股日线，不复权价用于市值，前复权价用于价格收益。
- `config/events/002594_events.yaml`：业绩预告、公司公告、政策/利率事件及其官方来源 URL。

## 关键口径

- **单位**：报表原始单位为千元（年报/半年报）或元（三季报、MD&A）；内部统一为千元，报告展示为亿元。
- **三表**：只解析合并报表，不解析母公司报表和权益变动表。
- **分部**：汽车分部收入包含整车、电池、零部件、售后等，不能把“分部收入/销量”当作整车 ASP；整车 ASP 只在年报的“新能源汽车整车及零部件”表中披露。
- **分部利润总额**：是调整后口径，不等于 EBIT；必须通过“汽车 + 电子 + 调整抵销 = 合并利润总额”桥接。
- **产能**：年报的“产能状况”在 FY2025 定义为报告期产量，不是实际产能；系统不做“产能利用率”伪指标，只用显式假设的代表性工厂模型。
- **成本性质**：公司不披露材料/人工/折旧拆分、电池成本/kWh、单车 BOM；单位成本只做到分部/每辆车层面，固定/可变拆分标注为估算。
- **现金流**：报表“期末现金及现金等价物”不等于资产负债表“货币资金”；两者差异为受限资金和应计利息，审计底稿保留调节。
- **重述与拆股**：FY2024 年报对 FY2023 保修费用重分类；FY2025 年报 2024 比较列标注经重述；EPS 因 3 倍拆股不可直接比较。
- **季度数据**：2026 半年报和三季报均未经审计。
- **事件窗口**：1/5/20 日事件指标的 `known_at` 取窗口结束日，而不是公告反应日；数据不足 5/20 个交易日时标记 `truncated_5d/truncated_20d`，不会把短窗口伪装成完整窗口。

## 系统结构

```
finval/
├── filings/          # 巨潮查询、PDF 下载、索引
├── extract/          # 坐标感知三表解析、附注、月度产销、校验
├── normalize/        # 统一数据对象、期间/口径映射
├── analysis/         # 历史指标、单位经济、诊断、历史估值/事件研究
├── model/            # 驱动假设、三表预测、平衡校验、敏感性
├── market/           # 历史股价抓取
├── report/           # 中文 Markdown/HTML、图表、Excel
└── llm/              # 预留：DeepSeek 假设编译器接口（不参与算术）
```

配置：

- `config/companies/002594.yaml`：报告页码映射、分部口径、月度销量配置
- `config/chart_of_accounts.yaml`：三表科目别名、符号、层级
- `config/scenarios/{base,bear,bull}.yaml`：三情景驱动假设
- `config/events/002594_events.yaml`：业绩预告、公司公告、政策/利率事件与来源

## 三表预测方法

- **2026E**：以 2026 三季报的 9M 实际利润表/现金流量表和 2026-09-30 资产负债表为起点，预测 Q4 单季；FY2026E = 9M 实际 + Q4E。
- **2027–2030E**：年度驱动假设（销量增速、ASP、分部毛利率、费用率、资本开支、营运资本天数、税、分红）。
- **平衡**：债务是有息负债的融资平衡项；现金由“经营 + 投资 + 筹资”现金流推导；每个期间校验 `资产 = 负债 + 权益` 和 `现金变动 = 期末 - 期初`。
- **简化**：交易性金融资产、其他流动资产、其他非流动资产、其他流动负债、其他非流动负债保持不变；未考虑股权融资、回购、永续债变动；分红在当年支付。报告和审计底稿明确披露这些简化。

## 测试

```bash
pytest -q
```

测试覆盖：

- 19 份定期报告的黄金值和会计恒等式
- 月度销量与年度/半年/三季度累计的交叉勾稽
- 单位经济口径、量价拆解、分部桥
- 三情景预测的资产负债平衡、现金流勾稽
- 历史估值 TTM、股本切换、拆股机械跳变、事件窗口
- 数据单位（千元/元）和重述口径

## 扩展到其他公司

1. 新建 `config/companies/<code>.yaml`，填写公司代码、巨潮 orgId、报告 URL、PDF 页码映射和附注页码。
2. 在 `config/chart_of_accounts.yaml` 补充该公司特有科目别名。
3. 运行 `fetch/extract/validate/analyze/report`。
4. 不同公司/年份的 PDF 版式可能需要微调页码和附注解析器；未映射科目会在审计报告中列出，不会静默丢弃。

## LLM 接口

`finval/llm/proposal.py` 提供预留接口：未来可由 DeepSeek 从 MD&A 提取量价、毛利率、费用等假设，附带原文引用和证伪条件；确定性引擎仍负责所有算术。当前版本不需要 LLM 即可完整运行。LLM/API Key 安全审计见 [docs/security/LLM_SECURITY.md](docs/security/LLM_SECURITY.md)。

## 免责声明

本项目和报告仅基于公开信息，不构成任何投资建议。预测情景是假设而非事实；实际结果可能因价格战、海外贸易政策、汇率、原材料价格、产能利用率和会计估计变化而显著不同。
