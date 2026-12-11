"""Point-in-time data helpers for the MVP replay.

The replay deliberately uses only information that was public on the event day:
the latest announced periodic report, the monthly sales bulletin, the closing
price and the share count.  Nothing from later reports or later prices leaks
into the event assessment.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import pandas as pd

from finval.analysis.unit_economics import unit_economics_table
from finval.analysis.valuation_history import shares_on
from finval.normalize.dataset import load_dataset
from finval.paths import DATA_DIR

REPORT_TYPES = {"annual", "h1", "q1", "q3"}
MONTHLY_LABEL = "新能源汽车"


@dataclass
class MonthlyEvent:
    period: str
    title: str
    announce_date: pd.Timestamp
    event_day: pd.Timestamp
    actual_sales: float
    prior_year_sales: float
    yoy: float
    pdf_page: int | None = None
    expected_sales: float | None = None
    expected_low: float | None = None
    expected_high: float | None = None
    confidence: str = "normal"
    confidence_reason: str = ""
    surprise: float | None = None


@dataclass
class ReportSnapshot:
    period: str
    announce_date: pd.Timestamp
    ttm_revenue_yi: float | None
    ttm_np_yi: float | None
    parent_equity_yi: float | None
    pe_ttm: float | None
    pb: float | None
    np_per_vehicle_kyuan: float | None
    annual_period: str | None
    annual_np_yi: float | None
    annual_volume: float | None


def load_prices(code: str = "002594") -> pd.Series:
    path = DATA_DIR / "market" / f"{code}_prices_unadjusted.csv"
    frame = pd.read_csv(path, parse_dates=["date"]).set_index("date").sort_index()
    return frame["close"].astype(float)


def load_adjusted_prices(code: str = "002594") -> pd.Series:
    """Split/dividend-adjusted close, used for returns and paper trading."""
    path = DATA_DIR / "market" / f"{code}_prices_adjusted.csv"
    frame = pd.read_csv(path, parse_dates=["date"]).set_index("date").sort_index()
    return frame["close_adj"].astype(float)


def _catalog(code: str) -> dict[str, Any]:
    path = DATA_DIR / "catalog" / f"{code}_filings.json"
    return json.loads(path.read_text(encoding="utf-8"))


def load_monthly_events(
    code: str = "002594",
    *,
    start: str | None = None,
    end: str | None = None,
    warmup: int = 3,
) -> list[MonthlyEvent]:
    """Load monthly NEV sales bulletins and compute an expectation range.

    Two point-in-time proxies are combined: (1) prior-year same-month sales
    times one plus the median YoY growth of the previous ``warmup`` bulletins,
    and (2) a three-month seasonal-block nowcast.  The low/high range is kept
    on the event; the midpoint is used as the point expectation.  The first
    ``warmup`` events are returned without an expectation so callers can skip
    them.
    """
    path = DATA_DIR / "extracted" / code / "monthly_sales.csv"
    frame = pd.read_csv(path, parse_dates=["period"])
    frame = frame[frame["label"] == MONTHLY_LABEL].sort_values("period")
    frame = frame.reset_index(drop=True)
    catalog = _catalog(code)
    announce = {
        row["period"]: row["announce_date"]
        for row in catalog["filings"].values()
        if row.get("type") == "monthly_sales"
    }
    prices = load_prices(code)
    events: list[MonthlyEvent] = []
    for _, row in frame.iterrows():
        period = row["period"].strftime("%Y-%m")
        if period not in announce:
            continue
        announce_date = pd.Timestamp(announce[period])
        # The bulletin is normally published after the close; the first
        # tradable reaction day is the next trading day.
        idx = prices.index.searchsorted(announce_date, side="right")
        if idx >= len(prices):
            continue
        actual = float(row["sales_month"])
        prior = float(row["sales_prior_year_month"])
        if not prior:
            continue
        events.append(
            MonthlyEvent(
                period=period,
                title=str(row.get("title", "")),
                announce_date=announce_date,
                event_day=prices.index[idx],
                actual_sales=actual,
                prior_year_sales=prior,
                yoy=actual / prior - 1.0,
                pdf_page=int(row["pdf_page"]) if pd.notna(row.get("pdf_page")) else None,
            )
        )
    for i, event in enumerate(events):
        prior_yoy = [events[j].yoy for j in range(max(0, i - warmup), i)]
        if i < warmup or not prior_yoy:
            continue
        trend = float(pd.Series(prior_yoy).median())
        median_expected = event.prior_year_sales * (1.0 + trend)
        block_expected = median_expected
        if i >= 2:
            prior_block = (
                events[i - 2].prior_year_sales
                + events[i - 1].prior_year_sales
                + event.prior_year_sales
            )
            known_actual = events[i - 2].actual_sales + events[i - 1].actual_sales
            candidate = prior_block * (1.0 + trend) - known_actual
            if candidate > 0:
                block_expected = candidate
        low, high = sorted((median_expected, block_expected))
        expected = (low + high) / 2.0
        event.expected_low = low
        event.expected_high = high
        event.expected_sales = expected
        event.surprise = event.actual_sales / expected - 1.0
        width = (high - low) / expected if expected else 0.0
        if low <= event.actual_sales <= high:
            event.confidence = "ambiguous"
            event.confidence_reason = (
                f"actual inside expectation range [{low:,.0f}, {high:,.0f}]"
            )
        elif width > 0.20:
            event.confidence = "wide_range"
            event.confidence_reason = (
                f"expectation range wide ({width:.0%}); outside but unreliable"
            )
        else:
            event.confidence = "normal"
            event.confidence_reason = (
                f"actual outside expectation range [{low:,.0f}, {high:,.0f}]"
            )
    if start:
        events = [event for event in events if event.period >= start]
    if end:
        events = [event for event in events if event.period <= end]
    return events


def load_report_table(code: str = "002594") -> dict[str, dict[str, Any]]:
    """Current-report facts keyed by period, plus announcement dates."""
    facts = pd.read_csv(DATA_DIR / "extracted" / code / "facts.csv")
    current = facts[facts["report_period"] == facts["fact_period"]]
    pivot = current.pivot_table(
        index="report_period",
        columns="account_key",
        values="value_kyuan",
        aggfunc="first",
    )
    catalog = _catalog(code)
    announce = {
        row["period"]: row["announce_date"]
        for row in catalog["filings"].values()
        if row.get("type") in REPORT_TYPES
    }
    table: dict[str, dict[str, Any]] = {}
    for period, row in pivot.iterrows():
        if period not in announce:
            continue
        table[period] = {
            "period": period,
            "announce_date": pd.Timestamp(announce[period]),
            **{key: float(value) for key, value in row.items() if pd.notna(value)},
        }
    return table


def latest_report(table: dict[str, dict[str, Any]], as_of: pd.Timestamp) -> dict[str, Any] | None:
    available = [row for row in table.values() if row["announce_date"] <= as_of]
    if not available:
        return None
    return max(available, key=lambda row: row["announce_date"])


def _ttm(table: dict[str, dict[str, Any]], period: str, account: str) -> float | None:
    """TTM value from a cumulative report period (FY/Q1/H1/9M)."""
    if period.startswith("FY"):
        value = table.get(period, {}).get(account)
        return value
    if period.startswith("Q1_"):
        year = int(period[-4:])
        prior_fy = f"FY{year - 1}"
        prior_period = f"Q1_{year - 1}"
    elif period.startswith("H1_"):
        year = int(period[-4:])
        prior_fy = f"FY{year - 1}"
        prior_period = f"H1_{year - 1}"
    elif period.startswith("9M_"):
        year = int(period[-4:])
        prior_fy = f"FY{year - 1}"
        prior_period = f"9M_{year - 1}"
    else:
        return None
    fy = table.get(prior_fy, {}).get(account)
    current = table.get(period, {}).get(account)
    prior = table.get(prior_period, {}).get(account)
    if fy is None or current is None or prior is None:
        return None
    return fy + current - prior


def _latest_annual_period(table: dict[str, dict[str, Any]], as_of: pd.Timestamp) -> str | None:
    annual = [
        row["period"]
        for row in table.values()
        if row["period"].startswith("FY") and row["announce_date"] <= as_of
    ]
    return max(annual, key=lambda period: int(period[-4:])) if annual else None


def build_report_snapshot(
    code: str,
    table: dict[str, dict[str, Any]],
    as_of: pd.Timestamp,
    *,
    price: float,
    shares: float,
    unit: pd.DataFrame | None = None,
) -> ReportSnapshot | None:
    report = latest_report(table, as_of)
    if report is None:
        return None
    period = report["period"]
    ttm_revenue = _ttm(table, period, "revenue")
    ttm_np = _ttm(table, period, "net_profit_parent")
    parent_equity = table.get(period, {}).get("parent_equity_total")
    market_cap_yi = price * shares / 1e8
    ttm_revenue_yi = ttm_revenue / 1e5 if ttm_revenue is not None else None
    ttm_np_yi = ttm_np / 1e5 if ttm_np is not None else None
    parent_equity_yi = parent_equity / 1e5 if parent_equity is not None else None
    pe_ttm = market_cap_yi / ttm_np_yi if ttm_np_yi else None
    pb = market_cap_yi / parent_equity_yi if parent_equity_yi else None

    annual_period = _latest_annual_period(table, as_of)
    np_per_vehicle = None
    annual_np_yi = None
    annual_volume = None
    if annual_period:
        if unit is None:
            ds = load_dataset(code)
            unit = unit_economics_table(ds).set_index("period")
        if annual_period in unit.index:
            np_kyuan = float(unit.loc[annual_period, "consolidated_net_parent"])
            volume = float(unit.loc[annual_period, "volume"])
            if volume:
                np_per_vehicle = np_kyuan / volume
                annual_np_yi = np_kyuan / 1e5
                annual_volume = volume
    return ReportSnapshot(
        period=period,
        announce_date=report["announce_date"],
        ttm_revenue_yi=ttm_revenue_yi,
        ttm_np_yi=ttm_np_yi,
        parent_equity_yi=parent_equity_yi,
        pe_ttm=pe_ttm,
        pb=pb,
        np_per_vehicle_kyuan=np_per_vehicle,
        annual_period=annual_period,
        annual_np_yi=annual_np_yi,
        annual_volume=annual_volume,
    )


def price_before(prices: pd.Series, day: pd.Timestamp) -> tuple[pd.Timestamp, float]:
    idx = prices.index.searchsorted(day, side="left") - 1
    if idx < 0:
        raise ValueError(f"no price before {day}")
    return prices.index[idx], float(prices.iloc[idx])


def price_on(prices: pd.Series, day: pd.Timestamp) -> tuple[pd.Timestamp, float]:
    idx = prices.index.searchsorted(day, side="left")
    if idx >= len(prices):
        raise ValueError(f"no price on/after {day}")
    return prices.index[idx], float(prices.iloc[idx])


def shares_at(day: pd.Timestamp) -> float:
    return float(shares_on(day))
