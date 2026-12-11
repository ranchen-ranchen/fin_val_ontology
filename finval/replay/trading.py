"""Paper-trade planning and execution for the MVP replay."""
from __future__ import annotations

from typing import Any

import pandas as pd

from finval.replay.data import MonthlyEvent


def make_trade_plan(
    event: MonthlyEvent,
    *,
    assessment: str,
    delta_value_yi: float,
    prices: pd.Series,
    min_surprise: float = 0.01,
    max_ratio: float = 0.70,
    position_pct: float = 0.10,
    stop_pct: float = 0.08,
    target_pct: float = 0.12,
    max_hold_days: int = 20,
) -> dict[str, Any]:
    """Long-only plan for a positive volume surprise that is not fully priced."""
    reason = "signal not actionable"
    should_trade = False
    if event.surprise is None:
        reason = "no expectation"
    elif assessment != "under_reaction_positive":
        reason = f"assessment is {assessment} (long-only MVP)"
    elif event.surprise < min_surprise:
        reason = "volume surprise below threshold"
    elif delta_value_yi <= 0:
        reason = "model-implied value delta is non-positive"
    else:
        should_trade = True
        reason = "positive volume surprise under-reacted"

    entry_idx = prices.index.searchsorted(event.event_day, side="right")
    if entry_idx >= len(prices):
        should_trade = False
        reason = "no trading day after the event"
        entry_day = None
        entry_price = None
    else:
        entry_day = prices.index[entry_idx]
        entry_price = float(prices.iloc[entry_idx])

    return {
        "should_trade": should_trade,
        "direction": "long",
        "entry_day": entry_day,
        "entry_price": entry_price,
        "stop_price": entry_price * (1.0 - stop_pct) if entry_price else None,
        "target_price": entry_price * (1.0 + target_pct) if entry_price else None,
        "max_hold_days": max_hold_days,
        "position_pct": position_pct,
        "reason": reason,
    }


def simulate_trade(
    plan: dict[str, Any],
    prices: pd.Series,
    *,
    equity: float,
    next_event_day: pd.Timestamp | None,
    cost: float = 0.002,
) -> dict[str, Any] | None:
    """Execute a paper trade on daily closes and return the trade record."""
    if not plan["should_trade"]:
        return None
    entry_day = plan["entry_day"]
    entry_price = plan["entry_price"]
    entry_idx = prices.index.get_loc(entry_day)
    max_hold_exit = entry_idx + int(plan["max_hold_days"])
    if next_event_day is not None:
        next_idx = prices.index.searchsorted(next_event_day, side="left")
        max_exit_idx = min(max_hold_exit, next_idx - 1, len(prices) - 1)
    else:
        max_exit_idx = min(max_hold_exit, len(prices) - 1)
    if max_exit_idx <= entry_idx:
        return {
            "executed": False,
            "reason": "no holding window before the next event",
            "entry_day": entry_day,
            "entry_price": entry_price,
        }

    exit_idx = max_exit_idx
    exit_price = float(prices.iloc[exit_idx])
    exit_reason = "horizon" if max_exit_idx == max_hold_exit else "next_event"
    for idx in range(entry_idx + 1, max_exit_idx + 1):
        close = float(prices.iloc[idx])
        if close <= plan["stop_price"]:
            exit_idx, exit_price, exit_reason = idx, close, "stop"
            break
        if close >= plan["target_price"]:
            exit_idx, exit_price, exit_reason = idx, close, "target"
            break

    trade_return = exit_price / entry_price - 1.0 - cost
    position_value = equity * float(plan["position_pct"])
    pnl = position_value * trade_return
    return {
        "executed": True,
        "direction": plan["direction"],
        "entry_day": entry_day,
        "entry_price": entry_price,
        "exit_day": prices.index[exit_idx],
        "exit_price": exit_price,
        "exit_reason": exit_reason,
        "holding_days": int(exit_idx - entry_idx),
        "position_value": position_value,
        "trade_return": trade_return,
        "pnl": pnl,
        "equity_before": equity,
        "equity_after": equity + pnl,
        "cost": cost,
    }


def buy_and_hold(
    prices: pd.Series, start_day: pd.Timestamp, end_day: pd.Timestamp
) -> float:
    start_idx = prices.index.searchsorted(start_day, side="left")
    end_idx = prices.index.searchsorted(end_day, side="right") - 1
    if start_idx >= len(prices) or end_idx < start_idx:
        return 0.0
    return float(prices.iloc[end_idx] / prices.iloc[start_idx] - 1.0)
