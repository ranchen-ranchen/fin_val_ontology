"""Already-started, not-yet-arrived items: physical and contractual lags.

The analysis separates four directions of latency:

1. cash already spent, not yet in P&L (CIP, inventory, prepayments, development);
2. revenue already recognized, cash not yet collected (AR, contract assets);
3. cash already received, revenue/income not yet recognized (contract liabilities,
   deferred income);
4. costs/obligations already incurred or contracted, cash not yet paid (warranty,
   payables, capital commitments, leases, debt maturities).
"""
from __future__ import annotations

from typing import Any

import pandas as pd

from finval.analysis.historical import metrics_table
from finval.extract.lagged_notes import extract_lagged_notes
from finval.normalize.dataset import CompanyData, load_dataset


def _get(note: dict[str, Any], key: str, field: str = "current") -> float | None:
    value = note.get(key)
    if isinstance(value, dict):
        value = value.get(field)
    return float(value) if isinstance(value, (int, float)) else None


def _bn(value: float | None) -> float | None:
    return None if value is None else value / 1e5


def _ratio(numer: float | None, denom: float | None) -> float | None:
    if numer is None or not denom:
        return None
    return numer / denom


def _fmt(value: Any, spec: str) -> str:
    """Format a possibly-missing note/ratio value without crashing the report."""
    if value is None:
        return "n/a"
    try:
        if pd.isna(value):
            return "n/a"
    except (TypeError, ValueError):
        pass
    try:
        return format(value, spec)
    except (TypeError, ValueError):
        return "n/a"


def _pct(value: Any, spec: str = ".1f") -> str:
    if value is None:
        return "n/a"
    try:
        if pd.isna(value):
            return "n/a"
        return format(float(value) * 100.0, spec)
    except (TypeError, ValueError):
        return "n/a"


