"""Rule-based fundamental diagnostics with explicit evidence."""
from __future__ import annotations

from typing import Any

import pandas as pd

from finval.analysis.historical import (
    metrics_table,
    profit_bridge,
    q3_bridge,
)
from finval.analysis.unit_economics import (
    monthly_volume_table,
    plant_payback,
    revenue_bridge,
    segment_bridge,
    unit_economics_table,
)
from finval.normalize.dataset import CompanyData


def bn(value: float | None) -> str:
    if value is None or pd.isna(value):
        return "n/a"
    return f"{value / 100_000:,.1f}"


def pct(value: float | None) -> str:
    if value is None or pd.isna(value):
        return "n/a"
    return f"{value * 100:,.1f}%"


def pct_pp(value: float | None) -> str:
    if value is None or pd.isna(value):
        return "n/a"
    return f"{value * 100:+.1f}pp"


def _metric(m: pd.DataFrame, period: str, key: str) -> float | None:
    row = m[m["period"] == period]
    if row.empty:
        return None
    value = row.iloc[0][key]
    return None if pd.isna(value) else float(value)


def _bridge_item(bridge: pd.DataFrame, key: str) -> dict[str, float]:
    row = bridge[bridge["key"] == key]
    if row.empty:
        return {"current": 0.0, "prior": 0.0, "delta": 0.0}
    r = row.iloc[0]
    return {
        "current": float(r["current"]),
        "prior": float(r["prior"]),
        "delta": float(r["delta"]),
    }


