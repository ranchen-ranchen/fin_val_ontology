"""Manufacturing operating analysis from official BYD disclosures.

Scope is deliberately limited to what the company actually discloses:

- monthly/annual production and wholesale sales;
- inventory totals and category notes;
- segment revenue / cost / gross margin;
- cash capex, D&A, OCF/FCF, invested capital and ROIC;
- DuPont ROE.

Plant-level capacity, channel inventory, model-level mix and BOM cost are not
disclosed; this module does not fabricate them.
"""
from __future__ import annotations

from typing import Any

import pandas as pd

from finval.analysis.historical import metrics_table
from finval.normalize.dataset import CompanyData, load_dataset

ANNUAL_PERIODS = ["FY2022", "FY2023", "FY2024", "FY2025"]
ANNUAL_LABELS = {"FY2022": "2022", "FY2023": "2023", "FY2024": "2024", "FY2025": "2025"}


def _volume_for_annual(ds: CompanyData, period: str) -> tuple[float | None, float | None]:
    vol = ds.volume(period) or {}
    total = vol.get("合计") or {}
    return total.get("production"), total.get("sales")


def _monthly_volume(ds: CompanyData, month: str) -> tuple[float | None, float | None]:
    row = ds.monthly_row(month)
    return row.get("production_ytd"), row.get("sales_ytd")


def _export_sum(ds: CompanyData, months: list[str]) -> float | None:
    total = 0.0
    found = False
    for month in months:
        value = ds.monthly_row(month).get("export_units")
        if value is not None and not pd.isna(value):
            total += float(value)
            found = True
    return total if found else None


def _months(year: int, end_month: int) -> list[str]:
    return [f"{year}-{m:02d}" for m in range(1, end_month + 1)]


def volume_table(ds: CompanyData) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    previous_sales = None
    for period in ANNUAL_PERIODS:
        prod, sales = _volume_for_annual(ds, period)
        yoy = None if previous_sales in (None, 0) else sales / previous_sales - 1
        rows.append(
            {
                "period": ANNUAL_LABELS[period],
                "production_wan": None if prod is None else prod / 1e4,
                "sales_wan": None if sales is None else sales / 1e4,
                "gap_wan": None if prod is None or sales is None else (prod - sales) / 1e4,
                "sales_yoy": yoy,
                "export_wan": None,
                "export_share": None,
            }
        )
        previous_sales = sales

    for label, month, year in (
        ("2025H1", "2025-06", 2025),
        ("2026H1", "2026-06", 2026),
        ("2026年1-10月", "2026-10", 2026),
    ):
        prod, sales = _monthly_volume(ds, month)
        row = ds.monthly_row(month)
        yoy = row.get("sales_ytd_yoy")
        if yoy is not None and not pd.isna(yoy):
            yoy = float(yoy)
            yoy = yoy / 100.0 if abs(yoy) > 1 else yoy
        else:
            yoy = None
        export = _export_sum(ds, _months(year, int(month[-2:])))
        rows.append(
            {
                "period": label,
                "production_wan": None if prod is None else prod / 1e4,
                "sales_wan": None if sales is None else sales / 1e4,
                "gap_wan": None if prod is None or sales is None else (prod - sales) / 1e4,
                "sales_yoy": yoy,
                "export_wan": None if export is None else export / 1e4,
                "export_share": None if export is None or not sales else export / sales,
            }
        )
    return pd.DataFrame(rows)


