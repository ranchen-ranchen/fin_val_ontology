"""Earnings and guidance events for the MVP event replay.

The expectation problem is harder than monthly sales because there is no
analyst consensus in the repository.  The MVP uses two transparent anchors:

- management guidance, when a 业绩预告 exists for the period;
- otherwise a range of two point-in-time trend proxies built from the latest
  announced report and the prior-year same-period report.

The result is deliberately a conditional surprise, not a consensus surprise.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import pymupdf as fitz

from finval.paths import DATA_DIR, RAW_DIR
from finval.replay.data import (
    latest_report,
    load_prices,
    load_report_table,
)

FORECAST_RE = re.compile(
    r"归属于上市公司\s*股东的净利润\s*盈利：\s*人民币\s*([\d,]+)\s*([万亿])元"
    r"\s*[–-]\s*([\d,]+)\s*([万亿])元"
)
PRIOR_PROFIT_RE = re.compile(
    r"盈利：\s*人民币\s*([\d,]+)\s*([万亿])元"
)
DATE_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
FILENAME_RE = re.compile(r"002594_(\d{4})_(q1|h1|9m|fy)_forecast")


@dataclass
class FundamentalEvent:
    period: str
    title: str
    event_type: str
    announce_date: pd.Timestamp
    event_day: pd.Timestamp
    actual_np_yi: float
    expected_np_yi: float | None = None
    expected_low_yi: float | None = None
    expected_high_yi: float | None = None
    confidence: str = "normal"
    confidence_reason: str = ""
    surprise: float | None = None
    source: str = ""
    pdf_page: int | None = None


def _yi(number: str, unit: str) -> float:
    value = float(number.replace(",", ""))
    return value / 1e4 if unit == "万" else value


def _event_day(prices: pd.Series, announce_date: pd.Timestamp) -> pd.Timestamp | None:
    idx = prices.index.searchsorted(announce_date, side="right")
    if idx >= len(prices):
        return None
    return prices.index[idx]


def _period_from_filename(path: Path) -> str | None:
    match = FILENAME_RE.search(path.stem)
    if not match:
        return None
    year, kind = match.groups()
    mapping = {"q1": f"Q1_{year}", "h1": f"H1_{year}", "9m": f"9M_{year}", "fy": f"FY{year}"}
    return mapping[kind]


def parse_guidance_pdf(path: Path) -> dict[str, Any] | None:
    """Parse one 业绩预告 PDF into period, range and announcement date."""
    period = _period_from_filename(path)
    if period is None:
        return None
    doc = fitz.open(path)
    text = " ".join(" ".join(page.get_text().split()) for page in doc)
    match = FORECAST_RE.search(text)
    if not match:
        return None
    low = _yi(match.group(1), match.group(2))
    high = _yi(match.group(3), match.group(4))
    prior = None
    prior_match = PRIOR_PROFIT_RE.search(text, match.end())
    if prior_match:
        prior = _yi(prior_match.group(1), prior_match.group(2))
    dates = DATE_RE.findall(text)
    if not dates:
        return None
    year, month, day = (int(part) for part in dates[-1])
    announce = pd.Timestamp(year=year, month=month, day=day)
    return {
        "period": period,
        "low": low,
        "high": high,
        "mid": (low + high) / 2.0,
        "prior_year": prior,
        "announce_date": announce,
        "pdf_page": 1,
        "path": str(path),
    }


def _period_parts(period: str) -> tuple[int, str]:
    for prefix in ("Q1_", "H1_", "9M_", "FY"):
        if period.startswith(prefix):
            return int(period[-4:]), prefix
    raise ValueError(f"unknown period {period}")


def _period_month(period: str) -> str:
    year, prefix = _period_parts(period)
    month = {"Q1": 3, "H1": 6, "9M": 9, "FY": 12}[prefix.rstrip("_")]
    return f"{year}-{month:02d}"


def _prior_same_period(period: str) -> str | None:
    year, prefix = _period_parts(period)
    if prefix == "FY":
        return f"FY{year - 1}"
    return f"{prefix}{year - 1}"


def _yoy(table: dict[str, dict[str, Any]], period: str) -> float | None:
    prior = _prior_same_period(period)
    if prior is None or prior not in table:
        return None
    current_np = table.get(period, {}).get("net_profit_parent")
    prior_np = table.get(prior, {}).get("net_profit_parent")
    if not current_np or not prior_np:
        return None
    return current_np / prior_np - 1.0


def _trend_range(
    table: dict[str, dict[str, Any]],
    period: str,
    as_of: pd.Timestamp,
) -> tuple[float | None, float | None, float | None, str, str]:
    """Range from prior-year same-period growth and the latest report growth."""
    prior = _prior_same_period(period)
    if prior is None or prior not in table:
        return None, None, None, "low_confidence", "no prior-year report"
    prior_np = table[prior].get("net_profit_parent")
    if not prior_np:
        return None, None, None, "low_confidence", "prior-year NP missing"
    prior_np_yi = prior_np / 1e5
    prior_yoy = _yoy(table, prior)
    latest = latest_report(table, as_of - pd.Timedelta(days=1))
    latest_yoy = _yoy(table, latest["period"]) if latest else None

    proxy_a = prior_np_yi * (1.0 + prior_yoy) if prior_yoy is not None else prior_np_yi
    proxy_b = prior_np_yi * (1.0 + latest_yoy) if latest_yoy is not None else proxy_a
    low, high = sorted((proxy_a, proxy_b))
    mid = (low + high) / 2.0
    width = (high - low) / mid if mid else 0.0
    if prior_yoy is None and latest_yoy is None:
        return low, high, mid, "low_confidence", "no prior growth anchor"
    if width > 0.25:
        return low, high, mid, "wide_range", f"trend range wide ({width:.0%})"
    return low, high, mid, "normal", "trend range"


def _confidence_from_actual(
    actual: float, low: float, high: float, base: str, reason: str
) -> tuple[str, str]:
    if base == "low_confidence":
        return base, reason
    if low <= actual <= high:
        return "ambiguous", f"actual inside expectation range [{low:,.2f}, {high:,.2f}]"
    width = (high - low) / ((low + high) / 2.0) if (low + high) else 0.0
    if width > 0.25:
        return "low_confidence", f"expectation range wide ({width:.0%})"
    return base, reason


def _guidance_map(code: str = "002594") -> dict[str, dict[str, Any]]:
    root = RAW_DIR / code / "forecast"
    mapping: dict[str, dict[str, Any]] = {}
    if not root.exists():
        return mapping
    for path in sorted(root.glob("*.pdf")):
        parsed = parse_guidance_pdf(path)
        if parsed:
            mapping[parsed["period"]] = parsed
    return mapping


def load_guidance_events(
    code: str = "002594",
    *,
    start: str = "2022-01",
    end: str = "2026-10",
) -> list[FundamentalEvent]:
    prices = load_prices(code)
    table = load_report_table(code)
    events: list[FundamentalEvent] = []
    for period, parsed in sorted(_guidance_map(code).items()):
        if not (start <= _period_month(period) <= end):
            continue
        announce = parsed["announce_date"]
        event_day = _event_day(prices, announce)
        if event_day is None:
            continue
        low, high, mid, base, reason = _trend_range(table, period, announce)
        if mid is None:
            expected = parsed.get("prior_year")
            if expected is None:
                continue
            expected = float(expected)
            low = high = expected
            confidence, confidence_reason = "low_confidence", "no prior-year growth anchor"
        else:
            confidence, confidence_reason = _confidence_from_actual(
                parsed["mid"], low, high, base, reason
            )
            expected = mid
        events.append(
            FundamentalEvent(
                period=period,
                title=f"{period} 业绩预告",
                event_type="guidance",
                announce_date=announce,
                event_day=event_day,
                actual_np_yi=parsed["mid"],
                expected_np_yi=expected,
                expected_low_yi=low,
                expected_high_yi=high,
                confidence=confidence,
                confidence_reason=confidence_reason,
                surprise=parsed["mid"] / expected - 1.0 if expected else None,
                source=str(parsed.get("path", "")),
                pdf_page=parsed.get("pdf_page"),
            )
        )
    return events


def load_earnings_events(
    code: str = "002594",
    *,
    start: str = "2022-01",
    end: str = "2026-10",
) -> list[FundamentalEvent]:
    prices = load_prices(code)
    table = load_report_table(code)
    guidance = _guidance_map(code)
    events: list[FundamentalEvent] = []
    for period, row in sorted(table.items(), key=lambda item: item[1]["announce_date"]):
        if not (start <= _period_month(period) <= end):
            continue
        announce = row["announce_date"]
        event_day = _event_day(prices, announce)
        if event_day is None:
            continue
        actual = row.get("net_profit_parent")
        if not actual:
            continue
        actual_yi = actual / 1e5
        guide = guidance.get(period)
        if guide is not None and guide["announce_date"] < announce:
            expected = guide["mid"]
            low, high = guide["low"], guide["high"]
            confidence, reason = "guidance", "management guidance anchor"
        else:
            low, high, expected, base, reason = _trend_range(
                table, period, announce
            )
            if expected is None:
                continue
            confidence, reason = _confidence_from_actual(
                actual_yi, low, high, base, reason
            )
        events.append(
            FundamentalEvent(
                period=period,
                title=f"{period} 定期报告",
                event_type="earnings",
                announce_date=announce,
                event_day=event_day,
                actual_np_yi=actual_yi,
                expected_np_yi=expected,
                expected_low_yi=low,
                expected_high_yi=high,
                confidence=confidence,
                confidence_reason=reason,
                surprise=actual_yi / expected - 1.0 if expected else None,
                source=period,
            )
        )
    return events


def fundamental_impact(event: FundamentalEvent, *, exit_pe: float = 12.0) -> dict[str, Any]:
    if event.expected_np_yi is None:
        raise ValueError("event has no expectation")
    delta_np = event.actual_np_yi - event.expected_np_yi
    return {
        "delta_np_yi": delta_np,
        "exit_pe": exit_pe,
        "delta_value_yi": delta_np * exit_pe,
    }
