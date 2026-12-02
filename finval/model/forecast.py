"""Driver-based, balanced three-statement forecast.

The model is deliberately transparent rather than maximally granular.  It
starts from the 2026-09-30 actual balance sheet, forecasts Q4 2026 (so FY2026E
is 9M actual + Q4E), then rolls FY2027E-FY2030E annually.  Debt is the
financing plug; cash is derived from the cash-flow statement, so the balance
sheet and cash flow are checked against each other every period.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from finval.normalize.dataset import CompanyData
from finval.paths import SCENARIO_DIR

PERIOD_DAYS = {"Q4_2026": 91, "FY2026E": 365, "FY2027E": 365, "FY2028E": 365, "FY2029E": 365, "FY2030E": 365}


def load_scenario(name: str) -> dict[str, Any]:
    with (SCENARIO_DIR / f"{name}.yaml").open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def bs_groups(ds: CompanyData, period: str, scp_estimate: float = 0.0) -> dict[str, float]:
    """Condense the balance sheet into economically meaningful groups."""
    g = ds.value_or_zero
    cash = g(period, "bs", "cash_and_equivalents")
    trading = g(period, "bs", "trading_financial_assets")
    ar = (
        g(period, "bs", "accounts_receivable")
        + g(period, "bs", "receivables_financing")
        + g(period, "bs", "contract_assets")
    )
    inventory = g(period, "bs", "inventory")
    prepaid_other = (
        g(period, "bs", "prepayments")
        + g(period, "bs", "other_receivables")
        + g(period, "bs", "current_portion_noncurrent_assets")
        + g(period, "bs", "other_current_assets")
    )
    lt_operating = (
        g(period, "bs", "fixed_assets")
        + g(period, "bs", "construction_in_progress")
        + g(period, "bs", "right_of_use_assets")
        + g(period, "bs", "intangible_assets")
        + g(period, "bs", "development_costs")
        + g(period, "bs", "long_term_prepaid_expenses")
        + g(period, "bs", "investment_property")
    )
    other_noncurrent_assets = (
        g(period, "bs", "long_term_receivables")
        + g(period, "bs", "long_term_equity_investments")
        + g(period, "bs", "other_equity_instruments")
        + g(period, "bs", "other_noncurrent_financial_assets")
        + g(period, "bs", "goodwill")
        + g(period, "bs", "deferred_tax_assets")
        + g(period, "bs", "other_noncurrent_assets")
    )
    scp = scp_estimate or ds.scp(period)
    ap_notes = g(period, "bs", "accounts_payable") + g(period, "bs", "notes_payable")
    contract_liab = g(period, "bs", "contract_liabilities")
    employee_tax_other = (
        g(period, "bs", "employee_compensation_payable")
        + g(period, "bs", "taxes_payable")
        + g(period, "bs", "other_payables")
        + g(period, "bs", "provisions")
        + g(period, "bs", "other_current_liabilities")
        - scp
    )
    debt = (
        g(period, "bs", "short_term_borrowings")
        + g(period, "bs", "current_portion_noncurrent_liabilities")
        + g(period, "bs", "long_term_borrowings")
        + g(period, "bs", "bonds_payable")
        + g(period, "bs", "lease_liabilities")
        + scp
    )
    other_noncurrent_liab = g(period, "bs", "deferred_tax_liabilities") + g(
        period, "bs", "other_noncurrent_liabilities"
    )
    parent_equity = g(period, "bs", "parent_equity_total")
    minority = g(period, "bs", "minority_interests")
    total_assets = cash + trading + ar + inventory + prepaid_other + lt_operating + other_noncurrent_assets
    total_le = ap_notes + contract_liab + employee_tax_other + debt + other_noncurrent_liab + parent_equity + minority
    return {
        "cash": cash,
        "trading": trading,
        "ar": ar,
        "inventory": inventory,
        "prepaid_other": prepaid_other,
        "lt_operating": lt_operating,
        "other_noncurrent_assets": other_noncurrent_assets,
        "ap_notes": ap_notes,
        "contract_liabilities": contract_liab,
        "employee_tax_other": employee_tax_other,
        "debt": debt,
        "other_noncurrent_liabilities": other_noncurrent_liab,
        "parent_equity": parent_equity,
        "minority": minority,
        "total_assets": total_assets,
        "total_liabilities_equity": total_le,
        "check": total_assets - total_le,
        "scp": scp,
    }


def _volume_q4(ds: CompanyData, driver: dict[str, Any]) -> float:
    oct_sales = ds.sales_month("2026-10") or 0.0
    fy2025 = ds.volume_for_period("FY2025") or 0.0
    ytd_oct_2025 = ds.ytd_sales("2025-10") or 0.0
    nov_dec_2025 = fy2025 - ytd_oct_2025
    return oct_sales + nov_dec_2025 * (1 + driver["nov_dec_volume_growth"])


def _q3_electronics_estimate(ds: CompanyData) -> tuple[float, float]:
    """Estimate Q3 electronics revenue and other revenue from disclosed data."""
    q3_revenue = ds.value_or_zero("9M_2026", "is", "revenue") - ds.value_or_zero(
        "H1_2026", "is", "revenue"
    )
    h1_comp = ds.revenue_composition("H1_2026")
    elec_share = (h1_comp.get("electronics") or {}).get("current_share") or 0.0
    other_share = (h1_comp.get("other_industry") or {}).get("current_share") or 0.0
    return q3_revenue * elec_share / 100.0, q3_revenue * other_share / 100.0


def _is_forecast(
    revenue: float,
    auto_revenue: float,
    electronics_revenue: float,
    other_revenue: float,
    driver: dict[str, Any],
    financial_expense: float,
) -> dict[str, float]:
    auto_gm = driver["auto_gross_margin"]
    elec_gm = driver["electronics_gross_margin"]
    auto_cogs = auto_revenue * (1 - auto_gm)
    elec_cogs = electronics_revenue * (1 - elec_gm)
    other_cogs = other_revenue * 0.9
    cogs = auto_cogs + elec_cogs + other_cogs
    gross = revenue - cogs
    selling = driver["selling_pct"] * revenue
    admin = driver["admin_pct"] * revenue
    rnd = driver["rnd_pct"] * revenue
    tax_surcharge = driver["tax_surcharge_pct"] * revenue
    other_income = driver["other_income_pct"] * revenue
    investment_income = driver["investment_income"] * revenue
    impairment = driver["impairment_pct"] * revenue
    op = (
        gross
        - selling
        - admin
        - rnd
        - financial_expense
        - tax_surcharge
        + other_income
        + investment_income
        - impairment
    )
    pbt = op
    tax = max(0.0, pbt * driver["tax_rate"])
    net = pbt - tax
    minority = max(0.0, net * driver["minority_share"])
    parent = net - minority
    return {
        "revenue": revenue,
        "auto_revenue": auto_revenue,
        "electronics_revenue": electronics_revenue,
        "other_revenue": other_revenue,
        "cost_of_sales": cogs,
        "gross_profit": gross,
        "selling_expenses": selling,
        "administrative_expenses": admin,
        "rnd_expenses": rnd,
        "taxes_and_surcharges": tax_surcharge,
        "other_income": other_income,
        "investment_income": investment_income,
        "impairment": impairment,
        "financial_expenses": financial_expense,
        "operating_profit": op,
        "profit_before_tax": pbt,
        "income_tax_expense": tax,
        "net_profit": net,
        "minority_interest_income": minority,
        "net_profit_parent": parent,
    }


def forecast_period(
    opening: dict[str, float],
    driver: dict[str, Any],
    *,
    period_days: int,
    revenue_inputs: dict[str, float],
    period_label: str,
) -> dict[str, Any]:
    """Forecast one period.  ``revenue_inputs`` supplies volume and segment
    revenue drivers; debt/cash are solved iteratively."""
    days_factor = period_days / 365.0
    auto_revenue = revenue_inputs["volume"] * revenue_inputs["auto_revenue_per_vehicle"]
    electronics_revenue = revenue_inputs["electronics_revenue"]
    other_revenue = revenue_inputs["other_revenue"]
    revenue = auto_revenue + electronics_revenue + other_revenue

    debt = opening["debt"]
    cash = opening["cash"]
    result = None
    for _ in range(12):
        interest_expense = (opening["debt"] + debt) / 2 * driver["interest_rate"] * days_factor
        interest_income = (opening["cash"] + cash) / 2 * driver["deposit_rate"] * days_factor
        financial_expense = (
            interest_expense - interest_income + driver["financial_other_pct"] * revenue
        )
        is_ = _is_forecast(
            revenue, auto_revenue, electronics_revenue, other_revenue, driver, financial_expense
        )
        depreciation = driver["da_pct_revenue"] * revenue
        capex = driver["capex_pct_revenue"] * revenue
        lt_operating = opening["lt_operating"] + capex - depreciation - is_["impairment"]

        ar = driver["dso"] / period_days * revenue
        inventory = driver["dio"] / period_days * is_["cost_of_sales"]
        ap_notes = driver["dpo"] / period_days * is_["cost_of_sales"]
        contract_liab = driver["contract_liability_days"] / period_days * revenue
        dividends = max(0.0, driver["dividend_payout"] * is_["net_profit_parent"])
        parent_equity = opening["parent_equity"] + is_["net_profit_parent"] - dividends
        minority = opening["minority"] + is_["minority_interest_income"]

        noncash_assets = (
            opening["trading"]
            + ar
            + inventory
            + opening["prepaid_other"]
            + lt_operating
            + opening["other_noncurrent_assets"]
        )
        nondebt_liabilities = (
            ap_notes
            + contract_liab
            + opening["employee_tax_other"]
            + opening["other_noncurrent_liabilities"]
        )
        delta_ar_inv_prepaid = (
            ar
            + inventory
            + opening["prepaid_other"]
            - opening["ar"]
            - opening["inventory"]
            - opening["prepaid_other"]
        )
        delta_ap_cl_emp = (
            ap_notes
            + contract_liab
            + opening["employee_tax_other"]
            - opening["ap_notes"]
            - opening["contract_liabilities"]
            - opening["employee_tax_other"]
        )
        ocf = (
            is_["net_profit"]
            + depreciation
            + is_["impairment"]
            - is_["investment_income"]
            - delta_ar_inv_prepaid
            + delta_ap_cl_emp
        )
        investing = -capex + is_["investment_income"]
        financing_no_debt = -dividends
        cash_before_debt = opening["cash"] + ocf + investing + financing_no_debt
        residual = noncash_assets + cash_before_debt - (
            nondebt_liabilities + opening["debt"] + parent_equity + minority
        )
        min_cash = driver.get("min_cash_pct_revenue", 0.03) * revenue
        delta_debt = max(residual, min_cash - cash_before_debt)
        new_debt = opening["debt"] + delta_debt
        new_cash = cash_before_debt + delta_debt

        result = {
            "period": period_label,
            "days": period_days,
            "volume": revenue_inputs["volume"],
            "auto_revenue_per_vehicle": revenue_inputs["auto_revenue_per_vehicle"],
            "is": is_,
            "depreciation": depreciation,
            "capex": capex,
            "ocf": ocf,
            "investing_cash_flow": investing,
            "financing_cash_flow": delta_debt - dividends,
            "delta_debt": delta_debt,
            "dividends": dividends,
            "cash_begin": opening["cash"],
            "cash_end": new_cash,
            "net_change_in_cash": new_cash - opening["cash"],
            "debt_end": new_debt,
            "bs": {
                "cash": new_cash,
                "trading": opening["trading"],
                "ar": ar,
                "inventory": inventory,
                "prepaid_other": opening["prepaid_other"],
                "lt_operating": lt_operating,
                "other_noncurrent_assets": opening["other_noncurrent_assets"],
                "ap_notes": ap_notes,
                "contract_liabilities": contract_liab,
                "employee_tax_other": opening["employee_tax_other"],
                "debt": new_debt,
                "other_noncurrent_liabilities": opening["other_noncurrent_liabilities"],
                "parent_equity": parent_equity,
                "minority": minority,
            },
            "cash_begin_cf": opening["cash"],
            "cash_end_cf": new_cash,
            "cash_reconciliation": 0.0,
            "fx_effect_on_cash": 0.0,
            "checks": {
                "assets": noncash_assets + new_cash,
                "liabilities_equity": nondebt_liabilities + new_debt + parent_equity + minority,
                "balance_delta": (noncash_assets + new_cash)
                - (nondebt_liabilities + new_debt + parent_equity + minority),
                "cash_flow_delta": new_cash - (opening["cash"] + ocf + investing + delta_debt - dividends),
                "interest_expense": interest_expense,
                "interest_income": interest_income,
            },
        }
        if abs(new_debt - debt) < 1.0 and abs(new_cash - cash) < 1.0:
            break
        debt, cash = new_debt, new_cash
    assert result is not None
    return result


def _opening_from_result(result: dict[str, Any]) -> dict[str, float]:
    bs = result["bs"]
    return {
        **bs,
        "total_assets": result["checks"]["assets"],
        "total_liabilities_equity": result["checks"]["liabilities_equity"],
        "check": result["checks"]["balance_delta"],
    }


def forecast_scenario(
    ds: CompanyData,
    scenario_name: str = "base",
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    scenario = config or load_scenario(scenario_name)
    opening_q3 = bs_groups(ds, "9M_2026", scp_estimate=5_000_000)
    q4_driver = scenario["q4_2026"]
    volume_q4 = _volume_q4(ds, q4_driver)
    q3_elec, q3_other = _q3_electronics_estimate(ds)
    q4_inputs = {
        "volume": volume_q4,
        "auto_revenue_per_vehicle": q4_driver["auto_revenue_per_vehicle"],
        "electronics_revenue": q3_elec * (1 + q4_driver["electronics_revenue_growth"]),
        "other_revenue": q3_other * (1 + q4_driver["other_revenue_growth"]),
    }
    q4 = forecast_period(
        opening_q3,
        q4_driver,
        period_days=91,
        revenue_inputs=q4_inputs,
        period_label="Q4_2026",
    )
    q3_cf_cash = ds.value_or_zero("9M_2026", "cf", "cash_ending")
    q4["cash_begin_cf"] = q3_cf_cash
    q4["cash_end_cf"] = q3_cf_cash + q4["net_change_in_cash"]
    q4["cash_reconciliation"] = q4["bs"]["cash"] - q4["cash_end_cf"]
    q4["fx_effect_on_cash"] = 0.0

    # FY2026E = 9M actual + Q4E.
    is_9m = {
        k: ds.value_or_zero("9M_2026", "is", k)
        for k in [
            "revenue",
            "cost_of_sales",
            "selling_expenses",
            "administrative_expenses",
            "rnd_expenses",
            "taxes_and_surcharges",
            "other_income",
            "investment_income",
            "financial_expenses",
            "operating_profit",
            "profit_before_tax",
            "income_tax_expense",
            "net_profit",
            "minority_interest_income",
            "net_profit_parent",
        ]
    }
    da_9m = (ds.da("H1_2026").get("total") or 0.0) * 1.5
    fy2026_is = {k: is_9m[k] + q4["is"].get(k, 0.0) for k in is_9m}
    # Reconstruct FY2026E segment revenue from 9M estimates + Q4E.
    h1_auto = (ds.segment("H1_2026").get("auto") or {}).get("revenue") or 0.0
    h1_elec = (ds.revenue_composition("H1_2026").get("electronics") or {}).get("current") or 0.0
    q3_elec, q3_other = _q3_electronics_estimate(ds)
    q3_total = ds.value_or_zero("9M_2026", "is", "revenue") - ds.value_or_zero("H1_2026", "is", "revenue")
    q3_auto = q3_total - q3_elec - q3_other
    nine_auto = h1_auto + q3_auto
    nine_elec = h1_elec + q3_elec
    nine_other = (
        (ds.revenue_composition("H1_2026").get("other_industry") or {}).get("current") or 0.0
    ) + q3_other
    fy2026_auto = nine_auto + q4["is"]["auto_revenue"]
    fy2026_elec = nine_elec + q4["is"]["electronics_revenue"]
    fy2026_other = nine_other + q4["is"]["other_revenue"]
    fy2026_volume = (ds.volume_for_period("9M_2026") or 0.0) + q4["volume"]
    fy2026_is["auto_revenue"] = fy2026_auto
    fy2026_is["electronics_revenue"] = fy2026_elec
    fy2026_is["other_revenue"] = fy2026_other
    fy2026_is["revenue"] = fy2026_auto + fy2026_elec + fy2026_other
    fy2026_is["gross_profit"] = fy2026_is["revenue"] - fy2026_is["cost_of_sales"]
    fy2026_is["impairment"] = (
        q4["is"]["impairment"]
        + abs(ds.value_or_zero("9M_2026", "is", "asset_impairment_loss"))
        + abs(ds.value_or_zero("9M_2026", "is", "credit_impairment_loss"))
    )
    fy2026 = {
        "period": "FY2026E",
        "days": 365,
        "volume": fy2026_volume,
        "auto_revenue_per_vehicle": fy2026_auto / fy2026_volume if fy2026_volume else q4["auto_revenue_per_vehicle"],
        "is": fy2026_is,
        "depreciation": da_9m + q4["depreciation"],
        "capex": ds.value_or_zero("9M_2026", "cf", "capex_cash") + q4["capex"],
        "ocf": ds.value_or_zero("9M_2026", "cf", "operating_cash_flow") + q4["ocf"],
        "investing_cash_flow": (
            ds.value_or_zero("9M_2026", "cf", "investing_cash_flow")
            + q4["investing_cash_flow"]
        ),
        "financing_cash_flow": (
            ds.value_or_zero("9M_2026", "cf", "financing_cash_flow")
            + q4["financing_cash_flow"]
        ),
        "fx_effect_on_cash": ds.value_or_zero("9M_2026", "cf", "fx_effect_on_cash"),
        "delta_debt": q4["delta_debt"],
        "dividends": q4["dividends"],
        "cash_begin": ds.value_or_zero("FY2025", "cf", "cash_ending"),
        "cash_end": ds.value_or_zero("FY2025", "cf", "cash_ending")
        + ds.value_or_zero("9M_2026", "cf", "net_increase_in_cash")
        + q4["net_change_in_cash"],
        "net_change_in_cash": ds.value_or_zero("9M_2026", "cf", "net_increase_in_cash")
        + q4["net_change_in_cash"],
        "debt_end": q4["debt_end"],
        "bs": q4["bs"],
        "checks": q4["checks"],
    }
    fy2026["cash_begin_cf"] = fy2026["cash_begin"]
    fy2026["cash_end_cf"] = fy2026["cash_end"]
    fy2026["cash_reconciliation"] = q4["bs"]["cash"] - fy2026["cash_end_cf"]
    periods = [q4, fy2026]
    opening = _opening_from_result(q4)
    prior = {
        "volume": fy2026["volume"],
        "auto_revenue_per_vehicle": fy2026_auto / fy2026_volume if fy2026_volume else q4["auto_revenue_per_vehicle"],
        "electronics_revenue": fy2026_elec,
        "other_revenue": fy2026_other,
    }
    for year in (2027, 2028, 2029, 2030):
        driver = {**scenario["years"][str(year)]}
        inputs = {
            "volume": prior["volume"] * (1 + driver["volume_growth"]),
            "auto_revenue_per_vehicle": prior["auto_revenue_per_vehicle"] * (1 + driver["asp_growth"]),
            "electronics_revenue": prior["electronics_revenue"] * (1 + driver["electronics_revenue_growth"]),
            "other_revenue": prior["other_revenue"] * (1 + driver["other_revenue_growth"]),
        }
        res = forecast_period(
            opening,
            driver,
            period_days=365,
            revenue_inputs=inputs,
            period_label=f"FY{year}E",
        )
        periods.append(res)
        opening = _opening_from_result(res)
        prior = {
            "volume": res["volume"],
            "auto_revenue_per_vehicle": res["auto_revenue_per_vehicle"],
            "electronics_revenue": res["is"]["electronics_revenue"],
            "other_revenue": res["is"]["other_revenue"],
        }
    return {
        "scenario": scenario_name,
        "label": scenario.get("label", scenario_name),
        "periods": periods,
        "scenario_config": scenario,
    }


def forecast_tables(result: dict[str, Any], ds: CompanyData | None = None) -> dict[str, pd.DataFrame]:
    """Convert a forecast result into report-friendly statements and ratios."""
    is_rows, bs_rows, cf_rows, check_rows = [], [], [], []
    for p in result["periods"]:
        is_ = p["is"]
        bs = p["bs"]
        revenue = is_["revenue"]
        gross = is_["gross_profit"]
        op = is_["operating_profit"]
        parent = is_["net_profit_parent"]
        net = is_["net_profit"]
        da = p["depreciation"]
        ebitda = op + da
        debt = bs["debt"]
        liquidity = bs["cash"] + bs["trading"]
        net_debt = debt - liquidity
        equity = bs["parent_equity"] + bs["minority"]
        nopat = op * (1 - is_["income_tax_expense"] / is_["profit_before_tax"]) if is_["profit_before_tax"] else op
        invested = equity + debt - liquidity
        invested_ex_cash = equity + debt
        is_rows.append(
            {
                "period": p["period"],
                "volume": p["volume"],
                "auto_revenue": is_.get("auto_revenue"),
                "electronics_revenue": is_.get("electronics_revenue"),
                "revenue": revenue,
                "cost_of_sales": is_["cost_of_sales"],
                "gross_profit": gross,
                "gross_margin": gross / revenue if revenue else None,
                "selling_expenses": is_["selling_expenses"],
                "administrative_expenses": is_["administrative_expenses"],
                "rnd_expenses": is_["rnd_expenses"],
                "taxes_and_surcharges": is_["taxes_and_surcharges"],
                "financial_expenses": is_["financial_expenses"],
                "other_income": is_["other_income"],
                "investment_income": is_["investment_income"],
                "impairment": is_.get("impairment", 0.0),
                "operating_profit": op,
                "operating_margin": op / revenue if revenue else None,
                "profit_before_tax": is_["profit_before_tax"],
                "income_tax_expense": is_["income_tax_expense"],
                "net_profit": net,
                "net_profit_parent": parent,
                "net_margin": net / revenue if revenue else None,
                "parent_net_margin": parent / revenue if revenue else None,
                "depreciation": da,
                "ebitda": ebitda,
                "ebitda_margin": ebitda / revenue if revenue else None,
                "capex": p["capex"],
                "capex_to_revenue": p["capex"] / revenue if revenue else None,
                "capex_to_da": p["capex"] / da if da else None,
            }
        )
        total_assets = p["checks"]["assets"]
        total_le = p["checks"]["liabilities_equity"]
        bs_rows.append(
            {
                "period": p["period"],
                "cash": bs["cash"],
                "trading_assets": bs["trading"],
                "accounts_receivable": bs["ar"],
                "inventory": bs["inventory"],
                "prepaid_other_current": bs["prepaid_other"],
                "lt_operating_assets": bs["lt_operating"],
                "other_noncurrent_assets": bs["other_noncurrent_assets"],
                "total_assets": total_assets,
                "accounts_payable_notes": bs["ap_notes"],
                "contract_liabilities": bs["contract_liabilities"],
                "employee_tax_other_current": bs["employee_tax_other"],
                "debt": debt,
                "other_noncurrent_liabilities": bs["other_noncurrent_liabilities"],
                "parent_equity": bs["parent_equity"],
                "minority_interests": bs["minority"],
                "total_equity": equity,
                "total_liabilities_equity": total_le,
                "balance_delta": p["checks"]["balance_delta"],
                "net_debt": net_debt,
            }
        )
        financing = p["financing_cash_flow"]
        cf_rows.append(
            {
                "period": p["period"],
                "operating_cash_flow": p["ocf"],
                "capex": p["capex"],
                "free_cash_flow": p["ocf"] - p["capex"],
                "investing_cash_flow": p["investing_cash_flow"],
                "financing_cash_flow": financing,
                "delta_debt": p["delta_debt"],
                "dividends": p["dividends"],
                "net_change_in_cash": p["net_change_in_cash"],
                "cash_begin": p.get("cash_begin_cf", p["cash_begin"]),
                "cash_end": p.get("cash_end_cf", p["cash_end"]),
                "cash_reconciliation": p.get("cash_reconciliation", 0.0),
                "fx_effect_on_cash": p.get("fx_effect_on_cash", 0.0),
                "ocf_to_net_profit": p["ocf"] / net if net else None,
            }
        )
        check_rows.append(
            {
                "period": p["period"],
                "balance_delta": p["checks"]["balance_delta"],
                "cash_flow_delta": p["checks"]["cash_flow_delta"],
                "interest_expense": p["checks"]["interest_expense"],
                "interest_income": p["checks"]["interest_income"],
                "delta_debt": p["delta_debt"],
                "net_debt": net_debt,
                "net_debt_to_ebitda": net_debt / ebitda if ebitda and ebitda > 0 else None,
                "roic": nopat / invested if invested and invested > 0 else None,
                "roic_ex_cash": nopat / invested_ex_cash if invested_ex_cash and invested_ex_cash > 0 else None,
                "roe": parent / equity if equity else None,
            }
        )
    return {
        "is": pd.DataFrame(is_rows),
        "bs": pd.DataFrame(bs_rows),
        "cf": pd.DataFrame(cf_rows),
        "checks": pd.DataFrame(check_rows),
    }


def sensitivity_grid(ds: CompanyData) -> pd.DataFrame:
    """2030E outcomes around the base case: volume growth x auto gross margin."""
    import copy

    base = load_scenario("base")
    rows = []
    for dv in (-0.04, 0.0, 0.04):
        for dg in (-0.02, 0.0, 0.02):
            cfg = copy.deepcopy(base)
            for year_driver in cfg["years"].values():
                year_driver["volume_growth"] += dv
                year_driver["auto_gross_margin"] += dg
            res = forecast_scenario(ds, "base", config=cfg)
            tables = forecast_tables(res, ds)
            is30 = tables["is"].set_index("period").loc["FY2030E"]
            cf30 = tables["cf"].set_index("period").loc["FY2030E"]
            chk30 = tables["checks"].set_index("period").loc["FY2030E"]
            rows.append(
                {
                    "volume_delta": dv,
                    "gm_delta": dg,
                    "revenue_2030": is30["revenue"],
                    "net_profit_parent_2030": is30["net_profit_parent"],
                    "fcf_2030": cf30["free_cash_flow"],
                    "roic_ex_cash_2030": chk30["roic_ex_cash"],
                }
            )
    return pd.DataFrame(rows)
