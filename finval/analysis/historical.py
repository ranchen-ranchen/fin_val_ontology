"""Historical three-statement analysis and profit bridges."""
from __future__ import annotations

from typing import Any

import pandas as pd

from finval.normalize.dataset import CompanyData

DAYS = {"FY": 365, "H1": 181, "9M": 273, "Q3": 91}

PERIODS = [
    "FY2022",
    "FY2023",
    "FY2024",
    "FY2025",
    "H1_2025",
    "H1_2026",
    "9M_2025",
    "9M_2026",
]


def period_kind(period: str) -> str:
    if period.startswith("FY"):
        return "FY"
    if period.startswith("H1_"):
        return "H1"
    if period.startswith("9M_"):
        return "9M"
    if period.startswith("Q3_"):
        return "Q3"
    return "FY"


def prior_period(period: str) -> str | None:
    if period.startswith("FY"):
        y = int(period[2:]) - 1
        return f"FY{y}" if y >= 2022 else None
    if period.startswith("H1_"):
        return f"H1_{int(period[3:]) - 1}"
    if period.startswith("9M_"):
        return f"9M_{int(period[3:]) - 1}"
    if period.startswith("Q3_"):
        return f"Q3_{int(period[3:]) - 1}"
    return None


def _bs(ds: CompanyData, period: str, key: str) -> float | None:
    value = ds.value(period, "bs", key)
    if value is not None:
        return value
    # Interim balance sheets are available from the same report; H1_2025 and
    # 9M_2025 do not have a period-end BS in our filings.
    return None


def _is(ds: CompanyData, period: str, key: str) -> float:
    return ds.value_or_zero(period, "is", key)


def _cf(ds: CompanyData, period: str, key: str) -> float:
    return ds.value_or_zero(period, "cf", key)


def _avg_bs(ds: CompanyData, period: str, key: str) -> float | None:
    end = _bs(ds, period, key)
    if end is None:
        return None
    if period_kind(period) == "FY":
        prev = prior_period(period)
        begin = _bs(ds, prev, key) if prev else None
    else:
        # The opening BS for H1/9M 2026 is the prior fiscal year-end.
        year = int(period[-4:])
        begin = _bs(ds, f"FY{year - 1}", key)
    if begin is None:
        return end
    return (begin + end) / 2.0


def interest_bearing_debt(ds: CompanyData, period: str) -> float:
    keys = [
        "short_term_borrowings",
        "current_portion_noncurrent_liabilities",
        "long_term_borrowings",
        "bonds_payable",
        "lease_liabilities",
    ]
    total = sum(ds.value_or_zero(period, "bs", k) for k in keys)
    total += ds.scp(period)
    return total


def cash_like(ds: CompanyData, period: str) -> float:
    return ds.value_or_zero(period, "bs", "cash_and_equivalents") + ds.value_or_zero(
        period, "bs", "trading_financial_assets"
    )


def da_for_period(ds: CompanyData, period: str) -> float | None:
    total = ds.da(period).get("total")
    if isinstance(total, (int, float)):
        return float(total)
    if period.startswith("9M_"):
        base = ds.da(f"H1_{period[-4:]}").get("total")
        if isinstance(base, (int, float)):
            return float(base) * 1.5
    return None


