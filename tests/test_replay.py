"""Tests for the monthly sales MVP replay."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from finval.paths import DATA_DIR
from finval.replay.benchmark import estimate_beta
from finval.replay.data import MonthlyEvent, ReportSnapshot, load_monthly_events
from finval.replay.events import (
    assess_abnormal_reaction,
    classify_event,
    event_impact,
)
from finval.replay.trading import simulate_trade

INDEX_READY = all(
    (DATA_DIR / "market" / f"{name}_prices.csv").exists()
    for name in ("000300", "399417")
)

def _event(**overrides) -> MonthlyEvent:
    values = dict(
        period="2025-02",
        title="2025年2月产销快报",
        announce_date=pd.Timestamp("2025-03-03"),
        event_day=pd.Timestamp("2025-03-04"),
        actual_sales=300_000.0,
        prior_year_sales=200_000.0,
        yoy=0.50,
        expected_sales=250_000.0,
        surprise=0.20,
    )
    values.update(overrides)
    return MonthlyEvent(**values)


def _report() -> ReportSnapshot:
    return ReportSnapshot(
        period="FY2024",
        announce_date=pd.Timestamp("2025-03-25"),
        ttm_revenue_yi=7_000.0,
        ttm_np_yi=400.0,
        parent_equity_yi=1_800.0,
        pe_ttm=15.0,
        pb=2.0,
        np_per_vehicle_kyuan=10.0,
        annual_period="FY2024",
        annual_np_yi=400.0,
        annual_volume=4_000_000.0,
    )


def test_event_impact_math() -> None:
    impact = event_impact(
        _event(), _report(), persistence_months=3, exit_pe=12.0
    )
    assert impact["surprise_units"] == pytest.approx(50_000.0)
    assert impact["delta_np_yi"] == pytest.approx(15.0)
    assert impact["delta_value_yi"] == pytest.approx(180.0)


def test_estimate_beta() -> None:
    import numpy as np

    rng = np.random.default_rng(0)
    dates = pd.date_range("2024-01-01", periods=220, freq="B")
    market_ret = pd.Series(rng.normal(0, 0.01, len(dates)), index=dates)
    market = (1.0 + market_ret).cumprod() * 100.0
    stock = (1.0 + 1.5 * market_ret).cumprod() * 100.0
    beta = estimate_beta(stock, market, market.index[-1], window=120)
    assert beta == pytest.approx(1.5, rel=1e-6)


def test_assess_abnormal_reaction() -> None:
    result = assess_abnormal_reaction(
        stock_return=0.02,
        market_return=0.01,
        sector_return=0.015,
        beta_market=1.2,
        beta_sector=1.0,
        pre_market_cap_yi=1000.0,
        delta_value_yi=20.0,
    )
    assert result["abnormal_market"] == pytest.approx(0.008)
    assert result["abnormal_sector"] == pytest.approx(0.005)
    assert result["actual_abnormal_mc_yi"] == pytest.approx(8.0)
    assert result["ratio"] == pytest.approx(0.4)


def test_classify_event() -> None:
    assert classify_event(surprise=0.05, ratio=0.3)[0] == "under_reaction_positive"
    assert classify_event(surprise=-0.05, ratio=0.3)[0] == "under_reaction_negative"
    assert classify_event(surprise=0.05, ratio=-0.3)[0] == "sign_mismatch"
    assert classify_event(surprise=0.001, ratio=0.3)[0] == "noise"
    assert classify_event(surprise=0.05, ratio=1.5)[0] == "over_reaction"
    assert classify_event(
        surprise=0.05, ratio=0.3, confidence="ambiguous"
    )[0] == "ambiguous"
    assert classify_event(
        surprise=0.05, ratio=0.3, confidence="wide_range"
    )[0] == "low_confidence"


def test_simulate_trade_stop() -> None:
    prices = pd.Series(
        [100.0, 95.0, 90.0, 91.0],
        index=pd.to_datetime(
            ["2025-03-04", "2025-03-05", "2025-03-06", "2025-03-07"]
        ),
    )
    plan = {
        "should_trade": True,
        "direction": "long",
        "entry_day": prices.index[0],
        "entry_price": 100.0,
        "stop_price": 92.0,
        "target_price": 112.0,
        "max_hold_days": 20,
        "position_pct": 0.10,
    }
    trade = simulate_trade(plan, prices, equity=100.0, next_event_day=None, cost=0.0)
    assert trade is not None
    assert trade["exit_reason"] == "stop"
    assert trade["exit_price"] == 90.0
    assert trade["trade_return"] == pytest.approx(-0.10)
    assert trade["pnl"] == pytest.approx(-1.0)


def test_simulate_trade_target() -> None:
    prices = pd.Series(
        [100.0, 105.0, 115.0],
        index=pd.to_datetime(["2025-03-04", "2025-03-05", "2025-03-06"]),
    )
    plan = {
        "should_trade": True,
        "direction": "long",
        "entry_day": prices.index[0],
        "entry_price": 100.0,
        "stop_price": 92.0,
        "target_price": 112.0,
        "max_hold_days": 20,
        "position_pct": 0.10,
    }
    trade = simulate_trade(plan, prices, equity=100.0, next_event_day=None, cost=0.0)
    assert trade is not None
    assert trade["exit_reason"] == "target"
    assert trade["trade_return"] == pytest.approx(0.15)


@pytest.mark.requires_extracted
def test_expectation_range_and_confidence() -> None:
    events = load_monthly_events(start="2025-02", end="2025-06")
    assert events
    for event in events:
        assert event.expected_low is not None
        assert event.expected_high is not None
        assert event.expected_low <= event.expected_sales <= event.expected_high
        assert event.confidence in {"normal", "ambiguous", "wide_range"}
    march = next(event for event in events if event.period == "2025-03")
    assert march.confidence == "ambiguous"


@pytest.mark.requires_extracted
@pytest.mark.skipif(not INDEX_READY, reason="benchmark index data missing")
def test_replay_end_to_end(tmp_path: Path) -> None:
    from finval.replay import run_mvp_replay

    result = run_mvp_replay(
        start="2025-02", end="2026-10", out=tmp_path
    )
    run_dir = Path(result["run_dir"])
    for name in (
        "events.csv",
        "trades.csv",
        "reasoning.jsonl",
        "summary.json",
        "REPORT.md",
        "equity_curve.csv",
    ):
        assert (run_dir / name).exists(), name
    assert result["summary"]["metrics"]["events"] > 0
    reasoning = (run_dir / "reasoning.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(reasoning) == result["summary"]["metrics"]["events"]
