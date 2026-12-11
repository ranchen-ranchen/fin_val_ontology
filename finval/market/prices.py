"""Daily A-share price history for valuation multiples.

The financial statements provide the denominator; this module provides the
market price.  The unadjusted series is used for market cap (price x shares),
the forward-adjusted series only for return charts / half-over-half returns.
"""
from __future__ import annotations

import time
from datetime import date
from pathlib import Path

import pandas as pd
import requests

from finval.config import load_company
from finval.paths import ROOT

EASTMONEY = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
    "Referer": "https://quote.eastmoney.com/",
}


def _fetch(secid: str, start: str, end: str, fqt: str, retries: int = 5) -> pd.DataFrame:
    params = {
        "secid": secid,
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
        "klt": "101",
        "fqt": fqt,
        "beg": start.replace("-", ""),
        "end": end.replace("-", ""),
    }
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(EASTMONEY, params=params, headers=HEADERS, timeout=40)
            resp.raise_for_status()
            data = resp.json().get("data") or {}
            rows = []
            for raw in data.get("klines") or []:
                p = raw.split(",")
                rows.append(
                    {
                        "date": p[0],
                        "open": float(p[1]),
                        "close": float(p[2]),
                        "high": float(p[3]),
                        "low": float(p[4]),
                        "volume": float(p[5]),
                        "amount": float(p[6]),
                        "pct_chg": float(p[8]),
                        "turnover": float(p[10]),
                    }
                )
            if not rows:
                raise RuntimeError("empty price response")
            return pd.DataFrame(rows)
        except Exception as exc:  # noqa: BLE001 - network retry
            last = exc
            if attempt < retries:
                time.sleep(2.0 * attempt)
    raise RuntimeError(f"price download failed after {retries} attempts: {secid}") from last


def fetch_index_prices(
    name: str = "000300",
    secid: str = "1.000300",
    *,
    start: str = "2021-12-01",
    end: str | None = None,
    out_dir: Path | None = None,
) -> dict[str, str]:
    """Download a benchmark index daily history to ``data/market/<name>_prices.csv``."""
    end = end or date.today().isoformat()
    out = out_dir or (ROOT / "data" / "market")
    out.mkdir(parents=True, exist_ok=True)
    frame = _fetch(secid, start, end, "0")
    path = out / f"{name}_prices.csv"
    frame[["date", "close", "pct_chg"]].to_csv(path, index=False)
    return {
        "path": str(path),
        "rows": str(len(frame)),
        "start": str(frame["date"].iloc[0]),
        "end": str(frame["date"].iloc[-1]),
    }


def fetch_prices(
    code: str = "002594",
    *,
    start: str = "2021-12-01",
    end: str | None = None,
    out_dir: Path | None = None,
) -> dict[str, str]:
    cfg = load_company(code)
    secid = cfg.get("market_secid") or f"0.{code}"
    end = end or date.today().isoformat()
    out = out_dir or (ROOT / "data" / "market")
    out.mkdir(parents=True, exist_ok=True)
    raw = _fetch(secid, start, end, "0")
    adj = _fetch(secid, start, end, "1")
    raw_path = out / f"{code}_prices_unadjusted.csv"
    adj_path = out / f"{code}_prices_adjusted.csv"
    raw.to_csv(raw_path, index=False)
    adj[["date", "close"]].rename(columns={"close": "close_adj"}).to_csv(
        adj_path, index=False
    )
    return {
        "unadjusted": str(raw_path),
        "adjusted": str(adj_path),
        "rows": str(len(raw)),
        "start": str(raw["date"].iloc[0]),
        "end": str(raw["date"].iloc[-1]),
    }