def build_lagged_analysis(code: str) -> dict[str, Any]:
    ds = load_dataset(code)
    notes = extract_lagged_notes(code)["filings"]
    fy = notes.get("fy2025_annual", {}).get("notes", {})
    h1 = notes.get("h1_2026", {}).get("notes", {})
    m = metrics_table(ds).set_index("period")

    # Balance-sheet amounts at 2026-09-30 (the latest official snapshot).
    q3 = {
        "cip": ds.value_or_zero("9M_2026", "bs", "construction_in_progress"),
        "inventory": ds.value_or_zero("9M_2026", "bs", "inventory"),
        "contract_liabilities": ds.value_or_zero("9M_2026", "bs", "contract_liabilities"),
        "accounts_receivable": ds.value_or_zero("9M_2026", "bs", "accounts_receivable"),
        "receivables_financing": ds.value_or_zero("9M_2026", "bs", "receivables_financing"),
        "contract_assets": ds.value_or_zero("9M_2026", "bs", "contract_assets"),
        "prepayments": ds.value_or_zero("9M_2026", "bs", "prepayments"),
        "development_costs": ds.value_or_zero("9M_2026", "bs", "development_costs"),
        "long_term_prepaid": ds.value_or_zero("9M_2026", "bs", "long_term_prepaid_expenses"),
        "cash": ds.value_or_zero("9M_2026", "bs", "cash_and_equivalents"),
        "trading_assets": ds.value_or_zero("9M_2026", "bs", "trading_financial_assets"),
        "accounts_payable": ds.value_or_zero("9M_2026", "bs", "accounts_payable"),
        "notes_payable": ds.value_or_zero("9M_2026", "bs", "notes_payable"),
        "employee_payable": ds.value_or_zero("9M_2026", "bs", "employee_compensation_payable"),
        "taxes_payable": ds.value_or_zero("9M_2026", "bs", "taxes_payable"),
        "other_payables": ds.value_or_zero("9M_2026", "bs", "other_payables"),
        "provisions_current": ds.value_or_zero("9M_2026", "bs", "provisions"),
        "other_current_liabilities": ds.value_or_zero("9M_2026", "bs", "other_current_liabilities"),
    }
    q3["ap_notes"] = q3["accounts_payable"] + q3["notes_payable"]
    q3["employee_tax_other"] = (
        q3["employee_payable"]
        + q3["taxes_payable"]
        + q3["other_payables"]
        + q3["provisions_current"]
        + q3["other_current_liabilities"]
    )

    # H1 / FY2025 note details.
    cip = h1.get("cip", {})
    cip_fy = fy.get("cip", {})
    commitments = h1.get("commitments", {})
    cl = h1.get("contract_liabilities", {})
    ca = h1.get("contract_assets", {})
    rf = h1.get("receivables_financing", {})
    prepay = h1.get("prepayments", {})
    dev = h1.get("development_costs", {})
    lt_prepaid = h1.get("long_term_prepaid", {})
    deferred = h1.get("deferred_income", {})
    liquidity = h1.get("liquidity_maturity", {})
    liquidity_fy = fy.get("liquidity_maturity", {})
    lease = h1.get("lease_liability", {})
    title = h1.get("title_certificates", {})
    ar_aging = h1.get("ar_aging", {})
    warranty = ds.warranty("H1_2026")
    inventory_detail = ds.inventory("H1_2026")

    cash_like = q3["cash"] + q3["trading_assets"]
    debt_1y = (
        (liquidity.get("银行借款及其他抵押借款", {}).get("within_1y") or 0)
        + (liquidity.get("应付债券", {}).get("within_1y") or 0)
        + (liquidity.get("租赁负债", {}).get("within_1y") or 0)
    )
    debt_1_5y = (
        (liquidity.get("银行借款及其他抵押借款", {}).get("1_5y") or 0)
        + (liquidity.get("应付债券", {}).get("1_5y") or 0)
        + (liquidity.get("租赁负债", {}).get("1_5y") or 0)
    )
    debt_over_5y = (liquidity.get("租赁负债", {}).get("over_5y") or 0)
    capital_commit = _get(commitments, "capital") or 0
    investment_commit = _get(commitments, "investment") or 0
    total_commit = _get(commitments, "total") or 0

    fy_capex = ds.value_or_zero("FY2025", "cf", "capex_cash")
    capex_9m = ds.value_or_zero("9M_2026", "cf", "capex_cash")
    capex_9m_annualized = capex_9m * 365 / 273
    remaining_budget = cip.get("remaining_budget") or 0
    cip_total_q3 = q3["cip"]

    da_5y = cip_total_q3 / 5
    da_10y = cip_total_q3 / 10
    da_20y = cip_total_q3 / 20

    revenue_9m = ds.value_or_zero("9M_2026", "is", "revenue")
    revenue_h1 = ds.value_or_zero("H1_2026", "is", "revenue")
    cogs_9m = ds.value_or_zero("9M_2026", "is", "cost_of_sales")
    revenue_9m_annualized = revenue_9m * 365 / 273
    revenue_h1_annualized = revenue_h1 * 365 / 181
    cogs_9m_annualized = cogs_9m * 365 / 273
    warranty_total = warranty.get("total")
    warranty_pq = warranty.get("product_quality")

    cl_days = (
        q3["contract_liabilities"] / revenue_9m_annualized * 365
        if revenue_9m_annualized
        else None
    )
    prepay_days = (
        q3["prepayments"] / cogs_9m_annualized * 365 if cogs_9m_annualized else None
    )
    ar_total = q3["accounts_receivable"] + q3["receivables_financing"] + q3["contract_assets"]
    deferred_years = (
        deferred.get("rollforward", {}).get("ending", 0)
        / (deferred.get("rollforward", {}).get("amortization", 0) * 2)
        if deferred.get("rollforward", {}).get("amortization")
        else None
    )
    lt_prepaid_years = (
        (lt_prepaid.get("ending") or 0) / ((lt_prepaid.get("amortization") or 0) * 2)
        if lt_prepaid.get("amortization")
        else None
    )

    ratios = {
        "dio": m.loc["9M_2026", "dio"],
        "dso": m.loc["9M_2026", "dso"],
        "dpo": m.loc["9M_2026", "dpo"],
        "ccc": m.loc["9M_2026", "ccc"],
        "fg_days": m.loc["H1_2026", "fg_days"],
        "cl_days": cl_days,
        "prepay_days": prepay_days,
        "deferred_years": deferred_years,
        "lt_prepaid_years": lt_prepaid_years,
        "cash_like": cash_like,
        "debt_1y": debt_1y,
        "debt_1_5y": debt_1_5y,
        "debt_over_5y": debt_over_5y,
        "liquidity_coverage_q3": _ratio(cash_like, debt_1y),
        "liquidity_coverage_h1": _ratio(
            ds.value_or_zero("H1_2026", "bs", "cash_and_equivalents")
            + ds.value_or_zero("H1_2026", "bs", "trading_financial_assets"),
            debt_1y,
        ),
        "liquidity_coverage_fy2025": _ratio(
            ds.value_or_zero("FY2025", "bs", "cash_and_equivalents")
            + ds.value_or_zero("FY2025", "bs", "trading_financial_assets"),
            (liquidity_fy.get("银行借款及其他抵押借款", {}).get("within_1y") or 0)
            + (liquidity_fy.get("应付债券", {}).get("within_1y") or 0)
            + (liquidity_fy.get("租赁负债", {}).get("within_1y") or 0),
        ),
        "cip_remaining_budget": remaining_budget,
        "cip_remaining_to_fy_capex": _ratio(remaining_budget, fy_capex),
        "cip_remaining_to_9m_annualized": _ratio(remaining_budget, capex_9m_annualized),
        "commitments_to_fy_capex": _ratio(total_commit, fy_capex),
        "commitments_to_9m_annualized": _ratio(total_commit, capex_9m_annualized),
        "cip_da_5y": da_5y,
        "cip_da_10y": da_10y,
        "cip_da_20y": da_20y,
        "warranty_to_revenue_h1": (
            warranty_total / revenue_h1_annualized
            if (warranty_total and revenue_h1_annualized)
            else None
        ),
        "warranty_pq_to_revenue_h1": (
            warranty_pq / revenue_h1_annualized
            if (warranty_pq and revenue_h1_annualized)
            else None
        ),
        "ar_over_1y_share": (
            (
                (ar_aging.get("1_2y", {}).get("current") or 0)
                + (ar_aging.get("2_3y", {}).get("current") or 0)
                + (ar_aging.get("over_3y", {}).get("current") or 0)
            )
            / (ar_aging.get("gross", {}).get("current") or 1)
        ),
        "contract_liabilities_growth": (
            q3["contract_liabilities"] / ds.value_or_zero("FY2025", "bs", "contract_liabilities") - 1
        ),
        "inventory_growth": q3["inventory"] / ds.value_or_zero("FY2025", "bs", "inventory") - 1,
        "cip_growth": q3["cip"] / ds.value_or_zero("FY2025", "bs", "construction_in_progress") - 1,
        "ap_notes_growth": q3["ap_notes"] / (
            ds.value_or_zero("FY2025", "bs", "accounts_payable")
            + ds.value_or_zero("FY2025", "bs", "notes_payable")
        ) - 1,
    }

    items = [
        {
            "key": "cip",
            "label": "在建工程及工程物资",
            "amount": cip_total_q3,
            "basis": "2026-09-30 合并资产负债表",
            "direction": "现金已投入，未转固/未生产",
            "lag_type": "物理",
            "timing": "6-24个月转固，再爬坡",
            "becomes": "固定资产 → 折旧、产能、收入",
            "source": "2026 三季报 BS；H1 在建工程附注 p126-127",
        },
        {
            "key": "inventory",
            "label": "存货",
            "amount": q3["inventory"],
            "basis": "2026-09-30 合并资产负债表",
            "direction": "现金已投入，未销售",
            "lag_type": "物理/商业",
            "timing": f"约 {_fmt(ratios['dio'], '.0f')} 天（DIO）",
            "becomes": "营业成本 → 收入",
            "source": "2026 三季报 BS；H1 存货附注 p115",
        },
        {
            "key": "prepayments",
            "label": "预付款项",
            "amount": q3["prepayments"],
            "basis": "2026-09-30 合并资产负债表",
            "direction": "现金已支付，未收到货物/服务",
            "lag_type": "物理/合约",
            "timing": f"约 {_fmt(ratios['prepay_days'], '.1f')} 天成本",
            "becomes": "原材料/服务 → 成本",
            "source": "2026 三季报 BS；H1 预付款项附注 p115",
        },
        {
            "key": "development_costs",
            "label": "开发支出（资本化研发）",
            "amount": q3["development_costs"],
            "basis": "2026-09-30 合并资产负债表",
            "direction": "现金已投入，未费用化",
            "lag_type": "物理/会计",
            "timing": "项目周期，转无形资产后摊销",
            "becomes": "无形资产摊销 / 未来车型",
            "source": "2026 三季报 BS；H1 研发支出附注 p167",
        },
        {
            "key": "long_term_prepaid",
            "label": "长期待摊费用",
            "amount": q3["long_term_prepaid"],
            "basis": "2026-09-30 合并资产负债表",
            "direction": "现金已投入，未摊销",
            "lag_type": "物理/会计",
            "timing": f"约 {_fmt(ratios['lt_prepaid_years'], '.1f')} 年",
            "becomes": "摊销费用",
            "source": "2026 三季报 BS；H1 长期待摊费用附注 p132",
        },
        {
            "key": "contract_assets",
            "label": "合同资产",
            "amount": q3["contract_assets"],
            "basis": "2026-09-30 合并资产负债表",
            "direction": "收入已确认，未无条件收款",
            "lag_type": "合约",
            "timing": "转应收账款后收款",
            "becomes": "应收账款 → 现金",
            "source": "2026 三季报 BS；H1 合同资产附注 p117",
        },
        {
            "key": "receivables",
            "label": "应收账款 + 应收款项融资",
            "amount": q3["accounts_receivable"] + q3["receivables_financing"],
            "basis": "2026-09-30 合并资产负债表",
            "direction": "收入已确认，现金未收到",
            "lag_type": "信用/合约",
            "timing": f"约 {_fmt(ratios['dso'], '.0f')} 天（DSO）",
            "becomes": "现金",
            "source": "2026 三季报 BS；H1 应收账款/应收款项融资附注 p108-110",
        },
        {
            "key": "contract_liabilities",
            "label": "合同负债（预收货款为主）",
            "amount": q3["contract_liabilities"],
            "basis": "2026-09-30 合并资产负债表",
            "direction": "现金已收到，收入未确认",
            "lag_type": "合约",
            "timing": f"约 {_fmt(cl_days, '.0f')} 天收入；公司称主要于1年内确认",
            "becomes": "营业收入",
            "source": "2026 三季报 BS；H1 合同负债附注 p137；履约义务 p152",
        },
        {
            "key": "deferred_income",
            "label": "递延收益",
            "amount": deferred.get("total", {}).get("current"),
            "basis": "2026-06-30 附注（Q3 未披露明细）",
            "direction": "现金已收到，收益未确认",
            "lag_type": "合约/政府补助",
            "timing": f"约 {_fmt(deferred_years, '.1f')} 年（按 H1 摊销速度）",
            "becomes": "其他收益",
            "source": "H1 其他非流动负债/递延收益附注 p143",
        },
        {
            "key": "warranty",
            "label": "预计负债（产品质量保证为主）",
            "amount": warranty_total,
            "basis": "2026-06-30 附注（Q3 仅流动部分 70.6 亿元）",
            "direction": "成本已计提，现金未支付",
            "lag_type": "合约/会计",
            "timing": "多年度保修期",
            "becomes": "维修/更换现金支出",
            "source": "H1 预计负债附注 p139；FY2025 p200",
        },
        {
            "key": "capital_commitments",
            "label": "资本承诺",
            "amount": capital_commit,
            "basis": "2026-06-30 附注",
            "direction": "已签约，现金未支付",
            "lag_type": "合约",
            "timing": "1-2年",
            "becomes": "资本开支 → 固定资产",
            "source": "H1 承诺及或有事项 p191",
        },
        {
            "key": "lease_commitments",
            "label": "租赁负债（未折现合同现金流）",
            "amount": (liquidity.get("租赁负债", {}).get("total") or 0),
            "basis": "2026-06-30 附注",
            "direction": "已签约，现金未支付",
            "lag_type": "合约",
            "timing": "1年内 27.0 亿；1-5年 73.8 亿；5年以上 22.6 亿",
            "becomes": "租金现金支出",
            "source": "H1 流动性风险表 p174",
        },
        {
            "key": "debt_1y",
            "label": "一年内到期银行借款/债券/租赁（未折现）",
            "amount": debt_1y,
            "basis": "2026-06-30 附注",
            "direction": "合同到期，现金未支付",
            "lag_type": "合约",
            "timing": "1年内",
            "becomes": "偿债现金支出",
            "source": "H1 流动性风险表 p174",
        },
        {
            "key": "ap_notes",
            "label": "应付账款 + 应付票据",
            "amount": q3["ap_notes"],
            "basis": "2026-09-30 合并资产负债表",
            "direction": "成本已发生，现金未支付",
            "lag_type": "信用/合约",
            "timing": f"约 {_fmt(ratios['dpo'], '.0f')} 天（DPO）",
            "becomes": "供应商现金支出",
            "source": "2026 三季报 BS",
        },
        {
            "key": "employee_tax_other",
            "label": "应付职工薪酬/税费/其他应付款/预计负债流动/其他流动负债",
            "amount": q3["employee_tax_other"],
            "basis": "2026-09-30 合并资产负债表",
            "direction": "费用已发生，现金未支付",
            "lag_type": "信用/合约",
            "timing": "1年内",
            "becomes": "薪酬/税费/其他现金支出",
            "source": "2026 三季报 BS",
        },
        {
            "key": "title_certificates",
            "label": "未办妥产权证书的固定资产",
            "amount": title.get("amount"),
            "basis": "2026-06-30 附注",
            "direction": "已使用，法律手续未完成",
            "lag_type": "法律",
            "timing": "手续完成时间不确定",
            "becomes": "产权证书（非损益）",
            "source": "H1 固定资产附注 p126",
        },
        {
            "key": "endorsed_notes",
            "label": "已背书/贴现未到期应收票据（终止确认）",
            "amount": rf.get("endorsed", {}).get("current"),
            "basis": "2026-06-30 附注",
            "direction": "已转换为现金（表外备忘）",
            "lag_type": "表外/信用",
            "timing": "票据到期前",
            "becomes": "不进入未来应收款回收",
            "source": "H1 应收款项融资附注 p110",
        },
    ]

    findings = [
        {
            "title": "最大的物理时滞是在建工程：791.8 亿元尚未转固，2026H1 转固率降至 48.4%",
            "detail": (
                f"2026-09-30 在建工程及工程物资 {_fmt(_bn(cip_total_q3), ',.1f')} 亿元，较 FY2025 年末 "
                f"{_fmt(_bn(ds.value_or_zero('FY2025','bs','construction_in_progress')), ',.1f')} 亿元增长 "
                f"{_pct(ratios['cip_growth'])}%。H1 在建工程本期增加 {_fmt(_bn(cip.get('totals',{}).get('additions')), ',.1f')} 亿元、"
                f"转入固定资产 {_fmt(_bn(abs(cip.get('totals',{}).get('transfers') or 0)), ',.1f')} 亿元，"
                f"转固/新增比率 {_pct(cip.get('conversion_ratio'))}%（FY2025 为 {_pct(cip_fy.get('conversion_ratio'))}%）。"
                f"H1 重要项目预算合计 {_fmt(_bn(cip.get('totals',{}).get('budget')), ',.1f')} 亿元，按披露进度估算剩余预算 "
                f"{_fmt(_bn(remaining_budget), ',.1f')} 亿元，相当于 FY2025 现金资本开支的 "
                f"{_fmt(ratios['cip_remaining_to_fy_capex'], '.2f')} 倍、9M 年化资本开支的 {_fmt(ratios['cip_remaining_to_9m_annualized'], '.2f')} 倍。"
                f"若 791.8 亿元未来按 5/10/20 年折旧，年化增量 D&A 约 "
                f"{_fmt(_bn(da_5y), ',.1f')}/{_fmt(_bn(da_10y), ',.1f')}/{_fmt(_bn(da_20y), ',.1f')} 亿元。"
            ),
            "evidence": ["2026 三季报 BS", "H1 在建工程附注 p126-127", "FY2025 在建工程附注 p186-187"],
        },
        {
            "title": "存货 2,215.8 亿元：现金已花、尚未销售，周转天数升至 131 天",
            "detail": (
                f"2026-09-30 存货 {_fmt(_bn(q3['inventory']), ',.1f')} 亿元，较 FY2025 年末增长 "
                f"{_pct(ratios['inventory_growth'])}%；9M 存货天数 {_fmt(ratios['dio'], '.1f')} 天，"
                f"FY2025 为 {_fmt(m.loc['FY2025','dio'], '.1f')} 天。H1 库存商品（成品）账面价值 "
                f"{_fmt(_bn(inventory_detail.get('库存商品',{}).get('net')), ',.1f')} 亿元，成品天数约 {_fmt(ratios['fg_days'], '.1f')} 天。"
                f"存货是“已经启动、尚未到账”的第二大项：未来转为 COGS/收入，但若销量不及预期，"
                f"会带来跌价和现金占用。"
            ),
            "evidence": ["2026 三季报 BS", "H1 存货附注 p115", "FY2025 存货附注 p174-175"],
        },
        {
            "title": "合同负债 929.5 亿元：现金已到账、收入未确认，是最接近订单 backlog 的官方口径",
            "detail": (
                f"2026-09-30 合同负债 {_fmt(_bn(q3['contract_liabilities']), ',.1f')} 亿元，较 FY2025 年末增长 "
                f"{_pct(ratios['contract_liabilities_growth'])}%；其中 H1 预收货款 "
                f"{_fmt(_bn(cl.get('goods',{}).get('current')), ',.1f')} 亿元、预收购房款 "
                f"{_fmt(_bn(cl.get('housing',{}).get('current')), ',.1f')} 亿元。按 9M 年化收入计算约 {_fmt(cl_days, '.0f')} 天收入；"
                f"公司披露主要已签订、未履行的履约义务预计于 1 年以内确认收入。"
                f"但这不是“在手订单”披露，BYD 未披露量化订单 backlog，合同负债只是已收现金的合同义务。"
            ),
            "evidence": ["2026 三季报 BS", "H1 合同负债附注 p137", "H1 履约义务附注 p152"],
        },
        {
            "title": "应收端：678.5 亿元已确认收入未收现，另有 1,070.4 亿元票据已贴现/背书",
            "detail": (
                f"2026-09-30 应收账款 {_fmt(_bn(q3['accounts_receivable']), ',.1f')} 亿元、应收款项融资 "
                f"{_fmt(_bn(q3['receivables_financing']), ',.1f')} 亿元、合同资产 {_fmt(_bn(q3['contract_assets']), ',.1f')} 亿元，"
                f"合计 {_fmt(_bn(ar_total), ',.1f')} 亿元；9M DSO {_fmt(ratios['dso'], '.1f')} 天。H1 应收账款账龄 1 年以上 "
                f"{_fmt(_bn((ar_aging.get('1_2y',{}).get('current') or 0)+(ar_aging.get('2_3y',{}).get('current') or 0)+(ar_aging.get('over_3y',{}).get('current') or 0)), ',.1f')} 亿元，"
                f"占应收账款余额 {_pct(ratios['ar_over_1y_share'])}%。此外 H1 已背书/贴现未到期银行承兑汇票 "
                f"{_fmt(_bn(rf.get('endorsed',{}).get('current')), ',.1f')} 亿元（终止确认，表外），"
                f"意味着部分应收已提前转为现金，未来不会形成应收账款回收。"
            ),
            "evidence": ["2026 三季报 BS", "H1 应收账款附注 p108", "H1 应收款项融资附注 p110"],
        },
        {
            "title": "递延收益 402.4 亿元：现金已收到、收益未确认，按 H1 摊销速度约 3 年",
            "detail": (
                f"2026-06-30 递延收益 {_fmt(_bn(deferred.get('total',{}).get('current')), ',.1f')} 亿元，"
                f"较 FY2025 年末 {_fmt(_bn(deferred.get('total',{}).get('prior')), ',.1f')} 亿元下降；"
                f"H1 摊销 {_fmt(_bn(deferred.get('rollforward',{}).get('amortization')), ',.1f')} 亿元，"
                f"按此速度剩余递延收益约 {_fmt(deferred_years, '.1f')} 年。递延收益主要是政府补助，"
                f"未来进入其他收益；它不是收入，但会平滑利润。"
            ),
            "evidence": ["H1 其他非流动负债/递延收益附注 p143", "FY2025 p204"],
        },
        {
            "title": "合约义务：资本承诺 353.4 亿元、投资承诺 3.8 亿元、租赁 123.4 亿元、一年内到期债务 433.2 亿元",
            "detail": (
                f"H1 资本承诺 {_fmt(_bn(capital_commit), ',.1f')} 亿元、投资承诺 {_fmt(_bn(investment_commit), ',.1f')} 亿元，"
                f"合计 {_fmt(_bn(total_commit), ',.1f')} 亿元，相当于 FY2025 现金资本开支的 "
                f"{_fmt(ratios['commitments_to_fy_capex'], '.2f')} 倍、9M 年化资本开支的 "
                f"{_fmt(ratios['commitments_to_9m_annualized'], '.2f')} 倍。H1 租赁负债未折现合同现金流 "
                f"{_fmt(_bn(liquidity.get('租赁负债',{}).get('total')), ',.1f')} 亿元；一年内到期银行借款/债券/租赁 "
                f"{_fmt(_bn(debt_1y), ',.1f')} 亿元。2026-09-30 现金+交易性金融资产 {_fmt(_bn(cash_like), ',.1f')} 亿元，"
                f"对一年内到期债务覆盖 {_fmt(ratios['liquidity_coverage_q3'], '.2f')} 倍，低于 FY2025 的 "
                f"{_fmt(ratios['liquidity_coverage_fy2025'], '.2f')} 倍（H1 为 {_fmt(ratios['liquidity_coverage_h1'], '.2f')} 倍）。"
            ),
            "evidence": ["H1 承诺及或有事项 p191", "H1 流动性风险表 p174", "2026 三季报 BS"],
        },
        {
            "title": "保修 366.6 亿元：已计提、未来多年度支付，年化收入占比约 5.3%",
            "detail": (
                f"2026-06-30 预计负债合计 {_fmt(_bn(warranty_total), ',.1f')} 亿元，其中产品质量保证 "
                f"{_fmt(_bn(warranty_pq), ',.1f')} 亿元；按 H1 年化收入计算总口径约 "
                f"{_pct(ratios['warranty_to_revenue_h1'])}%、产品质量保证口径约 "
                f"{_pct(ratios['warranty_pq_to_revenue_h1'])}%。保修是已销售车辆的未来现金成本，"
                f"不在当期资本开支/存货中体现。"
            ),
            "evidence": ["H1 预计负债附注 p139", "FY2025 p200"],
        },
        {
            "title": "开发支出与长期待摊费用：74.5 亿元和 30.1 亿元尚未摊销",
            "detail": (
                f"2026-09-30 开发支出 {_fmt(_bn(q3['development_costs']), ',.1f')} 亿元（H1 资本化研发 "
                f"{_fmt(_bn(dev.get('rnd_capitalized',{}).get('current')), ',.1f')} 亿元，占 H1 研发投入 "
                f"{(dev.get('rnd_capitalized',{}).get('current') or 0)/(dev.get('rnd_total',{}).get('current') or 1)*100:.1f}%）；"
                f"长期待摊费用 {_fmt(_bn(q3['long_term_prepaid']), ',.1f')} 亿元，H1 摊销 "
                f"{_fmt(_bn(lt_prepaid.get('amortization')), ',.1f')} 亿元，按此速度约 {_fmt(lt_prepaid_years, '.1f')} 年。"
                f"两者都是已发生现金、未来进入摊销的费用。"
            ),
            "evidence": ["2026 三季报 BS", "H1 研发支出附注 p167", "H1 长期待摊费用附注 p132"],
        },
        {
            "title": "法律/表外时滞：241 亿元固定资产未办妥产权证；1,070 亿元票据已贴现/背书",
            "detail": (
                f"H1 未办妥产权证书的固定资产 {_fmt(_bn(title.get('amount')), ',.1f')} 亿元，较 FY2025 年末 "
                f"{_fmt(_bn(fy.get('title_certificates',{}).get('amount')), ',.1f')} 亿元下降，属于“已使用、法律手续未完成”。"
                f"H1 已背书/贴现未到期银行承兑汇票 {_fmt(_bn(rf.get('endorsed',{}).get('current')), ',.1f')} 亿元"
                f"（终止确认，表外），已提前转换为现金，未来不形成应收回收；若票据到期出现追索，需关注或有风险。"
            ),
            "evidence": ["H1 固定资产附注 p126", "H1 应收款项融资附注 p110"],
        },
        {
            "title": "订单 backlog 未披露：不能用合同负债冒充订单",
            "detail": (
                "BYD 年报“重大销售合同/重大采购合同”披露为不适用，未披露量化在手订单。"
                "合同负债是已收现金的合同义务，H1 预收货款 792.2 亿元；公司称主要已签订、未履行的履约义务预计于 1 年以内确认收入。"
                "报告把合同负债/履约义务作为官方代理指标，但不将其等同于订单 backlog。"
            ),
            "evidence": ["FY2025 年报 p30", "H1 履约义务附注 p152"],
        },
    ]

    return {
        "company": code,
        "as_of_bs": "2026-09-30",
        "as_of_notes": "2026-06-30",
        "items": items,
        "ratios": ratios,
        "cip": {**cip, "fy2025": cip_fy, "q3_total": cip_total_q3},
        "commitments": commitments,
        "contract_liabilities": cl,
        "deferred_income": deferred,
        "warranty": warranty,
        "inventory": inventory_detail,
        "ar_aging": ar_aging,
        "liquidity": liquidity,
        "lease": lease,
        "title_certificates": title,
        "receivables_financing": rf,
        "development_costs": dev,
        "long_term_prepaid": lt_prepaid,
        "findings": findings,
    }