def metrics_row(ds: CompanyData, period: str) -> dict[str, Any]:
    kind = period_kind(period)
    days = DAYS[kind]
    has_bs = _bs(ds, period, "total_assets") is not None
    revenue = _is(ds, period, "revenue")
    cogs = _is(ds, period, "cost_of_sales")
    gross = revenue - cogs
    op = _is(ds, period, "operating_profit")
    pbt = _is(ds, period, "profit_before_tax")
    tax = _is(ds, period, "income_tax_expense")
    np_ = _is(ds, period, "net_profit")
    np_parent = _is(ds, period, "net_profit_parent")
    da = da_for_period(ds, period)
    ebitda = op + da if da is not None else None
    tax_rate = tax / pbt if pbt else None
    nopat = op * (1 - tax_rate) if tax_rate is not None else op
    annualize = 365.0 / days

    if has_bs:
        assets = _bs(ds, period, "total_assets")
        equity = _bs(ds, period, "total_equity")
        parent_equity = _bs(ds, period, "parent_equity_total")
        ar = ds.value_or_zero(period, "bs", "accounts_receivable") + ds.value_or_zero(
            period, "bs", "receivables_financing"
        )
        inventory = ds.value_or_zero(period, "bs", "inventory")
        ap = ds.value_or_zero(period, "bs", "accounts_payable") + ds.value_or_zero(
            period, "bs", "notes_payable"
        )
        current_assets = ds.value_or_zero(period, "bs", "current_assets_total")
        current_liabilities = ds.value_or_zero(period, "bs", "current_liabilities_total")
        debt = interest_bearing_debt(ds, period)
        cash = cash_like(ds, period)
        net_debt = debt - cash
        perpetual = ds.value_or_zero(period, "bs", "other_equity_instruments_equity")
        inv_detail = ds.inventory(period)
        fg = (inv_detail.get("库存商品") or {}).get("net")
        warranty = ds.warranty(period).get("total")
        if not isinstance(warranty, (int, float)):
            warranty = ds.value_or_zero(period, "bs", "provisions")
    else:
        assets = equity = parent_equity = ar = inventory = ap = None
        current_assets = current_liabilities = debt = cash = net_debt = None
        perpetual = fg = warranty = None
    volume = ds.volume_for_period(period)

    avg_assets = _avg_bs(ds, period, "total_assets") if has_bs else None
    avg_equity = _avg_bs(ds, period, "total_equity") if has_bs else None
    avg_parent_equity = _avg_bs(ds, period, "parent_equity_total") if has_bs else None
    avg_invested = None
    avg_invested_ex_cash = None
    if avg_equity is not None and debt is not None and cash is not None:
        avg_invested = avg_equity + debt - cash
        avg_invested_ex_cash = avg_equity + debt

    ocf = _cf(ds, period, "operating_cash_flow")
    capex = _cf(ds, period, "capex_cash")
    fcf = ocf - capex
    comp = ds.revenue_composition(period)
    overseas_share = (
        ((comp.get("overseas") or {}).get("current_share") or 0) / 100.0 if comp else None
    )
    auto_share = (
        ((comp.get("auto") or {}).get("current_share") or 0) / 100.0 if comp else None
    )
    electronics_share = (
        ((comp.get("electronics") or {}).get("current_share") or 0) / 100.0 if comp else None
    )
    sm = ds.segment_margins(period)
    auto_gm = (sm.get("auto") or {}).get("gross_margin")
    electronics_gm = (sm.get("electronics") or {}).get("gross_margin")

    row: dict[str, Any] = {
        "period": period,
        "kind": kind,
        "revenue": revenue,
        "cost_of_sales": cogs,
        "gross_profit": gross,
        "gross_margin": gross / revenue if revenue else None,
        "operating_profit": op,
        "operating_margin": op / revenue if revenue else None,
        "ebitda": ebitda,
        "ebitda_margin": ebitda / revenue if (ebitda is not None and revenue) else None,
        "net_profit": np_,
        "net_profit_parent": np_parent,
        "net_margin": np_ / revenue if revenue else None,
        "parent_net_margin": np_parent / revenue if revenue else None,
        "tax_rate": tax_rate,
        "selling_ratio": _is(ds, period, "selling_expenses") / revenue if revenue else None,
        "admin_ratio": _is(ds, period, "administrative_expenses") / revenue if revenue else None,
        "rnd_ratio": _is(ds, period, "rnd_expenses") / revenue if revenue else None,
        "financial_ratio": _is(ds, period, "financial_expenses") / revenue if revenue else None,
        "tax_surcharge_ratio": _is(ds, period, "taxes_and_surcharges") / revenue if revenue else None,
        "total_assets": assets,
        "total_liabilities": _bs(ds, period, "total_liabilities"),
        "total_equity": equity,
        "cash": cash,
        "interest_bearing_debt": debt,
        "net_debt": net_debt,
        "net_debt_incl_perpetual": (net_debt + perpetual) if (net_debt is not None and perpetual is not None) else None,
        "perpetual_bonds": perpetual,
        "current_ratio": (
            current_assets / current_liabilities
            if (current_assets is not None and current_liabilities)
            else None
        ),
        "quick_ratio": (
            (current_assets - inventory) / current_liabilities
            if (current_assets is not None and inventory is not None and current_liabilities)
            else None
        ),
        "liquidity_coverage": (
            cash / (
                ds.value_or_zero(period, "bs", "short_term_borrowings")
                + ds.value_or_zero(period, "bs", "current_portion_noncurrent_liabilities")
                + ds.scp(period)
            )
            if (
                cash is not None
                and (
                    ds.value_or_zero(period, "bs", "short_term_borrowings")
                    + ds.value_or_zero(period, "bs", "current_portion_noncurrent_liabilities")
                    + ds.scp(period)
                )
            )
            else None
        ),
        "dso": ar / revenue * days if (ar is not None and revenue) else None,
        "dio": inventory / cogs * days if (inventory is not None and cogs) else None,
        "dpo": ap / cogs * days if (ap is not None and cogs) else None,
        "ccc": None,
        "fg_days": fg / cogs * days if (fg and cogs) else None,
        "inventory_days": inventory / cogs * days if (inventory is not None and cogs) else None,
        "ocf": ocf,
        "capex": capex,
        "fcf": fcf,
        "ocf_to_net_profit": ocf / np_ if np_ else None,
        "capex_to_revenue": capex / revenue if revenue else None,
        "capex_to_da": capex / da if da else None,
        "warranty": warranty if kind in {"FY", "H1"} else None,
        "warranty_to_revenue": (
            warranty / (revenue * annualize) if (warranty and revenue and kind in {"FY", "H1"}) else None
        ),
        "warranty_per_vehicle": (
            warranty / volume if (warranty and volume and kind in {"FY", "H1"}) else None
        ),
        "volume": volume,
        "overseas_share": overseas_share,
        "auto_share": auto_share,
        "electronics_share": electronics_share,
        "auto_gross_margin": auto_gm,
        "electronics_gross_margin": electronics_gm,
        "roe": (np_parent * annualize) / avg_parent_equity if avg_parent_equity else None,
        "roa": (np_ * annualize) / avg_assets if avg_assets else None,
        "asset_turnover": (revenue * annualize) / avg_assets if avg_assets else None,
        "equity_multiplier": avg_assets / avg_equity if (avg_assets and avg_equity) else None,
        "roic": (nopat * annualize) / avg_invested if avg_invested and avg_invested > 0 else None,
        "roic_ex_cash": (
            (nopat * annualize) / avg_invested_ex_cash
            if avg_invested_ex_cash and avg_invested_ex_cash > 0
            else None
        ),
        "invested_capital": avg_invested,
        "invested_capital_ex_cash": avg_invested_ex_cash,
        "net_debt_to_ebitda": (
            (net_debt * annualize) / ebitda
            if (net_debt is not None and ebitda and ebitda > 0)
            else None
        ),
        "revenue_growth": None,
        "net_profit_growth": None,
        "segment_auto_revenue_growth": (sm.get("auto") or {}).get("revenue_yoy"),
        "segment_electronics_revenue_growth": (sm.get("electronics") or {}).get("revenue_yoy"),
    }
    if row["dso"] is not None and row["dio"] is not None and row["dpo"] is not None:
        row["ccc"] = row["dso"] + row["dio"] - row["dpo"]
    return row


