# BYD 估值 + 事件本体迁移包

- 生成时间：2026-12-02T03:32:29Z
- 公司：002594
- Schema 版本：0.2.0；指标注册表：v2；情景驱动注册表：v1
- Parity：通过
- 对象：6,285；链接：7,484；指标定义：66

## 对象计数

| 对象类型 | 数量 |
|---|---:|
| Assumption | 378 |
| Company | 1 |
| Event | 51 |
| Fact | 4,513 |
| Filing | 43 |
| Metric | 1,289 |
| Scenario | 3 |
| Security | 2 |
| Segment | 2 |
| Valuation | 3 |

## 链接计数

| 链接类型 | 数量 |
|---|---:|
| AFFECTS | 102 |
| ASSUMES | 378 |
| DERIVED_FROM | 1,368 |
| HAS_IMPACT | 714 |
| HAS_SECURITY | 2 |
| HAS_SEGMENT | 2 |
| SOURCED_FROM | 4,513 |
| TARGETS | 378 |
| USES | 27 |

## 文件

| 文件 | 行数 |
|---|---:|
| objects.jsonl | 6,285 |
| links.jsonl | 7,484 |
| metric_definitions.jsonl | 66 |
| companies.jsonl | 1 |
| securities.jsonl | 2 |
| segments.jsonl | 2 |
| filings.jsonl | 43 |
| facts.jsonl | 4,513 |
| metric_values.jsonl | 1,163 |
| events.jsonl | 51 |
| scenarios.jsonl | 3 |
| valuations.jsonl | 3 |
| assumptions.jsonl | 378 |

## 映射规则

- `Company`、`Security`、`Segment`：来自公司配置、行情快照和公司目录。
- `Filing`：来自 `data/catalog/002594_filings.json`，共 43 份（含月度产销快报）。
- `Fact`：来自 `facts.csv`，共 4,513 条；保留原始单位、页码、PDF 哈希、原始标签和行文本；
  `value × unit_multiplier` 统一到千元，并与 `value_kyuan` 做 4,513 条 parity。
- `Event`：来自估值事件研究，中文类型映射为 earnings/guidance/policy/rate/corporate；
  来源 URL 与 filing 目录匹配时写入 `source_filing_id`。
- `Metric`：来自指标注册表和历史估值/事件结果；半年度历史 9 个时点用收盘价，
  当前时点用行情快照；事件时点用事件后价格。百分比指标存百分点（21.26 表示 21.26%）。
- 双时间轴：价格/股本类指标 `known_at = as_of`；财务类指标若对应 filing 公告日晚于
  `as_of`，`known_at` 取公告日，避免把 H1 财报的 TTM 利润回填到 6 月 30 日。
- `Scenario`：base/bear/bull 三套 YAML 驱动完整保存在 `Scenario.drivers` 和 typed `scenario.drivers`。
- `Valuation`：三个情景各一个当前快照；`pe` 为 A 股价格 / FY2027E EPS，
  `implied_roe` 和 `expected_return` 为小数。

## 暂缓项

- `Assumption` 对象：三套情景的 driver 已拆成一等 Assumption，目标为 driver Metric；
  更新动作会在 `actions/` 生成新的 Scenario 版本和完整假设集。
- 情景输出指标（scenario_revenue / scenario_net_profit_parent 等）暂存在 valuation.inputs，
  因为现有 `metric:{key}:{as_of}:v1` ID 不包含 scenario 维度。
- TTM 指标到 Fact 的逐项血缘暂未展开；当前使用 Metric → Metric 的依赖图。
- 政策/利率事件的 `effective_date` 暂等于事件 `date`；事件配置尚未维护单独生效日。
- 验收问题 5 需要加载 `actions/action_log.jsonl`；示例动作由 `ontology-action --demo` 生成。

## 加载顺序建议

1. `schema.sql` 中的词表和表结构；
2. `objects.jsonl` → `ontology_object` / `ontology_object_version`；
3. `companies.jsonl`、`securities.jsonl`、`segments.jsonl`、`filings.jsonl`、`facts.jsonl`；
4. `metric_definitions.jsonl` → `metric_values.jsonl`；
5. `events.jsonl`、`scenarios.jsonl`、`valuations.jsonl`；
6. `links.jsonl`；
7. `assumptions.jsonl`（378 条情景驱动假设）。

加载提示：`objects.jsonl` 每行同时含身份字段和版本字段，需拆分到 `ontology_object`
与 `ontology_object_version`；`depends_on_metrics`/`inputs` 为 JSON 数组，需转换为
Postgres `text[]`；`properties`/`drivers`/`inputs` 写入 `jsonb`。

## Parity

全部检查通过。