def items_table(lagged: dict[str, Any]) -> pd.DataFrame:
    rows = []
    for item in lagged["items"]:
        amount = item.get("amount")
        rows.append(
            {
                "项目": item["label"],
                "金额（亿元）": None if amount is None else round(amount / 1e5, 1),
                "数据时点": item["basis"],
                "方向": item["direction"],
                "时滞类型": item["lag_type"],
                "预计时滞": item["timing"],
                "未来转化": item["becomes"],
                "依据": item["source"],
            }
        )
    return pd.DataFrame(rows)


def cip_table(lagged: dict[str, Any]) -> pd.DataFrame:
    rows = []
    for name, p in (lagged["cip"].get("projects") or {}).items():
        rows.append(
            {
                "项目": name,
                "预算数（亿元）": _bn(p.get("budget")),
                "期初（亿元）": _bn(p.get("beginning")),
                "本期增加（亿元）": _bn(p.get("additions")),
                "转入固定资产（亿元）": _bn(abs(p.get("transfers") or 0)),
                "期末（亿元）": _bn(p.get("ending")),
                "工程进度": None if p.get("progress") is None else f"{p['progress']*100:.0f}%",
                "剩余预算（亿元）": _bn((p.get("budget") or 0) * (1 - (p.get("progress") or 0))),
            }
        )
    return pd.DataFrame(rows)


def liquidity_table(lagged: dict[str, Any]) -> pd.DataFrame:
    rows = []
    for label, values in (lagged["liquidity"] or {}).items():
        rows.append(
            {
                "金融负债": label,
                "1年以内（亿元）": _bn(values.get("within_1y")),
                "1-5年（亿元）": _bn(values.get("1_5y")),
                "5年以上（亿元）": _bn(values.get("over_5y")),
                "合计（亿元）": _bn(values.get("total")),
            }
        )
    return pd.DataFrame(rows)
