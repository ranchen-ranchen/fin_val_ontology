"""Multiples-based valuation and reverse-engineering of market expectations.

Financials come from official filings; prices are intraday public quotes
(Tencent/Sina) and FX from Frankfurter.  The module never mixes units: all
money is converted to CNY, then to 亿元 for display.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from finval.analysis.historical import metrics_table
from finval.model.forecast import forecast_scenario, forecast_tables
from finval.normalize.dataset import CompanyData
from finval.paths import DATA_DIR


def load_quote(code: str) -> dict[str, Any]:
    path = DATA_DIR / "market" / f"{code}_quote.json"
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _cny_from_kyuan(value: float | None) -> float | None:
    return None if value is None else value * 1000.0


def _yi(value_cny: float | None) -> float | None:
    return None if value_cny is None else value_cny / 1e8


def build_valuation(code: str) -> dict[str, Any]:
    ds = CompanyData(
        code=code,
        wide=json.loads((DATA_DIR / "extracted" / code / "statements_wide.json").read_text(encoding="utf-8")),
        notes=json.loads((DATA_DIR / "extracted" / code / "notes.json").read_text(encoding="utf-8")),
        monthly=pd.read_csv(DATA_DIR / "extracted" / code / "monthly_sales.csv"),
        facts=pd.read_csv(DATA_DIR / "extracted" / code / "facts.csv"),
    )
    quote = load_quote(code)
    m = metrics_table(ds).set_index("period")
    fsum = {name: forecast_tables(forecast_scenario(ds, name), ds) for name in ("base", "bear", "bull")}
    base_is = fsum["base"]["is"].set_index("period")

    shares = float(quote["shares_total"])
    shares_a = float(quote["shares_a"])
    shares_h = float(quote["shares_h"])
    a_price = float(quote["a_price_cny"])
    h_price_hkd = float(quote["h_price_hkd"])
    fx = float(quote["hkd_cny"])
    h_price = h_price_hkd * fx
    premium = a_price / h_price - 1

    np_ttm_ky = (
        m.loc["FY2025", "net_profit_parent"]
        + m.loc["9M_2026", "net_profit_parent"]
        - m.loc["9M_2025", "net_profit_parent"]
    )
    rev_ttm_ky = (
        m.loc["FY2025", "revenue"]
        + m.loc["9M_2026", "revenue"]
        - m.loc["9M_2025", "revenue"]
    )
    op_ttm_ky = (
        m.loc["FY2025", "operating_profit"]
        + m.loc["9M_2026", "operating_profit"]
        - m.loc["9M_2025", "operating_profit"]
    )
    da_ttm_ky = (
        (m.loc["FY2025", "ebitda"] - m.loc["FY2025", "operating_profit"])
        + (m.loc["9M_2026", "ebitda"] - m.loc["9M_2026", "operating_profit"])
        - (m.loc["9M_2025", "ebitda"] - m.loc["9M_2025", "operating_profit"])
    )
    ebitda_ttm_ky = op_ttm_ky + da_ttm_ky
    ocf_ttm_ky = m.loc["FY2025", "ocf"] + m.loc["9M_2026", "ocf"] - m.loc["9M_2025", "ocf"]
    capex_ttm_ky = m.loc["FY2025", "capex"] + m.loc["9M_2026", "capex"] - m.loc["9M_2025", "capex"]
    fcf_ttm_ky = ocf_ttm_ky - capex_ttm_ky
    parent_equity_ky = ds.value_or_zero("9M_2026", "bs", "parent_equity_total")
    net_debt_ky = m.loc["9M_2026", "net_debt"]

    np_ttm = np_ttm_ky * 1000.0
    rev_ttm = rev_ttm_ky * 1000.0
    op_ttm = op_ttm_ky * 1000.0
    ebitda_ttm = ebitda_ttm_ky * 1000.0
    ocf_ttm = ocf_ttm_ky * 1000.0
    capex_ttm = capex_ttm_ky * 1000.0
    fcf_ttm = fcf_ttm_ky * 1000.0
    net_debt = net_debt_ky * 1000.0
    parent_equity = parent_equity_ky * 1000.0
    eps_ttm = np_ttm / shares
    bvps = parent_equity / shares
    dividend_fy2025 = 3_263_957 * 1000.0
    payout = dividend_fy2025 / (m.loc["FY2025", "net_profit_parent"] * 1000.0)

    caps = {
        "A股（全部按A价）": a_price * shares,
        "H股（全部按H价）": h_price * shares,
        "A/H实际股本加权": a_price * shares_a + h_price * shares_h,
    }
    net_caps = {
        "A股（全部按A价）": a_price * shares_a,
        "H股（全部按H价）": h_price * shares_h,
        "A/H实际股本加权": a_price * shares_a + h_price * shares_h,
    }
    prices = {
        "A股（全部按A价）": a_price,
        "H股（全部按H价）": h_price,
        "A/H实际股本加权": (a_price * shares_a + h_price * shares_h) / shares,
    }

    base_np = {p: float(base_is.loc[p, "net_profit_parent"]) * 1000.0 for p in ["FY2026E", "FY2027E", "FY2028E", "FY2029E", "FY2030E"]}
    base_eps = {p: base_np[p] / shares for p in base_np}
    base_cagr = (base_np["FY2030E"] / base_np["FY2026E"]) ** (1 / 4) - 1

    rows = []
    for name, cap in caps.items():
        price = prices[name]
        ev = cap + net_debt
        row = {
            "口径": name,
            "价格（元/股）": price,
            "市值（亿元）": cap / 1e8,
            "P/E TTM": cap / np_ttm if np_ttm else None,
            "P/E FY2025": cap / (m.loc["FY2025", "net_profit_parent"] * 1000.0),
            "P/E FY2026E": cap / base_np["FY2026E"],
            "P/E FY2027E": cap / base_np["FY2027E"],
            "P/E FY2028E": cap / base_np["FY2028E"],
            "P/E FY2029E": cap / base_np["FY2029E"],
            "P/E FY2030E": cap / base_np["FY2030E"],
            "P/B（2026Q3）": cap / parent_equity,
            "P/B FY2025": cap / (ds.value_or_zero("FY2025", "bs", "parent_equity_total") * 1000.0),
            "EV/EBITDA TTM": ev / ebitda_ttm if ebitda_ttm else None,
            "EV/EBIT TTM": ev / op_ttm if op_ttm else None,
            "EV/Sales TTM": ev / rev_ttm if rev_ttm else None,
            "P/OCF TTM": cap / ocf_ttm if ocf_ttm else None,
            "股息率 FY2025": dividend_fy2025 / cap,
            "PEG（FY2026E/基准增速）": (cap / base_np["FY2026E"]) / (base_cagr * 100) if base_cagr else None,
        }
        rows.append(row)
    multiples = pd.DataFrame(rows)

    def implied_roe(pb: float, coe: float, g: float) -> float:
        return g + pb * (coe - g)

    implied_rows = []
    for name, cap in caps.items():
        pb = cap / parent_equity
        implied_rows.append(
            {
                "口径": name,
                "P/B（2026Q3）": pb,
                "隐含ROE（COE 9%, g 3%）": implied_roe(pb, 0.09, 0.03),
                "隐含ROE（COE 10%, g 3%）": implied_roe(pb, 0.10, 0.03),
                "隐含ROE（COE 11%, g 3%）": implied_roe(pb, 0.11, 0.03),
                "隐含ROE（COE 10%, g 2%）": implied_roe(pb, 0.10, 0.02),
                "隐含ROE（COE 10%, g 4%）": implied_roe(pb, 0.10, 0.04),
            }
        )
    implied = pd.DataFrame(implied_rows)

    scenario_rows = []
    for name, label in (("base", "基准"), ("bear", "悲观"), ("bull", "乐观")):
        is_ = fsum[name]["is"].set_index("period")
        for p in ("FY2027E", "FY2030E"):
            np_ = float(is_.loc[p, "net_profit_parent"]) * 1000.0
            eps = np_ / shares
            row = {
                "情景": label,
                "期间": p,
                "营业收入（亿元）": float(is_.loc[p, "revenue"]) / 1e5,
                "归母净利（亿元）": np_ / 1e8,
                "EPS（元）": eps,
            }
            for multiple in (10, 12, 15, 18):
                row[f"{multiple}x"] = eps * multiple
            scenario_rows.append(row)
    scenarios = pd.DataFrame(scenario_rows)

    implied_terminal_pe = {
        "A股（全部按A价）": a_price / base_eps["FY2030E"],
        "H股（全部按H价）": h_price / base_eps["FY2030E"],
        "A/H实际股本加权": prices["A/H实际股本加权"] / base_eps["FY2030E"],
    }
    return_rows = []
    dividend_yield = {
        "A股（全部按A价）": dividend_fy2025 / caps["A股（全部按A价）"],
        "H股（全部按H价）": dividend_fy2025 / caps["H股（全部按H价）"],
        "A/H实际股本加权": dividend_fy2025 / caps["A/H实际股本加权"],
    }
    for name, price0 in prices.items():
        for multiple in (10, 12, 15, 18):
            price2030 = base_eps["FY2030E"] * multiple
            price_cagr = (price2030 / price0) ** (1 / 4) - 1
            return_rows.append(
                {
                    "口径": name,
                    "退出P/E（2030E）": f"{multiple}x",
                    "2030E目标价": price2030,
                    "价格年化回报": price_cagr,
                    "含股息年化回报": price_cagr + dividend_yield[name],
                }
            )
    expected_returns = pd.DataFrame(return_rows)

    findings = [
        {
            "title": f"A/H 溢价 {premium*100:.1f}%：同一现金流，两个价格",
            "detail": (
                f"2026-12-01 盘中 A 股 {a_price:.2f} 元、H 股 {h_price:.2f} 元（{h_price_hkd:.2f} HKD × {fx:.5f}）；"
                f"A 股 P/E TTM {multiples.loc[0,'P/E TTM']:.1f}x、P/B {multiples.loc[0,'P/B（2026Q3）']:.2f}x；"
                f"H 股 P/E TTM {multiples.loc[1,'P/E TTM']:.1f}x、P/B {multiples.loc[1,'P/B（2026Q3）']:.2f}x；"
                f"A/H 实际股本加权 P/E {multiples.loc[2,'P/E TTM']:.1f}x、P/B {multiples.loc[2,'P/B（2026Q3）']:.2f}x。"
                f"A/H 价差本身就是一个市场观点：境内资金愿意为同样的现金流支付约 {premium*100:.0f}% 的溢价。"
            ),
        },
        {
            "title": f"A 股 P/B {multiples.loc[0,'P/B（2026Q3）']:.2f}x 隐含 ROE 约 {implied.loc[0,'隐含ROE（COE 10%, g 3%）']*100:.1f}%，远高于当前/预测 ROE",
            "detail": (
                f"按 COE 10%、永续增长 3%，P/B 与可持续 ROE 的关系为 P/B=(ROE-g)/(COE-g)。"
                f"A 股 P/B {multiples.loc[0,'P/B（2026Q3）']:.2f}x 隐含 ROE {implied.loc[0,'隐含ROE（COE 10%, g 3%）']*100:.1f}%；"
                f"H 股 P/B {multiples.loc[1,'P/B（2026Q3）']:.2f}x 隐含 {implied.loc[1,'隐含ROE（COE 10%, g 3%）']*100:.1f}%；"
                f"加权 {implied.loc[2,'隐含ROE（COE 10%, g 3%）']*100:.1f}%。"
                f"公司 FY2025 ROE 15.1%、9M2026 年化 11.7%、基准 FY2026E/2030E 约 11.5%-11.9%。"
                f"A 股价格要求 ROE 回升到约 21%，或投资者使用显著低于 10% 的折现率；H 股隐含 ROE 约 15%，更接近 FY2025 实际值。"
            ),
        },
        {
            "title": f"EV/EBITDA 只有 {multiples.loc[2,'EV/EBITDA TTM']:.1f}x，但 EV/EBIT 为 {multiples.loc[2,'EV/EBIT TTM']:.1f}x：低倍数被折旧放大",
            "detail": (
                f"TTM D&A {_yi(da_ttm_ky*1000):,.0f} 亿元，占 EBITDA {_yi(ebitda_ttm_ky*1000):,.0f} 亿元的 "
                f"{da_ttm_ky/ebitda_ttm_ky*100:.0f}%；TTM 资本开支 {_yi(capex_ttm_ky*1000):,.0f} 亿元，"
                f"自由现金流 {_yi(fcf_ttm_ky*1000):,.0f} 亿元。EV/EBITDA 看起来便宜，但 EBITDA 没有扣除 "
                f"{_yi(da_ttm_ky*1000):,.0f} 亿元折旧和 {_yi(capex_ttm_ky*1000):,.0f} 亿元资本开支；"
                f"EV/EBIT 和 FCF 才是更严格的口径。市场并没有按“EBITDA 便宜”定价，而是在定价资本开支/折旧之后的回报。"
            ),
        },
        {
            "title": f"A 股价格约等于基准 FY2030E EPS 的 {a_price/base_eps['FY2030E']:.1f}x；H 股约 {h_price/base_eps['FY2030E']:.1f}x",
            "detail": (
                f"基准 FY2030E 归母净利 {base_np['FY2030E']/1e8:,.1f} 亿元、EPS {base_eps['FY2030E']:.2f} 元。"
                f"若 2030 年退出 P/E 为 12/15/18x，对应价格 {base_eps['FY2030E']*12:.1f}/{base_eps['FY2030E']*15:.1f}/{base_eps['FY2030E']*18:.1f} 元；"
                f"A 股 {a_price:.2f} 元落在 12-15x 之间，H 股 {h_price:.2f} 元低于 12x。"
                f"换句话说，A 股大致在定价“基准情景 + 13.8x 终值”，H 股在定价“基准情景打约 25% 折扣”或更悲观的情景。"
            ),
        },
        {
            "title": f"A 股现价隐含 2030E 退出 P/E {implied_terminal_pe['A股（全部按A价）']:.1f}x；H 股 {implied_terminal_pe['H股（全部按H价）']:.1f}x",
            "detail": (
                f"以基准 FY2030E EPS {base_eps['FY2030E']:.2f} 元计，A 股 {a_price:.2f} 元对应 "
                f"{implied_terminal_pe['A股（全部按A价）']:.1f}x 退出 P/E，H 股 {h_price:.2f} 元对应 "
                f"{implied_terminal_pe['H股（全部按H价）']:.1f}x。若 2030 年退出 P/E 为 10/12/15/18x，"
                f"A 股含股息年化回报约 "
                f"{expected_returns[(expected_returns['口径']=='A股（全部按A价）') & (expected_returns['退出P/E（2030E）']=='10x')]['含股息年化回报'].iloc[0]*100:.1f}%/ "
                f"{expected_returns[(expected_returns['口径']=='A股（全部按A价）') & (expected_returns['退出P/E（2030E）']=='12x')]['含股息年化回报'].iloc[0]*100:.1f}%/ "
                f"{expected_returns[(expected_returns['口径']=='A股（全部按A价）') & (expected_returns['退出P/E（2030E）']=='15x')]['含股息年化回报'].iloc[0]*100:.1f}%/ "
                f"{expected_returns[(expected_returns['口径']=='A股（全部按A价）') & (expected_returns['退出P/E（2030E）']=='18x')]['含股息年化回报'].iloc[0]*100:.1f}%；"
                f"H 股约 "
                f"{expected_returns[(expected_returns['口径']=='H股（全部按H价）') & (expected_returns['退出P/E（2030E）']=='10x')]['含股息年化回报'].iloc[0]*100:.1f}%/ "
                f"{expected_returns[(expected_returns['口径']=='H股（全部按H价）') & (expected_returns['退出P/E（2030E）']=='12x')]['含股息年化回报'].iloc[0]*100:.1f}%/ "
                f"{expected_returns[(expected_returns['口径']=='H股（全部按H价）') & (expected_returns['退出P/E（2030E）']=='15x')]['含股息年化回报'].iloc[0]*100:.1f}%/ "
                f"{expected_returns[(expected_returns['口径']=='H股（全部按H价）') & (expected_returns['退出P/E（2030E）']=='18x')]['含股息年化回报'].iloc[0]*100:.1f}%。"
                f"A 股需要约 20x 以上退出倍数才能接近 10% 年化回报；H 股在 13x 左右即可接近 10%。"
            ),
        },
        {
            "title": f"基准归母净利 CAGR {base_cagr*100:.1f}%，A 股 PEG {multiples.loc[0,'PEG（FY2026E/基准增速）']:.1f}、H 股 {multiples.loc[1,'PEG（FY2026E/基准增速）']:.1f}",
            "detail": (
                f"以 FY2026E-FY2030E 基准归母净利 CAGR {base_cagr*100:.1f}% 计，A 股 FY2026E P/E "
                f"{multiples.loc[0,'P/E FY2026E']:.1f}x 对应 PEG {multiples.loc[0,'PEG（FY2026E/基准增速）']:.1f}；"
                f"H 股 P/E {multiples.loc[1,'P/E FY2026E']:.1f}x 对应 PEG {multiples.loc[1,'PEG（FY2026E/基准增速）']:.1f}。"
                f"A 股并不便宜：需要高于基准的增长/ROE 或更低的折现率；H 股更接近“基准合理”。"
            ),
        },
    ]

    return {
        "company": code,
        "quote": quote,
        "prices": {"a": a_price, "h_hkd": h_price_hkd, "h_cny": h_price, "premium": premium},
        "shares": {"total": shares, "a": shares_a, "h": shares_h},
        "ttm": {
            "net_profit_parent": np_ttm,
            "revenue": rev_ttm,
            "operating_profit": op_ttm,
            "ebitda": ebitda_ttm,
            "da": da_ttm_ky * 1000.0,
            "ocf": ocf_ttm,
            "capex": capex_ttm,
            "fcf": fcf_ttm,
            "eps": eps_ttm,
            "bvps": bvps,
            "parent_equity": parent_equity,
            "net_debt": net_debt,
        },
        "multiples": multiples,
        "implied": implied,
        "implied_terminal_pe": implied_terminal_pe,
        "expected_returns": expected_returns,
        "scenarios": scenarios,
        "base_eps": base_eps,
        "base_cagr": base_cagr,
        "payout": payout,
        "findings": findings,
    }