def metrics_table(ds: CompanyData, periods: list[str] | None = None) -> pd.DataFrame:
    periods = periods or PERIODS
    df = pd.DataFrame([metrics_row(ds, p) for p in periods])
    for i, row in df.iterrows():
        prev = prior_period(row["period"])
        if prev and prev in set(df["period"]):
            prev_row = df[df["period"] == prev].iloc[0]
            if prev_row["revenue"]:
                df.at[i, "revenue_growth"] = row["revenue"] / prev_row["revenue"] - 1
            if prev_row["net_profit_parent"]:
                df.at[i, "net_profit_growth"] = (
                    row["net_profit_parent"] / prev_row["net_profit_parent"] - 1
                )
    return df


PROFIT_BRIDGE_KEYS = [
    ("revenue", "营业收入"),
    ("cost_of_sales", "营业成本"),
    ("gross_profit", "毛利"),
    ("taxes_and_surcharges", "税金及附加"),
    ("selling_expenses", "销售费用"),
    ("administrative_expenses", "管理费用"),
    ("rnd_expenses", "研发费用"),
    ("financial_expenses", "财务费用"),
    ("other_income", "其他收益"),
    ("investment_income", "投资收益"),
    ("fair_value_change_income", "公允价值变动收益"),
    ("credit_impairment_loss", "信用减值损失"),
    ("asset_impairment_loss", "资产减值损失"),
    ("asset_disposal_income", "资产处置收益"),
    ("operating_profit", "营业利润"),
    ("non_operating_income", "营业外收入"),
    ("non_operating_expense", "营业外支出"),
    ("profit_before_tax", "利润总额"),
    ("income_tax_expense", "所得税费用"),
    ("net_profit", "净利润"),
    ("minority_interest_income", "少数股东损益"),
    ("net_profit_parent", "归母净利润"),
]