def build_diagnostics(ds: CompanyData) -> list[dict[str, Any]]:
    m = metrics_table(ds)
    u = unit_economics_table(ds).set_index("period")
    b9 = profit_bridge(ds, "9M_2026", "9M_2025")
    bh1 = profit_bridge(ds, "H1_2026", "H1_2025")
    bq3 = q3_bridge(ds)
    h1_rev = revenue_bridge(ds, "H1_2026", "H1_2025")
    seg = segment_bridge(ds, "FY2025")
    plant = plant_payback(ds)
    monthly = monthly_volume_table(ds)
    last = monthly.iloc[-1] if not monthly.empty else None

    out: list[dict[str, Any]] = []

    def add(
        code: str,
        severity: str,
        category: str,
        title: str,
        detail: str,
        evidence: list[str] | None = None,
    ) -> None:
        out.append(
            {
                "code": code,
                "severity": severity,
                "category": category,
                "title": title,
                "detail": detail,
                "evidence": evidence or [],
            }
        )

    # 1. H1 volume/price mix
    add(
        "h1_volume_price",
        "info",
        "单位经济",
        "2026H1 量价背离：销量 -15.7%，汽车分部收入/辆 +8.0%",
        (
            f"2026H1 销量 {h1_rev.get('volume_current', 0):,.0f} 辆，同比 "
            f"{pct(h1_rev.get('volume_growth'))}；汽车分部收入/辆 "
            f"{h1_rev.get('revenue_per_vehicle_current', 0):,.1f} 千元，"
            f"上年同期 {h1_rev.get('revenue_per_vehicle_prior', 0):,.1f} 千元。"
            f"收入同比 {bn(h1_rev.get('revenue_change'))} 亿元中，销量效应 "
            f"{bn(h1_rev.get('volume_effect'))} 亿元、价格/结构效应 "
            f"{bn(h1_rev.get('price_mix_effect'))} 亿元。汽车分部毛利率 "
            f"{pct(_metric(m, 'H1_2026', 'auto_gross_margin'))}，同比 "
            f"{pct_pp(_metric(m, 'H1_2026', 'auto_gross_margin') - _metric(m, 'H1_2025', 'auto_gross_margin') if _metric(m, 'H1_2025', 'auto_gross_margin') is not None else None)}；"
            f"境外收入占比 {pct(_metric(m, 'H1_2026', 'overseas_share'))}。"
        ),
        ["2026H1 合并利润表", "2026H1 汽车分部收入/成本", "2026年6月产销快报"],
    )

    # 2. Q3 inflection
    q3_rev = _bridge_item(bq3, "revenue")
    q3_gross = _bridge_item(bq3, "gross_profit")
    q3_rnd = _bridge_item(bq3, "rnd_expenses")
    q3_fin = _bridge_item(bq3, "financial_expenses")
    q3_parent = _bridge_item(bq3, "net_profit_parent")
    add(
        "q3_inflection",
        "watch",
        "经营趋势",
        "Q3 拐点：量升价跌，利润改善主要来自毛利与费用，而非单价",
        (
            f"Q3 单季销量 {ds.volume_quarter('Q3_2026'):,.0f} 辆，同比 "
            f"+{ds.volume_quarter('Q3_2026') / ds.volume_quarter('Q3_2025') - 1:.1%}；"
            f"营业收入 {bn(q3_rev['current'])} 亿元（同比 +{pct(q3_rev['current'] / q3_rev['prior'] - 1)}），"
            f"归母净利 {bn(q3_parent['current'])} 亿元（同比 +{pct(q3_parent['current'] / q3_parent['prior'] - 1)}）。"
            f"毛利同比 +{bn(q3_gross['delta'])} 亿元；财务费用增加 {bn(q3_fin['delta'])} 亿元、"
            f"研发费用减少 {bn(-q3_rnd['delta'])} 亿元。"
            f"收入/辆同比下降约 4.3%，说明 Q3 是销量驱动、单价/结构回落，与 H1 相反。"
        ),
        ["2026 三季报", "2026H1 合并利润表", "2025 三季报比较列"],
    )

    # 3. 9M profit bridge
    gp = _bridge_item(b9, "gross_profit")
    rnd = _bridge_item(b9, "rnd_expenses")
    fin = _bridge_item(b9, "financial_expenses")
    inv = _bridge_item(b9, "investment_income")
    imp = _bridge_item(b9, "asset_impairment_loss")
    crd = _bridge_item(b9, "credit_impairment_loss")
    npp = _bridge_item(b9, "net_profit_parent")
    add(
        "9m_bridge",
        "watch",
        "利润质量",
        "9M 归母净利 -4.2%：毛利改善被财务费用、投资收益和减值抵消",
        (
            f"9M 归母净利 {bn(npp['current'])} 亿元，同比 {bn(npp['delta'])} 亿元。"
            f"毛利 +{bn(gp['delta'])} 亿元、研发费用减少 {bn(-rnd['delta'])} 亿元，"
            f"但财务费用增加 {bn(fin['delta'])} 亿元（由 {bn(fin['prior'])} 转为 {bn(fin['current'])}）、"
            f"投资收益 {bn(inv['delta'])} 亿元、资产减值 {bn(imp['delta'])} 亿元、"
            f"信用减值 {bn(crd['delta'])} 亿元。研发费用下降和财务费用中的汇兑/利息因素是可持续性的关键问号。"
        ),
        ["2026 三季报 9M 利润表", "2025 三季报比较列"],
    )

    # 4. Working capital
    inv26 = ds.value_or_zero("9M_2026", "bs", "inventory")
    inv25 = ds.value_or_zero("FY2025", "bs", "inventory")
    cl26 = ds.value_or_zero("9M_2026", "bs", "contract_liabilities")
    cl25 = ds.value_or_zero("FY2025", "bs", "contract_liabilities")
    np26 = ds.value_or_zero("9M_2026", "bs", "notes_payable")
    np25 = ds.value_or_zero("FY2025", "bs", "notes_payable")
    add(
        "working_capital",
        "risk",
        "营运资本",
        "存货、应付票据和合同负债同步膨胀，现金转换周期转正",
        (
            f"2026-09-30 存货 {bn(inv26)} 亿元，较年初 +{inv26 / inv25 - 1:.1%}；"
            f"合同负债 {bn(cl26)} 亿元（+{cl26 / cl25 - 1:.1%}）、应付票据 {bn(np26)} 亿元"
            f"（+{np26 / np25 - 1:.1%}）。9M DIO {_metric(m, '9M_2026', 'dio'):.1f} 天，"
            f"较 FY2025 的 {_metric(m, 'FY2025', 'dio'):.1f} 天大幅上升；CCC "
            f"{_metric(m, '9M_2026', 'ccc'):.1f} 天，FY2025 为 {_metric(m, 'FY2025', 'ccc'):.1f} 天。"
            f"需要区分海外备货/渠道扩张的正常占用与需求不足导致的库存积压。"
        ),
        ["2026-09-30 合并资产负债表", "FY2025 存货附注"],
    )

    # 5. Capex and CIP
    add(
        "capex",
        "watch",
        "资本开支",
        "资本开支仍高、在建工程 +64%，单位产能投资和回收期是核心变量",
        (
            f"9M 现金资本开支 {bn(_metric(m, '9M_2026', 'capex'))} 亿元，"
            f"较 9M2025 的 {bn(_metric(m, '9M_2025', 'capex'))} 亿元同比 "
            f"{_metric(m, '9M_2026', 'capex') / _metric(m, '9M_2025', 'capex') - 1:.1%}，"
            f"9M 资本开支/收入约 {pct(_metric(m, '9M_2026', 'capex_to_revenue'))}（未年化）。"
            f"在建工程 {bn(ds.value_or_zero('9M_2026', 'bs', 'construction_in_progress'))} 亿元，"
            f"较年初 +{ds.value_or_zero('9M_2026', 'bs', 'construction_in_progress') / ds.value_or_zero('FY2025', 'bs', 'construction_in_progress') - 1:.1%}。"
            f"FY2025 汽车分部资本开支/产量约 {plant.get('capex_per_unit_capacity', 0) * 1000:,.0f} 元/辆；"
            f"代表性 20 万辆工厂在 80% 利用率下，按 PBT+D&A 的税后现金利润回收期约 "
            f"{plant.get('payback_cash_profit', 0):.1f} 年（毛利率口径约 {plant.get('payback_gross_profit', 0):.1f} 年）。"
        ),
        ["2026 三季报 现金流量表", "FY2025 分部报告", "2026-09-30 合并资产负债表"],
    )

    # 6. Net debt swing
    add(
        "net_debt",
        "risk",
        "流动性与杠杆",
        "净现金转为净负债：9M 净有息负债约 339 亿元",
        (
            f"净有息负债（含租赁；FY2025 含超短融 50.3 亿元，9M 未单独披露超短融）从 FY2025 的 "
            f"{bn(_metric(m, 'FY2025', 'net_debt'))} 亿元（净现金）转为 2026H1 的 "
            f"{bn(_metric(m, 'H1_2026', 'net_debt'))} 亿元、9M 的 "
            f"{bn(_metric(m, '9M_2026', 'net_debt'))} 亿元。若计入永续债（其他权益工具 "
            f"{bn(ds.value_or_zero('9M_2026', 'bs', 'other_equity_instruments_equity'))} 亿元），"
            f"9M 净负债约 {bn(_metric(m, '9M_2026', 'net_debt_incl_perpetual'))} 亿元。"
            f"9M 财务费用 {bn(ds.value_or_zero('9M_2026', 'is', 'financial_expenses'))} 亿元，"
            f"上年同期为 {bn(ds.value_or_zero('9M_2025', 'is', 'financial_expenses'))} 亿元；"
            f"利息费用 {bn(ds.value_or_zero('9M_2026', 'is', 'interest_expense'))} 亿元、"
            f"利息收入 {bn(ds.value_or_zero('9M_2026', 'is', 'interest_income'))} 亿元，"
            f"其余主要是汇兑和手续费。"
        ),
        ["2026-09-30 合并资产负债表", "2026 三季报 9M 利润表"],
    )

    # 7. Warranty
    wq = ds.warranty("H1_2026").get("product_quality") or ds.warranty("H1_2026").get("total")
    add(
        "warranty",
        "watch",
        "会计质量",
        "保修计提上升：H1 产品质量保证余额 340 亿元，总口径年化收入占比 5.3%",
        (
            f"2026-06-30 产品质量保证余额 {bn(wq)} 亿元，较 2025 年末 "
            f"{bn(ds.warranty('FY2025').get('product_quality'))} 亿元增加 "
            f"{bn(wq - (ds.warranty('FY2025').get('product_quality') or 0))} 亿元；"
            f"按总预计负债/年化收入计算约 {pct(_metric(m, 'H1_2026', 'warranty_to_revenue'))}，"
            f"按产品质量保证口径约 {pct(wq / (_metric(m, 'H1_2026', 'revenue') * 365 / 181))}；"
            f"FY2025 总口径 {pct(_metric(m, 'FY2025', 'warranty_to_revenue'))}。"
            f"保修计提是未来现金成本，且不属于当期 FCFF 的非现金项目，需单独跟踪。"
        ),
        ["2026H1 预计负债附注", "FY2025 预计负债附注"],
    )

    # 8. Segment mix
    add(
        "segment_mix",
        "info",
        "业务结构",
        "汽车分部毛利率 22.3%，电子分部 5.0%：利润高度依赖汽车",
        (
            f"FY2025 汽车分部收入 {bn(seg.get('auto_revenue'))} 亿元、分部利润总额 "
            f"{bn(seg.get('auto_pbt'))} 亿元（利润率 {pct(seg.get('auto_margin'))}）；"
            f"电子分部收入 {bn(seg.get('electronics_revenue'))} 亿元、利润总额 "
            f"{bn(seg.get('electronics_pbt'))} 亿元（{pct(seg.get('electronics_margin'))}）。"
            f"2026H1 电子分部毛利率降至 {pct(_metric(m, 'H1_2026', 'electronics_gross_margin'))}"
            f"（同比 {pct_pp(_metric(m, 'H1_2026', 'electronics_gross_margin') - _metric(m, 'H1_2025', 'electronics_gross_margin'))}），"
            f"汽车分部毛利率 {pct(_metric(m, 'H1_2026', 'auto_gross_margin'))}。"
            f"分部利润总额需加回调整抵销项才能与合并利润总额勾稽，不能把分部利润率当成 EBIT 利润率。"
        ),
        ["FY2025 分部报告", "2026H1 分部报告"],
    )

    # 9. Overseas
    add(
        "overseas",
        "watch",
        "地区结构",
        "海外收入占比升至 52.6%，成为增长与毛利率的主要来源",
        (
            f"2026H1 境外收入 {bn(ds.value_or_zero('H1_2026', 'is', 'revenue') * _metric(m, 'H1_2026', 'overseas_share'))} 亿元，"
            f"同比 +{(ds.value_or_zero('H1_2026', 'is', 'revenue') * _metric(m, 'H1_2026', 'overseas_share')) / (ds.value_or_zero('H1_2025', 'is', 'revenue') * _metric(m, 'H1_2025', 'overseas_share')) - 1:.1%}；"
            f"中国收入同比 -30.7%。海外毛利率 {pct((ds.segment_margins('H1_2026').get('overseas') or {}).get('gross_margin'))}，"
            f"高于国内的 {pct((ds.segment_margins('H1_2026').get('china') or {}).get('gross_margin'))}。"
            f"2026 年 6 月出口 17.5 万辆、占当月销量 43.5%；10 月出口 17.0 万辆、占 34.7%，出口占比边际回落。"
            f"关税、汇率和本地化生产是后续变量。"
        ),
        ["2026H1 营业收入构成", "2026年6月/10月产销快报"],
    )

    # 10. R&D
    add(
        "rnd",
        "watch",
        "费用与创新",
        "研发费用下降 17%，需区分效率提升与为保利润而收缩",
        (
            f"9M 研发费用 {bn(ds.value_or_zero('9M_2026', 'is', 'rnd_expenses'))} 亿元，同比 "
            f"{pct(ds.value_or_zero('9M_2026', 'is', 'rnd_expenses') / ds.value_or_zero('9M_2025', 'is', 'rnd_expenses') - 1)}；"
            f"研发费用率 {pct(_metric(m, '9M_2026', 'rnd_ratio'))}，上年同期 "
            f"{pct(_metric(m, '9M_2025', 'rnd_ratio'))}。FY2025 研发投入 634.4 亿元（占收入 7.89%），"
            f"资本化 54.6 亿元（资本化率 8.61%），研发人员 127,665 人。"
            f"研发是比亚迪产品周期和成本优势的基础，费用收缩的持续性需要跟踪。"
        ),
        ["2026 三季报 9M 利润表", "FY2025 研发投入表"],
    )

    # 11. Cash quality
    add(
        "cash_quality",
        "info",
        "现金流",
        "经营现金流 +33.4%，但主要由应付项目和合同负债贡献",
        (
            f"9M 经营现金流 {bn(_metric(m, '9M_2026', 'ocf'))} 亿元，同比 "
            f"{pct(_metric(m, '9M_2026', 'ocf') / _metric(m, '9M_2025', 'ocf') - 1)}；"
            f"OCF/归母净利 {_metric(m, '9M_2026', 'ocf_to_net_profit'):.2f}x。"
            f"销售商品/提供劳务收到的现金 {bn(ds.value_or_zero('9M_2026', 'cf', 'cash_from_sales'))} 亿元，"
            f"为营业收入的 {ds.value_or_zero('9M_2026', 'cf', 'cash_from_sales') / ds.value_or_zero('9M_2026', 'is', 'revenue'):.2f}x。"
            f"同期存货增加、应付票据和合同负债大幅上升，经营现金流改善部分来自营运资本占用，"
            f"不能简单等同于盈利质量提升。"
        ),
        ["2026 三季报 现金流量表", "2026-09-30 合并资产负债表"],
    )

    # 12. ROIC
    add(
        "roic",
        "watch",
        "资本回报",
        "ROIC（不含净现金）从 19.7% 降至 9.7%，9M 年化约 8.1%",
        (
            f"FY2025 ROIC（NOPAT/（权益+有息负债-现金））{pct(_metric(m, 'FY2025', 'roic'))}，"
            f"不含净现金口径 {pct(_metric(m, 'FY2025', 'roic_ex_cash'))}；FY2024 不含净现金口径 "
            f"{pct(_metric(m, 'FY2024', 'roic_ex_cash'))}。9M2026 年化不含净现金口径 "
            f"{pct(_metric(m, '9M_2026', 'roic_ex_cash'))}。净现金/净负债会显著扭曲 ROIC，"
            f"报告同时展示两个口径；资本开支上升、回报下降是估值的关键约束。"
        ),
        ["FY2024/FY2025 合并报表", "2026 三季报"],
    )

    # 13. Customer concentration
    add(
        "customers",
        "info",
        "客户结构",
        "前五大客户占收入 18.1%，单一最大客户 12.5%",
        "FY2025 前五名客户合计销售 1,456.5 亿元，占年度销售总额 18.12%；"
        "第一大客户 1,007.4 亿元，占 12.53%。客户集中度中等，但单一客户依赖度不低。",
        ["FY2025 主要销售客户情况"],
    )

    # 14. Accounting/restatement flags
    add(
        "accounting_flags",
        "info",
        "会计与可比性",
        "保修费用重分类、拆股和季度未审计影响同比可比性",
        "FY2024 年报将保修费用从销售费用重分类至营业成本（FY2023 营业成本 +98.4 亿元、销售费用 -98.4 亿元）；"
        "FY2025 年报的 2024 比较列标注经重述，EPS 因 3 倍拆股不可直接比较；"
        "2026 半年报和三季报均未经审计。跨期比较应以重述后口径为准。",
        ["FY2024 年报附注", "FY2025 年报", "2026 半年报/三季报"],
    )

    return out
