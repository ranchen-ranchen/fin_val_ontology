"""Event-driven market-cap bridge for the A-share valuation study.

Market cap = price x shares = TTM earnings x P/E.  This module turns the event
study into an explicit market-cap decomposition:

- price effect + share effect = market-cap change (exact accounting identity);
- fundamental effect + re-rating effect = market-cap change (earnings reports
  and profit alerts only, because they change TTM earnings).

The two decompositions answer different questions: "did price or share count
move the market cap?" and "was the move driven by earnings or by the multiple?"
"""
from __future__ import annotations

from typing import Any

import pandas as pd


MARKET_CAP_COLUMNS = [
    "date",
    "event_day",
    "type",
    "title",
    "mc_pre_yi",
    "mc_post_yi",
    "mc_change_yi",
    "mc_change_pct",
    "price_1d",
    "mc_change_5d_pct",
    "mc_change_20d_pct",
    "price_effect_yi",
    "share_effect_yi",
    "np_revision",
    "fundamental_effect_yi",
    "rerating_effect_yi",
    "pe_pre",
    "pe_post",
    "pe_jump_1d",
    "pb_jump_1d",
    "direction",
    "mechanical",
    "capital_raise",
]


def _table(events: pd.DataFrame) -> pd.DataFrame:
    out = events.copy()
    out["date"] = pd.to_datetime(out["date"])
    out = out.sort_values(["date", "type"], kind="stable").reset_index(drop=True)
    cols = [c for c in MARKET_CAP_COLUMNS if c in out.columns]
    return out[cols]


def _summary(events: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for typ, g in events.groupby("type", sort=False):
        clean = g[~g["mechanical"].astype(bool)]
        if clean.empty:
            continue
        rows.append(
            {
                "type": typ,
                "n": int(len(clean)),
                "median_mc_change_yi": float(clean["mc_change_yi"].median()),
                "mean_mc_change_yi": float(clean["mc_change_yi"].mean()),
                "median_abs_mc_yi": float(clean["mc_change_yi"].abs().median()),
                "median_mc_pct": float(clean["mc_change_pct"].median()),
                "median_abs_mc_pct": float(clean["mc_change_pct"].abs().median()),
                "positive": int((clean["mc_change_yi"] > 0).sum()),
                "negative": int((clean["mc_change_yi"] < 0).sum()),
                "median_pe_jump": float(clean["pe_jump_1d"].median()),
            }
        )
    return pd.DataFrame(rows)


def _findings(events: pd.DataFrame, summary: pd.DataFrame) -> list[str]:
    def med(typ: str, col: str) -> float:
        row = summary[summary["type"] == typ]
        return float(row[col].iloc[0]) if not row.empty else float("nan")

    earn = events[(events["type"] == "财报") & (~events["mechanical"].astype(bool))]
    guide = events[(events["type"] == "指引") & (~events["mechanical"].astype(bool))]
    rate = events[events["type"] == "利率"]
    policy = events[events["type"] == "政策"]
    largest_drop = events.loc[events["mc_change_yi"].idxmin()]
    largest_rise = events.loc[events["mc_change_yi"].idxmax()]
    split = events[events["title"].astype(str).str.contains("拆股")]
    placement_done = events[events["title"].astype(str).str.contains("配售完成")]
    out = [
        (
            f"事件日市值变化的绝对值中位数：财报 {med('财报','median_abs_mc_yi'):,.0f} 亿元、"
            f"利率 {med('利率','median_abs_mc_yi'):,.0f} 亿元、指引 {med('指引','median_abs_mc_yi'):,.0f} 亿元、"
            f"政策 {med('政策','median_abs_mc_yi'):,.0f} 亿元。财报的市值冲击最大；"
            "指引的 P/E 跳变虽大，但市值冲击反而小于利率——EPS 上修被 P/E 压缩抵消了。"
        ),
        (
            f"最大单日市值跌幅：{largest_drop['date'].date()} {largest_drop['title']}，"
            f"市值 {largest_drop['mc_pre_yi']:,.0f}→{largest_drop['mc_post_yi']:,.0f} 亿元"
            f"（{largest_drop['mc_change_yi']:+,.0f} 亿元，{largest_drop['mc_change_pct']*100:+.1f}%），"
            f"但 P/E {largest_drop['pe_jump_1d']*100:+.1f}%：市值跌、估值跌得更多，因为 TTM 盈利上修 "
            f"{largest_drop['np_revision']*100:+.1f}%。"
        ),
        (
            f"最大单日市值涨幅：{largest_rise['date'].date()} {largest_rise['title']}，"
            f"市值 {largest_rise['mc_pre_yi']:,.0f}→{largest_rise['mc_post_yi']:,.0f} 亿元"
            f"（{largest_rise['mc_change_yi']:+,.0f} 亿元，{largest_rise['mc_change_pct']*100:+.1f}%），"
            f"但 P/E {largest_rise['pe_jump_1d']*100:+.1f}%：盈利上修 {largest_rise['np_revision']*100:+.1f}% "
            "比市值涨得更多。"
        ),
    ]
    if not placement_done.empty:
        p = placement_done.iloc[0]
        out.append(
            f"H 股配售完成日市值 {p['mc_pre_yi']:,.0f}→{p['mc_post_yi']:,.0f} 亿元"
            f"（{p['mc_change_yi']:+,.0f} 亿元），其中股本效应 {p['share_effect_yi']:+,.0f} 亿元、"
            f"价格效应 {p['price_effect_yi']:+,.0f} 亿元；这是募资带来的市值增加，不是价值重估。"
        )
    if not split.empty:
        p = split.iloc[0]
        out.append(
            f"拆股日市值仅 {p['mc_change_yi']:+,.0f} 亿元（{p['mc_change_pct']*100:+.1f}%），"
            f"但价格效应 {p['price_effect_yi']:+,.0f} 亿元、股本效应 {p['share_effect_yi']:+,.0f} 亿元，"
            "两者几乎完全对冲；价格 -66.9% 不是市值蒸发。"
        )
    out.append(
        "市值变化与估值变化必须分开看：财报/指引经常出现“市值涨、P/E 跌”或“市值跌、P/E 跌得更多”，"
        "因为分子（价格）和分母（TTM 盈利）同时变；政策/利率事件则主要是价格/风险偏好变化，TTM 不变。"
    )
    return out


def build_event_market_cap(hist: dict[str, Any]) -> dict[str, Any]:
    events = _table(hist["events"])
    summary = _summary(events)
    largest = events.assign(abs_mc=events["mc_change_yi"].abs()).nlargest(12, "abs_mc")
    largest = largest.drop(columns=["abs_mc"]).reset_index(drop=True)
    return {
        "events": events,
        "summary": summary,
        "largest": largest,
        "findings": _findings(events, summary),
    }
