"""Benchmark indices and beta estimation for market-adjusted event reactions."""
from __future__ import annotations

import numpy as np
import pandas as pd

from finval.paths import DATA_DIR

MARKET_INDEX = "000300"
SECTOR_INDEX = "399417"


def load_index_prices(name: str = MARKET_INDEX) -> pd.Series:
    """Load a daily index close series from ``data/market/<name>_prices.csv``.

    The files are produced by ``python -m finval fetch-index``.
    """
    path = DATA_DIR / "market" / f"{name}_prices.csv"
    if not path.exists():
        raise FileNotFoundError(
            f"missing index file {path}; run "
            f"`python -m finval fetch-index --name {name}` first"
        )
    frame = pd.read_csv(path, parse_dates=["date"]).set_index("date").sort_index()
    return frame["close"].astype(float)


def estimate_beta(
    stock: pd.Series,
    benchmark: pd.Series,
    end_day: pd.Timestamp,
    *,
    window: int = 120,
    default: float = 1.0,
) -> float:
    """Trailing OLS beta of stock returns on benchmark returns.

    The window ends at ``end_day`` (inclusive) and never uses future prices.
    """
    stock_ret = stock.pct_change()
    bench_ret = benchmark.pct_change()
    joined = pd.concat(
        [stock_ret.rename("stock"), bench_ret.rename("bench")], axis=1, join="inner"
    ).dropna()
    joined = joined.loc[:end_day].tail(window)
    if len(joined) < 10:
        return default
    variance = float(joined["bench"].var())
    if variance <= 0:
        return default
    return float(joined["stock"].cov(joined["bench"]) / variance)


def index_return(
    benchmark: pd.Series, start_day: pd.Timestamp, end_day: pd.Timestamp
) -> float:
    start = benchmark.index.searchsorted(start_day, side="right") - 1
    end = benchmark.index.searchsorted(end_day, side="right") - 1
    if start < 0 or end < 0 or end < start:
        return 0.0
    return float(benchmark.iloc[end] / benchmark.iloc[start] - 1.0)
