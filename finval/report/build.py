"""Build the Chinese report, Excel workbook, CSVs and audit appendix."""
from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from finval.analysis.diagnostics import build_diagnostics
from finval.analysis.valuation import build_valuation
from finval.analysis.valuation_history import build_valuation_history
from finval.analysis.event_market_cap import build_event_market_cap
from finval.analysis.manufacturing import build_manufacturing_analysis
from finval.analysis.lagged import (
    build_lagged_analysis,
    cip_table,
    items_table,
    liquidity_table,
)
from finval.analysis.historical import (
    metrics_table,
    profit_bridge,
    q3_bridge,
)
from finval.analysis.unit_economics import (
    monthly_volume_table,
    payback_sensitivity,
    plant_payback,
    revenue_bridge,
    segment_bridge,
    unit_economics_table,
)
from finval.config import load_chart_of_accounts, load_company, normalize_label
from finval.filings.catalog import load_catalog
from finval.model.forecast import forecast_scenario, forecast_tables, load_scenario, sensitivity_grid
from finval.normalize.dataset import CompanyData, load_dataset
from finval.paths import OUTPUT_DIR, extracted_dir
from finval.report.charts import build_all_charts

HISTORY_PERIODS = [
    "FY2022",
    "FY2023",
    "FY2024",
    "FY2025",
    "H1_2025",
    "H1_2026",
    "9M_2025",
    "9M_2026",
]
REPORT_PERIODS = ["FY2022", "FY2023", "FY2024", "FY2025", "H1_2025", "H1_2026", "9M_2025", "9M_2026"]


def now_run_id() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y%m%dT%H%M%S")


def fmt_bn(value: float | None, digits: int = 1) -> str:
    if value is None or pd.isna(value):
        return "n/a"
    return f"{value / 1e5:,.{digits}f}"


def fmt_pct(value: float | None, digits: int = 1) -> str:
    if value is None or pd.isna(value):
        return "n/a"
    return f"{value * 100:,.{digits}f}%"


def fmt_pp(value: float | None, digits: int = 1) -> str:
    if value is None or pd.isna(value):
        return "n/a"
    return f"{value * 100:+.{digits}f}pp"


def md_table(df: pd.DataFrame, *, index: bool = False) -> str:
    return df.to_markdown(index=index, floatfmt=".2f")


def account_labels(statement: str) -> tuple[dict[str, str], list[str]]:
    chart = load_chart_of_accounts()
    labels: dict[str, str] = {}
    order: list[str] = []
    for item in chart["statements"][statement]["accounts"]:
        key = item["key"]
        order.append(key)
        aliases = item.get("aliases") or [key]
        labels[key] = aliases[0]
    return labels, order


def wide_statement_df(ds: CompanyData, statement: str, periods: list[str]) -> pd.DataFrame:
    labels, order = account_labels(statement)
    rows = []
    for key in order:
        row = {"项目": labels.get(key, key), "key": key}
        has = False
        for p in periods:
            value = ds.value(p, statement, key)
            row[p] = None if value is None else value / 1e5
            has = has or value is not None
        if has:
            rows.append(row)
    return pd.DataFrame(rows)


def selected_history_table(ds: CompanyData) -> pd.DataFrame:
    m = metrics_table(ds)
    percent = {
        "收入增速", "毛利率", "经营利润率", "归母净利率", "销售费用率", "管理费用率",
        "研发费用率", "财务费用率", "ROE（年化）", "ROIC（净现金口径）",
        "ROIC（不含净现金）", "保修/年化收入", "境外收入占比",
    }
    days = {"存货天数", "应收天数", "应付天数", "现金转换周期"}
    money = {"营业收入（亿元）", "经营现金流（亿元）", "资本开支（亿元）", "自由现金流（亿元）", "净有息负债（亿元）"}
    multiple = {"OCF/归母净利"}
    wanted = [
        ("营业收入（亿元）", "revenue", lambda v: v / 1e5),
        ("收入增速", "revenue_growth", lambda v: v),
        ("毛利率", "gross_margin", lambda v: v),
        ("经营利润率", "operating_margin", lambda v: v),
        ("归母净利率", "parent_net_margin", lambda v: v),
        ("销售费用率", "selling_ratio", lambda v: v),
        ("管理费用率", "admin_ratio", lambda v: v),
        ("研发费用率", "rnd_ratio", lambda v: v),
        ("财务费用率", "financial_ratio", lambda v: v),
        ("ROE（年化）", "roe", lambda v: v),
        ("ROIC（净现金口径）", "roic", lambda v: v),
        ("ROIC（不含净现金）", "roic_ex_cash", lambda v: v),
        ("存货天数", "dio", lambda v: v),
        ("应收天数", "dso", lambda v: v),
        ("应付天数", "dpo", lambda v: v),
        ("现金转换周期", "ccc", lambda v: v),
        ("经营现金流（亿元）", "ocf", lambda v: v / 1e5),
        ("资本开支（亿元）", "capex", lambda v: v / 1e5),
        ("自由现金流（亿元）", "fcf", lambda v: v / 1e5),
        ("OCF/归母净利", "ocf_to_net_profit", lambda v: v),
        ("净有息负债（亿元）", "net_debt", lambda v: v / 1e5),
        ("保修/年化收入", "warranty_to_revenue", lambda v: v),
        ("境外收入占比", "overseas_share", lambda v: v),
    ]

    def fmt(label: str, value: float | None) -> str:
        if value is None or pd.isna(value):
            return "n/a"
        if label in percent:
            return f"{value * 100:.1f}%"
        if label in days:
            return f"{value:.1f}"
        if label in money:
            return f"{value:,.1f}"
        if label in multiple:
            return f"{value:.2f}x"
        return f"{value:.2f}"

    out = pd.DataFrame({"指标": [label for label, _, _ in wanted]})
    for p in REPORT_PERIODS:
        row = m[m["period"] == p]
        if row.empty:
            out[p] = "n/a"
            continue
        r = row.iloc[0]
        out[p] = [
            fmt(label, fn(r[key]) if key in r else None)
            for label, key, fn in wanted
        ]
    return out

