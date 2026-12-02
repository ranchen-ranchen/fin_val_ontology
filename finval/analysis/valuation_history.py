"""Semi-annual valuation history and event-driven multiple jumps.

The module deliberately separates two questions:

1. What multiple was the market paying at each half-year end?  This uses the
   financial statements for that period (reported later), so it is a
   descriptive period-end multiple, not a point-in-time trading signal.
2. What happened to the multiple when a report, guidance, policy, rate or
   corporate event landed?  This uses only information available before the
   event for the "pre" multiple and the event's new information for the
   "post" multiple.

All monetary statement values are in RMB thousand; prices are in RMB per
A-share; market cap is price x total shares.  A-share P/E uses total shares
(not only A shares) so that the numerator and the parent net profit cover the
same equity claim.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from finval.filings.catalog import load_catalog
from finval.normalize.dataset import CompanyData, load_dataset
from finval.paths import ROOT, extracted_dir

PRICE_PATH = ROOT / "data" / "market" / "002594_prices_unadjusted.csv"
ADJ_PATH = ROOT / "data" / "market" / "002594_prices_adjusted.csv"
EVENT_PATH = ROOT / "config" / "events" / "002594_events.yaml"

# Total shares in issue, effective from the given date.  Sources: FY2023/FY2024/
# FY2025 annual reports (share capital note) and the 2025 H-share placement
# completion announcement.
SHARE_SCHEDULE: list[tuple[date, int]] = [
    (date(1900, 1, 1), 2_911_142_855),
    (date(2024, 5, 10), 2_909_265_855),
    (date(2025, 3, 11), 3_039_065_855),
    (date(2025, 7, 29), 9_117_197_565),
]

SEMI_PERIODS: list[tuple[str, str, str]] = [
    ("H1_2022", "2022-06-30", "2022H1"),
    ("FY2022", "2022-12-31", "2022H2"),
    ("H1_2023", "2023-06-30", "2023H1"),
    ("FY2023", "2023-12-31", "2023H2"),
    ("H1_2024", "2024-06-30", "2024H1"),
    ("FY2024", "2024-12-31", "2024H2"),
    ("H1_2025", "2025-06-30", "2025H1"),
    ("FY2025", "2025-12-31", "2025H2"),
    ("H1_2026", "2026-06-30", "2026H1"),
    ("9M_2026", "2026-12-01", "2026H2（截至12/1）"),
]

TYPE_ORDER = {"annual": 0, "h1": 1, "q3": 2, "q1": 3}
KIND_LABEL = {"FY": "年报", "Q1": "一季报", "H1": "半年报", "9M": "三季报"}


def _as_date(value: str | date | pd.Timestamp) -> date:
    if isinstance(value, date) and not isinstance(value, pd.Timestamp):
        return value
    return pd.Timestamp(value).date()


def shares_on(value: str | date | pd.Timestamp) -> int:
    d = _as_date(value)
    out = SHARE_SCHEDULE[0][1]
    for effective, shares in SHARE_SCHEDULE:
        if d >= effective:
            out = shares
    return out


def period_end(period: str) -> date:
    year = int(period[-4:])
    if period.startswith("FY"):
        return date(year, 12, 31)
    if period.startswith("Q1_"):
        return date(year, 3, 31)
    if period.startswith("H1_"):
        return date(year, 6, 30)
    if period.startswith("9M_"):
        return date(year, 9, 30)
    raise ValueError(f"unknown period: {period}")


def _kind(period: str) -> str:
    if period.startswith("FY"):
        return "FY"
    if period.startswith("Q1_"):
        return "Q1"
    if period.startswith("H1_"):
        return "H1"
    if period.startswith("9M_"):
        return "9M"
    return ""


def _prior_year_period(period: str) -> str | None:
    kind = _kind(period)
    year = int(period[-4:])
    if kind in {"FY", "Q1", "H1", "9M"}:
        return f"{kind}_{year - 1}"
    return None


def load_prices() -> pd.DataFrame:
    if not PRICE_PATH.exists():
        raise FileNotFoundError(
            f"missing price history: {PRICE_PATH}. "
            "Run the market-data fetch step or place the Eastmoney daily CSV there."
        )
    px = pd.read_csv(PRICE_PATH, parse_dates=["date"]).set_index("date").sort_index()
    if ADJ_PATH.exists():
        adj = pd.read_csv(ADJ_PATH, parse_dates=["date"]).set_index("date").sort_index()
        px = px.join(adj, how="left")
    else:
        px["close_adj"] = px["close"]
    return px


def ttm(ds: CompanyData, period: str, statement: str, key: str) -> float | None:
    """Trailing-twelve-month value ending at ``period`` (RMB thousand)."""
    if period.startswith("FY"):
        return ds.value(period, statement, key)
    year = int(period[-4:])
    kind = _kind(period)
    base = f"{kind}_{year - 1}"
    prior_fy = f"FY{year - 1}"
    a = ds.value(prior_fy, statement, key)
    b = ds.value(period, statement, key)
    c = ds.value(base, statement, key)
    if a is None or b is None or c is None:
        return None
    return a + b - c


def ttm_np(ds: CompanyData, period: str) -> float | None:
    return ttm(ds, period, "is", "net_profit_parent")


def ttm_revenue(ds: CompanyData, period: str) -> float | None:
    return ttm(ds, period, "is", "revenue")


def ttm_ocf(ds: CompanyData, period: str) -> float | None:
    return ttm(ds, period, "cf", "operating_cash_flow")


def equity_at(ds: CompanyData, period: str) -> float | None:
    return ds.value(period, "bs", "parent_equity_total")


def _price_on_or_before(px: pd.DataFrame, d: date | pd.Timestamp) -> pd.Series:
    ts = pd.Timestamp(d)
    sub = px.loc[px.index <= ts]
    if sub.empty:
        raise ValueError(f"no price on or before {d}")
    return sub.iloc[-1]


def _price_on_or_after(px: pd.DataFrame, d: date | pd.Timestamp) -> pd.Series:
    ts = pd.Timestamp(d)
    sub = px.loc[px.index >= ts]
    if sub.empty:
        raise ValueError(f"no price on or after {d}")
    return sub.iloc[0]


def _event_day(px: pd.DataFrame, d: date, timing: str) -> pd.Timestamp:
    ts = pd.Timestamp(d)
    if timing == "same_day":
        sub = px.loc[px.index >= ts]
    else:
        sub = px.loc[px.index > ts]
    if sub.empty:
        return px.index[-1]
    return sub.index[0]


def _report_timeline(ds: CompanyData) -> list[dict[str, Any]]:
    """All periodic reports with the data needed for TTM, oldest first."""
    catalog = load_catalog(ds.code)
    rows: list[dict[str, Any]] = []
    for f in catalog["filings"].values():
        if f.get("type") not in TYPE_ORDER:
            continue
        period = f.get("period")
        if not period or ttm_np(ds, period) is None:
            continue
        rows.append(
            {
                "period": period,
                "period_end": f.get("period_end") or period_end(period).isoformat(),
                "announce_date": f.get("announce_date"),
                "type": f.get("type"),
                "title": f.get("title"),
                "source": f.get("url"),
                "doc_id": f.get("doc_id"),
            }
        )
    # FY2021 is the base for Q1/H1/9M 2022 TTM.  Its annual report is not in the
    # local catalog, but the income-statement comparatives are.
    if not any(r["period"] == "FY2021" for r in rows):
        rows.append(
            {
                "period": "FY2021",
                "period_end": "2021-12-31",
                "announce_date": "2022-03-30",
                "type": "annual",
                "title": "2021年年度报告",
                "source": "http://static.cninfo.com.cn/finalpage/2022-03-30/1212730520.PDF",
                "doc_id": "fy2021_annual",
            }
        )
    rows.sort(key=lambda r: (r["announce_date"] or "", TYPE_ORDER.get(r["type"], 9)))
    return rows


def _latest_before(timeline: list[dict[str, Any]], d: date) -> dict[str, Any]:
    ts = pd.Timestamp(d)
    eligible = [
        r for r in timeline
        if pd.Timestamp(r["announce_date"]) < ts
    ]
    if not eligible:
        return timeline[0]
    return eligible[-1]


def _multiple(price: float, shares: int, value_kyuan: float | None) -> float | None:
    if value_kyuan is None or value_kyuan == 0:
        return None
    return price * shares / (value_kyuan * 1000.0)


def _guarded_ratio(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or b == 0:
        return None
    return a / b - 1.0


def _event_record(
    *,
    px: pd.DataFrame,
    event_date: str,
    event_type: str,
    title: str,
    description: str,
    source: str,
    timing: str,
    ttm_pre: float | None,
    ttm_post: float | None,
    equity_pre: float | None,
    equity_post: float | None,
    mechanical: bool = False,
    guidance: bool = False,
    capital_raise: bool = False,
) -> dict[str, Any]:
    d = _as_date(event_date)
    ed = _event_day(px, d, timing)
    prior = px.loc[px.index < ed]
    if prior.empty:
        return {}
    pre_day = prior.index[-1]
    pre_price = float(px.loc[pre_day, "close"])
    idx = px.index.get_loc(ed)
    post_price = float(px.iloc[idx]["close"])
    p5_day = px.index[min(idx + 5, len(px) - 1)]
    p20_day = px.index[min(idx + 20, len(px) - 1)]
    p5 = float(px.loc[p5_day, "close"])
    p20 = float(px.loc[p20_day, "close"])
    days_after = len(px) - 1 - idx

    shares_pre = shares_on(pre_day)
    shares_post = shares_on(ed)
    shares_5 = shares_on(px.index[min(idx + 5, len(px) - 1)])
    shares_20 = shares_on(px.index[min(idx + 20, len(px) - 1)])

    pe_pre = _multiple(pre_price, shares_pre, ttm_pre)
    pe_post = _multiple(post_price, shares_post, ttm_post)
    pe_5 = _multiple(p5, shares_5, ttm_post)
    pe_20 = _multiple(p20, shares_20, ttm_post)
    pb_pre = _multiple(pre_price, shares_pre, equity_pre)
    pb_post = _multiple(post_price, shares_post, equity_post)

    eps_pre = None if not ttm_pre else ttm_pre * 1000.0 / shares_pre
    eps_post = None if not ttm_post else ttm_post * 1000.0 / shares_post
    bvps_pre = None if not equity_pre else equity_pre * 1000.0 / shares_pre
    bvps_post = None if not equity_post else equity_post * 1000.0 / shares_post

    pe_jump_1d = _guarded_ratio(pe_post, pe_pre)
    pe_jump_5d = _guarded_ratio(pe_5, pe_pre)
    pe_jump_20d = _guarded_ratio(pe_20, pe_pre)
    pb_jump_1d = _guarded_ratio(pb_post, pb_pre)
    eps_revision = _guarded_ratio(eps_post, eps_pre)
    bvps_revision = _guarded_ratio(bvps_post, bvps_pre)
    price_1d = post_price / pre_price - 1.0
    price_5d = p5 / pre_price - 1.0
    price_20d = p20 / pre_price - 1.0

    # Market-cap bridge.  Market cap = price x shares = TTM earnings x P/E.
    # The exact accounting split is price effect + share effect; the
    # fundamental/re-rating split is only meaningful for events that change TTM
    # earnings (earnings reports and profit alerts).
    mc_pre = pre_price * shares_pre
    mc_post = post_price * shares_post
    mc_5 = p5 * shares_5
    mc_20 = p20 * shares_20
    mc_change = mc_post - mc_pre
    price_effect = mc_pre * price_1d
    share_effect = mc_change - price_effect
    np_revision = _guarded_ratio(ttm_post, ttm_pre)
    fundamental_effect = (
        None if np_revision is None else mc_pre * np_revision
    )
    rerating_effect = (
        None
        if np_revision is None or pe_jump_1d is None
        else mc_pre * (1.0 + np_revision) * pe_jump_1d
    )

    if mechanical:
        direction = "机械/中性"
    elif capital_raise:
        direction = "融资/中性"
    elif pe_jump_1d is None:
        direction = "n/a"
    elif pe_jump_1d > 0.02:
        direction = "正向"
    elif pe_jump_1d < -0.02:
        direction = "负向"
    else:
        direction = "中性"

    return {
        "date": event_date,
        "event_day": ed.date().isoformat(),
        "type": event_type,
        "title": title,
        "description": description,
        "source": source,
        "timing": timing,
        "guidance": guidance,
        "mechanical": mechanical,
        "capital_raise": capital_raise,
        "ttm_pre_kyuan": ttm_pre,
        "ttm_post_kyuan": ttm_post,
        "equity_pre_kyuan": equity_pre,
        "equity_post_kyuan": equity_post,
        "shares_pre": shares_pre,
        "shares_post": shares_post,
        "mc_pre_yi": mc_pre / 1e8,
        "mc_post_yi": mc_post / 1e8,
        "mc_change_yi": mc_change / 1e8,
        "mc_change_pct": mc_change / mc_pre if mc_pre else None,
        "mc_change_5d_yi": (mc_5 - mc_pre) / 1e8,
        "mc_change_20d_yi": (mc_20 - mc_pre) / 1e8,
        "mc_change_5d_pct": mc_5 / mc_pre - 1.0 if mc_pre else None,
        "mc_change_20d_pct": mc_20 / mc_pre - 1.0 if mc_pre else None,
        "price_effect_yi": price_effect / 1e8,
        "share_effect_yi": share_effect / 1e8,
        "np_revision": np_revision,
        "fundamental_effect_yi": None if fundamental_effect is None else fundamental_effect / 1e8,
        "rerating_effect_yi": None if rerating_effect is None else rerating_effect / 1e8,
        "price_pre": pre_price,
        "price_post": post_price,
        "price_1d": price_1d,
        "price_5d": price_5d,
        "price_20d": price_20d,
        "window_5d_end": p5_day.date().isoformat(),
        "window_20d_end": p20_day.date().isoformat(),
        "days_after": days_after,
        "truncated_5d": days_after < 5,
        "truncated_20d": days_after < 20,
        "eps_pre": eps_pre,
        "eps_post": eps_post,
        "eps_revision": eps_revision,
        "bvps_pre": bvps_pre,
        "bvps_post": bvps_post,
        "bvps_revision": bvps_revision,
        "pe_pre": pe_pre,
        "pe_post": pe_post,
        "pe_jump_1d": pe_jump_1d,
        "pe_jump_5d": pe_jump_5d,
        "pe_jump_20d": pe_jump_20d,
        "pb_pre": pb_pre,
        "pb_post": pb_post,
        "pb_jump_1d": pb_jump_1d,
        "direction": direction,
    }


def semi_annual_table(ds: CompanyData, px: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for period, d, label in SEMI_PERIODS:
        price_row = _price_on_or_before(px, d)
        price = float(price_row["close"])
        shares = shares_on(d)
        np_ = ttm_np(ds, period)
        rev = ttm_revenue(ds, period)
        ocf = ttm_ocf(ds, period)
        eq = equity_at(ds, period)
        mc = price * shares
        rows.append(
            {
                "period": period,
                "label": label,
                "date": d,
                "price": price,
                "price_adj": float(price_row.get("close_adj", price)),
                "shares": shares,
                "market_cap_yi": mc / 1e8,
                "ttm_np_yi": None if np_ is None else np_ / 1e5,
                "ttm_revenue_yi": None if rev is None else rev / 1e5,
                "ttm_ocf_yi": None if ocf is None else ocf / 1e5,
                "pe": _multiple(price, shares, np_),
                "parent_equity_yi": None if eq is None else eq / 1e5,
                "pb": _multiple(price, shares, eq),
                "ps": _multiple(price, shares, rev),
                "p_ocf": _multiple(price, shares, ocf),
                "eps": None if np_ is None else np_ * 1000.0 / shares,
                "bvps": None if eq is None else eq * 1000.0 / shares,
            }
        )
    out = pd.DataFrame(rows)
    out["price_return_adj"] = out["price_adj"].pct_change()
    out["pe_change"] = out["pe"].pct_change()
    out["pb_change"] = out["pb"].pct_change()
    # TTM profit growth versus the same half-year label last year.
    np_by_label = dict(zip(out["label"], out["ttm_np_yi"]))
    yoy = []
    for label in out["label"]:
        prior = {
            "2022H1": None,
            "2022H2": None,
            "2023H1": "2022H1",
            "2023H2": "2022H2",
            "2024H1": "2023H1",
            "2024H2": "2023H2",
            "2025H1": "2024H1",
            "2025H2": "2024H2",
            "2026H1": "2025H1",
            "2026H2（截至12/1）": "2025H2",
        }.get(label)
        if prior is None or np_by_label.get(prior) in (None, 0):
            yoy.append(None)
        else:
            yoy.append(np_by_label[label] / np_by_label[prior] - 1.0)
    out["ttm_np_yoy"] = yoy
    return out


def quarterly_table(ds: CompanyData, px: pd.DataFrame, timeline: list[dict[str, Any]]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for r in timeline:
        period = r["period"]
        d = r["period_end"]
        price_row = _price_on_or_before(px, d)
        price = float(price_row["close"])
        shares = shares_on(d)
        np_ = ttm_np(ds, period)
        eq = equity_at(ds, period)
        rows.append(
            {
                "period": period,
                "date": d,
                "announce_date": r["announce_date"],
                "price": price,
                "shares": shares,
                "ttm_np_yi": None if np_ is None else np_ / 1e5,
                "pe": _multiple(price, shares, np_),
                "pb": _multiple(price, shares, eq),
            }
        )
    return pd.DataFrame(rows)


def earnings_events(
    ds: CompanyData, px: pd.DataFrame, timeline: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, report in enumerate(timeline):
        if report["period"] == "FY2021":
            continue
        pre = timeline[i - 1]
        ttm_pre = ttm_np(ds, pre["period"])
        ttm_post = ttm_np(ds, report["period"])
        eq_pre = equity_at(ds, pre["period"])
        eq_post = equity_at(ds, report["period"])
        kind = KIND_LABEL.get(_kind(report["period"]), "财报")
        desc = (
            f"{kind}发布；TTM 归母净利 "
            f"{ttm_pre/1e5:.1f}→{ttm_post/1e5:.1f} 亿元"
        )
        rec = _event_record(
            px=px,
            event_date=report["announce_date"],
            event_type="财报",
            title=f"{report['period']} {kind}",
            description=desc,
            source=report.get("source") or "",
            timing="after_close",
            ttm_pre=ttm_pre,
            ttm_post=ttm_post,
            equity_pre=eq_pre,
            equity_post=eq_post,
        )
        if rec:
            rec["period"] = report["period"]
            out.append(rec)
    return out


def guidance_events(
    ds: CompanyData, px: pd.DataFrame, timeline: list[dict[str, Any]], cfg: dict[str, Any]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for g in cfg.get("guidance") or []:
        period = g["period"]
        low, high = float(g["low_yi"]), float(g["high_yi"])
        mid = (low + high) / 2.0
        if period.startswith("FY"):
            implied = mid * 1e5
        else:
            year = int(period[-4:])
            base = f"{_kind(period)}_{year - 1}"
            fy_prior = ds.value(f"FY{year - 1}", "is", "net_profit_parent")
            base_np = ds.value(base, "is", "net_profit_parent")
            if fy_prior is None or base_np is None:
                continue
            implied = fy_prior + mid * 1e5 - base_np
        pre = _latest_before(timeline, _as_date(g["date"]))
        ttm_pre = ttm_np(ds, pre["period"])
        eq = equity_at(ds, pre["period"])
        rec = _event_record(
            px=px,
            event_date=g["date"],
            event_type="指引",
            title=g["title"],
            description=(
                f"{period} 业绩预告 {low:.1f}-{high:.1f} 亿元，中值 {mid:.1f} 亿元；"
                f"指引隐含 TTM 归母净利 {implied/1e5:.1f} 亿元"
            ),
            source=g["source"],
            timing="after_close",
            ttm_pre=ttm_pre,
            ttm_post=implied,
            equity_pre=eq,
            equity_post=eq,
            guidance=True,
        )
        if rec:
            rec["period"] = period
            rec["low_yi"] = low
            rec["high_yi"] = high
            rec["mid_yi"] = mid
            out.append(rec)
    return out


def corporate_events(
    ds: CompanyData, px: pd.DataFrame, timeline: list[dict[str, Any]], cfg: dict[str, Any]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for e in cfg.get("corporate") or []:
        pre = _latest_before(timeline, _as_date(e["date"]))
        ttm_pre = ttm_np(ds, pre["period"])
        eq = equity_at(ds, pre["period"])
        rec = _event_record(
            px=px,
            event_date=e["date"],
            event_type="公告",
            title=e["title"],
            description=e["description"],
            source=e["source"],
            timing=e.get("timing", "after_close"),
            ttm_pre=ttm_pre,
            ttm_post=ttm_pre,
            equity_pre=eq,
            equity_post=eq,
            mechanical=bool(e.get("mechanical")),
            capital_raise=bool(e.get("capital_raise")),
        )
        if rec:
            out.append(rec)
    return out


def policy_rate_events(
    ds: CompanyData, px: pd.DataFrame, timeline: list[dict[str, Any]], cfg: dict[str, Any]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for e in cfg.get("policy_rate") or []:
        pre = _latest_before(timeline, _as_date(e["date"]))
        ttm_pre = ttm_np(ds, pre["period"])
        eq = equity_at(ds, pre["period"])
        rec = _event_record(
            px=px,
            event_date=e["date"],
            event_type=e.get("type", "政策"),
            title=e["title"],
            description=e.get("description", ""),
            source=e["source"],
            timing=e.get("timing", "same_day"),
            ttm_pre=ttm_pre,
            ttm_post=ttm_pre,
            equity_pre=eq,
            equity_post=eq,
        )
        if rec:
            rec["expected_direction"] = e.get("direction", "n/a")
            out.append(rec)
    return out


def event_summary(events: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for typ, group in events.groupby("type", sort=False):
        mask = ~group["mechanical"].astype(bool)
        if "capital_raise" in group:
            mask &= ~group["capital_raise"].astype(bool)
        clean = group[mask]
        jumps = clean["pe_jump_1d"].dropna()
        if jumps.empty:
            continue
        rows.append(
            {
                "type": typ,
                "n": int(len(jumps)),
                "mean_jump": float(jumps.mean()),
                "median_jump": float(jumps.median()),
                "mean_abs_jump": float(jumps.abs().mean()),
                "positive": int((jumps > 0.02).sum()),
                "negative": int((jumps < -0.02).sum()),
                "neutral": int(((jumps >= -0.02) & (jumps <= 0.02)).sum()),
            }
        )
    return pd.DataFrame(rows)


def _pct_rank(series: pd.Series, value: float) -> float:
    clean = series.dropna()
    if clean.empty:
        return float("nan")
    return float((clean <= value).mean())


def build_valuation_history(code: str = "002594") -> dict[str, Any]:
    ds = load_dataset(code)
    px = load_prices()
    with EVENT_PATH.open("r", encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh) or {}
    timeline = _report_timeline(ds)
    semi = semi_annual_table(ds, px)
    quarterly = quarterly_table(ds, px, timeline)
    events = pd.DataFrame(
        earnings_events(ds, px, timeline)
        + guidance_events(ds, px, timeline, cfg)
        + corporate_events(ds, px, timeline, cfg)
        + policy_rate_events(ds, px, timeline, cfg)
    )
    if not events.empty:
        events["date"] = pd.to_datetime(events["date"])
        events = events.sort_values(["date", "type"], kind="stable").reset_index(drop=True)
    summary = event_summary(events) if not events.empty else pd.DataFrame()
    current = semi.iloc[-1]
    pe_series = semi["pe"].dropna()
    pb_series = semi["pb"].dropna()
    stats = {
        "pe_min": float(pe_series.min()),
        "pe_median": float(pe_series.median()),
        "pe_max": float(pe_series.max()),
        "pe_current": float(current["pe"]),
        "pe_percentile": _pct_rank(pe_series, float(current["pe"])),
        "pb_min": float(pb_series.min()),
        "pb_median": float(pb_series.median()),
        "pb_max": float(pb_series.max()),
        "pb_current": float(current["pb"]),
        "pb_percentile": _pct_rank(pb_series, float(current["pb"])),
    }
    findings = _findings(semi, events, summary, stats)
    payload = {
        "company": code,
        "as_of": str(px.index[-1].date()),
        "price_source": "东方财富 A 股日线（不复权用于市值；前复权用于价格收益）",
        "timeline": timeline,
        "semi": semi,
        "quarterly": quarterly,
        "events": events,
        "event_summary": summary,
        "stats": stats,
        "findings": findings,
    }
    return payload


def _findings(
    semi: pd.DataFrame,
    events: pd.DataFrame,
    summary: pd.DataFrame,
    stats: dict[str, Any],
) -> list[str]:
    first = semi.iloc[0]
    cur = semi.iloc[-1]
    out = [
        (
            f"样本内 A 股 P/E 从 2022H1 的 {first['pe']:.1f}x 降至 {cur['date']} 的 "
            f"{cur['pe']:.1f}x，P/B 从 {first['pb']:.2f}x 降至 {cur['pb']:.2f}x；"
            f"当前 P/B 为样本最低，P/E 位于样本的 {stats['pe_percentile']*100:.0f}% 分位。"
        ),
        (
            f"P/E 的大幅压缩发生在 2022-2023 年盈利爆发期：TTM 归母净利从 "
            f"{first['ttm_np_yi']:.1f} 亿元升至 FY2023 的 "
            f"{semi.loc[semi['period']=='FY2023','ttm_np_yi'].iloc[0]:.1f} 亿元，"
            f"而 P/E 从 {first['pe']:.1f}x 降到 "
            f"{semi.loc[semi['period']=='FY2023','pe'].iloc[0]:.1f}x。"
            "这不是股价下跌，而是盈利增长快于股价。"
        ),
        (
            f"2024 年以来 P/E 在 "
            f"{semi.loc[semi['period'].isin(['H1_2024','FY2024','H1_2025','FY2025','H1_2026','9M_2026']),'pe'].min():.1f}-"
            f"{semi.loc[semi['period'].isin(['H1_2024','FY2024','H1_2025','FY2025','H1_2026','9M_2026']),'pe'].max():.1f}x 区间，"
            f"但 P/B 从 {semi.loc[semi['period']=='H1_2024','pb'].iloc[0]:.2f}x 降至 {cur['pb']:.2f}x；"
            "这一阶段的估值下移主要发生在 P/B，而不是 P/E。"
        ),
    ]
    if not events.empty:
        earn = events[(events["type"] == "财报") & (~events["mechanical"])]
        guide = events[(events["type"] == "指引") & (~events["mechanical"])]
        if not earn.empty:
            med = earn["pe_jump_1d"].median()
            neg = int((earn["pe_jump_1d"] < -0.02).sum())
            pos = int((earn["pe_jump_1d"] > 0.02).sum())
            out.append(
                f"财报落地后 1 个交易日，P/E 跳变中位数 {med*100:+.1f}%，"
                f"{neg} 次负向、{pos} 次正向（共 {len(earn)} 次）；"
                "多数财报的 EPS 修正幅度大于价格反应，所以 P/E 被动压缩。"
            )
        if not guide.empty:
            med = guide["pe_jump_1d"].median()
            price_med = guide["price_1d"].median()
            out.append(
                f"业绩预告落地后 1 个交易日，P/E 跳变中位数 {med*100:+.1f}%，"
                f"价格反应中位数 {price_med*100:+.1f}%；"
                "盈利上修更多体现为 P/E 压缩，而不是股价上涨，说明好消息已被提前定价。"
            )
        rate = events[events["type"] == "利率"]
        policy = events[events["type"] == "政策"]
        if not rate.empty:
            out.append(
                f"利率事件后 1 个交易日 P/E 跳变中位数 "
                f"{rate['pe_jump_1d'].median()*100:+.1f}%、5 日 "
                f"{rate['pe_jump_5d'].median()*100:+.1f}%；"
                "方向以小幅正向为主，但单次离散度大，不能把降息直接等同于估值扩张。"
            )
        if not policy.empty:
            out.append(
                f"产业政策事件后 1 个交易日 P/E 跳变中位数 "
                f"{policy['pe_jump_1d'].median()*100:+.1f}%、5 日 "
                f"{policy['pe_jump_5d'].median()*100:+.1f}%；"
                "政策落地本身很少改变当期盈利，更多通过风险偏好和远期销量预期影响倍数，"
                "且常与财报/其他政策重叠。"
            )
        mech = events[events["mechanical"].astype(bool)]
        if not mech.empty:
            m = mech.iloc[0]
            out.append(
                f"2025-07-29 的 3 倍拆股是机械跳变：价格 {m['price_1d']*100:+.1f}%、"
                f"EPS {m['eps_revision']*100:+.1f}%、P/E {m['pe_jump_1d']*100:+.1f}%；"
                "不能把价格下跌解读为估值下杀。"
            )
    out.append(
        f"当前 P/E {cur['pe']:.1f}x 接近样本中位数 {stats['pe_median']:.1f}x，"
        f"P/B {cur['pb']:.2f}x 为样本最低（中位数 {stats['pb_median']:.2f}x）。"
        "历史信息更多指向“账面倍数已大幅出清”，而不是“P/E 已到极端低位”；"
        "下一步的分歧是盈利能否止跌，而不是倍数能否继续扩张。"
    )
    return out


def _json_clean(obj: Any) -> Any:
    """Replace pandas/numpy NaN with JSON null and timestamps with strings."""
    if isinstance(obj, dict):
        return {k: _json_clean(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_clean(v) for v in obj]
    if isinstance(obj, float) and obj != obj:  # NaN
        return None
    if isinstance(obj, (pd.Timestamp,)):
        return obj.isoformat()
    return obj


def write_valuation_history_audit(payload: dict[str, Any], out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "valuation_history_audit.json"
    serializable = {
        k: v
        for k, v in payload.items()
        if k not in {"semi", "quarterly", "events", "event_summary"}
    }
    serializable["semi"] = payload["semi"].to_dict(orient="records")
    serializable["quarterly"] = payload["quarterly"].to_dict(orient="records")
    serializable["events"] = payload["events"].to_dict(orient="records")
    serializable["event_summary"] = payload["event_summary"].to_dict(orient="records")
    with path.open("w", encoding="utf-8") as fh:
        json.dump(_json_clean(serializable), fh, ensure_ascii=False, indent=2, default=str)
    return path
