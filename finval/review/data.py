"""Point-in-time event and factor data for the review agent.

The frame intentionally contains only information observable at or before each
date.  Lagged style/liquidity covariates are shifted by one trading day; the
event model is estimated on a window ending ten days before the reaction day.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from finval.analysis.valuation_history import shares_on
from finval.paths import DATA_DIR
from finval.replay.benchmark import load_index_prices

MARKET_INDEX = "000300"
SECTOR_INDEX = "399417"
DEFAULT_EVENTS = DATA_DIR / "ontology" / "002594" / "events.jsonl"


def _read_price(path: Path, columns: list[str]) -> pd.DataFrame:
    frame = pd.read_csv(path, parse_dates=["date"]).set_index("date").sort_index()
    return frame[columns].astype(float)


def load_review_frame(
    company: str = "002594",
    *,
    market_index: str = MARKET_INDEX,
    sector_index: str = SECTOR_INDEX,
) -> pd.DataFrame:
    """Build a daily point-in-time frame for factor-adjusted event studies."""
    adjusted = _read_price(
        DATA_DIR / "market" / f"{company}_prices_adjusted.csv", ["close_adj"]
    )
    raw = _read_price(
        DATA_DIR / "market" / f"{company}_prices_unadjusted.csv",
        ["close", "turnover", "amount", "volume"],
    )
    market = load_index_prices(market_index).rename("market_close")
    sector = load_index_prices(sector_index).rename("sector_close")

    frame = adjusted.join(raw, how="inner").join(market, how="inner").join(
        sector, how="inner"
    )
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()
    frame["stock_ret"] = frame["close_adj"].pct_change()
    frame["market_ret"] = frame["market_close"].pct_change()
    frame["sector_ret"] = frame["sector_close"].pct_change()
    frame["turnover_20"] = frame["turnover"].rolling(20).mean().shift(1)
    frame["volume_20"] = frame["volume"].rolling(20).mean().shift(1)
    frame["vol_20"] = frame["stock_ret"].rolling(20).std().shift(1)
    frame["mom_60"] = frame["close_adj"].pct_change(60).shift(1)
    frame["market_mom_60"] = frame["market_close"].pct_change(60).shift(1)
    frame["market_vol_20"] = frame["market_ret"].rolling(20).std().shift(1)
    frame["shares"] = [float(shares_on(day)) for day in frame.index]
    frame["log_mcap"] = np.log(frame["close"] * frame["shares"])
    # Amihud illiquidity, scaled only for numerical stability.
    frame["amihud"] = frame["stock_ret"].abs() / frame["amount"].replace(0, np.nan)
    frame["amihud_20"] = frame["amihud"].rolling(20).mean().shift(1)
    frame["market_regime"] = np.where(
        frame["market_mom_60"].fillna(0.0) > 0, "risk_on", "risk_off"
    )
    frame["market_vol_regime"] = np.where(
        frame["market_vol_20"]
        >= frame["market_vol_20"].expanding(min_periods=60).median(),
        "high_vol",
        "low_vol",
    )
    return frame


def load_events(
    path: str | Path | None = None,
    *,
    frame: pd.DataFrame | None = None,
) -> list[dict[str, Any]]:
    """Load ontology events and attach point-in-time regime/liquidity buckets."""
    source = Path(path) if path else DEFAULT_EVENTS
    rows = [
        json.loads(line)
        for line in source.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    frame = frame if frame is not None else load_review_frame()
    by_reaction: dict[str, int] = {}
    for row in rows:
        reaction = row.get("market_reaction_date") or row.get("announce_date")
        by_reaction[str(reaction)] = by_reaction.get(str(reaction), 0) + 1

    events: list[dict[str, Any]] = []
    for row in rows:
        reaction_raw = row.get("market_reaction_date") or row.get("announce_date")
        if not reaction_raw:
            continue
        reaction = pd.Timestamp(str(reaction_raw))
        idx = int(frame.index.searchsorted(reaction, side="left"))
        if idx >= len(frame):
            continue
        reaction = frame.index[idx]
        row_frame = frame.iloc[idx]
        turnover = row_frame.get("turnover_20")
        trailing_median = frame["turnover_20"].iloc[:idx].median()
        if pd.isna(turnover) or pd.isna(trailing_median):
            liquidity = "unknown"
        elif turnover >= trailing_median:
            liquidity = "high_turnover"
        else:
            liquidity = "low_turnover"
        events.append(
            {
                "event_id": row["object_id"],
                "event_key": row.get("event_key"),
                "event_type": str(row.get("event_type") or "unknown"),
                "direction": str(row.get("direction") or "neutral"),
                "title": str(row.get("title") or ""),
                "summary": str(row.get("summary") or ""),
                "announce_date": str(row.get("announce_date") or ""),
                "reaction_date": reaction.strftime("%Y-%m-%d"),
                "source_url": row.get("source_url"),
                "status": row.get("status"),
                "properties": row.get("properties") or {},
                "market_regime": str(row_frame.get("market_regime") or "unknown"),
                "market_vol_regime": str(
                    row_frame.get("market_vol_regime") or "unknown"
                ),
                "liquidity_bucket": liquidity,
                "same_day_event_count": by_reaction.get(str(reaction_raw), 1),
                "pre_event_drift": None,
                "valid": True,
            }
        )

    # Pre-event drift over [-20, -1], used only as a condition/diagnostic.
    for event in events:
        idx = int(frame.index.searchsorted(pd.Timestamp(event["reaction_date"])))
        if idx < 21:
            continue
        stock = frame["close_adj"].iloc[idx - 1] / frame["close_adj"].iloc[idx - 21] - 1
        market = (
            frame["market_close"].iloc[idx - 1] / frame["market_close"].iloc[idx - 21]
            - 1
        )
        event["pre_event_drift"] = float(stock - market)
    events.sort(key=lambda row: (row["reaction_date"], row["event_id"]))
    return events
