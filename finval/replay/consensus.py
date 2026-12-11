"""Point-in-time consensus snapshot for the MVP replay."""
from __future__ import annotations

from typing import Any

from finval.replay.data import ReportSnapshot

DEFAULT_EXIT_MULTIPLES = (10.0, 12.0, 15.0, 18.0)
DEFAULT_COE = 0.10
DEFAULT_GROWTH = 0.03


def build_consensus_snapshot(
    *,
    price: float,
    shares: float,
    report: ReportSnapshot,
    exit_multiples: tuple[float, ...] = DEFAULT_EXIT_MULTIPLES,
    coe: float = DEFAULT_COE,
    growth: float = DEFAULT_GROWTH,
) -> dict[str, Any]:
    """Conditional market-implied expectations at the event date.

    Uses only the price, share count and the latest announced report.  The
    implied 2030 net profit at a given exit P/E is market cap / exit P/E; it
    does not depend on the forecast model.
    """
    market_cap_yi = price * shares / 1e8
    implied_np = {
        f"{multiple:.0f}x": market_cap_yi / multiple for multiple in exit_multiples
    }
    implied_roe = (
        growth + report.pb * (coe - growth) if report.pb is not None else None
    )
    return {
        "price": price,
        "price_basis": "unadjusted",
        "shares": shares,
        "market_cap_yi": market_cap_yi,
        "pe_ttm": report.pe_ttm,
        "pb": report.pb,
        "implied_roe": implied_roe,
        "implied_np_2030_yi": implied_np,
        "assumptions": {
            "exit_multiples": list(exit_multiples),
            "coe": coe,
            "growth": growth,
        },
    }