def inventory_table(ds: CompanyData, m: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for period, label in (
        ("FY2022", "2022"),
        ("FY2023", "2023"),
        ("FY2024", "2024"),
        ("FY2025", "2025"),
        ("H1_2026", "2026H1"),
        ("9M_2026", "2026Q3"),
    ):
        total = ds.value(period, "bs", "inventory")
        detail = ds.inventory(period)
        fg = (detail.get("库存商品") or {}).get("net")
        if detail:
            if "合计" in detail and detail["合计"].get("provision") is not None:
                provision = float(detail["合计"]["provision"])
            else:
                provision = sum(
                    float(v.get("provision") or 0)
                    for k, v in detail.items()
                    if k != "合计" and isinstance(v, dict) and v.get("provision") is not None
                )
        else:
            provision = None
        row = m[m["period"] == period]
        dio = float(row["dio"].iloc[0]) if not row.empty else None
        fg_days = float(row["fg_days"].iloc[0]) if not row.empty and pd.notna(row["fg_days"].iloc[0]) else None
        rows.append(
            {
                "period": label,
                "inventory_yi": None if total is None else total / 1e5,
                "finished_goods_yi": None if fg is None else fg / 1e5,
                "provision_yi": None if provision is None else provision / 1e5,
                "dio": dio,
                "fg_days": fg_days,
            }
        )
    return pd.DataFrame(rows)


def segment_table(ds: CompanyData) -> pd.DataFrame:
    volumes = {
        "FY2022": 1_802_464,
        "FY2023": 3_024_417,
        "FY2024": 4_272_145,
        "FY2025": 4_602_436,
        "H1_2025": 2_145_954,
        "H1_2026": 1_808_511,
    }
    rows = []
    for period, label in (
        ("FY2022", "2022"),
        ("FY2023", "2023"),
        ("FY2024", "2024"),
        ("FY2025", "2025"),
        ("H1_2025", "2025H1"),
        ("H1_2026", "2026H1"),
    ):
        seg = ds.segment_margins(period)
        auto = seg.get("auto") or {}
        elec = seg.get("electronics") or {}
        vol = volumes.get(period)
        auto_rev = auto.get("revenue")
        auto_gm = auto.get("gross_margin")
        rows.append(
            {
                "period": label,
                "auto_revenue_yi": None if auto_rev is None else auto_rev / 1e5,
                "auto_gm": auto_gm,
                "electronics_revenue_yi": None if elec.get("revenue") is None else elec["revenue"] / 1e5,
                "electronics_gm": elec.get("gross_margin"),
                "consolidated_gm": (
                    None
                    if not ds.value(period, "is", "revenue")
                    else 1 - ds.value(period, "is", "cost_of_sales") / ds.value(period, "is", "revenue")
                ),
                "volume": vol,
                "auto_revenue_per_vehicle_wan": None if auto_rev is None or not vol else auto_rev / 1e5 / (vol / 1e4),
                "auto_gp_per_vehicle_wan": None if auto_rev is None or auto_gm is None or not vol else (auto_rev * auto_gm) / 1e5 / (vol / 1e4),
            }
        )
    return pd.DataFrame(rows)


def capex_table(m: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for period, label in (
        ("FY2022", "2022"),
        ("FY2023", "2023"),
        ("FY2024", "2024"),
        ("FY2025", "2025"),
        ("9M_2026", "2026Q1-3"),
    ):
        r = m[m["period"] == period].iloc[0]
        rows.append(
            {
                "period": label,
                "capex_yi": r["capex"] / 1e5,
                "revenue_yi": r["revenue"] / 1e5,
                "capex_to_revenue": r["capex_to_revenue"],
                "capex_to_da": r["capex_to_da"],
                "ocf_yi": r["ocf"] / 1e5,
                "fcf_yi": r["fcf"] / 1e5,
                "roic_ex_cash": r["roic_ex_cash"],
                "invested_capital_ex_cash_yi": r["invested_capital_ex_cash"] / 1e5,
            }
        )
    return pd.DataFrame(rows)


def roe_table(m: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for period, label in (
        ("FY2022", "2022"),
        ("FY2023", "2023"),
        ("FY2024", "2024"),
        ("FY2025", "2025"),
        ("9M_2026", "2026Q1-3年化"),
    ):
        r = m[m["period"] == period].iloc[0]
        rows.append(
            {
                "period": label,
                "net_margin": r["parent_net_margin"],
                "asset_turnover": r["asset_turnover"],
                "equity_multiplier": r["equity_multiplier"],
                "roe": r["roe"],
                "roic_ex_cash": r["roic_ex_cash"],
            }
        )
    return pd.DataFrame(rows)


def _findings(vol: pd.DataFrame, inv: pd.DataFrame, seg: pd.DataFrame, capex: pd.DataFrame, roe: pd.DataFrame) -> list[str]:
    v26 = vol[vol["period"] == "2026年1-10月"].iloc[0]
    i25 = inv[inv["period"] == "2025"].iloc[0]
    i26 = inv[inv["period"] == "2026Q3"].iloc[0]
    ih1 = inv[inv["period"] == "2026H1"].iloc[0]
    s26 = seg[seg["period"] == "2026H1"].iloc[0]
    s25 = seg[seg["period"] == "2025H1"].iloc[0]
    c25 = capex[capex["period"] == "2025"].iloc[0]
    c26 = capex[capex["period"] == "2026Q1-3"].iloc[0]
    r24 = roe[roe["period"] == "2024"].iloc[0]
    r25 = roe[roe["period"] == "2025"].iloc[0]
    r26 = roe[roe["period"] == "2026Q1-3年化"].iloc[0]
    return [
        (
            f"销量增速从 2023 年 +67.8% 降到 2024 年 +41.3%、2025 年 +7.7%，"
            f"2026 年 1-10 月 {v26['sales_yoy']*100:+.1f}%；7-10 月同比 +16.5%，Q3 单季 +18.7%，"
            "增长从国内价格战转向海外与产品结构。"
        ),
        (
            f"2026Q3 存货 {i26['inventory_yi']:,.0f} 亿元，较 2025 年末 {i25['inventory_yi']:,.0f} 亿元 "
            f"增长 {(i26['inventory_yi']/i25['inventory_yi']-1)*100:.1f}%；DIO {i26['dio']:.0f} 天 vs "
            f"{i25['dio']:.0f} 天。2026H1 成品库存 {ih1['finished_goods_yi']:,.0f} 亿元、成品天数 {ih1['fg_days']:.0f} 天；"
            "同期产量仅比销量多 0.5 万辆，库存上升更多来自海外备货/在途、零部件和在产品，而不是单纯整车滞销。"
        ),
        (
            f"2026H1 汽车分部毛利率 {s26['auto_gm']*100:.1f}%（2025H1 {s25['auto_gm']*100:.1f}%），"
            f"汽车收入/辆 {s26['auto_revenue_per_vehicle_wan']:.1f} 万元、毛利/辆 {s26['auto_gp_per_vehicle_wan']:.1f} 万元；"
            f"电子分部毛利率 {s26['electronics_gm']*100:.1f}%（2025H1 {s25['electronics_gm']*100:.1f}%），是毛利率拖累。"
        ),
        (
            f"2025 年资本开支 {c25['capex_yi']:,.0f} 亿元、FCF {c25['fcf_yi']:+,.0f} 亿元；2026 年 1-9 月资本开支 "
            f"{c26['capex_yi']:,.0f} 亿元、FCF {c26['fcf_yi']:+,.0f} 亿元，capex/收入 {c26['capex_to_revenue']*100:.1f}%、"
            f"capex/D&A {c26['capex_to_da']:.2f}x；ROIC（不含净现金）从 2024 年 {r24['roic_ex_cash']*100:.1f}% 降到 "
            f"{r26['roic_ex_cash']*100:.1f}%，投入资本增长快于 NOPAT。"
        ),
        (
            f"ROE 从 2024 年 {r24['roe']*100:.1f}% 降到 2025 年 {r25['roe']*100:.1f}%、"
            f"2026 年 1-9 月年化 {r26['roe']*100:.1f}%；净利率、资产周转率、权益乘数三者同时下移。"
            "当前 P/B 2.62x 在 COE 10%、g 3% 下隐含约 21% ROE，而当前 ROE 约 12%，资本回报是估值的主要约束。"
        ),
    ]


def build_manufacturing_analysis(code: str = "002594") -> dict[str, Any]:
    ds = load_dataset(code)
    m = metrics_table(ds)
    vol = volume_table(ds)
    inv = inventory_table(ds, m)
    seg = segment_table(ds)
    capex = capex_table(m)
    roe = roe_table(m)
    return {
        "company": code,
        "as_of": str(ds.monthly["period"].max()) if not ds.monthly.empty else "",
        "volumes": vol,
        "inventory": inv,
        "segments": seg,
        "capex": capex,
        "roe": roe,
        "findings": _findings(vol, inv, seg, capex, roe),
    }
