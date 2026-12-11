# 研究记忆层评估报告

- 公司：002594
- 生成时间：2026-12-11T12:16:09Z
- 存储：data/research/002594

## CMB

| 指标 | 值 |
|---|---:|
| 当前 CMB | 19 |
| 生效 CMB | 19 |
| 状态 | {'shared': 19} |
| 角色 | {'role:financial-conservative:v1': 3, 'role:governance-skeptic:v1': 3, 'role:macro-cycle-analyst:v1': 4, 'role:strategic-expansionist:v1': 9} |
| Driver | {'driver_auto_gross_margin': 2, 'driver_capex_pct_revenue': 1, 'driver_dio': 1, 'driver_dividend_payout': 1, 'driver_volume_growth': 2} |

## 证据

| 指标 | 值 |
|---|---:|
| 引文 | 28 |
| 一手引文 | 19 |
| 一手比例 | 67.9% |
| 核验级别 | {'L1': 28} |
| 内部引用闭环 | 0.0% |
| 派生 CMB | 0 |

## 证据核验

| 指标 | 值 |
|---|---:|
| 核验记录 | 28 |
| 已核验 CMB | 19 |
| L1 通过/失败 | 28 / 0 |
| L2 判定 | {'partially_supports': 11, 'supports': 17} |
| L2 矛盾 | 0 |
| 独立根分布 | {1: 12, 2: 6, 4: 1} |
| 佐证状态 | {'corroborated': 7, 'single_source': 12} |

## 治理

| 指标 | 值 |
|---|---:|
| 晋升 | {'total': 38, 'promoted': 19, 'rejected': 19, 'demoted': 0} |
| 冲突 | {'total': 0, 'by_status': {}, 'by_dimension': {}, 'scenario_splits': 0} |
| 视图 | {'total': 0, 'by_type': {}, 'low_sample': 0, 'invalidated': 0} |
| 消费记录 | {'total': 0, 'draft': 0, 'accepted': 0, 'rejected': 0, 'field_complete': 0, 'field_complete_rate': 0.0, 'basis_invalidated': 0} |
| 动作 | {'total': 85, 'by_type': {'PromoteCMB': 38, 'RecordCMB': 19, 'VerifyEvidence': 28}} |
| 联邦查询 | 0 |

## 消费质量

- accepted：0
- 字段完整率：0.0%
- 因来源撤回失效：0

## 边界

- 本报告是研究层运行指标，不是投资收益回测。
- 低样本视图不应被解读为统计显著。
- L2 支持性/L3 独立性核验已自动化，但 L2 当前以启发式为主；跨脚本/长引文需人工复核或 LLM judge。
