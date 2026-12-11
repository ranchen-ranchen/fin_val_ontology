"""Event surprise and first-order fundamental impact."""
from __future__ import annotations

from typing import Any

from finval.replay.data import MonthlyEvent, ReportSnapshot


def event_impact(
    event: MonthlyEvent,
    report: ReportSnapshot,
    *,
    persistence_months: int = 3,
    exit_pe: float = 12.0,
) -> dict[str, Any]:
    """Translate a monthly volume surprise into a first-order NP/value delta.

    The mapping is deliberately simple and auditable:
    surprise units x persistence months x latest annual NP per vehicle.
    """
    if event.expected_sales is None or event.surprise is None:
        raise ValueError("event has no expectation")
    if report.np_per_vehicle_kyuan is None:
        raise ValueError("latest annual NP per vehicle is unavailable")
    surprise_units = event.actual_sales - event.expected_sales
    delta_np_kyuan = (
        surprise_units * persistence_months * report.np_per_vehicle_kyuan
    )
    delta_np_yi = delta_np_kyuan / 1e5
    return {
        "surprise_units": surprise_units,
        "persistence_months": persistence_months,
        "np_per_vehicle_kyuan": report.np_per_vehicle_kyuan,
        "delta_np_yi": delta_np_yi,
        "exit_pe": exit_pe,
        "delta_value_yi": delta_np_yi * exit_pe,
    }


def assess_reaction(
    *,
    pre_price: float,
    reaction_price: float,
    pre_market_cap_yi: float,
    delta_value_yi: float,
) -> dict[str, Any]:
    """Compare the actual market-cap move with the model-implied value delta."""
    actual_delta_mc_yi = (reaction_price / pre_price - 1.0) * pre_market_cap_yi
    ratio = (
        actual_delta_mc_yi / delta_value_yi
        if delta_value_yi not in (0.0, None)
        else None
    )
    return {
        "pre_price": pre_price,
        "reaction_price": reaction_price,
        "actual_delta_mc_yi": actual_delta_mc_yi,
        "ratio": ratio,
    }


def assess_abnormal_reaction(
    *,
    stock_return: float,
    market_return: float,
    sector_return: float,
    beta_market: float,
    beta_sector: float,
    pre_market_cap_yi: float,
    delta_value_yi: float,
) -> dict[str, float | None]:
    """Market/sector-adjusted reaction and reaction ratio."""
    abnormal_market = stock_return - beta_market * market_return
    abnormal_sector = stock_return - beta_sector * sector_return
    actual_abnormal_mc_yi = abnormal_market * pre_market_cap_yi
    ratio = (
        actual_abnormal_mc_yi / delta_value_yi
        if delta_value_yi not in (0.0, None)
        else None
    )
    return {
        "stock_return": stock_return,
        "market_return": market_return,
        "sector_return": sector_return,
        "beta_market": beta_market,
        "beta_sector": beta_sector,
        "abnormal_market": abnormal_market,
        "abnormal_sector": abnormal_sector,
        "actual_abnormal_mc_yi": actual_abnormal_mc_yi,
        "ratio": ratio,
    }


def classify_event(
    *,
    surprise: float,
    ratio: float | None,
    confidence: str = "normal",
    min_surprise: float = 0.01,
    max_ratio: float = 0.70,
) -> tuple[str, str]:
    """Return (assessment, reason) for the event/consensus test."""
    if confidence == "ambiguous":
        return "ambiguous", "actual value inside the expectation range"
    if confidence == "wide_range":
        return "low_confidence", "expectation range too wide to trade"
    if confidence == "low_confidence":
        return "low_confidence", "expectation anchor too weak to trade"
    if abs(surprise) < min_surprise:
        return "noise", "volume surprise below threshold"
    if ratio is None:
        return "unclassified", "model-implied value delta is zero"
    if ratio <= 0:
        return "sign_mismatch", "market moved against the surprise direction"
    if surprise > 0 and ratio < max_ratio:
        return "under_reaction_positive", "positive surprise not fully priced"
    if surprise < 0 and ratio < max_ratio:
        return "under_reaction_negative", "negative surprise not fully priced"
    if ratio >= 1.0:
        return "over_reaction", "market move exceeds model-implied value delta"
    return "fully_priced", "market move broadly matches model-implied delta"