def _pct_cols(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    out = df.copy()
    for col in cols:
        if col in out:
            out[col] = out[col].map(lambda v: None if pd.isna(v) else f"{v * 100:.1f}%")
    return out


def driver_table(scenarios: dict[str, dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for name in ("base", "bear", "bull"):
        sc = scenarios[name]
        q4 = sc["q4_2026"]
        y = sc["years"]["2027"]
        rows.append(
            {
                "情景": sc.get("label", name),
                "2026Q4 11-12月销量增速": fmt_pct(q4["nov_dec_volume_growth"]),
                "2026Q4 汽车分部收入/辆（千元）": f"{q4['auto_revenue_per_vehicle']:.1f}",
                "2026Q4 汽车毛利率": fmt_pct(q4["auto_gross_margin"]),
                "2027 销量增速": fmt_pct(y["volume_growth"]),
                "2027 ASP 增速": fmt_pct(y["asp_growth"]),
                "2027 汽车毛利率": fmt_pct(y["auto_gross_margin"]),
                "2027 电子毛利率": fmt_pct(y["electronics_gross_margin"]),
                "2027 资本开支/收入": fmt_pct(y["capex_pct_revenue"]),
                "2027 存货天数": f"{y['dio']:.0f}",
                "2027 应付天数": f"{y['dpo']:.0f}",
                "分红率": fmt_pct(y["dividend_payout"]),
            }
        )
    return pd.DataFrame(rows)


def forecast_summary_tables(results: dict[str, Any], ds: CompanyData) -> dict[str, pd.DataFrame]:
    out = {}
    for name in ("base", "bear", "bull"):
        tables = forecast_tables(results[name], ds)
        is_ = tables["is"].copy()
        bs = tables["bs"].copy()
        cf = tables["cf"].copy()
        checks = tables["checks"].copy()
        summary = is_[
            ["period", "revenue", "gross_margin", "operating_margin", "net_profit_parent", "capex", "capex_to_revenue"]
        ].copy()
        summary["revenue"] = summary["revenue"] / 1e5
        summary["net_profit_parent"] = summary["net_profit_parent"] / 1e5
        summary["capex"] = summary["capex"] / 1e5
        summary = summary.rename(
            columns={
                "period": "期间",
                "revenue": "营业收入（亿元）",
                "gross_margin": "毛利率",
                "operating_margin": "经营利润率",
                "net_profit_parent": "归母净利（亿元）",
                "capex": "资本开支（亿元）",
                "capex_to_revenue": "资本开支/收入",
            }
        )
        for col in ("毛利率", "经营利润率", "资本开支/收入"):
            summary[col] = summary[col].map(lambda v: None if pd.isna(v) else f"{v * 100:.1f}%")
        bs_summary = bs[
            ["period", "cash", "trading_assets", "inventory", "total_assets", "accounts_payable_notes", "contract_liabilities", "debt", "net_debt", "total_equity", "balance_delta"]
        ].copy()
        for col in bs_summary.columns:
            if col != "period":
                bs_summary[col] = bs_summary[col] / 1e5
        bs_summary = bs_summary.rename(
            columns={
                "period": "期间",
                "cash": "货币资金",
                "trading_assets": "交易性金融资产",
                "inventory": "存货",
                "total_assets": "总资产",
                "accounts_payable_notes": "应付账款+票据",
                "contract_liabilities": "合同负债",
                "debt": "有息负债",
                "net_debt": "净有息负债",
                "total_equity": "股东权益",
                "balance_delta": "平衡差",
            }
        )
        cf_summary = cf[
            ["period", "operating_cash_flow", "capex", "free_cash_flow", "net_change_in_cash", "cash_end"]
        ].copy()
        for col in cf_summary.columns:
            if col != "period":
                cf_summary[col] = cf_summary[col] / 1e5
        cf_summary = cf_summary.rename(
            columns={
                "period": "期间",
                "operating_cash_flow": "经营现金流",
                "capex": "资本开支",
                "free_cash_flow": "自由现金流",
                "net_change_in_cash": "现金净变动",
                "cash_end": "期末现金",
            }
        )
        out[name] = {
            "is": summary,
            "bs": bs_summary,
            "cf": cf_summary,
            "checks": checks,
            "tables": tables,
        }
    return out


def scenario_comparison(fsum: dict[str, Any], ds: CompanyData) -> pd.DataFrame:
    rows = []
    for name, label in (("base", "基准"), ("bear", "悲观"), ("bull", "乐观")):
        tables = fsum[name]["tables"]
        is_ = tables["is"].set_index("period")
        cf = tables["cf"].set_index("period")
        checks = tables["checks"].set_index("period")
        for p in ["FY2026E", "FY2027E", "FY2028E", "FY2029E", "FY2030E"]:
            rows.append(
                {
                    "情景": label,
                    "期间": p,
                    "营业收入（亿元）": is_.loc[p, "revenue"] / 1e5,
                    "归母净利（亿元）": is_.loc[p, "net_profit_parent"] / 1e5,
                    "自由现金流（亿元）": cf.loc[p, "free_cash_flow"] / 1e5,
                    "净有息负债（亿元）": checks.loc[p, "net_debt"] / 1e5,
                    "ROIC（不含净现金）": checks.loc[p, "roic_ex_cash"],
                }
            )
    df = pd.DataFrame(rows)
    df["ROIC（不含净现金）"] = df["ROIC（不含净现金）"].map(lambda v: None if pd.isna(v) else f"{v * 100:.1f}%")
    return df


def key_citation_rows(ds: CompanyData) -> pd.DataFrame:
    catalog = load_catalog(ds.code)
    title_by_doc = {r["doc_id"]: r["title"] for r in catalog["filings"].values()}
    wanted = [
        ("FY2025", "is", "revenue", "营业收入"),
        ("FY2025", "is", "net_profit_parent", "归母净利润"),
        ("FY2025", "bs", "total_assets", "总资产"),
        ("FY2025", "bs", "inventory", "存货"),
        ("FY2025", "cf", "operating_cash_flow", "经营现金流"),
        ("FY2025", "cf", "capex_cash", "资本开支"),
        ("H1_2026", "is", "revenue", "营业收入"),
        ("H1_2026", "is", "net_profit_parent", "归母净利润"),
        ("9M_2026", "is", "revenue", "营业收入"),
        ("9M_2026", "is", "net_profit_parent", "归母净利润"),
        ("9M_2026", "bs", "inventory", "存货"),
        ("9M_2026", "cf", "operating_cash_flow", "经营现金流"),
    ]
    rows = []
    for period, statement, key, label in wanted:
        sub = ds.facts[
            (ds.facts["fact_period"] == period)
            & (ds.facts["statement"] == statement)
            & (ds.facts["account_key"] == key)
            & (ds.facts["value_kyuan"].notna())
        ]
        if sub.empty:
            continue
        current = sub[sub["column_role"] == "current"]
        row = (current if not current.empty else sub).iloc[0]
        rows.append(
            {
                "项目": label,
                "期间": period,
                "金额（亿元）": f"{row['value_kyuan'] / 1e5:,.1f}",
                "来源": title_by_doc.get(row["doc_id"], row["doc_id"]),
                "页码": int(row["pdf_page"]),
            }
        )
    # Note-based figures (volume and segment revenue) are not in the fact table.
    cfg = load_company(ds.code)
    doc_pages = {r["doc_id"]: r.get("pages", {}) for r in catalog["filings"].values()}
    note_pages = {r["doc_id"]: r.get("notes", {}) for r in catalog["filings"].values()}
    if "fy2025_annual" in note_pages:
        seg = note_pages["fy2025_annual"].get("segment") or []
        vol = note_pages["fy2025_annual"].get("volume") or []
        if seg:
            rows.append({"项目": "汽车分部对外交易收入", "期间": "FY2025", "金额（亿元）": "6,486.5", "来源": "2025年年度报告", "页码": f"{seg[0]}-{seg[-1]}"})
        if vol:
            rows.append({"项目": "汽车销量（辆）", "期间": "FY2025", "金额（亿元）": "4,602,436 辆", "来源": "2025年年度报告", "页码": f"{vol[0]}-{vol[-1]}"})
    if "h1_2026" in note_pages:
        seg = note_pages["h1_2026"].get("segment") or []
        if seg:
            rows.append({"项目": "汽车分部对外交易收入", "期间": "H1_2026", "金额（亿元）": "2,753.4", "来源": "2026年半年度报告", "页码": f"{seg[0]}-{seg[-1]}"})
    rows.append({"项目": "月度销量（辆）", "期间": "2026-10", "金额（亿元）": "490,168 辆", "来源": "2026年10月产销快报", "页码": 1})
    return pd.DataFrame(rows)


def build_markdown(
    ds: CompanyData,
    *,
    run_id: str,
    charts: dict[str, str],
    fsum: dict[str, Any],
    diagnostics: list[dict[str, Any]],
    scenarios: dict[str, dict[str, Any]],
) -> str:
    cfg = load_company(ds.code)
    m = metrics_table(ds)
    u = unit_economics_table(ds)
    monthly = monthly_volume_table(ds)
    b9 = profit_bridge(ds, "9M_2026", "9M_2025")
    bq3 = q3_bridge(ds)
    h1_rev = revenue_bridge(ds, "H1_2026", "H1_2025")
    seg = segment_bridge(ds, "FY2025")
    plant = plant_payback(ds)
    ps = payback_sensitivity(ds)
    hist = selected_history_table(ds)
    base = fsum["base"]
    base_tables = base["tables"]

    def row(period: str) -> pd.Series:
        return m[m["period"] == period].iloc[0]

    def urow(period: str) -> pd.Series:
        return u[u["period"] == period].iloc[0]

    lines: list[str] = []
    add = lines.append
    add(f"# 比亚迪（002594.SZ）基本面分析：单位经济与三表模型")
    add("")
    add(f"**报告日期：** 2026-12-01　　**数据截止：** 2026 年三季报（2026-09-30）及 2026 年 10 月产销快报　　**单位：** 人民币亿元（除特别注明）")
    add("")
    add("> 本报告基于比亚迪官方公告和定期报告，不构成投资建议。所有数字均可通过附录中的文件、页码和审计底稿追溯。")
    add("")
    add("## 一、摘要与核心结论")
    add("")
    add("### 1.1 关键数据")
    add("")
    f25 = row("FY2025")
    h26 = row("H1_2026")
    q3p = urow("Q3_2026")
    q3np = (
        (ds.value_or_zero("9M_2026", "is", "net_profit_parent") - ds.value_or_zero("H1_2026", "is", "net_profit_parent"))
        / 1e5
    )
    q3np_prior = (
        (ds.value_or_zero("9M_2025", "is", "net_profit_parent") - ds.value_or_zero("H1_2025", "is", "net_profit_parent"))
        / 1e5
    )
    add(
        f"- **FY2025**：营业收入 {fmt_bn(f25['revenue'])} 亿元，归母净利 {fmt_bn(f25['net_profit_parent'])} 亿元；汽车销量 460.2 万辆；汽车分部毛利率 {fmt_pct(f25['auto_gross_margin'])}。"
    )
    add(
        f"- **2026H1**：营业收入 {fmt_bn(h26['revenue'])} 亿元（同比 {fmt_pct(h26['revenue_growth'])}），归母净利 {fmt_bn(h26['net_profit_parent'])} 亿元（同比 {fmt_pct(h26['net_profit_growth'])}）；销量 180.9 万辆（-15.7%），汽车分部毛利率 {fmt_pct(h26['auto_gross_margin'])}（+2.0pp），境外收入占比 {fmt_pct(h26['overseas_share'])}。"
    )
    add(
        f"- **2026Q3 单季**：营业收入 {fmt_bn(q3p['consolidated_revenue'])} 亿元（+13.6%），归母净利 {q3np:,.1f} 亿元（+28.1%），销量 132.3 万辆（+18.7%）；增长由销量驱动，单价/结构回落。"
    )
    add(
        f"- **2026 前三季度**：营业收入 {fmt_bn(row('9M_2026')['revenue'])} 亿元（+0.01%），归母净利 {fmt_bn(row('9M_2026')['net_profit_parent'])} 亿元（-4.2%），经营现金流 {fmt_bn(row('9M_2026')['ocf'])} 亿元（+33.4%），资本开支 {fmt_bn(row('9M_2026')['capex'])} 亿元。"
    )
    add(
        f"- **资产负债表**：2026-09-30 存货 {fmt_bn(ds.value_or_zero('9M_2026','bs','inventory'))} 亿元（较年初 +60.1%），存货天数 {row('9M_2026')['dio']:.0f} 天，现金转换周期 {row('9M_2026')['ccc']:.1f} 天；净有息负债 {fmt_bn(row('9M_2026')['net_debt'])} 亿元，较 FY2025 的净现金 {fmt_bn(-row('FY2025')['net_debt'])} 亿元明显转弱。"
    )
    add(
        f"- **基准预测**：FY2026E 营业收入 {fmt_bn(base_tables['is'].set_index('period').loc['FY2026E','revenue'])} 亿元、归母净利 {fmt_bn(base_tables['is'].set_index('period').loc['FY2026E','net_profit_parent'])} 亿元；FY2030E 归母净利 {fmt_bn(base_tables['is'].set_index('period').loc['FY2030E','net_profit_parent'])} 亿元。"
    )
    add("")
    add("### 1.2 核心判断")
    add("")
    add("1. **2026 年是“量价切换”之年，而不是单纯的需求崩塌或复苏。** H1 销量 -15.7%，但汽车分部收入/辆 +8.0%、毛利率 +2.0pp；Q3 销量 +18.7%，但收入/辆 -4.3%、毛利率环比回落。海外和高端车型在 H1 支撑价格，Q3 则靠销量恢复。理解这一切换，比单看月度销量更重要。")
    add("2. **利润表改善的“质量”需要拆开看。** 9M 毛利同比 +36.6 亿元，但财务费用同比 +103.0 亿元、投资收益 -17.9 亿元、减值 -17.2 亿元；归母净利 -9.9 亿元。研发费用同比减少 74.7 亿元，是利润的重要支撑，也意味着未来产品周期的投入强度下降。")
    add("3. **营运资本和净负债是当前最大的财务风险。** 存货、应付票据、合同负债同步膨胀，9M 存货天数 131 天（FY2025 76 天），CCC 从 -19.8 天转为 +14.6 天；净有息负债从 FY2025 的净现金 58 亿元转为 9M 的 339 亿元。若海外扩张不及预期，库存和应付链条会放大下行风险。")
    add("4. **资本开支仍高，回报率下台阶。** 9M 资本开支 873.8 亿元，在建工程 791.8 亿元（+64%）；ROIC（不含净现金）从 FY2024 的 19.7% 降至 FY2025 的 9.7%、9M2026 年化约 8.1%。未来增长必须由销量、ASP 和毛利率共同兑现，否则资本开支会稀释回报。")
    add("5. **基准情景是“弱复苏”，不是“重回高增长”。** FY2026E 归母净利 333.3 亿元（+2.2%），FY2027-2030E 归母净利年复合增速约 10.8%，主要来自销量恢复、海外占比提升和费用率稳定；悲观情景下 FY2027E 归母净利仅 72.8 亿元，经营杠杆下行风险显著。")
    add("")
    add("### 1.3 情景概览")
    add("")
    comp = scenario_comparison(fsum, ds)
    add(md_table(comp[comp["期间"].isin(["FY2026E", "FY2028E", "FY2030E"])]))
    add("")
    add("## 二、公司与业务结构")
    add("")
    add("比亚迪主营业务包括新能源汽车、手机部件及组装、二次充电电池及光伏，并拓展城市轨道交通。按产品口径，FY2025 汽车及相关产品收入 6,486.5 亿元（占 80.68%），电子 1,552.4 亿元（19.31%）；按地区口径，境外收入 3,107.4 亿元（38.65%）。2026H1 境外收入占比升至 52.57%，超过国内。")
    add("")
    add("### 2.1 收入结构")
    add("")
    comp_rows = []
    for p in ["FY2022", "FY2023", "FY2024", "FY2025", "H1_2026"]:
        c = ds.revenue_composition(p)
        comp_rows.append(
            {
                "期间": p,
                "汽车及相关（亿元）": (c.get("auto") or {}).get("current", 0) / 1e5,
                "电子（亿元）": (c.get("electronics") or {}).get("current", 0) / 1e5,
                "中国（亿元）": (c.get("china") or {}).get("current", 0) / 1e5,
                "境外（亿元）": (c.get("overseas") or {}).get("current", 0) / 1e5,
                "境外占比": (c.get("overseas") or {}).get("current_share", 0) / 100 if c else None,
            }
        )
    comp_df = pd.DataFrame(comp_rows)
    comp_df["境外占比"] = comp_df["境外占比"].map(lambda v: None if pd.isna(v) else f"{v * 100:.1f}%")
    add(md_table(comp_df))
    add("")
    add("### 2.2 销量与月度节奏")
    add("")
    add(
        f"FY2025 汽车销量 460.2 万辆（乘用车 454.5 万辆、商用车 5.7 万辆）。2026H1 销量 180.9 万辆（-15.7%）；7-10 月销量分别为 41.9、44.0、46.4、49.0 万辆，1-10 月累计 362.2 万辆（-2.2%），其中 7-10 月同比增长 16.5%。Q3 单季销量 132.3 万辆（+18.7%），H2 恢复明显。月度产销数据为快报数，未经审计。"
    )
    add("")
    mon = monthly.tail(12)[["period", "sales_month", "yoy", "sales_ytd", "export_units", "export_share"]].copy()
    mon["sales_month"] = mon["sales_month"].map(lambda v: f"{v / 1e4:,.1f}")
    mon["sales_ytd"] = mon["sales_ytd"].map(lambda v: f"{v / 1e4:,.1f}")
    mon["export_units"] = mon["export_units"].map(lambda v: f"{v / 1e4:,.1f}")
    mon["yoy"] = mon["yoy"].map(lambda v: f"{v * 100:+.1f}%")
    mon["export_share"] = mon["export_share"].map(lambda v: f"{v * 100:.1f}%")
    add(md_table(mon.rename(columns={"period": "月份", "sales_month": "月销量（万辆）", "yoy": "同比", "sales_ytd": "累计销量（万辆）", "export_units": "出口（万辆）", "export_share": "出口占比"})))
    add("")
    add("### 2.3 客户、研发与员工")
    add("")
    add(
        "FY2025 前五名客户合计销售 1,456.5 亿元，占年度销售总额 18.12%；第一大客户 1,007.4 亿元，占 12.53%。研发投入 634.4 亿元（占收入 7.89%），资本化 54.6 亿元（资本化率 8.61%），研发人员 127,665 人；员工总数 869,622 人。"
    )
    add("")
    add("## 三、单位经济模型")
    add("")
    add("### 3.1 口径说明")
    add("")
    add("公司不披露电池成本/kWh、单车 BOM、材料/人工/折旧拆分，也不披露实际产能利用率。因此本报告并列三个口径，避免把“分部收入/销量”误称为整车 ASP：")
    add("")
    add("| 口径 | 收入 | 成本/利润 | 用途 |")
    add("|---|---|---|---|")
    add("| 整车口径 | 乘用车+商用车整车收入 | 用汽车分部毛利率估算整车毛利 | ASP、单车毛利（估算） |")
    add("| 汽车分部口径 | 汽车、汽车相关产品及其他产品收入 | 分部成本、分部利润总额 | 含电池/零部件/售后，反映汽车业务整体 |")
    add("| 合并口径 | 合并营业收入 | 合并成本、归母净利润 | 公司整体每辆车负担 |")
    add("")
    add("### 3.2 单车经济历史")
    add("")
    unit_rows = []
    for p in ["FY2022", "FY2023", "FY2024", "FY2025", "H1_2026"]:
        r = urow(p)
        unit_rows.append(
            {
                "期间": p,
                "销量（万辆）": r["volume"] / 1e4,
                "整车 ASP（千元）": r["vehicle_asp"],
                "分部收入/辆（千元）": r["auto_revenue_per_vehicle"],
                "分部成本/辆（千元）": r["auto_cost_per_vehicle"],
                "分部毛利/辆（千元）": r["auto_gp_per_vehicle"],
                "分部利润总额/辆（千元）": r["auto_pbt_per_vehicle"],
                "分部净利/辆（千元）": r["auto_np_per_vehicle"],
                "资本开支/辆（千元）": r["auto_capex_per_vehicle"],
                "D&A/辆（千元）": r["auto_da_per_vehicle"],
                "合并归母净利/辆（千元）": r["consolidated_net_profit_per_vehicle"],
            }
        )
    unit_df = pd.DataFrame(unit_rows)
    add(md_table(unit_df))
    add("")
    add("**注意**：整车 ASP 只在年报披露整车收入；2026H1 的整车收入按 FY2025 整车/分部收入比例估算，标注为“估算”。汽车分部口径可直接跨期比较。")
    add("")
    add("### 3.3 2026H1 量价拆解")
    add("")
    add(
        f"2026H1 汽车分部收入同比减少 {fmt_bn(-h1_rev.get('revenue_change'))} 亿元。按“销量效应 + 价格/结构效应”拆解：销量效应 {fmt_bn(h1_rev.get('volume_effect'))} 亿元，价格/结构效应 +{fmt_bn(h1_rev.get('price_mix_effect'))} 亿元。销量下滑 33.7 万辆是收入下降的主因，但收入/辆从 141.0 千元升至 152.2 千元，部分抵消。毛利端，销量效应 {fmt_bn(h1_rev.get('gp_volume_effect'))} 亿元、毛利率效应 +{fmt_bn(h1_rev.get('gp_margin_effect'))} 亿元，汽车分部毛利基本持平（-0.8 亿元）。结构上，2026H1 方程豹/腾势/仰望合计销量同比 +61.0%，占乘用车销量 12.8%（2026 半年报 p14）；海外收入同比 +33.9%、占比 52.6%。"
    )
    add("")
    add("### 3.4 Q3 拐点")
    add("")
    add(
        f"Q3 单季销量 132.3 万辆（+18.7%），营业收入 2,214.9 亿元（+13.6%），归母净利 100.2 亿元（+28.1%）。收入/辆 167.4 千元，同比下降 4.3%，说明 Q3 是销量驱动、单价/结构回落。毛利同比 +55.4 亿元；财务费用增加 19.6 亿元、研发费用减少 11.8 亿元。Q3 净利率改善主要来自费用率下降，而非毛利率提升。"
    )
    add("")
    add("### 3.5 分部桥")
    add("")
    add(
        f"FY2025 分部利润总额：汽车 {fmt_bn(seg.get('auto_pbt'))} 亿元、电子 {fmt_bn(seg.get('electronics_pbt'))} 亿元、调整抵销 {fmt_bn(seg.get('unallocated_pbt'))} 亿元，合计 {fmt_bn(seg.get('reported_total_pbt'))} 亿元，与合并利润总额 {fmt_bn(seg.get('consolidated_pbt'))} 亿元一致。汽车分部利润总额率 {fmt_pct(seg.get('auto_margin'))}、电子 {fmt_pct(seg.get('electronics_margin'))}。分部利润总额是调整后口径，不等于 EBIT；不能把 22.3% 的汽车分部毛利率误读为汽车业务经营利润率。"
    )
    add("")
    add("### 3.6 代表性工厂与回收期")
    add("")
    add(
        f"FY2025 汽车分部资本开支 1,344.9 亿元、产量 453.7 万辆，折合单位产能投资约 {plant.get('capex_per_unit_capacity', 0) * 1000:,.0f} 元/辆。假设 20 万辆/年工厂、80% 利用率，资本开支约 {plant.get('capex', 0) / 1e5:,.1f} 亿元；单车毛利 {plant.get('gp_per_vehicle', 0) * 1000:,.0f} 元、分部利润总额 {plant.get('pbt_per_vehicle', 0) * 1000:,.0f} 元、D&A {plant.get('da_per_vehicle', 0) * 1000:,.0f} 元。按 PBT+D&A 的税后现金利润，静态回收期约 {plant.get('payback_cash_profit', 0):.1f} 年；仅按毛利约 {plant.get('payback_gross_profit', 0):.1f} 年；仅按 PBT 约 {plant.get('payback_pbt', 0):.1f} 年。毛利口径忽略费用，PBT 口径忽略折旧，PBT+D&A 更接近现金回收。"
    )
    add("")
    ps_show = ps[["capacity", "utilization", "capex", "payback_gross_profit", "payback_pbt", "payback_cash_profit"]].copy()
    ps_show["capacity"] = ps_show["capacity"] / 1e4
    ps_show["utilization"] = ps_show["utilization"].map(lambda v: f"{v * 100:.0f}%")
    ps_show["capex"] = ps_show["capex"] / 1e5
    for col in ("payback_gross_profit", "payback_pbt", "payback_cash_profit"):
        ps_show[col] = ps_show[col].map(lambda v: f"{v:.2f}")
    ps_show = ps_show.rename(columns={"capacity": "年产能（万辆）", "utilization": "利用率", "capex": "资本开支（亿元）", "payback_gross_profit": "毛利回收期（年）", "payback_pbt": "PBT回收期（年）", "payback_cash_profit": "现金利润回收期（年）"})
    add(md_table(ps_show))
    add("")
    add("## 四、历史三表与财务诊断")
    add("")
    add("### 4.1 关键指标")
    add("")
    add(md_table(hist))
    add("")
    add("> 注：净有息负债 = 短期借款 + 一年内到期非流动负债 + 长期借款 + 应付债券 + 租赁负债 + 超短融（可得时）− 货币资金 − 交易性金融资产。FY2025 含超短融 50.3 亿元；2026-09-30 未单独披露超短融，表中未计入。")
    add("")
    add("### 4.2 利润表")
    add("")
    add(
        f"FY2025 营业收入 8,039.6 亿元（+3.5%），毛利率 {fmt_pct(f25['gross_margin'])}（-1.7pp），归母净利率 {fmt_pct(f25['parent_net_margin'])}。2026H1 收入 -7.1%，但毛利率升至 {fmt_pct(h26['gross_margin'])}；9M 收入持平、毛利率 {fmt_pct(row('9M_2026')['gross_margin'])}，归母净利 -4.2%。Q3 单季毛利率约 18.0%（按 9M−H1 推算），环比 H1 的 18.85% 下降，但净利率改善，主要靠费用率下降。"
    )
    add("")
    add("**9M 2026 利润桥（亿元）：**")
    add("")
    b9_show = b9[b9["key"].isin(["revenue", "gross_profit", "selling_expenses", "administrative_expenses", "rnd_expenses", "financial_expenses", "other_income", "investment_income", "credit_impairment_loss", "asset_impairment_loss", "operating_profit", "profit_before_tax", "income_tax_expense", "net_profit", "minority_interest_income", "net_profit_parent"])].copy()
    b9_show["current"] = b9_show["current"] / 1e5
    b9_show["prior"] = b9_show["prior"] / 1e5
    b9_show["delta"] = b9_show["delta"] / 1e5
    b9_show["contribution"] = b9_show["contribution"] / 1e5
    b9_show = b9_show.rename(columns={"label": "项目", "current": "2026 9M", "prior": "2025 9M", "delta": "同比变化", "contribution": "利润贡献"})
    add(md_table(b9_show[["项目", "2026 9M", "2025 9M", "同比变化", "利润贡献"]]))
    add("")
    add("**Q3 单季利润桥（亿元）：**")
    add("")
    bq_show = bq3[bq3["key"].isin(["revenue", "gross_profit", "selling_expenses", "administrative_expenses", "rnd_expenses", "financial_expenses", "other_income", "investment_income", "asset_impairment_loss", "operating_profit", "net_profit", "net_profit_parent"])].copy()
    for col in ("current", "prior", "delta", "contribution"):
        bq_show[col] = bq_show[col] / 1e5
    bq_show = bq_show.rename(columns={"label": "项目", "current": "2026Q3", "prior": "2025Q3", "delta": "同比变化", "contribution": "利润贡献"})
    add(md_table(bq_show[["项目", "2026Q3", "2025Q3", "同比变化", "利润贡献"]]))
    add("")
    add("### 4.3 资产负债表与营运资本")
    add("")
    add(
        f"2026-09-30 存货 2,215.8 亿元（较年初 +60.1%），存货天数 131.1 天（FY2025 76.4 天）；应收账款+应收款项融资 671.5 亿元，应收天数 32.4 天；应付账款+应付票据 2,515.7 亿元，应付天数 148.8 天；合同负债 929.5 亿元（+80.6%）。现金转换周期 14.6 天，FY2025 为 -19.8 天。存货和应付票据的同步上升，既可能是海外备货/渠道扩张，也可能是需求不足下的库存积压；需要结合 2026Q4 和 2027Q1 销量验证。"
    )
    add("")
    add(
        f"2026-09-30 货币资金 309.9 亿元、交易性金融资产 407.4 亿元；有息负债 1,056.4 亿元（短期 186.7 + 一年内到期 34.9 + 长期 594.8 + 债券 149.9 + 租赁 90.0；未含超短融），净有息负债 339.1 亿元（未含超短融；FY2025 的 -58.1 亿元含超短融 50.3 亿元，剔除后 FY2025 净现金约 108.4 亿元）。若计入永续债 170.8 亿元，净负债约 509.9 亿元。按 H1 流动性风险表的一年内到期银行借款/债券/租赁 433.2 亿元计算，现金+交易性金融资产 717.2 亿元覆盖约 1.66 倍；若仅按资产负债表短期借款+一年内到期非流动负债计算约 3.2 倍。口径差异来自长期借款的年内到期部分，前者更接近真实合同现金流。"
    )
    add("")
    add("### 4.4 现金流量表")
    add("")
    add(
        f"FY2025 经营现金流 591.4 亿元、资本开支 1,568.1 亿元、自由现金流 -976.7 亿元；2026 9M 经营现金流 544.7 亿元（+33.4%）、资本开支 873.8 亿元（-24.0%）、自由现金流 -329.1 亿元。OCF/归母净利 2.42x，但经营现金流改善部分来自应付票据和合同负债增加；同期存货大幅上升，现金转换周期转正。资本开支/收入 15.4%（9M，未年化），资本开支/D&A 约 {row('9M_2026')['capex_to_da']:.2f}x。"
    )
    add("")
    add("### 4.5 回报率")
    add("")
    add(
        f"FY2025 ROE {fmt_pct(f25['roe'])}、ROIC（净现金口径）{fmt_pct(f25['roic'])}、ROIC（不含净现金）{fmt_pct(f25['roic_ex_cash'])}；FY2024 不含净现金 ROIC {fmt_pct(row('FY2024')['roic_ex_cash'])}。2026 9M 年化不含净现金 ROIC {fmt_pct(row('9M_2026')['roic_ex_cash'])}。净现金/净负债会显著扭曲 ROIC，报告同时展示两个口径；资本开支上升、回报下降是后续估值的核心约束。"
    )
    add("")
    add("### 4.6 诊断清单")
    add("")
    for i, f in enumerate(diagnostics, 1):
        add(f"**{i}. [{f['severity']}] {f['title']}**")
        add("")
        add(f["detail"])
        add("")
    add("## 五、三表情景预测")
    add("")
    add("### 5.1 方法与假设")
    add("")
    add("FY2026E 采用“9M 实际 + Q4 预测”拼接：以 2026 三季报的 9M 利润表/现金流量表和 2026-09-30 资产负债表为起点，预测 Q4 单季；2027-2030 用年度驱动假设。Q4 销量用 10 月实际 + 11-12 月情景假设。债务是有息负债的融资平衡项，现金由现金流量表推导；每个期间校验“资产=负债+权益”和“现金变动=期末-期初”。")
    add("")
    add(md_table(driver_table(scenarios)))
    add("")
    add("**重要简化**：交易性金融资产、其他流动资产、其他非流动资产、其他流动负债、其他非流动负债在预测期内保持不变；有息负债作为融资平衡项；分红在当年支付；未考虑股权融资、回购和永续债变动。这些简化会在审计底稿中列示。")
    add("")
    add("### 5.2 基准情景三表")
    add("")
    add("**利润表摘要（亿元）**")
    add("")
    add(md_table(base["is"]))
    add("")
    add("**资产负债表摘要（亿元）**")
    add("")
    add("> FY2026E 资产负债表即 2026Q4 末；Q4 与 FY2026E 两列相同。")
    add("")
    add(md_table(base["bs"]))
    add("")
    add("**现金流量表摘要（亿元）**")
    add("")
    add(md_table(base["cf"]))
    add("")
    add("> 注：Q4/FY2026E 现金流量表的期末现金为现金及现金等价物，与资产负债表货币资金的差异约 12.1 亿元，为受限资金和应计利息；2027 年起简化处理，不再区分。")
    add("")
    add("**平衡与回报校验**")
    add("")
    chk = base["checks"][base["checks"]["period"].str.startswith("FY")].copy()
    for col in ("balance_delta", "cash_flow_delta", "net_debt", "interest_expense", "interest_income", "delta_debt"):
        chk[col] = chk[col] / 1e5
    chk["net_debt_to_ebitda"] = chk["net_debt_to_ebitda"].map(lambda v: None if pd.isna(v) else f"{v:.2f}x")
    chk["roic"] = chk["roic"].map(lambda v: None if pd.isna(v) else f"{v * 100:.1f}%")
    chk["roic_ex_cash"] = chk["roic_ex_cash"].map(lambda v: None if pd.isna(v) else f"{v * 100:.1f}%")
    chk["roe"] = chk["roe"].map(lambda v: None if pd.isna(v) else f"{v * 100:.1f}%")
    chk = chk.rename(columns={"period": "期间", "balance_delta": "平衡差（亿元）", "cash_flow_delta": "现金流差（亿元）", "interest_expense": "利息费用（亿元）", "interest_income": "利息收入（亿元）", "delta_debt": "债务净增（亿元）", "net_debt": "净有息负债（亿元）", "net_debt_to_ebitda": "净负债/EBITDA", "roic": "ROIC（净现金口径）", "roic_ex_cash": "ROIC（不含净现金）", "roe": "ROE"})
    add(md_table(chk[["期间", "平衡差（亿元）", "现金流差（亿元）", "净有息负债（亿元）", "净负债/EBITDA", "ROIC（净现金口径）", "ROIC（不含净现金）", "ROE"]]))
    add("")
    add("> 注：Q4 为单季，ROIC/ROE/净负债/EBITDA 未年化，因此校验表只列全年；Q4 的资产负债和现金流见上表。")
    add("")
    add("### 5.3 情景对比")
    add("")
    add(md_table(comp))
    add("")
    add("### 5.4 敏感性")
    add("")
    add("基准情景的关键分歧点是销量增速、汽车毛利率、存货/应付天数和资本开支。围绕基准情形的敏感性如下（2027-2030 年销量增速和汽车毛利率同时调整）：")
    add("")
    sens = sensitivity_grid(ds)
    sens_show = sens.copy()
    sens_show["volume_delta"] = sens_show["volume_delta"].map(lambda v: f"{v * 100:+.0f}pp")
    sens_show["gm_delta"] = sens_show["gm_delta"].map(lambda v: f"{v * 100:+.0f}pp")
    sens_show["revenue_2030"] = sens_show["revenue_2030"] / 1e5
    sens_show["net_profit_parent_2030"] = sens_show["net_profit_parent_2030"] / 1e5
    sens_show["fcf_2030"] = sens_show["fcf_2030"] / 1e5
    sens_show["roic_ex_cash_2030"] = sens_show["roic_ex_cash_2030"].map(lambda v: f"{v * 100:.1f}%")
    sens_show = sens_show.rename(columns={
        "volume_delta": "销量增速调整", "gm_delta": "汽车毛利率调整",
        "revenue_2030": "2030E 收入（亿元）", "net_profit_parent_2030": "2030E 归母净利（亿元）",
        "fcf_2030": "2030E 自由现金流（亿元）", "roic_ex_cash_2030": "2030E ROIC（不含净现金）",
    })
    add(md_table(sens_show))
    add("")
    add("报告建议重点跟踪：2027 年销量增速是否达到 4%、汽车分部毛利率能否维持 21.5%、存货天数能否从 131 天回落至 110 天以内、资本开支/收入能否降至 13% 以下。若上述四项中有两项不达预期，基准情景的归母净利和 ROIC 将向悲观情景靠拢。")
    add("")
    add("## 六、结论、监控指标与证伪条件")
    add("")
    add("### 6.1 结论")
    add("")
    add("比亚迪的基本面没有崩，但“高增长、高回报”的阶段已经结束。2026H1 的量价背离和 Q3 的量升价跌，说明公司正在用价格/结构换取销量；海外和高端化是毛利率的支撑，但库存、应付票据和净负债的上升表明扩张的现金成本在累积。基准情景下，公司能维持约 8,000-9,800 亿元收入和 330-500 亿元归母净利，但 ROIC（不含净现金）只有 8-10%，资本开支的回报需要销量和毛利率共同验证。")
    add("")
    add("### 6.2 监控指标")
    add("")
    add("- **月度销量**：2026 年 11-12 月及 2027Q1 能否维持 45 万辆/月以上；出口占比是否稳定在 35% 以上。")
    add("- **汽车分部毛利率**：能否维持 21% 以上；电子分部毛利率能否止跌。")
    add("- **存货天数/CCC**：存货天数能否从 131 天回落；合同负债和应付票据是否继续膨胀。")
    add("- **资本开支/在建工程**：资本开支/收入能否降至 13% 以下；在建工程转固后的 D&A 压力。")
    add("- **财务费用/净负债**：净有息负债是否继续上升；利息和汇兑对利润的侵蚀。")
    add("- **研发费用率**：能否稳定在 6% 以上；资本化率是否上升。")
    add("")
    add("### 6.3 证伪条件")
    add("")
    add("- **基准情景证伪**：2027 年销量增速 <0%、汽车毛利率 <19%、存货天数 >140 天、资本开支/收入 >15%、净负债/EBITDA >1.5x 中任意两项同时出现。")
    add("- **乐观情景证伪**：销量增速 <5%、汽车毛利率 <22%、海外收入占比回落至 45% 以下。")
    add("- **悲观情景证伪**：销量连续两个季度同比正增长、汽车毛利率回升至 22% 以上、存货天数回落至 100 天以下。")
    add("")
    add("## 附录")
    add("")
    add("### A. 数据来源")
    add("")
    add("| 文件 | 期间 | 公告日 | 原始单位 | 页数 | 来源 |")
    add("|---|---|---|---|---|---|")
    catalog = load_catalog(ds.code)
    for doc in sorted(catalog["filings"].values(), key=lambda r: (r["period"], r["doc_id"])):
        if doc["type"] not in {"annual", "h1", "q3"}:
            continue
        pages = doc.get("pages") or {}
        page_text = " / ".join(
            f"{name.upper()} {vals[0] if len(vals) == 1 else str(vals[0]) + '-' + str(vals[1])}"
            for name, vals in pages.items()
            if isinstance(vals, list) and vals
        )
        add(f"| {doc['title']} | {doc['period']} | {doc['announce_date']} | {doc['unit']} | {page_text} | {doc['url']} |")
    add("| 月度产销快报（24 份） | 2024-11 至 2026-10 | 每月初 | 辆 | 1 | 巨潮资讯网（清单见 data/catalog/002594_filings.json） |")
    add("")
    add("**关键数字页码索引**")
    add("")
    add(md_table(key_citation_rows(ds)))
    add("")
    add("### B. 解析与校验")
    add("")
    audit_path = extracted_dir(ds.code) / "extract_audit.json"
    if audit_path.exists():
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        add(f"- 解析事实数：{audit.get('fact_count', 0):,} 条；月度产销记录：{audit.get('monthly_rows', 0):,} 条。")
        max_delta = 0.0
        for filing in audit.get("filings", []):
            for check in filing.get("identities", {}).values():
                max_delta = max(max_delta, abs(check.get("delta", 0.0)))
        add(f"- 会计恒等式最大绝对差异：{max_delta:,.0f} 千元（应为 0）。")
        cross = audit.get("cross_report_ties", [])
        if cross:
            cross_max = max(t.get("max_abs_delta_kyuan", 0.0) for t in cross)
            add(f"- 跨报告关键科目勾稽：{len(cross)} 组，最大绝对差异 {cross_max:,.0f} 千元。")
        vol_ties = audit.get("volume_cross_ties", [])
        if vol_ties:
            vol_max = max(abs(t.get("delta", 0.0)) for t in vol_ties)
            add(f"- 年度销量与 12 月产销快报累计销量勾稽：{len(vol_ties)} 组，最大差异 {vol_max:,.0f} 辆。")
        add("- 校验覆盖：资产=负债+权益、权益=归母+少数股东、营业利润+营业外收支=利润总额、净利润=利润总额-所得税、净利润=归母+少数股东、现金流三项+汇率=现金净增加、期初现金+净增加=期末现金。")
    add("- PDF 解析采用坐标感知的科目/附注/数值列分离，所有事实保留 PDF 页码、原始科目、原始单位和金额。")
    add("- 主要口径风险：报表为千元、MD&A 为元、三季报为元；FY2023 保修费用重分类；FY2024 比较列经重述；2026 半年报/三季报未经审计。")
    add("")
    add("### C. 复现命令")
    add("")
    add("```bash")
    add("cd ~/work/fin_val_ontology")
    add("python -m finval fetch --company 002594")
    add("python -m finval extract --company 002594")
    add("python -m finval analyze --company 002594")
    add("python -m finval forecast --company 002594 --scenario base")
    add("python -m finval report --company 002594")
    add("```")
    add("")
    add("### D. 免责声明")
    add("")
    add("本报告仅基于公开信息，不构成任何投资建议。预测情景是假设而非事实；实际结果可能因价格战、海外贸易政策、汇率、原材料价格、产能利用率和会计估计变化而显著不同。")
    add("")
    return "\n".join(lines)


def _embed_images(md: str, md_path: Path, charts_dir: Path) -> str:
    """Replace relative image links with base64 data URIs for a self-contained HTML."""
    def repl(match: re.Match) -> str:
        alt, src = match.group(1), match.group(2)
        path = (md_path.parent / src).resolve()
        if not path.exists():
            return match.group(0)
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        return f"![{alt}](data:image/png;base64,{data})"

    return re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", repl, md)


def markdown_to_html(md: str, title: str) -> str:
    import markdown

    body = markdown.markdown(md, extensions=["tables", "toc", "fenced_code"])
    css = """
    body { font-family: -apple-system, BlinkMacSystemFont, "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
           max-width: 1080px; margin: 40px auto; padding: 0 24px; color: #1f2937; line-height: 1.75; }
    h1 { font-size: 28px; border-bottom: 2px solid #2563eb; padding-bottom: 12px; }
    h2 { font-size: 22px; margin-top: 36px; border-left: 4px solid #2563eb; padding-left: 10px; }
    h3 { font-size: 17px; margin-top: 24px; }
    table { border-collapse: collapse; width: 100%; margin: 14px 0; font-size: 13px; }
    th, td { border: 1px solid #e5e7eb; padding: 6px 8px; text-align: right; }
    th { background: #f3f4f6; font-weight: 600; }
    td:first-child, th:first-child { text-align: left; }
    img { max-width: 100%; display: block; margin: 18px auto; }
    blockquote { color: #6b7280; border-left: 3px solid #d1d5db; padding-left: 12px; }
    code { background: #f3f4f6; padding: 1px 4px; border-radius: 3px; }
    pre { background: #f3f4f6; padding: 12px; overflow-x: auto; }
    """
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>{title}</title><style>{css}</style></head>
<body>{body}</body></html>"""



def build_lagged_markdown(lagged: dict[str, Any], ds: CompanyData) -> str:
    lines: list[str] = []
    add = lines.append
    add("# 比亚迪（002594.SZ）：已启动、尚未到账的时滞项")
    add("")
    add("**数据截止：** 2026-09-30 合并资产负债表；2026-06-30 附注（三季报未披露附注明细）；2026 年 10 月产销快报。**单位：** 人民币亿元（除特别注明）。")
    add("")
    add("> 本报告只使用比亚迪官方公告和定期报告。它不做预测，也不把未披露的订单、产能或海外投资“估”出来；它只把已经发生、但尚未进入利润表/现金流量表的项目，按物理时滞和合约时滞拆开。")
    add("")
    add("## 一、口径：什么算“已启动、尚未到账”")
    add("")
    add("本报告把时滞项分为四类，避免把“现金已收到”和“现金未收到”混在一起：")
    add("")
    add("| 类型 | 含义 | 本报告中的例子 |")
    add("|---|---|---|")
    add("| 现金已投入，未进入损益 | 钱已经花了，但还没有转成收入/成本/折旧 | 在建工程、存货、预付款项、开发支出、长期待摊费用 |")
    add("| 收入已确认，现金未收到 | 已经交付/确认收入，但还没收到钱 | 应收账款、应收款项融资、合同资产 |")
    add("| 现金已收到，收入/收益未确认 | 已经收到客户/政府现金，但还没确认收入或收益 | 合同负债、递延收益 |")
    add("| 成本/义务已发生，现金未支付 | 已经计提或签约，但未来才付钱 | 保修、应付账款/票据、资本承诺、租赁负债、一年内到期债务 |")
    add("")
    add("## 二、时滞地图")
    add("")
    items = items_table(lagged).copy()
    items["金额（亿元）"] = items["金额（亿元）"].map(lambda v: None if pd.isna(v) else round(v, 1))
    add(md_table(items))
    add("")
    add("## 三、物理时滞")
    add("")
    add("### 3.1 在建工程：791.8 亿元尚未转固")
    add("")
    r = lagged["ratios"]
    cip = lagged["cip"]
    add(
        f"2026-09-30 在建工程及工程物资 {cip['q3_total']/1e5:,.1f} 亿元，较 FY2025 年末 "
        f"{48_293_781/1e5:,.1f} 亿元增长 {r['cip_growth']*100:.1f}%。H1 在建工程本期增加 "
        f"{cip.get('totals',{}).get('additions',0)/1e5:,.1f} 亿元、转入固定资产 "
        f"{abs(cip.get('totals',{}).get('transfers') or 0)/1e5:,.1f} 亿元，转固/新增比率 "
        f"{cip.get('conversion_ratio',0)*100:.1f}%（FY2025 为 {cip.get('fy2025',{}).get('conversion_ratio',0)*100:.1f}%）。"
        f"H1 重要项目预算合计 {cip.get('totals',{}).get('budget',0)/1e5:,.1f} 亿元，按披露进度估算剩余预算 "
        f"{r['cip_remaining_budget']/1e5:,.1f} 亿元，相当于 FY2025 现金资本开支的 "
        f"{r['cip_remaining_to_fy_capex']:.2f} 倍、9M 年化资本开支的 {r['cip_remaining_to_9m_annualized']:.2f} 倍。"
    )
    add("")
    cip_show = cip_table(lagged).copy()
    for col in cip_show.columns[1:]:
        cip_show[col] = cip_show[col].map(lambda v: None if pd.isna(v) else (f"{v:,.1f}" if isinstance(v, (int, float)) else v))
    add(md_table(cip_show))
    add("")
    add(
        f"**未来折旧影响：** 若 791.8 亿元未来按 5/10/20 年折旧，年化增量 D&A 约 "
        f"{r['cip_da_5y']/1e5:,.1f}/{r['cip_da_10y']/1e5:,.1f}/{r['cip_da_20y']/1e5:,.1f} 亿元，"
        f"相当于 FY2025 营业收入的 {r['cip_da_5y']/ds.value_or_zero('FY2025','is','revenue')*100:.1f}%/"
        f"{r['cip_da_10y']/ds.value_or_zero('FY2025','is','revenue')*100:.1f}%/"
        f"{r['cip_da_20y']/ds.value_or_zero('FY2025','is','revenue')*100:.1f}%。"
        f"这只是折旧口径的物理时滞，不含转固后的产能爬坡和收入实现。"
    )
    add("")
    add(
        f"**对会计利润的影响：** 按 10 年折旧，年化 79.2 亿元 D&A 相当于 FY2025 归母净利 326.2 亿元的 "
        f"{r['cip_da_10y']/ds.value_or_zero('FY2025','is','net_profit_parent')*100:.1f}%；按 5 年 158.4 亿元相当于 "
        f"{r['cip_da_5y']/ds.value_or_zero('FY2025','is','net_profit_parent')*100:.1f}%。D&A 不是现金流出，但会压低会计利润和 EBIT；"
        f"在建工程转固是未来利润的“已承诺成本”。"
    )
    add("")
    add("### 3.2 存货：2,215.8 亿元，现金已花、尚未销售")
    add("")
    inv = lagged["inventory"]
    add(
        f"2026-09-30 存货 {lagged['items'][1]['amount']/1e5:,.1f} 亿元，较 FY2025 年末增长 "
        f"{r['inventory_growth']*100:.1f}%；9M 存货天数 {r['dio']:.1f} 天（FY2025 76.4 天），"
        f"成品天数约 {r['fg_days']:.1f} 天。H1 库存商品（成品）账面价值 "
        f"{inv.get('库存商品',{}).get('net',0)/1e5:,.1f} 亿元，存货跌价准备 "
        f"{inv.get('合计',{}).get('provision',0)/1e5:,.1f} 亿元（占存货余额 "
        f"{inv.get('合计',{}).get('provision',0)/(inv.get('合计',{}).get('gross') or 1)*100:.1f}%）。"
        f"存货是“已经启动、尚未到账”的第二大项：未来转为 COGS/收入；若销量不及预期，会带来跌价和现金占用。"
    )
    add("")
    add("### 3.3 海外工厂与物流：物理时滞存在，但公司不披露产能/投资额")
    add("")
    add(
        "2026H1 公司披露：巴西、泰国工厂已投入运营；巴西工厂 7 月迎来第 10 万辆新能源汽车下线、员工超 5,500 人；"
        "泰国工厂投产一周年、累计交付第 9 万辆；柬埔寨乘用车工厂年内奠基；欧洲总部及匈牙利工厂等更多海外产能筹备/建设推进；"
        "自有出海船队已有 8 艘滚装船投入运营。公司未披露海外工厂的投资额、产能、爬坡计划或订单 backlog，"
        "因此本报告不量化海外产能时滞，只用境外收入、出口量和合同负债作为代理指标。"
    )
    add("")
    add("### 3.4 开发支出与长期待摊费用：已发生、未来摊销")
    add("")
    dev = lagged["development_costs"]
    lt = lagged["long_term_prepaid"]
    add(
        f"2026-09-30 开发支出 {lagged['items'][3]['amount']/1e5:,.1f} 亿元（H1 资本化研发 "
        f"{dev.get('rnd_capitalized',{}).get('current',0)/1e5:,.1f} 亿元，占 H1 研发投入 "
        f"{dev.get('rnd_capitalized',{}).get('current',0)/(dev.get('rnd_total',{}).get('current') or 1)*100:.1f}%，"
        f"较 FY2025 的 8.61% 明显上升，需关注资本化率），"
        f"长期待摊费用 {lagged['items'][4]['amount']/1e5:,.1f} 亿元；H1 长期待摊费用摊销 "
        f"{lt.get('amortization',0)/1e5:,.1f} 亿元，按此速度约 {r['lt_prepaid_years']:.1f} 年。"
    )
    add("")
    add("## 四、合约时滞")
    add("")
    add("### 4.1 合同负债：929.5 亿元，现金已到账、收入未确认")
    add("")
    cl = lagged["contract_liabilities"]
    add(
        f"2026-09-30 合同负债 {lagged['items'][7]['amount']/1e5:,.1f} 亿元，较 FY2025 年末增长 "
        f"{r['contract_liabilities_growth']*100:.1f}%。H1 合同负债中预收货款 "
        f"{cl.get('goods',{}).get('current',0)/1e5:,.1f} 亿元、预收购房款 "
        f"{cl.get('housing',{}).get('current',0)/1e5:,.1f} 亿元；按 9M 年化收入计算约 {r['cl_days']:.0f} 天收入。"
        f"公司披露主要已签订、未履行的履约义务预计于 1 年以内确认收入。"
        f"这是最接近“订单 backlog”的官方口径，但它只是已收现金的合同义务，不等于订单总量。"
    )
    add("")
    add("### 4.2 递延收益：402.4 亿元，现金已收到、收益未确认")
    add("")
    add(
        f"2026-06-30 递延收益 {lagged['items'][8]['amount']/1e5:,.1f} 亿元，H1 摊销 "
        f"{lagged['deferred_income'].get('rollforward',{}).get('amortization',0)/1e5:,.1f} 亿元，"
        f"按此速度约 {r['deferred_years']:.1f} 年。递延收益主要是政府补助，未来进入其他收益，"
        f"不是营业收入，但会平滑利润。按 3 年摊销约 134 亿元/年其他收益，相当于 FY2025 归母净利的约 41%；"
        f"这是利润的“存量缓冲”，不是新增经营改善。"
    )
    add("")
    add("### 4.3 资本承诺、租赁与一年内到期债务")
    add("")
    add(
        f"H1 资本承诺 {lagged['items'][10]['amount']/1e5:,.1f} 亿元、投资承诺 "
        f"{(_get_commit_investment(lagged))/1e5:,.1f} 亿元、租赁负债未折现合同现金流 "
        f"{lagged['items'][11]['amount']/1e5:,.1f} 亿元；一年内到期银行借款/债券/租赁 "
        f"{lagged['items'][12]['amount']/1e5:,.1f} 亿元。2026-09-30 现金+交易性金融资产 "
        f"{r['cash_like']/1e5:,.1f} 亿元，对一年内到期债务覆盖 {r['liquidity_coverage_q3']:.2f} 倍，"
        f"低于 FY2025 的 {r['liquidity_coverage_fy2025']:.2f} 倍（H1 为 {r['liquidity_coverage_h1']:.2f} 倍）。"
    )
    add("")
    liq = liquidity_table(lagged).copy()
    for col in liq.columns[1:]:
        liq[col] = liq[col].map(lambda v: None if pd.isna(v) else round(v, 1))
    add(md_table(liq))
    add("")
    add("### 4.4 保修：366.6 亿元，已计提、未来多年度支付")
    add("")
    add(
        f"2026-06-30 预计负债合计 {lagged['items'][9]['amount']/1e5:,.1f} 亿元，其中产品质量保证 "
        f"{(lagged['warranty'].get('product_quality') or 0)/1e5:,.1f} 亿元；按 H1 年化收入计算总口径约 "
        f"{r['warranty_to_revenue_h1']*100:.1f}%、产品质量保证口径约 {r['warranty_pq_to_revenue_h1']*100:.1f}%。"
        f"保修是已销售车辆的未来现金成本，不在当期资本开支或存货中体现；若按 3/5 年支付，年化现金支出约 122/73 亿元（情景假设，公司未披露保修期限）。"
    )
    add("")
    add("## 五、信用与营运资本时滞")
    add("")
    add(
        f"2026-09-30 应收账款 {lagged['items'][6]['amount']/1e5:,.1f} 亿元（含应收款项融资），"
        f"合同资产 {lagged['items'][5]['amount']/1e5:,.1f} 亿元；9M DSO {r['dso']:.1f} 天。"
        f"H1 应收账款 1 年以上占比 {r['ar_over_1y_share']*100:.1f}%；已背书/贴现未到期银行承兑汇票 "
        f"{lagged['items'][16]['amount']/1e5:,.1f} 亿元（终止确认，表外），说明部分应收已提前转为现金。"
        f"应付账款+应付票据 {lagged['items'][13]['amount']/1e5:,.1f} 亿元，9M DPO {r['dpo']:.1f} 天；"
        f"应付职工薪酬/税费/其他应付款等 {lagged['items'][14]['amount']/1e5:,.1f} 亿元。"
    )
    add("")
    add("## 六、量化影响与监测指标")
    add("")
    add("| 时滞项 | 未来影响 | 监测指标 | 证伪/触发条件 |")
    add("|---|---|---|---|")
    add(f"| 在建工程 791.8 亿元 | 未来 D&A 约 40-158 亿元/年；产能与收入 | 转固/新增比率、CIP/总资产、项目进度 | 转固率持续低于 40%、CIP 继续快于收入 |")
    add(f"| 存货 2,215.8 亿元 | 未来 COGS/收入；跌价风险 | DIO、成品天数、存货跌价准备 | DIO >150 天、成品天数继续上升 |")
    add(f"| 合同负债 929.5 亿元 | 未来 1 年内收入 | 合同负债/收入、月度销量 | 合同负债/收入下降、交付不及预期 |")
    add(f"| 递延收益 402.4 亿元 | 未来约 3 年其他收益 | H1 摊销额、递延收益余额 | 摊销速度大幅下降 |")
    add(f"| 保修 366.6 亿元 | 未来多年度维修现金支出 | 保修/年化收入、单车保修 | 保修计提率 >6%、实际维修支出上升 |")
    add(f"| 资本承诺 353.4 亿元 | 未来资本开支/固定资产 | 资本承诺/资本开支、CIP | 资本承诺继续上升而收入不增 |")
    add(f"| 一年内到期债务 433.2 亿元 | 未来 1 年偿债现金 | 现金+交易性金融资产/1年债务、净负债/EBITDA | 覆盖倍数 <1.5x、净负债/EBITDA >1.5x |")
    add(f"| 应收 671.5 亿元 | 未来现金回收 | DSO、1年以上应收占比、票据贴现 | DSO >45 天、1年以上占比 >20% |")
    add("")
    add("## 七、结论")
    add("")
    add("1. **比亚迪的资产负债表里有一条很长的“在途管线”。** 最大的物理时滞是在建工程 791.8 亿元和存货 2,215.8 亿元；前者尚未转固、尚未产生折旧和产能，后者尚未销售、尚未进入 COGS。两者合计 3,007.6 亿元，相当于 FY2025 营业收入的 37.4%。")
    add("2. **合约时滞是双向的。** 合同负债 929.5 亿元和递延收益 402.4 亿元是“现金已到、收入/收益未确认”的正向时滞；应付账款/票据 2,515.7 亿元、保修 366.6 亿元、资本承诺 353.4 亿元和一年内到期债务 433.2 亿元是“义务已发生、现金未支付”的负向时滞。")
    add("3. **流动性缓冲变薄是最需要盯的合约时滞。** 2026-09-30 现金+交易性金融资产 717.2 亿元，对一年内到期银行借款/债券/租赁 433.2 亿元的覆盖为 1.66 倍，低于 FY2025 的 2.82 倍；同时存货和应付票据还在膨胀。")
    add("4. **不能把合同负债当订单 backlog。** 公司没有披露量化在手订单；合同负债只是已收现金的合同义务。海外工厂（巴西、泰国、柬埔寨、匈牙利）和 8 艘滚装船是真实的物理时滞，但公司未披露产能/投资额，无法量化。")
    add("")
    add("## 附录：来源与局限")
    add("")
    add("- 资产负债表数据：2026 三季报（2026-09-30，未审计）。")
    add("- 附注明细：2026 半年报（2026-06-30，未审计）；三季报不披露附注明细。")
    add("- 在建工程/资本承诺/合同负债/递延收益/保修/租赁/流动性风险/产权证书/票据贴现：H1 附注页码见各表“依据”列。")
    add("- FY2025 对比：2025 年年度报告（2025-12-31，经审计）。")
    add("- 月度销量/出口：2026 年 10 月产销快报（未经审计）。")
    add("- 未披露项：订单 backlog、实际产能/利用率、海外工厂投资额/产能、保修期限；报告不做估算。")
    add("")
    return "\n".join(lines)


def _get_commit_investment(lagged: dict[str, Any]) -> float:
    commit = lagged.get("commitments", {})
    value = commit.get("investment")
    if isinstance(value, dict):
        value = value.get("current")
    return float(value or 0.0)


def build_valuation_markdown(v: dict[str, Any], ds: CompanyData) -> str:
    lines: list[str] = []
    add = lines.append
    q = v["quote"]
    prices = v["prices"]
    ttm = v["ttm"]
    mult = v["multiples"].copy()
    imp = v["implied"].copy()
    scen = v["scenarios"].copy()
    er = v["expected_returns"].copy()
    add("# 比亚迪（002594.SZ）：估值水平与市场隐含观点")
    add("")
    add(f"**价格快照：** A 股 {prices['a']:.2f} 元（{q['as_of_a']}）；H 股 {prices['h_hkd']:.2f} 港元 × {q['hkd_cny']:.5f} = {prices['h_cny']:.2f} 元（{q['as_of_h']}）；A/H 溢价 {prices['premium']*100:.1f}%。**单位：** 人民币亿元（除特别注明）。")
    add("")
    add("> 财务数据来自比亚迪官方公告和定期报告；价格来自公开行情快照，汇率来自 Frankfurter。倍数是市场观点，不是公司披露。本报告不构成投资建议。")
    add("")
    add("## 一、价格与股本快照")
    add("")
    add("| 项目 | A 股 | H 股 | A/H 实际股本加权 |")
    add("|---|---:|---:|---:|")
    add(f"| 价格（元/股） | {prices['a']:.2f} | {prices['h_cny']:.2f}（{prices['h_hkd']:.2f} HKD） | {mult.loc[2,'价格（元/股）']:.2f} |")
    add(f"| 股本（亿股） | {v['shares']['a']/1e8:.2f} | {v['shares']['h']/1e8:.2f} | {v['shares']['total']/1e8:.2f} |")
    add(f"| 市值（亿元） | {mult.loc[0,'市值（亿元）']:,.1f} | {mult.loc[1,'市值（亿元）']:,.1f} | {mult.loc[2,'市值（亿元）']:,.1f} |")
    add(f"| P/E TTM | {mult.loc[0,'P/E TTM']:.1f}x | {mult.loc[1,'P/E TTM']:.1f}x | {mult.loc[2,'P/E TTM']:.1f}x |")
    add(f"| P/B（2026Q3） | {mult.loc[0,'P/B（2026Q3）']:.2f}x | {mult.loc[1,'P/B（2026Q3）']:.2f}x | {mult.loc[2,'P/B（2026Q3）']:.2f}x |")
    add("")
    add(f"总股本 {v['shares']['total']/1e8:.2f} 亿股（A 股 {v['shares']['a']/1e8:.2f} 亿、H 股 {v['shares']['h']/1e8:.2f} 亿）。A 股市值按 A 股价格 × A 股股本；H 股市值按 H 股价格 × H 股股本；加权市值 = 两者相加。")
    add("")
    add("## 二、倍数估值")
    add("")
    add("### 2.1 市盈率与市净率")
    add("")
    pe_cols = ["口径", "价格（元/股）", "P/E TTM", "P/E FY2025", "P/E FY2026E", "P/E FY2027E", "P/E FY2028E", "P/E FY2029E", "P/E FY2030E", "P/B（2026Q3）", "P/B FY2025"]
    pe_show = mult[pe_cols].copy()
    for col in pe_cols[1:]:
        pe_show[col] = pe_show[col].map(lambda x: f"{x:,.2f}")
    add(md_table(pe_show))
    add("")
    add("### 2.2 EV 与现金流倍数")
    add("")
    ev_cols = ["口径", "EV/EBITDA TTM", "EV/EBIT TTM", "EV/Sales TTM", "P/OCF TTM", "股息率 FY2025", "PEG（FY2026E/基准增速）"]
    ev_show = mult[ev_cols].copy()
    for col in ev_cols[1:]:
        ev_show[col] = ev_show[col].map(lambda x: f"{x*100:,.2f}%" if col in ("股息率 FY2025",) else f"{x:,.2f}")
    add(md_table(ev_show))
    add("")
    add(f"TTM 口径：归母净利 {ttm['net_profit_parent']/1e8:,.1f} 亿元、营业收入 {ttm['revenue']/1e8:,.1f} 亿元、EBIT {ttm['operating_profit']/1e8:,.1f} 亿元、EBITDA {ttm['ebitda']/1e8:,.1f} 亿元、D&A {ttm['da']/1e8:,.1f} 亿元、经营现金流 {ttm['ocf']/1e8:,.1f} 亿元、资本开支 {ttm['capex']/1e8:,.1f} 亿元、自由现金流 {ttm['fcf']/1e8:,.1f} 亿元；净有息负债 {ttm['net_debt']/1e8:,.1f} 亿元；EPS {ttm['eps']:.2f} 元、BVPS {ttm['bvps']:.2f} 元。")
    add("")
    add("## 三、市场隐含了什么")
    add("")
    add("### 3.1 P/B 反推 ROE")
    add("")
    add("P/B 与可持续 ROE 的关系：**P/B = (ROE − g) / (COE − g)**。给定 COE 和永续增长 g，可以反推当前 P/B 隐含的 ROE。")
    add("")
    imp_show = imp.copy()
    imp_show["P/B（2026Q3）"] = imp_show["P/B（2026Q3）"].map(lambda x: f"{x:.2f}x")
    for col in imp_show.columns[2:]:
        imp_show[col] = imp_show[col].map(lambda x: f"{x*100:.1f}%")
    add(md_table(imp_show))
    add("")
    add(f"公司 FY2025 ROE 15.1%、9M2026 年化 11.7%、基准 FY2026E/2030E 约 11.5%-11.9%。A 股 P/B 2.61x 在 COE 10%、g 3% 下隐含 ROE 约 21.3%，需要 ROE 从当前水平大幅回升；H 股 P/B 1.72x 隐含约 15.1%，接近 FY2025 实际值。")
    add("")
    add("### 3.2 当前价格隐含的 2030 年退出 P/E 与预期回报")
    add("")
    add(f"以基准 FY2030E EPS {v['base_eps']['FY2030E']:.2f} 元计：A 股 {prices['a']:.2f} 元对应 {v['implied_terminal_pe']['A股（全部按A价）']:.1f}x 退出 P/E；H 股 {prices['h_cny']:.2f} 元对应 {v['implied_terminal_pe']['H股（全部按H价）']:.1f}x；加权 {v['implied_terminal_pe']['A/H实际股本加权']:.1f}x。")
    add("")
    er_show = er.copy()
    er_show["价格年化回报"] = er_show["价格年化回报"].map(lambda x: f"{x*100:+.1f}%")
    er_show["含股息年化回报"] = er_show["含股息年化回报"].map(lambda x: f"{x*100:+.1f}%")
    er_show["2030E目标价"] = er_show["2030E目标价"].map(lambda x: f"{x:.2f}")
    add(md_table(er_show))
    add("")
    add("### 3.3 情景隐含价格")
    add("")
    scen_show = scen.copy()
    for col in ["归母净利（亿元）", "EPS（元）", "10x", "12x", "15x", "18x"]:
        scen_show[col] = scen_show[col].map(lambda x: f"{x:,.2f}")
    add(md_table(scen_show))
    add("")
    add(f"当前 A 股 {prices['a']:.2f} 元、H 股 {prices['h_cny']:.2f} 元。A 股位于基准 FY2030E 的 12x-15x 之间；H 股低于基准 12x，接近悲观与基准之间。市场在 A 股定价“基准情景 + 约 13.8x 终值”，在 H 股定价“基准打约 25% 折扣”或更悲观情景。")
    add("")
    add("### 3.4 A/H 溢价")
    add("")
    add(f"A 股 {prices['a']:.2f} 元 vs H 股 {prices['h_cny']:.2f} 元，A/H 溢价 {prices['premium']*100:.1f}%（H 股相对 A 股折价 {prices['premium']/(1+prices['premium'])*100:.1f}%）。同一现金流、同一股本，两个市场给出的 P/E 分别是 {mult.loc[0,'P/E TTM']:.1f}x 和 {mult.loc[1,'P/E TTM']:.1f}x；这本身就是市场观点差异：境内流动性/零售资金 vs 境外机构/地缘风险定价。")
    add("")
    add("## 四、市场观点在什么情况下会出错")
    add("")
    add("1. **A 股乐观情景出错：ROE 没有回到 20% 附近。** A 股 P/B 2.61x 隐含 ROE 约 21%；若 2027 年销量增速 <0、汽车毛利率 <19%、存货/应收回升，基准 FY2027E 归母净利 373.6 亿元可能向悲观 72.8 亿元靠拢。按悲观 FY2027E EPS 0.80 元，A 股 P/E 约 95x；若 P/B 向 H 股 1.72x 收敛，价格约 50 元，较 76.14 元下跌约 34%。")
    add("2. **H 股悲观情景出错：基准复苏被低估。** H 股 P/E 14.5x、P/B 1.72x、2030E 退出 P/E 仅 9.1x；若基准实现，H 股在 12x-15x 退出倍数下含股息年化回报约 7.7%-13.9%，明显高于 A 股。H 股折价可能反映地缘政治/海外风险，但也可能过度外推 2026H1 的销量下滑。")
    add("3. **两者都可能错在资本开支/ROIC。** 在建工程 791.8 亿元转固后，年化 D&A 增量约 40-158 亿元；若 ROIC（不含净现金）停留在 8%-10%，P/B 2.61x 缺乏支撑，H 股 1.72x 也可能只是“合理”。TTM 资本开支 1,292.5 亿元、自由现金流 -565.0 亿元，EV/EBITDA 低不等于 FCF 便宜。")
    add("4. **营运资本/流动性冲击。** 2026-09-30 存货 2,215.8 亿元、净有息负债 339.1 亿元；一年内到期债务 433.2 亿元对现金+交易性金融资产 717.2 亿元覆盖 1.66x。若销量低于预期，存货跌价、应付票据/应付款链条反向收缩，A/H 可能同时杀盈利和估值。")
    add("5. **海外/地缘政治。** 2026H1 境外收入占比 52.6%；关税、欧盟/美国政策、汇率和本地化生产是 H 股折价的重要来源。若海外增长失速，A 股溢价可能更快压缩；若海外持续超预期，H 股折价可能收窄。")
    add("6. **研发资本化/盈利质量。** H1 资本化研发占研发投入 19.2%，高于 FY2025 的 8.61%；若未来摊销上升或产品周期弱化，当前 P/E 可能高估可持续盈利。")
    add("")
    add("## 五、值得追踪的指标")
    add("")
    add("| 维度 | 当前值 | 需要追踪/触发条件 | 为什么重要 |")
    add("|---|---:|---|---|")
    add("| 月度销量/出口 | 2026-10 销量 49.0 万辆，1-10 月 -2.2% | 连续两个月 <40 万辆；出口占比 <30% | 决定收入/产能利用率 |")
    add("| 汽车分部毛利率 | H1 22.3%，FY2025 20.5% | <19% 或连续两个季度下降 | 决定盈利和 P/B 支撑 |")
    add("| 存货天数/成品天数 | 131.1 天/69.7 天 | DIO >150 天、成品天数继续上升 | 跌价/现金占用风险 |")
    add("| 合同负债/交付 | 929.5 亿元，约 45 天收入 | 合同负债/收入下降、交付不及预期 | 未来收入与订单代理 |")
    add("| 在建工程转固 | H1 转固/新增 48.4% | 转固率 <40%、CIP 继续快于收入 | 未来 D&A/产能/ROIC |")
    add("| 资本开支/收入 | 9M 15.4% | >15% 且 FCF 持续为负 | 自由现金流与估值 |")
    add("| 净负债/EBITDA | 9M 净负债 339 亿元 | >1.5x；1 年债务覆盖 <1.2x | 流动性/财务费用 |")
    add("| ROIC（不含净现金） | 9M 年化 8.1% | 持续 <8% 或无法回升至 10%+ | P/B 2.6x 的核心支撑 |")
    add("| 研发费用率/资本化率 | 9M 6.4%/H1 19.2% | 资本化率 >20%、研发费用率继续下降 | 盈利质量/产品周期 |")
    add("| A/H 溢价 | 51.3% | >60% 或 <30% | 市场情绪/资金/风险定价 |")
    add("")
    add("## 六、结论")
    add("")
    add(f"1. **A 股估值不便宜，H 股相对便宜。** A 股 P/E TTM {mult.loc[0,'P/E TTM']:.1f}x、P/B {mult.loc[0,'P/B（2026Q3）']:.2f}x、EV/EBITDA {mult.loc[0,'EV/EBITDA TTM']:.1f}x；H 股 P/E {mult.loc[1,'P/E TTM']:.1f}x、P/B {mult.loc[1,'P/B（2026Q3）']:.2f}x、EV/EBITDA {mult.loc[1,'EV/EBITDA TTM']:.1f}x。A/H 溢价 {prices['premium']*100:.1f}%。")
    add(f"2. **A 股价格要求 ROE 从 11%-15% 回升到约 21%，或使用显著低于 10% 的折现率。** 这是市场对海外扩张、高端化、资本开支周期和竞争格局的乐观定价；H 股隐含 ROE 约 15%，更接近当前实际值。")
    add(f"3. **EV/EBITDA 低是折旧/资本开支造成的，不是 FCF 便宜。** TTM D&A {ttm['da']/1e8:,.1f} 亿元、资本开支 {ttm['capex']/1e8:,.1f} 亿元、FCF {ttm['fcf']/1e8:,.1f} 亿元；EV/EBIT {mult.loc[2,'EV/EBIT TTM']:.1f}x 才是更严格的口径。")
    add(f"4. **市场最可能出错的地方：** A 股对 ROE 回升的假设、H 股对地缘/销量下滑的外推、两者对资本开支回报和营运资本的假设。跟踪上表中的销量、毛利率、存货天数、CIP 转固、资本开支、净负债/覆盖和 A/H 溢价。")
    add("")
    add("## 附录：数据与口径")
    add("")
    add(f"- A 股价格：{q['source_a']}，{q['as_of_a']}，{prices['a']:.2f} 元（盘中）。")
    add(f"- H 股价格：{q['source_h']}，{q['as_of_h']}，{prices['h_hkd']:.2f} 港元（盘中）。")
    add(f"- 汇率：{q['source_fx']}，HKD/CNY {q['hkd_cny']:.5f}，{q['fx_date']}。")
    add(f"- 股本：总股本 {v['shares']['total']:,} 股；A 股 {v['shares']['a']:,} 股；H 股 {v['shares']['h']:,} 股（FY2025 年报 p109）。")
    add("- 财务数据：2026 三季报 TTM、FY2025 年报、2026 半年报；预测为项目基准/悲观/乐观情景，不是市场一致预期。")
    add("- 倍数口径：A 股 = A 价 × 总股本；H 股 = H 价（折人民币）× 总股本；加权 = A 股实际市值 + H 股实际市值；EV = 市值 + 净有息负债（2026-09-30，339.1 亿元，未含超短融）。P/B 用 2026-09-30 归母权益。")
    add(f"- FY2025 分红率约 {v['payout']*100:.1f}%（现金分红/归母净利）；股息率按 FY2025 分红和当前市值计算。")
    add("- 历史半年度 P/E/P/B 分位与事件研究见 `finval valuation-history` 生成的专题报告；本报告不做同业倍数，因为未接入可比公司数据。")
    add("- 价格是盘中快照，不是收盘价；A/H 两个时点不完全同步；估值随价格、汇率和财报更新而变化。")
    add("")
    return "\n".join(lines)


def _vh_x(value: float | None) -> str:
    return "n/a" if value is None or pd.isna(value) else f"{value:.2f}x"


def _vh_pct(value: float | None, signed: bool = True) -> str:
    if value is None or pd.isna(value):
        return "n/a"
    return f"{value*100:+.1f}%" if signed else f"{value*100:.1f}%"


def _signed_yi(value: float | None) -> str:
    if value is None or pd.isna(value):
        return "n/a"
    if abs(float(value)) < 0.5:
        return "0"
    return f"{float(value):+,.0f}"


def _vh_md(headers: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(headers) + " |"]
    out.append("|" + "|".join(["---"] * len(headers)) + "|")
    for row in rows:
        out.append("| " + " | ".join(row) + " |")
    return "\n".join(out)


def build_valuation_history_markdown(h: dict[str, Any], ds: CompanyData) -> str:
    semi = h["semi"].copy()
    events = h["events"].copy()
    stats = h["stats"]
    summary = h["event_summary"].copy()
    mc = build_event_market_cap(h)
    first = semi.iloc[0]
    cur = semi.iloc[-1]
    earn = events[(events["type"] == "财报") & (~events["mechanical"].astype(bool))].copy()
    guide = events[(events["type"] == "指引") & (~events["mechanical"].astype(bool))].copy()
    rate = events[events["type"] == "利率"].copy()
    policy = events[events["type"] == "政策"].copy()
    corp = events[events["type"] == "公告"].copy()

    lines: list[str] = []
    add = lines.append
    add("# 比亚迪（002594.SZ）：历史估值与事件驱动倍数跳变")
    add("")
    add(
        f"**数据截止：** {h['as_of']}（A 股最新价，可能为盘中）。**样本：** 2022H1-2026H2，10 个半年度点；"
        f"财报 19 次、业绩预告 8 次、政策 12 次、利率 8 次、公司公告 4 次（含 1 次机械拆股、1 次 H 股配售完成）。**单位：** 人民币亿元，除特别注明。"
    )
    add("")
    add(
        "> 财务数据来自比亚迪官方公告和定期报告；价格来自公开行情（东方财富日线）；"
        "政策/利率事件来自政府、央行和欧盟官方文件。倍数是市场观点，不是公司披露。本报告不构成投资建议。"
    )
    add("")

    add("## 一、核心结论")
    add("")
    add(
        f"1. **P/E 从 2022H1 的 {first['pe']:.1f}x 降到 {cur['pe']:.1f}x，P/B 从 {first['pb']:.2f}x 降到 {cur['pb']:.2f}x。** "
        f"当前 P/B 是样本最低（中位数 {stats['pb_median']:.2f}x），P/E 位于样本 {stats['pe_percentile']*100:.0f}% 分位、接近中位数 {stats['pe_median']:.1f}x。"
    )
    add(
        f"2. **P/E 的大幅压缩主要发生在 2022-2023 年盈利爆发期，而不是股价下跌。** TTM 归母净利从 {first['ttm_np_yi']:.1f} 亿元升至 FY2023 的 "
        f"{semi.loc[semi['period']=='FY2023','ttm_np_yi'].iloc[0]:.1f} 亿元，P/E 从 {first['pe']:.1f}x 降到 {semi.loc[semi['period']=='FY2023','pe'].iloc[0]:.1f}x；"
        "价格同期是下跌的，但盈利增长更快。"
    )
    add(
        f"3. **2024 年以来 P/E 稳定在 20-27x，P/B 从 {semi.loc[semi['period']=='H1_2024','pb'].iloc[0]:.2f}x 降到 {cur['pb']:.2f}x。** "
        "这一阶段的估值下移主要发生在 P/B：市场不再愿意为账面净资产支付 4-5 倍，而是把 BYD 当作成熟制造业定价。"
    )
    if not earn.empty:
        add(
            f"4. **财报落地后 P/E 多数向下跳变。** 19 次财报的 1 日 P/E 跳变中位数 {earn['pe_jump_1d'].median()*100:+.1f}%，"
            f"{(earn['pe_jump_1d']<-0.02).sum()} 次负向、{(earn['pe_jump_1d']>0.02).sum()} 次正向；"
            "EPS 修正幅度通常大于价格反应，所以“好财报”也经常表现为 P/E 压缩。"
        )
    if not guide.empty:
        add(
            f"5. **业绩预告的好消息被提前定价。** 8 次预告的 1 日 P/E 跳变中位数 {guide['pe_jump_1d'].median()*100:+.1f}%，"
            f"价格反应中位数 {guide['price_1d'].median()*100:+.1f}%；多数盈利上修没有转化为上涨，而是转化为更低的 P/E。"
        )
    add(
        f"6. **宏观事件不是 BYD 倍数的主要驱动。** 利率事件 1 日 P/E 跳变中位数 {rate['pe_jump_1d'].median()*100:+.1f}%、"
        f"政策事件 {policy['pe_jump_1d'].median()*100:+.1f}%，绝对值远小于财报/指引的 {abs(earn['pe_jump_1d'].median())*100:.1f}%/"
        f"{abs(guide['pe_jump_1d'].median())*100:.1f}%；且方向不一致。"
    )
    add(
        f"7. **当前的矛盾不是“P/E 贵不贵”，而是“盈利能否止跌”。** P/E {cur['pe']:.1f}x 接近历史中位数，P/B {cur['pb']:.2f}x 已是历史最低；"
        "如果盈利恢复，P/E 会被动下降；如果盈利继续下修，P/B 低并不构成安全垫。"
    )
    add("")

    add("## 二、方法与口径")
    add("")
    add("### 2.1 半年度期末倍数")
    add("")
    add(
        "- 每个半年度点用**该期已披露的 TTM 财务数据**除以**期末/截至日 A 股价×总股本**。这是一种“期末财务口径”，"
        "财报在期末之后才公告，因此不是可交易的实时倍数；它的用途是描述市场在不同经营阶段愿意支付的倍数。"
    )
    add(
        "- P/E = 期末 A 股价 × A 股等价总股本 ÷ TTM 归母净利；P/B = 同口径市值 ÷ 期末归母权益；"
        "P/S、P/OCF 分别除以 TTM 营业收入、TTM 经营现金流。"
    )
    add(
        "- 2025-07-29 A 股执行 10 送 8 转 12（3 倍拆股），股价和每股指标按 3 倍机械调整；P/E、P/B 不受影响。"
        "H 股拆股时点与 A 股不同步；本文 A 股 P/E 使用 A 股等价总股本，避免用未拆股的 A 价乘以已拆股的 H 股本。"
    )
    add("")
    add("### 2.2 事件窗口")
    add("")
    add(
        "- 事件日：财报/指引/公司公告取公告日后的第一个交易日（公告通常在收盘后）；政策/利率取公告日当日或下一个交易日，"
        "按信息是否在开盘前公开区分。"
    )
    add(
        "- “前”倍数用事件日前一交易日收盘价和**事件前最新已披露 TTM**；“后”倍数用事件日收盘价和**事件后的新 TTM**。"
        "财报/指引的 P/E 跳变因此同时包含价格反应和 EPS 修正；政策/利率/公司公告的 TTM 不变，跳变等于价格反应。"
    )
    add(
        "- 比亚迪没有正式的年度收入/利润指引；本文把“业绩预告”作为指引类事件。业绩预告没有完整报表，"
        "用预告区间中值构造“指引隐含 TTM 归母净利”：FY 预告直接用中值；"
        "Q1/H1/9M 预告 = 上年 FY + 本期预告中值 − 上年同期实际值。"
    )
    add(
        "- 5 日/20 日窗口从事件日收盘算起。样本只有 4.5 年，事件窗口可能重叠；2026-11-24 事件距数据截止只有 4 个交易日，5 日/20 日窗口均被截断。"
    )
    add("")

    add("## 三、半年度估值水平")
    add("")
    add("### 3.1 倍数表")
    add("")
    rows = []
    for _, r in semi.iterrows():
        rows.append(
            [
                r["label"],
                str(pd.Timestamp(r["date"]).date()),
                f"{r['price']:.2f}",
                f"{r['market_cap_yi']:,.0f}",
                f"{r['ttm_np_yi']:,.1f}",
                _vh_x(r["pe"]),
                f"{r['parent_equity_yi']:,.0f}",
                _vh_x(r["pb"]),
                _vh_x(r["ps"]),
                _vh_x(r["p_ocf"]),
            ]
        )
    add(_vh_md(["半年度", "期末日", "A股价（元）", "市值（亿元）", "TTM归母（亿元）", "P/E", "归母权益（亿元）", "P/B", "P/S", "P/OCF"], rows))
    add("")
    add("### 3.2 变动与每股指标")
    add("")
    rows = []
    for _, r in semi.iterrows():
        rows.append(
            [
                r["label"],
                f"{r['eps']:.2f}",
                f"{r['bvps']:.2f}",
                _vh_pct(r["ttm_np_yoy"]),
                _vh_pct(r["price_return_adj"]),
                _vh_pct(r["pe_change"]),
                _vh_pct(r["pb_change"]),
            ]
        )
    add(_vh_md(["半年度", "TTM EPS（元）", "BVPS（元）", "TTM归母同比", "价格收益（前复权）", "P/E变化", "P/B变化"], rows))
    add("")
    add(
        "注：EPS/BVPS 按当期股本计算，2025-07-29 的 3 倍拆股会造成每股指标机械下降 2/3，不能直接跨期比较；"
        "P/E、P/B 和价格收益（前复权）不受影响。2025 年 6-7 月 H 股与 A 股拆股时点不同步，"
        "3.1 的市值/P/E 按 A 股等价总股本计算（H 股按 1/3 折算），不是交易所口径的实际总股本。"
    )
    add("")
    add("![半年度市值、P/E与P/B](charts/09_valuation_history.png)")
    add("")
    add(
        f"市值路径与倍数并不同步：2022H1 市值 {first['market_cap_yi']:,.0f} 亿元，FY2023 降至 "
        f"{semi.loc[semi['period']=='FY2023','market_cap_yi'].iloc[0]:,.0f} 亿元，2025H1 回升至 "
        f"{semi.loc[semi['period']=='H1_2025','market_cap_yi'].iloc[0]:,.0f} 亿元，当前 "
        f"{cur['market_cap_yi']:,.0f} 亿元。市值的高点对应 P/E 23.9x、P/B 4.34x，而不是估值最贵的时候；"
        "2022H1 的 P/E 177.6x 对应的是盈利底部，不是市值高点。"
    )
    add("")
    add("### 3.3 三个阶段")
    add("")
    add(
        f"**第一阶段（2022H1-2023H2）：盈利爆发把 P/E 从 {first['pe']:.1f}x 打到 {semi.loc[semi['period']=='FY2023','pe'].iloc[0]:.1f}x。** "
        f"2022H1 的 TTM 归母只有 {first['ttm_np_yi']:.1f} 亿元，市场按成长股定价，P/B 高达 {first['pb']:.2f}x；"
        "随后 2022-2023 年盈利连续翻倍，P/E 被动压缩，P/B 也从 10x 降到 4x 附近。"
    )
    add(
        f"**第二阶段（2024-2025H1）：P/E 在 20-24x、P/B 在 4-5x 震荡。** FY2024 TTM 归母 {semi.loc[semi['period']=='FY2024','ttm_np_yi'].iloc[0]:.1f} 亿元、"
        f"P/E {semi.loc[semi['period']=='FY2024','pe'].iloc[0]:.1f}x；2025H1 TTM 归母 {semi.loc[semi['period']=='H1_2025','ttm_np_yi'].iloc[0]:.1f} 亿元、P/E "
        f"{semi.loc[semi['period']=='H1_2025','pe'].iloc[0]:.1f}x。盈利见顶，但市场仍愿意给 4x 以上 P/B。"
    )
    add(
        f"**第三阶段（2025H2-2026H2）：盈利下修，P/E 先升后降，P/B 持续下杀。** FY2025 TTM 归母 {semi.loc[semi['period']=='FY2025','ttm_np_yi'].iloc[0]:.1f} 亿元、"
        f"P/E {semi.loc[semi['period']=='FY2025','pe'].iloc[0]:.1f}x、P/B {semi.loc[semi['period']=='FY2025','pb'].iloc[0]:.2f}x；"
        f"当前 TTM 归母 {cur['ttm_np_yi']:.1f} 亿元、P/E {cur['pe']:.1f}x、P/B {cur['pb']:.2f}x。"
        "盈利下修时 P/E 本应上升，但 P/B 下杀得更快，说明市场在下调长期 ROE/增长假设，而不是单纯按周期盈利定价。"
    )
    add(
        f"把 P/B 与 TTM ROE 放在一起：2022H1 P/B {first['pb']:.2f}x / ROE {first['ttm_np_yi']/first['parent_equity_yi']*100:.1f}%；"
        f"FY2023 P/B {semi.loc[semi['period']=='FY2023','pb'].iloc[0]:.2f}x / ROE "
        f"{semi.loc[semi['period']=='FY2023','ttm_np_yi'].iloc[0]/semi.loc[semi['period']=='FY2023','parent_equity_yi'].iloc[0]*100:.1f}%；"
        f"FY2025 P/B {semi.loc[semi['period']=='FY2025','pb'].iloc[0]:.2f}x / ROE "
        f"{semi.loc[semi['period']=='FY2025','ttm_np_yi'].iloc[0]/semi.loc[semi['period']=='FY2025','parent_equity_yi'].iloc[0]*100:.1f}%；"
        f"当前 P/B {cur['pb']:.2f}x / ROE {cur['ttm_np_yi']/cur['parent_equity_yi']*100:.1f}%。"
        f"FY2023 到当前，P/B 下降 {abs((cur['pb']/semi.loc[semi['period']=='FY2023','pb'].iloc[0]-1)*100):.1f}%，"
        f"ROE 下降 {abs((cur['ttm_np_yi']/cur['parent_equity_yi'])/(semi.loc[semi['period']=='FY2023','ttm_np_yi'].iloc[0]/semi.loc[semi['period']=='FY2023','parent_equity_yi'].iloc[0])*100-100):.1f}%；"
        "P/B 降幅略小于 ROE，P/E 从 19.2x 升到 22.0x，说明市场仍保留一定的龙头/增长溢价，而不是完全按当前 ROE 定价。"
    )
    add("")

    add("## 四、财报与指引：EPS 修正主导倍数跳变")
    add("")
    add("### 4.1 财报事件")
    add("")
    rows = []
    for _, r in earn.sort_values("date").iterrows():
        rows.append(
            [
                str(pd.Timestamp(r["date"]).date()),
                r["title"],
                _vh_pct(r["price_1d"]),
                _vh_pct(r["eps_revision"]),
                _vh_x(r["pe_pre"]),
                _vh_x(r["pe_post"]),
                _vh_pct(r["pe_jump_1d"]),
                _vh_pct(r["pb_jump_1d"]),
                r["direction"],
            ]
        )
    add(_vh_md(["公告日", "事件", "价格1日", "EPS修正", "P/E前", "P/E后", "P/E跳变", "P/B跳变", "方向"], rows))
    add("")
    add(
        "注：方向按 1 日 P/E 跳变 ±2% 判定。2025-04-26 的 P/B 跳变 -22.9% 包含 2025Q1 H 股配售完成带来的归母权益跳升"
        "（1,852→2,334 亿元），不是单纯估值下杀；同日 P/E 跳变 -12.8% 更接近盈利/价格反应。"
    )
    add("")
    add("### 4.2 业绩预告事件")
    add("")
    rows = []
    for _, r in guide.sort_values("date").iterrows():
        rows.append(
            [
                str(pd.Timestamp(r["date"]).date()),
                r["period"],
                f"{r['low_yi']:.1f}-{r['high_yi']:.1f}",
                f"{r['mid_yi']:.1f}",
                f"{r['ttm_post_kyuan']/1e5:.1f}",
                _vh_pct(r["price_1d"]),
                _vh_pct(r["eps_revision"]),
                _vh_pct(r["pe_jump_1d"]),
                r["direction"],
            ]
        )
    add(_vh_md(["公告日", "预告期", "预告区间（亿元）", "中值", "指引隐含TTM（亿元）", "价格1日", "EPS修正", "P/E跳变", "方向"], rows))
    add("")
    add("![事件跳变](charts/10_event_jumps.png)")
    add("")
    add("### 4.3 事件类型汇总")
    add("")
    rows = []
    for typ in ("财报", "指引", "政策", "利率", "公告"):
        g = events[
            (events["type"] == typ)
            & (~events["mechanical"].astype(bool))
            & (~events["capital_raise"].astype(bool))
        ]
        if g.empty:
            continue
        rows.append(
            [
                typ,
                str(len(g)),
                _vh_pct(g["pe_jump_1d"].median()),
                _vh_pct(g["pe_jump_5d"].median()),
                f"{(g['pe_jump_1d']<-0.02).sum()}/{(g['pe_jump_1d']>0.02).sum()}",
            ]
        )
    add(_vh_md(["事件类型", "样本数", "1日P/E中位", "5日P/E中位", "负向/正向（±2%）"], rows))
    add("")
    add("注：汇总表剔除 2025-07-29 的机械拆股和 2025-03-11 的 H 股配售完成；拆股见 5.2，融资/拆股的市值拆解见 6.3。")
    add("")
    add("### 4.4 怎么读这些跳变")
    add("")
    add(
        f"- **财报的 P/E 跳变中位数 {earn['pe_jump_1d'].median()*100:+.1f}%，但价格反应中位数只有 {earn['price_1d'].median()*100:+.1f}%。** "
        "P/E 的主要变动来自 EPS 修正，而不是股价。2022-2023 年 EPS 大幅上修，P/E 被动压缩 12%-43%；"
        "2025 年至 2026Q1 EPS 下修，P/E 被动扩张 2%-18%；2026H1 起 EPS 重新上修。"
    )
    add(
        f"- **2026 年出现拐点信号。** FY2025 年报和 2026Q1 的 EPS 修正分别为 "
        f"{earn.loc[earn['title'].str.contains('FY2025'),'eps_revision'].iloc[0]*100:+.1f}%、"
        f"{earn.loc[earn['title'].str.contains('Q1_2026'),'eps_revision'].iloc[0]*100:+.1f}%，P/E 向上跳；"
        f"但 2026H1 和 9M2026 的 EPS 修正转为 "
        f"{earn.loc[earn['title'].str.contains('H1_2026'),'eps_revision'].iloc[0]*100:+.1f}%、"
        f"{earn.loc[earn['title'].str.contains('9M_2026'),'eps_revision'].iloc[0]*100:+.1f}%，P/E 重新向下。"
        "盈利预期的方向仍未稳定。"
    )
    add(
        f"- **业绩预告 8 次全部为负向 P/E 跳变，中位数 {guide['pe_jump_1d'].median()*100:+.1f}%，价格中位数 {guide['price_1d'].median()*100:+.1f}%。** "
        "这不是“预告不好”，而是预告之前市场已经按更高的盈利预期定价；预告只是把预期兑现，P/E 随 EPS 上修而下降。"
    )
    add(
        "- **事件窗口有重叠。** 2023-06-20 的 LPR 与 2023-06-21 的购置税政策相邻，2024-07-04 的欧盟临时关税与 2024-07-25 的以旧换新相邻；"
        "1 日窗口相对干净，5/20 日窗口只能作为方向参考。"
    )
    add("")

    add("## 五、政策、利率与公司公告")
    add("")
    add("### 5.1 政策与利率事件")
    add("")
    direction_cn = {"positive": "正面", "negative": "负面", "ambiguous": "不确定"}
    rows = []
    for _, r in events[events["type"].isin(["政策", "利率"])].sort_values("date").iterrows():
        star = "*" if (bool(r.get("truncated_5d")) or bool(r.get("truncated_20d"))) else ""
        rows.append(
            [
                str(pd.Timestamp(r["date"]).date()),
                r["type"],
                r["title"],
                direction_cn.get(str(r.get("expected_direction", "")), "n/a"),
                _vh_pct(r["price_1d"]),
                _vh_pct(r["price_5d"]),
                _vh_pct(r["pe_jump_1d"]),
                _vh_pct(r["pe_jump_5d"]),
                _vh_pct(r["pe_jump_20d"]) + star,
                r["direction"],
            ]
        )
    add(_vh_md(["日期", "类型", "事件", "预期方向", "价格1日", "价格5日", "P/E 1日", "P/E 5日", "P/E 20日", "实际方向"], rows))
    add("")
    add("* 2026-11-24 事件距数据截止仅 4 个交易日，5 日/20 日窗口均被截断。实际方向按 1 日 P/E 跳变 ±2% 判定；5/20 日方向可能不同。")
    add("")
    add("### 5.2 公司公告")
    add("")
    rows = []
    for _, r in corp.sort_values("date").iterrows():
        mech = bool(r["mechanical"])
        rows.append(
            [
                str(pd.Timestamp(r["date"]).date()),
                r["title"],
                _vh_pct(r["price_1d"]),
                "—" if mech else _vh_pct(r["price_5d"]),
                "—" if mech else _vh_pct(r["price_20d"]),
                _vh_pct(r["eps_revision"]),
                _vh_pct(r["pe_jump_1d"]),
                "机械" if mech else r["direction"],
            ]
        )
    add(_vh_md(["日期", "事件", "价格1日", "价格5日", "价格20日", "EPS修正", "P/E 1日", "方向"], rows))
    add("")
    add(
        "注：配售的股本稀释在 2025-03-11 完成，事件日 2025-03-03 的 EPS/P/E 尚未计入新增股份；"
        "-4.3% 的 1 日价格反应已包含市场对稀释的定价。2025-03-11 完成日 P/E +4.3% 主要来自股本增加，"
        "不能解读为估值扩张；市值拆解见 6.3。拆股行的 5/20 日价格变化仍受拆股影响，故不展示。"
    )
    add("")
    add(
        f"- **利率事件：** 1 日 P/E 跳变中位数 {rate['pe_jump_1d'].median()*100:+.1f}%、5 日 {rate['pe_jump_5d'].median()*100:+.1f}%；"
        "方向偏正，但单次离散度大。2024-09-24 一揽子政策 1 日 +1.7%、5 日 +31.0%；2024-12-02 10Y 国债收益率跌破 2% 当日 +2.8%；"
        "2022-08-22 降息后 20 日反而 -14.1%。降息不是 BYD 倍数扩张的充分条件。"
    )
    add(
        f"- **产业政策：** 1 日 P/E 跳变中位数 {policy['pe_jump_1d'].median()*100:+.1f}%、5 日 {policy['pe_jump_5d'].median()*100:+.1f}%。"
        "以旧换新在 5 日窗口偏正（2024-03-13 +6.5%、2024-04-26 +4.0%）；欧盟关税 1 日反应小，但 20 日偏负"
        "（2024-07-04 -4.0%、2024-10-29 -8.0%）；2026-01-01 购置税减半后 20 日 -10.9%。政策更多改变远期销量/风险偏好，而不是当期 EPS。"
    )
    add(
        "- **公司公告：** H 股配售公告 1 日 -4.3%，5 日 -2.7%、20 日 +1.5%，市场先交易稀释、后回到基本面；"
        "2025-03-11 配售完成日市值 +437 亿元，其中股本效应 +455 亿元、价格效应 -18 亿元，是募资带来的市值增加，不是价值重估；"
        "2025-07-29 的 3 倍拆股是机械跳变（价格 -66.9%、EPS -66.7%、P/E -0.8%），不是估值下杀；"
        "2026-06-09 美国国防部名单 1 日 -1.7%、5 日 -4.8%、20 日 -5.5%，地缘风险有持续折价。"
    )
    add("")

    add("## 六、事件驱动的市值与估值变化")
    add("")
    add(
        "市值 = A 股价 × A 股等价总股本 = TTM 归母净利 × P/E。事件日同时看三个数："
        "**市值变了多少、价格/股本各贡献多少、EPS 修正与 P/E 跳变谁主导**。"
        "市值变化大不等于估值变化大：财报/指引会同时改变分子（价格）和分母（TTM 盈利），"
        "融资/拆股则主要改变股本。"
    )
    add("")
    add("### 6.1 事件日市值变化")
    add("")
    mc_events = mc["events"]
    rows = []
    for _, r in mc["largest"].iterrows():
        rows.append(
            [
                str(pd.Timestamp(r["date"]).date()),
                r["type"],
                str(r["title"]),
                f"{r['mc_pre_yi']:,.0f}→{r['mc_post_yi']:,.0f}",
                _signed_yi(r["mc_change_yi"]),
                _vh_pct(r["mc_change_pct"]),
                _signed_yi(r["price_effect_yi"]),
                _signed_yi(r["share_effect_yi"]),
                _vh_pct(r["np_revision"]) if r["type"] in ("财报", "指引") else "—",
                _vh_pct(r["pe_jump_1d"]),
            ]
        )
    add(_vh_md(["日期", "类型", "事件", "市值前→后（亿元）", "ΔMC（亿元）", "ΔMC%", "价格效应", "股本效应", "EPS修正", "P/E跳变"], rows))
    add("")
    add("![事件日市值变化](charts/11_event_market_cap.png)")
    add("")
    add("### 6.2 市值变化来自盈利还是估值？")
    add("")
    add(
        "把财报/指引事件放在“EPS 修正 × 价格反应”平面上：右上角是盈利上修且股价上涨，"
        "左上角是盈利上修但股价下跌（估值压缩），右下角是盈利下修但股价上涨（估值扩张），"
        "左下角是双杀。气泡大小是事件日市值变化的绝对值。"
    )
    add("")
    add("![EPS修正与价格反应](charts/12_eps_price_quadrant.png)")
    add("")
    add("### 6.3 融资与拆股：市值变化的“假动作”")
    add("")
    special = mc_events[
        mc_events["title"].astype(str).str.contains("配售|拆股", regex=True)
    ].sort_values("date")
    rows = []
    for _, r in special.iterrows():
        rows.append(
            [
                str(pd.Timestamp(r["date"]).date()),
                str(r["title"]),
                _signed_yi(r["mc_change_yi"]),
                _signed_yi(r["price_effect_yi"]),
                _signed_yi(r["share_effect_yi"]),
                _vh_pct(r["pe_jump_1d"]),
            ]
        )
    add(_vh_md(["日期", "事件", "ΔMC（亿元）", "价格效应", "股本效应", "P/E跳变"], rows))
    add("")
    for finding in mc["findings"]:
        add(f"- {finding}")
    add("")
    add("## 七、历史估值对当前的含义")
    add("")
    add(
        f"当前 A 股市值约 {cur['market_cap_yi']:,.0f} 亿元、TTM 归母 {cur['ttm_np_yi']:.1f} 亿元、归母权益 {cur['parent_equity_yi']:,.0f} 亿元。"
        f"P/E {cur['pe']:.1f}x 位于样本 {stats['pe_percentile']*100:.0f}% 分位，P/B {cur['pb']:.2f}x 是样本最低（中位数 {stats['pb_median']:.2f}x）。"
    )
    add("")
    add("### 7.1 三种盈利路径下的估值")
    add("")
    add("| 情景 | TTM归母（亿元） | 当前市值下P/E | 当前P/B | 含义 |")
    add("|---|---:|---:|---:|---|")
    for label, np_yi, note in [
        ("盈利恢复到 400 亿元", 400.0, "P/E 降到约 17x；若市场愿意给 24x，市值有约 38% 空间"),
        ("盈利维持 316 亿元", 316.0, "P/E 约 22x，接近历史中位数；P/B 2.6x 对应 ROE 约 12%"),
        ("盈利降到 250 亿元", 250.0, "P/E 约 28x；若 P/E 回到 20x，市值有约 28% 下行"),
    ]:
        pe = cur["market_cap_yi"] / np_yi
        add(f"| {label} | {np_yi:.0f} | {pe:.1f}x | {cur['pb']:.2f}x | {note} |")
    add("")
    add(
        "这张表说明：**P/B 低不等于便宜，P/E 中位数也不等于贵。** 当前市值对应约 22x TTM 盈利；"
        "如果盈利回到 400 亿元，P/E 会被动降到 17x，估值反而显得便宜；如果盈利跌到 250 亿元，22x 会变成 28x。"
        "历史上市值/盈利的分子分母同时变化，单看 P/E 分位容易误判。"
    )
    add("")
    add("### 7.2 市场可能错在哪里")
    add("")
    add(
        f"1. **市场可能错在把 P/B 低当作便宜：{cur['pb']:.1f}x 仍隐含约 {cur['pb']*0.07+0.03:.0%} ROE。** 当前 P/B 是样本最低，但按简单永续模型"
        f"（P/B=(ROE−g)/(COE−g)，COE 10%、g 3%）反推，仍要求 ROE 约 {cur['pb']*0.07+0.03:.0%}。"
        f"只有 ROE 回到约 {cur['pb']*0.07+0.03:.0%}，{cur['pb']:.1f}x P/B 才有支撑；如果 ROE 停在 10%-12%，"
        f"{cur['pb']:.1f}x 并不便宜，P/B 仍有下修空间。"
    )
    add(
        "2. **市场也可能高估 P/E 的均值回归。** P/E 22x 接近历史中位数，但历史中位数对应的是 2023-2025 年盈利上行期；"
        "当前 TTM 盈利仍在 2025 年高点下方。如果 2027 年销量/价格战再次下修，P/E 会被动抬升，而不是均值回归。"
    )
    add(
        "3. **政策/利率不是主要变量。** 历史事件研究表明，降息/政策对 BYD 的 1 日倍数影响通常只有 0-2%，"
        "而财报/指引的 P/E 跳变中位数是 -10% 到 -18%。跟踪宏观事件不如跟踪销量、毛利率和 TTM 盈利。"
    )
    add("")
    add("### 7.3 值得跟踪的指标")
    add("")
    add("| 维度 | 当前值 | 触发条件 | 为什么重要 |")
    add("|---|---:|---|---|")
    add(f"| TTM 归母净利 | {cur['ttm_np_yi']:.1f} 亿元 | 连续两个季度下修 / 回升至 350 亿元以上 | 决定 P/E 的分母 |")
    add(f"| P/B | {cur['pb']:.2f}x | 跌破 2.3x / 回升至 3.5x | 决定账面倍数的安全垫 |")
    add(f"| P/E | {cur['pe']:.1f}x | 超过 30x / 低于 18x | 历史区间 19-27x（2024 年以来） |")
    add("| 汽车分部毛利率 | 2026H1 22.3% | <19% 或连续两个季度下降 | 盈利/ROE 的核心 |")
    add("| 月度销量/出口 | 2026-10 49.0 万辆 | 连续两个月 <40 万辆；出口占比 <30% | 收入/产能利用率 |")
    add("| 存货天数 | 2026Q3 131 天 | >150 天；成品天数继续上升 | 跌价/现金占用 |")
    add("| A/H 溢价 | 约 51% | >60% / <30% | 市场情绪/资金/风险定价 |")
    add("")
    add("## 八、结论")
    add("")
    add(
        f"1. **BYD 的历史是一部“P/E 压缩、P/B 下杀”的历史。** P/E 从 {first['pe']:.1f}x 降到 {cur['pe']:.1f}x，"
        f"P/B 从 {first['pb']:.2f}x 降到 {cur['pb']:.2f}x；前者主要靠盈利增长，后者主要靠市场下调长期 ROE/增长假设。"
    )
    add(
        f"2. **财报和指引是倍数跳变的主要来源，宏观事件不是。** 财报 P/E 跳变中位数 {earn['pe_jump_1d'].median()*100:+.1f}%、"
        f"指引 {guide['pe_jump_1d'].median()*100:+.1f}%、利率 {rate['pe_jump_1d'].median()*100:+.1f}%、政策 {policy['pe_jump_1d'].median()*100:+.1f}%。"
        "跟踪 BYD 的估值，优先跟踪盈利修正，而不是降息/政策标题。"
    )
    add(
        f"3. **当前 P/E 接近中位数、P/B 处于历史最低。** 这不是一个“整体便宜”或“整体贵”的位置，而是一个**分歧位置**："
        "P/B 在说市场已经把 BYD 当成熟制造业；P/E 在说盈利还没有证明能止跌。下一步的关键变量是 TTM 盈利的方向，而不是倍数本身。"
    )
    add("")
    add("## 附录：数据与口径")
    add("")
    add("- 财务数据：比亚迪 2022-2026 年定期报告（年报、半年报、一季报、三季报），共 19 份；所有报表科目保留 PDF 页码和 SHA-256。")
    add("- 价格：东方财富 A 股日线（002594），2021-12-01 至 2026-12-01；不复权价用于市值，前复权价用于价格收益。")
    add("- 股本：2,911,142,855 股（2024-05-10 前）→ 2,909,265,855 股（回购注销后）→ 3,039,065,855 股（2025-03-11 H 股配售完成）→ 9,117,197,565 股（2025-07-29 10 送 8 转 12）。")
    add("- 事件来源：财报/预告/公司公告来自巨潮资讯网；政策/利率来自 gov.cn、pbc.gov.cn、mofcom.gov.cn、ndrc.gov.cn、EUR-Lex；2024-12-02 的 10Y 国债收益率里程碑为市场数据（Reuters/Investing.com）。完整事件表和 URL 见 `valuation_history_events.csv`。")
    add("- 事件日市值变化、价格/股本效应与盈利/估值拆解见 `event_market_cap.csv` 和 `event_market_cap_summary.csv`；交互式版本见 `valuation_dashboard.html`。")
    add("- 业绩预告中值为区间中点；指引隐含 TTM 为项目计算，不是公司披露。政策/利率事件的“预期方向”是事后标注，不是市场一致预期。")
    add("- 本文只覆盖 A 股；H 股与 A 股拆股时点不同步，A/H 溢价历史需单独处理。")
    add("- 利率事件用 LPR 和 10Y 国债收益率；未单独覆盖比亚迪公司债发行利率（发行频率低，公告日与定价日不同）。")
    add("- 半年度表存在“期末财务口径”的前视偏差；事件表用事件前最新报表避免前视，但公告时点按收盘后处理，可能与实际盘中反应有 1 日误差。")
    add("- 样本仅 4.5 年，经历了一轮完整的新能源车景气周期和价格战，不能外推为长期均值。")
    add("")
    return "\n".join(lines)


def build_manufacturing_markdown(man: dict[str, Any]) -> str:
    lines: list[str] = []
    add = lines.append
    add("## 十、制造业运营：产量、销量、存货、毛利、资本开支与 ROE")
    add("")
    add(
        "本节只使用比亚迪官方公告和定期报告的“总量、分部、月度、类别”数据。"
        "销量为批发口径，不是终端零售；汽车分部收入含电池、零部件、售后，不是纯整车 ASP；"
        "年报“产能状况”口径不可靠，因此不计算产能利用率。"
    )
    add("")

    add("### 10.1 产量与销量")
    add("")
    vol = man["volumes"]
    rows = []
    for _, r in vol.iterrows():
        rows.append(
            [
                r["period"],
                "n/a" if pd.isna(r["production_wan"]) else f"{r['production_wan']:,.1f}",
                "n/a" if pd.isna(r["sales_wan"]) else f"{r['sales_wan']:,.1f}",
                "n/a" if pd.isna(r["gap_wan"]) else f"{r['gap_wan']:+,.1f}",
                "n/a" if pd.isna(r["sales_yoy"]) else _vh_pct(r["sales_yoy"]),
                "n/a" if pd.isna(r["export_wan"]) else f"{r['export_wan']:,.1f}",
                "n/a" if pd.isna(r["export_share"]) else _vh_pct(r["export_share"], signed=False),
            ]
        )
    add(_vh_md(["期间", "产量（万辆）", "销量（万辆）", "产销差（万辆）", "销量同比", "出口（万辆）", "出口占销量"], rows))
    add("")
    add("![产量销量存货](charts/13_manufacturing_volume_inventory.png)")
    add("")
    add(
        "2023/2024 年是销量爆发期（+67.8%/+41.3%），2025 年降到 +7.7%，2026 年 1-10 月 -2.2%；"
        "7-10 月同比 +16.5%、Q3 单季 +18.7%，恢复主要由海外和产品结构驱动。"
        "2026 年 1-10 月出口约 151.3 万辆，占销量 41.8%；2026H1 出口占销量 43.8%，但海外收入占 52.6%，海外单价/结构更高。"
    )
    add("")

    add("### 10.2 存货：当前最大的运营异常")
    add("")
    inv = man["inventory"]
    rows = []
    for _, r in inv.iterrows():
        rows.append(
            [
                r["period"],
                "n/a" if pd.isna(r["inventory_yi"]) else f"{r['inventory_yi']:,.1f}",
                "n/a" if pd.isna(r["finished_goods_yi"]) else f"{r['finished_goods_yi']:,.1f}",
                "n/a" if pd.isna(r["provision_yi"]) else f"{r['provision_yi']:,.1f}",
                "n/a" if pd.isna(r["dio"]) else f"{r['dio']:.1f}",
                "n/a" if pd.isna(r["fg_days"]) else f"{r['fg_days']:.1f}",
            ]
        )
    add(_vh_md(["期间", "存货（亿元）", "库存商品（亿元）", "跌价准备（亿元）", "存货天数", "成品天数"], rows))
    add("")
    add(
        f"2026Q3 存货 {inv.iloc[-1]['inventory_yi']:,.0f} 亿元，较 2025 年末增长 "
        f"{(inv.iloc[-1]['inventory_yi']/inv.iloc[3]['inventory_yi']-1)*100:.1f}%；"
        f"存货天数从 {inv.iloc[3]['dio']:.0f} 天升到 {inv.iloc[-1]['dio']:.0f} 天。"
        f"2026H1 库存商品 {inv.iloc[-2]['finished_goods_yi']:,.0f} 亿元、成品天数 {inv.iloc[-2]['fg_days']:.0f} 天。"
        "2026 年 1-10 月产量仅比销量多 0.5 万辆，库存上升不能简单归因于整车滞销，更可能来自海外备货/在途、零部件和在产品；"
        "但成品库存和跌价准备仍需跟踪。"
    )
    add("")

    add("### 10.3 分部毛利：汽车有韧性，电子是拖累")
    add("")
    seg = man["segments"]
    rows = []
    for _, r in seg.iterrows():
        rows.append(
            [
                r["period"],
                f"{r['auto_revenue_yi']:,.1f}",
                _vh_pct(r["auto_gm"], signed=False),
                f"{r['electronics_revenue_yi']:,.1f}",
                _vh_pct(r["electronics_gm"], signed=False),
                _vh_pct(r["consolidated_gm"], signed=False),
                f"{r['auto_revenue_per_vehicle_wan']:.1f}",
                f"{r['auto_gp_per_vehicle_wan']:.1f}",
            ]
        )
    add(_vh_md(["期间", "汽车收入（亿元）", "汽车毛利率", "电子收入（亿元）", "电子毛利率", "合并毛利率", "汽车收入/辆（万元）", "汽车毛利/辆（万元）"], rows))
    add("")
    add(
        "2026H1 汽车毛利率 22.3%，同比 +2.0pp；汽车收入/辆 15.2 万元、毛利/辆 3.4 万元，分别同比 +8.0%/+18.4%。"
        "电子毛利率 5.04%，是毛利率拖累，但电子分部利润总额只有 1.94 亿元，主要影响毛利率读数，不是利润主引擎。"
        "海外收入占比 52.6%、海外分地区毛利率 21.7% vs 国内 15.7%，是汽车毛利率韧性的重要来源。"
    )
    add("")

    add("### 10.4 资本开支与 ROE")
    add("")
    capex = man["capex"]
    rows = []
    for _, r in capex.iterrows():
        rows.append(
            [
                r["period"],
                f"{r['capex_yi']:,.1f}",
                _vh_pct(r["capex_to_revenue"], signed=False),
                f"{r['capex_to_da']:.2f}x",
                f"{r['ocf_yi']:,.1f}",
                f"{r['fcf_yi']:+,.1f}",
                _vh_pct(r["roic_ex_cash"], signed=False),
                f"{r['invested_capital_ex_cash_yi']:,.0f}",
            ]
        )
    add(_vh_md(["期间", "资本开支（亿元）", "资本开支/收入", "资本开支/D&A", "经营现金流（亿元）", "FCF（亿元）", "ROIC（不含净现金）", "投入资本（亿元）"], rows))
    add("")
    roe = man["roe"]
    rows = []
    for _, r in roe.iterrows():
        rows.append(
            [
                r["period"],
                _vh_pct(r["net_margin"], signed=False),
                f"{r['asset_turnover']:.2f}",
                f"{r['equity_multiplier']:.2f}",
                _vh_pct(r["roe"], signed=False),
                _vh_pct(r["roic_ex_cash"], signed=False),
            ]
        )
    add(_vh_md(["期间", "净利率", "资产周转率", "权益乘数", "ROE", "ROIC（不含净现金）"], rows))
    add("")
    add("![分部毛利资本开支回报](charts/14_manufacturing_margin_capex_roe.png)")
    add("")
    add(
        "2025 年资本开支 1,568 亿元、FCF -977 亿元；2026 年 1-9 月资本开支 874 亿元、FCF -329 亿元，"
        "capex/收入 15.4%、capex/D&A 1.44x。不含净现金的投入资本从 FY2024 的 2,150 亿元增至 2026 年 9M 的 3,743 亿元（+74%），"
        "ROIC 从 19.7% 降到 8.1%。在建工程 791.8 亿元、资本承诺 353.4 亿元，重资产周期尚未结束。"
        "ROE 从 2024 年 24.8% 降到 2025 年 15.1%、2026 年 1-9 月年化 11.7%，净利率、资产周转率、权益乘数三者同时下移。"
    )
    add("")

    add("### 10.5 结论与跟踪")
    add("")
    for finding in man["findings"]:
        add(f"- {finding}")
    add("")
    add("| 变量 | 当前 | 关注阈值 |")
    add("|---|---:|---|")
    add("| 2026 年 1-10 月销量 | 362.2 万辆，-2.2% | 连续两个月 <40 万辆 |")
    add("| 存货/存货天数 | 2,215.8 亿元 / 131 天 | DIO >150 天；成品库存继续上升 |")
    add("| 汽车分部毛利率 | 2026H1 22.3% | <19% 连续两个季度 |")
    add("| 资本开支/收入 | 2026 年 1-9 月 15.4% | >15% 且 FCF 持续为负 |")
    add("| ROIC（不含净现金） | 2026 年 1-9 月 8.1% | 持续 <8% 或无法回到 10%+ |")
    add("| ROE | 2026 年 1-9 月年化 11.7% | 不能回到 15% 以上，P/B 2.62x 缺乏支撑 |")
    add("")
    return "\n".join(lines)


def build_valuation_history_report(
    code: str, *, run_id: str | None = None, out_dir: Path | None = None
) -> dict[str, Any]:
    ds = load_dataset(code)
    if out_dir is None:
        out_dir = OUTPUT_DIR / code / (run_id or now_run_id())
    run_id = run_id or out_dir.name
    charts_dir = out_dir / "charts"
    out_dir.mkdir(parents=True, exist_ok=True)
    h = build_valuation_history(code)
    mc = build_event_market_cap(h)
    from finval.report.charts import (
        chart_eps_price_quadrant,
        chart_event_jumps,
        chart_event_market_cap,
        chart_valuation_history,
        setup_fonts,
    )

    setup_fonts()
    chart_valuation_history(h, charts_dir)
    chart_event_jumps(h, charts_dir)
    chart_event_market_cap(h, charts_dir)
    chart_eps_price_quadrant(h, charts_dir)
    md = build_valuation_history_markdown(h, ds)
    md_path = out_dir / "valuation_history_zh.md"
    md_path.write_text(md, encoding="utf-8")
    html_path = out_dir / "valuation_history_zh.html"
    html_path.write_text(
        markdown_to_html(md, "比亚迪（002594.SZ）历史估值与事件研究"),
        encoding="utf-8",
    )
    h["semi"].to_csv(out_dir / "valuation_history_semi.csv", index=False)
    h["quarterly"].to_csv(out_dir / "valuation_history_quarterly.csv", index=False)
    h["events"].to_csv(out_dir / "valuation_history_events.csv", index=False)
    h["event_summary"].to_csv(out_dir / "valuation_history_event_summary.csv", index=False)
    mc["events"].to_csv(out_dir / "event_market_cap.csv", index=False)
    mc["summary"].to_csv(out_dir / "event_market_cap_summary.csv", index=False)
    with (out_dir / "event_market_cap_audit.json").open("w", encoding="utf-8") as fh:
        json.dump(
            {
                "summary": mc["summary"].to_dict(orient="records"),
                "largest": mc["largest"].to_dict(orient="records"),
                "findings": mc["findings"],
            },
            fh,
            ensure_ascii=False,
            indent=2,
            default=str,
        )
    from finval.analysis.valuation_history import write_valuation_history_audit

    write_valuation_history_audit(h, out_dir)
    return {
        "run_id": run_id,
        "out_dir": str(out_dir),
        "markdown": str(md_path),
        "html": str(html_path),
    }


def build_valuation_report(code: str, *, run_id: str | None = None) -> dict[str, Any]:
    ds = load_dataset(code)
    run_id = run_id or now_run_id()
    out_dir = OUTPUT_DIR / code / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    v = build_valuation(code)
    md = build_valuation_markdown(v, ds)
    md_path = out_dir / "valuation_zh.md"
    md_path.write_text(md, encoding="utf-8")
    html_path = out_dir / "valuation_zh.html"
    html_path.write_text(markdown_to_html(md, "比亚迪（002594.SZ）估值分析"), encoding="utf-8")
    v["multiples"].to_csv(out_dir / "valuation_multiples.csv", index=False)
    v["implied"].to_csv(out_dir / "valuation_implied.csv", index=False)
    v["scenarios"].to_csv(out_dir / "valuation_scenarios.csv", index=False)
    v["expected_returns"].to_csv(out_dir / "valuation_expected_returns.csv", index=False)
    with (out_dir / "valuation_audit.json").open("w", encoding="utf-8") as fh:
        json.dump(
            {
                "company": code,
                "run_id": run_id,
                "quote": v["quote"],
                "prices": v["prices"],
                "shares": v["shares"],
                "ttm": v["ttm"],
                "multiples": v["multiples"].to_dict(orient="records"),
                "implied": v["implied"].to_dict(orient="records"),
                "implied_terminal_pe": v["implied_terminal_pe"],
                "expected_returns": v["expected_returns"].to_dict(orient="records"),
                "scenarios": v["scenarios"].to_dict(orient="records"),
                "findings": v["findings"],
            },
            fh,
            ensure_ascii=False,
            indent=2,
        )
    return {"run_id": run_id, "out_dir": str(out_dir), "markdown": str(md_path), "html": str(html_path)}

def write_excel(
    ds: CompanyData,
    path: Path,
    fsum: dict[str, Any],
    diagnostics: list[dict[str, Any]],
    valuation: dict[str, Any] | None = None,
    valuation_history: dict[str, Any] | None = None,
    event_market_cap: dict[str, Any] | None = None,
    manufacturing: dict[str, Any] | None = None,
) -> None:
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        selected_history_table(ds).to_excel(writer, sheet_name="历史指标", index=False)
        for statement, sheet in (("is", "历史利润表"), ("bs", "历史资产负债表"), ("cf", "历史现金流量表")):
            wide_statement_df(ds, statement, REPORT_PERIODS).to_excel(writer, sheet_name=sheet, index=False)
        unit_economics_table(ds).to_excel(writer, sheet_name="单位经济", index=False)
        monthly_volume_table(ds).to_excel(writer, sheet_name="月度销量", index=False)
        for name, label in (("base", "基准"), ("bear", "悲观"), ("bull", "乐观")):
            for key, sheet in (("is", "利润表"), ("bs", "资产负债表"), ("cf", "现金流量表")):
                fsum[name]["tables"][key].to_excel(
                    writer, sheet_name=f"预测{label}{sheet}", index=False
                )
        pd.DataFrame(diagnostics).to_excel(writer, sheet_name="诊断", index=False)
        if valuation is not None:
            valuation["multiples"].to_excel(writer, sheet_name="估值倍数", index=False)
            valuation["implied"].to_excel(writer, sheet_name="估值隐含ROE", index=False)
            valuation["scenarios"].to_excel(writer, sheet_name="估值情景", index=False)
            valuation["expected_returns"].to_excel(writer, sheet_name="估值预期回报", index=False)
        if valuation_history is not None:
            valuation_history["semi"].to_excel(writer, sheet_name="历史估值半年度", index=False)
            valuation_history["quarterly"].to_excel(writer, sheet_name="历史估值季度", index=False)
            valuation_history["events"].to_excel(writer, sheet_name="估值事件", index=False)
            valuation_history["event_summary"].to_excel(writer, sheet_name="估值事件汇总", index=False)
        if event_market_cap is not None:
            event_market_cap["events"].to_excel(writer, sheet_name="市值事件", index=False)
            event_market_cap["summary"].to_excel(writer, sheet_name="市值事件汇总", index=False)
        if manufacturing is not None:
            manufacturing["volumes"].to_excel(writer, sheet_name="产量销量", index=False)
            manufacturing["inventory"].to_excel(writer, sheet_name="存货", index=False)
            manufacturing["segments"].to_excel(writer, sheet_name="分部毛利", index=False)
            manufacturing["capex"].to_excel(writer, sheet_name="资本开支", index=False)
            manufacturing["roe"].to_excel(writer, sheet_name="ROE杜邦", index=False)
        audit_path = extracted_dir(ds.code) / "extract_audit.json"
        if audit_path.exists():
            audit = json.loads(audit_path.read_text(encoding="utf-8"))
            flat = []
            for filing in audit.get("filings", []):
                for name, check in filing.get("identities", {}).items():
                    flat.append(
                        {
                            "doc_id": filing["doc_id"],
                            "period": filing["period"],
                            "check": name,
                            "expected": check.get("expected"),
                            "actual": check.get("actual"),
                            "delta": check.get("delta"),
                        }
                    )
            pd.DataFrame(flat).to_excel(writer, sheet_name="审计", index=False)



def build_lagged_report(code: str, *, run_id: str | None = None) -> dict[str, Any]:
    ds = load_dataset(code)
    run_id = run_id or now_run_id()
    out_dir = OUTPUT_DIR / code / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    lab = build_lagged_analysis(code)
    md = build_lagged_markdown(lab, ds)
    md_path = out_dir / "lagged_pipeline_zh.md"
    md_path.write_text(md, encoding="utf-8")
    html_path = out_dir / "lagged_pipeline_zh.html"
    html_path.write_text(markdown_to_html(md, "比亚迪（002594.SZ）时滞项分析"), encoding="utf-8")
    items_table(lab).to_csv(out_dir / "lagged_items.csv", index=False)
    cip_table(lab).to_csv(out_dir / "lagged_cip.csv", index=False)
    liquidity_table(lab).to_csv(out_dir / "lagged_liquidity.csv", index=False)
    with (out_dir / "lagged_audit.json").open("w", encoding="utf-8") as fh:
        json.dump(
            {
                "company": code,
                "run_id": run_id,
                "as_of_bs": lab["as_of_bs"],
                "as_of_notes": lab["as_of_notes"],
                "ratios": lab["ratios"],
                "findings": lab["findings"],
            },
            fh,
            ensure_ascii=False,
            indent=2,
        )
    return {
        "run_id": run_id,
        "out_dir": str(out_dir),
        "markdown": str(md_path),
        "html": str(html_path),
    }

def build_report(
    code: str,
    *,
    run_id: str | None = None,
    scenario: str = "base",
) -> dict[str, Any]:
    ds = load_dataset(code)
    run_id = run_id or now_run_id()
    out_dir = OUTPUT_DIR / code / run_id
    charts_dir = out_dir / "charts"
    out_dir.mkdir(parents=True, exist_ok=True)
    charts = build_all_charts(ds, charts_dir)

    scenarios = {name: load_scenario(name) for name in ("base", "bear", "bull")}
    fsum = forecast_summary_tables(
        {name: forecast_scenario(ds, name) for name in ("base", "bear", "bull")}, ds
    )
    diagnostics = build_diagnostics(ds)

    lab = build_lagged_analysis(code)
    lagged_md = build_lagged_markdown(lab, ds)
    lagged_md_path = out_dir / "lagged_pipeline_zh.md"
    lagged_md_path.write_text(lagged_md, encoding="utf-8")
    lagged_html_path = out_dir / "lagged_pipeline_zh.html"
    lagged_html_path.write_text(
        markdown_to_html(lagged_md, "比亚迪（002594.SZ）时滞项分析"),
        encoding="utf-8",
    )
    items_csv = items_table(lab).copy()
    items_csv.to_csv(out_dir / "lagged_items.csv", index=False)
    cip_table(lab).to_csv(out_dir / "lagged_cip.csv", index=False)
    liquidity_table(lab).to_csv(out_dir / "lagged_liquidity.csv", index=False)
    with (out_dir / "lagged_audit.json").open("w", encoding="utf-8") as fh:
        json.dump(
            {
                "company": code,
                "as_of_bs": lab["as_of_bs"],
                "as_of_notes": lab["as_of_notes"],
                "ratios": lab["ratios"],
                "findings": lab["findings"],
            },
            fh,
            ensure_ascii=False,
            indent=2,
        )

    val = build_valuation(code)
    val_md = build_valuation_markdown(val, ds)
    val_md_path = out_dir / "valuation_zh.md"
    val_md_path.write_text(val_md, encoding="utf-8")
    val_html_path = out_dir / "valuation_zh.html"
    val_html_path.write_text(
        markdown_to_html(val_md, "比亚迪（002594.SZ）估值分析"),
        encoding="utf-8",
    )
    val["multiples"].to_csv(out_dir / "valuation_multiples.csv", index=False)
    val["implied"].to_csv(out_dir / "valuation_implied.csv", index=False)
    val["scenarios"].to_csv(out_dir / "valuation_scenarios.csv", index=False)
    val["expected_returns"].to_csv(out_dir / "valuation_expected_returns.csv", index=False)
    with (out_dir / "valuation_audit.json").open("w", encoding="utf-8") as fh:
        json.dump(
            {
                "company": code,
                "quote": val["quote"],
                "prices": val["prices"],
                "shares": val["shares"],
                "ttm": val["ttm"],
                "multiples": val["multiples"].to_dict(orient="records"),
                "implied": val["implied"].to_dict(orient="records"),
                "implied_terminal_pe": val["implied_terminal_pe"],
                "expected_returns": val["expected_returns"].to_dict(orient="records"),
                "scenarios": val["scenarios"].to_dict(orient="records"),
                "findings": val["findings"],
            },
            fh,
            ensure_ascii=False,
            indent=2,
        )

    vh = build_valuation_history(code)
    vh_md = build_valuation_history_markdown(vh, ds)
    vh_md_path = out_dir / "valuation_history_zh.md"
    vh_md_path.write_text(vh_md, encoding="utf-8")
    vh_html_path = out_dir / "valuation_history_zh.html"
    vh_html_path.write_text(
        markdown_to_html(vh_md, "比亚迪（002594.SZ）历史估值与事件研究"),
        encoding="utf-8",
    )
    from finval.report.charts import (
        chart_eps_price_quadrant,
        chart_event_jumps,
        chart_event_market_cap,
        chart_manufacturing_margin_capex_roe,
        chart_manufacturing_volume_inventory,
        chart_valuation_history,
    )

    chart_valuation_history(vh, charts_dir)
    chart_event_jumps(vh, charts_dir)
    chart_event_market_cap(vh, charts_dir)
    chart_eps_price_quadrant(vh, charts_dir)
    vh_mc = build_event_market_cap(vh)
    vh["semi"].to_csv(out_dir / "valuation_history_semi.csv", index=False)
    vh["quarterly"].to_csv(out_dir / "valuation_history_quarterly.csv", index=False)
    vh["events"].to_csv(out_dir / "valuation_history_events.csv", index=False)
    vh["event_summary"].to_csv(out_dir / "valuation_history_event_summary.csv", index=False)
    vh_mc["events"].to_csv(out_dir / "event_market_cap.csv", index=False)
    vh_mc["summary"].to_csv(out_dir / "event_market_cap_summary.csv", index=False)
    from finval.analysis.valuation_history import write_valuation_history_audit

    write_valuation_history_audit(vh, out_dir)

    man = build_manufacturing_analysis(code)
    man_md = build_manufacturing_markdown(man)
    (out_dir / "manufacturing_zh.md").write_text(man_md, encoding="utf-8")
    (out_dir / "manufacturing_zh.html").write_text(
        markdown_to_html(man_md, "比亚迪（002594.SZ）制造业运营分析"),
        encoding="utf-8",
    )
    chart_manufacturing_volume_inventory(man, charts_dir)
    chart_manufacturing_margin_capex_roe(man, charts_dir)
    man["volumes"].to_csv(out_dir / "manufacturing_volumes.csv", index=False)
    man["inventory"].to_csv(out_dir / "manufacturing_inventory.csv", index=False)
    man["segments"].to_csv(out_dir / "manufacturing_segments.csv", index=False)
    man["capex"].to_csv(out_dir / "manufacturing_capex.csv", index=False)
    man["roe"].to_csv(out_dir / "manufacturing_roe.csv", index=False)
    with (out_dir / "manufacturing_audit.json").open("w", encoding="utf-8") as fh:
        json.dump(
            {
                "as_of": man["as_of"],
                "findings": man["findings"],
                "volumes": man["volumes"].to_dict(orient="records"),
                "inventory": man["inventory"].to_dict(orient="records"),
                "segments": man["segments"].to_dict(orient="records"),
                "capex": man["capex"].to_dict(orient="records"),
                "roe": man["roe"].to_dict(orient="records"),
            },
            fh,
            ensure_ascii=False,
            indent=2,
            default=str,
        )

    md = build_markdown(
        ds,
        run_id=run_id,
        charts=charts,
        fsum=fsum,
        diagnostics=diagnostics,
        scenarios=scenarios,
    )
    # Add a compact lagged-items summary before the appendix.
    lab_items = items_table(lab).copy()
    lab_items = lab_items[
        lab_items["项目"].isin([
            "在建工程及工程物资", "存货", "合同负债（预收货款为主）", "递延收益",
            "预计负债（产品质量保证为主）", "资本承诺", "一年内到期银行借款/债券/租赁（未折现）",
            "应收账款 + 应收款项融资",
        ])
    ]
    lab_items["金额（亿元）"] = lab_items["金额（亿元）"].map(lambda v: None if pd.isna(v) else round(v, 1))
    lag_section = [
        "## 七、专题：已启动、尚未到账的时滞项",
        "",
        "比亚迪的资产负债表里存在大量“已经启动、尚未到账”的项目：在建工程和存货是现金已经花掉、但尚未转固/销售的物理时滞；合同负债和递延收益是现金已经收到、但尚未确认收入/收益的合约时滞；应付账款、保修、资本承诺和一年内到期债务是义务已经发生/签约、但尚未支付现金的负向时滞。",
        "",
        "| 项目 | 金额（亿元） | 方向 | 预计时滞 |",
        "|---|---:|---|---|",
    ]
    for _, row in lab_items.iterrows():
        lag_section.append(f"| {row['项目']} | {row['金额（亿元）']:,.1f} | {row['方向']} | {row['预计时滞']} |")
    lag_section += [
        "",
        f"完整分析见 [时滞项专题报告](lagged_pipeline_zh.html)。核心数字：在建工程 791.8 亿元、存货 2,215.8 亿元、合同负债 929.5 亿元、递延收益 402.4 亿元、保修 366.6 亿元、资本承诺 353.4 亿元、一年内到期债务 433.2 亿元；2026-09-30 现金+交易性金融资产 717.2 亿元，对一年内到期债务覆盖 1.66 倍（FY2025 为 2.82 倍）。",
        "",
    ]
    md = md.replace("## 附录", "\n".join(lag_section) + "\n## 附录")

    mlt = val["multiples"]
    val_section = [
        "## 八、估值水平与市场隐含观点",
        "",
        f"价格快照：A 股 {val['prices']['a']:.2f} 元、H 股 {val['prices']['h_cny']:.2f} 元（{val['prices']['h_hkd']:.2f} HKD），A/H 溢价 {val['prices']['premium']*100:.1f}%。财务数据来自官方报告，价格来自公开行情快照；倍数是市场观点。",
        "",
        "| 口径 | P/E TTM | P/E FY2026E | P/E FY2030E | P/B（2026Q3） | EV/EBITDA | EV/EBIT |",
        "|---|---:|---:|---:|---:|---:|---:|",
        f"| A 股 | {mlt.loc[0,'P/E TTM']:.1f}x | {mlt.loc[0,'P/E FY2026E']:.1f}x | {mlt.loc[0,'P/E FY2030E']:.1f}x | {mlt.loc[0,'P/B（2026Q3）']:.2f}x | {mlt.loc[0,'EV/EBITDA TTM']:.1f}x | {mlt.loc[0,'EV/EBIT TTM']:.1f}x |",
        f"| H 股 | {mlt.loc[1,'P/E TTM']:.1f}x | {mlt.loc[1,'P/E FY2026E']:.1f}x | {mlt.loc[1,'P/E FY2030E']:.1f}x | {mlt.loc[1,'P/B（2026Q3）']:.2f}x | {mlt.loc[1,'EV/EBITDA TTM']:.1f}x | {mlt.loc[1,'EV/EBIT TTM']:.1f}x |",
        f"| A/H 加权 | {mlt.loc[2,'P/E TTM']:.1f}x | {mlt.loc[2,'P/E FY2026E']:.1f}x | {mlt.loc[2,'P/E FY2030E']:.1f}x | {mlt.loc[2,'P/B（2026Q3）']:.2f}x | {mlt.loc[2,'EV/EBITDA TTM']:.1f}x | {mlt.loc[2,'EV/EBIT TTM']:.1f}x |",
        "",
        "核心判断：",
        "",
        f"1. **A 股 P/B {mlt.loc[0,'P/B（2026Q3）']:.2f}x 隐含 ROE 约 21%**（COE 10%、g 3%），远高于当前/预测 11.5%-15.1%；H 股 P/B {mlt.loc[1,'P/B（2026Q3）']:.2f}x 隐含约 15.1%，更接近 FY2025 实际。A 股需要 ROE 大幅回升或更低折现率。",
        f"2. **A 股价格约等于基准 FY2030E EPS 的 {val['implied_terminal_pe']['A股（全部按A价）']:.1f}x，H 股约 {val['implied_terminal_pe']['H股（全部按H价）']:.1f}x。** 基准 12/15x 终值对应 {val['base_eps']['FY2030E']*12:.1f}/{val['base_eps']['FY2030E']*15:.1f} 元；A 股在 12-15x 之间，H 股低于 12x。",
        f"3. **EV/EBITDA 只有 {mlt.loc[2,'EV/EBITDA TTM']:.1f}x，但 EV/EBIT 为 {mlt.loc[2,'EV/EBIT TTM']:.1f}x。** TTM D&A 832 亿元、资本开支 1,292 亿元、FCF -565 亿元；低 EV/EBITDA 不是 FCF 便宜。",
        f"4. **A/H 溢价 {val['prices']['premium']*100:.1f}% 本身就是市场观点。** A 股 21.9x vs H 股 14.5x P/E；A 股对 ROE 回升更乐观，H 股对地缘/销量风险更谨慎。",
        "",
        "完整分析见 [估值专题报告](valuation_zh.html)。",
        "",
    ]
    md = md.replace("## 附录", "\n".join(val_section) + "\n## 附录")

    vh_s = vh["semi"]
    vh_cur = vh_s.iloc[-1]
    vh_first = vh_s.iloc[0]
    vh_earn = vh["events"][(vh["events"]["type"] == "财报") & (~vh["events"]["mechanical"].astype(bool))]
    vh_guide = vh["events"][(vh["events"]["type"] == "指引") & (~vh["events"]["mechanical"].astype(bool))]
    vh_mc = build_event_market_cap(vh)
    vh_earn_mc = vh_mc["events"][vh_mc["events"]["type"] == "财报"]
    vh_section = [
        "## 九、历史估值与事件驱动跳变",
        "",
        f"2022H1-2026H2 的 10 个半年度点：P/E 从 {vh_first['pe']:.1f}x 降至 {vh_cur['pe']:.1f}x，"
        f"P/B 从 {vh_first['pb']:.2f}x 降至 {vh_cur['pb']:.2f}x；当前 P/B 为样本最低，"
        f"P/E 位于样本 {vh['stats']['pe_percentile']*100:.0f}% 分位、接近中位数 {vh['stats']['pe_median']:.1f}x。"
        f"（第 8 节估值用 {str(val['quote']['as_of_a']).replace('T', ' ')[:16]} 快照 {val['prices']['a']:.2f} 元；本节历史表用到 {vh_cur['price']:.2f} 元，差异来自盘中时点。）",
        "",
        "| 半年度 | P/E | P/B | TTM归母（亿元） |",
        "|---|---:|---:|---:|",
    ]
    for period in ("H1_2022", "FY2022", "FY2023", "FY2024", "FY2025", "9M_2026"):
        row = vh_s[vh_s["period"] == period]
        if row.empty:
            continue
        r = row.iloc[0]
        vh_section.append(f"| {r['label']} | {r['pe']:.1f}x | {r['pb']:.2f}x | {r['ttm_np_yi']:,.1f} |")
    vh_section += [
        "",
        "![历史估值](charts/09_valuation_history.png)",
        "",
        "![事件跳变](charts/10_event_jumps.png)",
        "",
        "![事件日市值变化](charts/11_event_market_cap.png)",
        "",
        f"财报落地后的 1 日 P/E 跳变中位数 {vh_earn['pe_jump_1d'].median()*100:+.1f}%，"
        f"业绩预告 {vh_guide['pe_jump_1d'].median()*100:+.1f}%，"
        "而利率/政策事件的同口径跳变通常只有 0-2%。历史信息表明，BYD 的倍数主要由盈利修正驱动，"
        "不是由降息或政策标题驱动。当前 P/E 接近中位数、P/B 处于历史最低，"
        "下一步的分歧是 TTM 盈利能否止跌，而不是倍数能否继续扩张。",
        "",
        f"事件驱动的市值变化：财报事件日 |ΔMC| 中位数 {vh_earn_mc['mc_change_yi'].abs().median():,.0f} 亿元，"
        f"最大单日跌幅 {vh_earn_mc['mc_change_yi'].min():+,.0f} 亿元；"
        "2025-07-29 拆股日价格 -66.9%、市值仅 -0.8%，价格效应与股本效应几乎完全对冲；"
        f"H 股配售完成日市值 {vh_mc['events'].loc[vh_mc['events']['title'].astype(str).str.contains('配售完成'),'mc_change_yi'].iloc[0]:+,.0f} 亿元，"
        "主要是股本/募资效应，不是价值重估。",
        "",
        "完整分析见 [历史估值与事件研究](valuation_history_zh.html)。",
        "",
    ]
    md = md.replace("## 附录", "\n".join(vh_section) + "\n## 附录")
    md = md.replace("## 附录", man_md + "\n## 附录")
    # Insert chart references at appropriate places.
    chart_refs = {
        "## 二、公司与业务结构": f"![分部收入结构](charts/02_segment_mix.png)\n\n",
        "## 三、单位经济模型": f"![单车经济](charts/04_unit_economics.png)\n\n",
        "### 4.1 关键指标": f"![收入与利润率](charts/01_revenue_margin.png)\n\n",
        "### 4.3 资产负债表与营运资本": f"![营运资本天数](charts/05_working_capital.png)\n\n",
        "### 4.4 现金流量表": f"![现金流](charts/06_cash_flow.png)\n\n",
        "### 4.5 回报率": f"![净有息负债](charts/07_net_debt.png)\n\n",
        "### 5.3 情景对比": f"![三情景预测](charts/08_forecast_scenarios.png)\n\n",
    }
    for anchor, image in chart_refs.items():
        md = md.replace(anchor, anchor + "\n\n" + image)
    md = md.replace("### 2.2 销量与月度节奏", "### 2.2 销量与月度节奏\n\n![月度销量](charts/03_monthly_sales.png)\n")
    md_path = out_dir / "report_zh.md"
    md_path.write_text(md, encoding="utf-8")

    title = f"{load_company(code).get('name', code)}（{load_company(code).get('ticker', code)}）基本面分析"
    html_md = _embed_images(md, md_path, charts_dir)
    html_path = out_dir / "report_zh.html"
    html_path.write_text(markdown_to_html(html_md, title), encoding="utf-8")

    excel_path = out_dir / "model.xlsx"
    write_excel(ds, excel_path, fsum, diagnostics, valuation=val, valuation_history=vh, event_market_cap=vh_mc, manufacturing=man)

    # CSVs
    metrics_table(ds).to_csv(out_dir / "metrics_history.csv", index=False)
    unit_economics_table(ds).to_csv(out_dir / "unit_economics.csv", index=False)
    monthly_volume_table(ds).to_csv(out_dir / "monthly_sales.csv", index=False)
    for name in ("base", "bear", "bull"):
        for key in ("is", "bs", "cf", "checks"):
            fsum[name]["tables"][key].to_csv(out_dir / f"forecast_{name}_{key}.csv", index=False)

    audit = {
        "company": code,
        "run_id": run_id,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scenario": scenario,
        "charts": charts,
        "report_md": str(md_path),
        "report_html": str(html_path),
        "excel": str(excel_path),
        "diagnostics": diagnostics,
        "lagged_items": items_table(lab).to_dict(orient="records"),
        "lagged_ratios": lab["ratios"],
        "lagged_findings": lab["findings"],
        "valuation_multiples": val["multiples"].to_dict(orient="records"),
        "valuation_implied": val["implied"].to_dict(orient="records"),
        "valuation_findings": val["findings"],
        "forecast_checks": {
            name: fsum[name]["checks"].to_dict(orient="records") for name in fsum
        },
        "source_manifest": ds.source_manifest(),
    }
    with (out_dir / "audit.json").open("w", encoding="utf-8") as fh:
        json.dump(audit, fh, ensure_ascii=False, indent=2)

    return {
        "run_id": run_id,
        "out_dir": str(out_dir),
        "markdown": str(md_path),
        "html": str(html_path),
        "excel": str(excel_path),
        "charts": charts,
        "lagged_markdown": str(lagged_md_path),
        "lagged_html": str(lagged_html_path),
        "valuation_markdown": str(val_md_path),
        "valuation_html": str(val_html_path),
    }