def profit_bridge(ds: CompanyData, current: str, prior: str) -> pd.DataFrame:
    """Line-by-line change; sign convention: positive = increases profit.

    Cost/expense lines are shown as negative contributions (a cost increase is
    negative).  Revenue and profit lines are positive contributions.
    """
    negative_lines = {
        "cost_of_sales",
        "taxes_and_surcharges",
        "selling_expenses",
        "administrative_expenses",
        "rnd_expenses",
        "financial_expenses",
        "non_operating_expense",
        "income_tax_expense",
        "minority_interest_income",
    }
    rows = []
    for key, label in PROFIT_BRIDGE_KEYS:
        if key == "gross_profit":
            cur = _is(ds, current, "revenue") - _is(ds, current, "cost_of_sales")
            pri = _is(ds, prior, "revenue") - _is(ds, prior, "cost_of_sales")
        else:
            cur = _is(ds, current, key)
            pri = _is(ds, prior, key)
        delta = cur - pri
        contribution = -delta if key in negative_lines else delta
        rows.append(
            {
                "key": key,
                "label": label,
                "current": cur,
                "prior": pri,
                "delta": delta,
                "contribution": contribution,
            }
        )
    return pd.DataFrame(rows)


def single_quarter(ds: CompanyData, q3_period: str = "9M_2026", h1_period: str = "H1_2026") -> dict[str, float]:
    """Approximate Q3 single-quarter IS by subtracting H1 from 9M."""
    keys = [
        "revenue",
        "cost_of_sales",
        "taxes_and_surcharges",
        "selling_expenses",
        "administrative_expenses",
        "rnd_expenses",
        "financial_expenses",
        "other_income",
        "investment_income",
        "fair_value_change_income",
        "credit_impairment_loss",
        "asset_impairment_loss",
        "asset_disposal_income",
        "operating_profit",
        "non_operating_income",
        "non_operating_expense",
        "profit_before_tax",
        "income_tax_expense",
        "net_profit",
        "net_profit_parent",
        "minority_interest_income",
    ]
    return {k: _is(ds, q3_period, k) - _is(ds, h1_period, k) for k in keys}


def q3_bridge(ds: CompanyData) -> pd.DataFrame:
    """Q3 single-quarter bridge (9M minus H1) for 2026 vs 2025."""
    cur = single_quarter(ds, "9M_2026", "H1_2026")
    pri = single_quarter(ds, "9M_2025", "H1_2025")
    negative_lines = {
        "cost_of_sales", "taxes_and_surcharges", "selling_expenses",
        "administrative_expenses", "rnd_expenses", "financial_expenses",
        "non_operating_expense", "income_tax_expense", "minority_interest_income",
    }
    rows = []
    for key, label in PROFIT_BRIDGE_KEYS:
        if key == "gross_profit":
            c = cur.get("revenue", 0) - cur.get("cost_of_sales", 0)
            p = pri.get("revenue", 0) - pri.get("cost_of_sales", 0)
        else:
            c = cur.get(key, 0)
            p = pri.get(key, 0)
        delta = c - p
        contribution = -delta if key in negative_lines else delta
        rows.append({"key": key, "label": label, "current": c, "prior": p, "delta": delta, "contribution": contribution})
    return pd.DataFrame(rows)
