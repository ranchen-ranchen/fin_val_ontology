"""Tests for earnings and guidance event loading and replay."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from finval.paths import DATA_DIR, RAW_DIR
from finval.replay.fundamental import (
    FundamentalEvent,
    fundamental_impact,
    load_earnings_events,
    load_guidance_events,
    parse_guidance_pdf,
)

INDEX_READY = all(
    (DATA_DIR / "market" / f"{name}_prices.csv").exists()
    for name in ("000300", "399417")
)


def test_fundamental_impact() -> None:
    event = FundamentalEvent(
        period="Q1_2025",
        title="test",
        event_type="earnings",
        announce_date=pd.Timestamp("2025-04-26"),
        event_day=pd.Timestamp("2025-04-28"),
        actual_np_yi=100.0,
        expected_np_yi=90.0,
    )
    impact = fundamental_impact(event, exit_pe=12.0)
    assert impact["delta_np_yi"] == pytest.approx(10.0)
    assert impact["delta_value_yi"] == pytest.approx(120.0)


@pytest.mark.requires_raw
def test_parse_guidance_pdf() -> None:
    path = RAW_DIR / "002594" / "forecast" / "002594_2022_q1_forecast.pdf"
    parsed = parse_guidance_pdf(path)
    assert parsed is not None
    assert parsed["period"] == "Q1_2022"
    assert parsed["low"] == pytest.approx(6.5)
    assert parsed["high"] == pytest.approx(9.5)
    assert parsed["announce_date"] == pd.Timestamp("2022-04-18")


@pytest.mark.requires_raw
@pytest.mark.requires_extracted
def test_load_guidance_events() -> None:
    events = load_guidance_events(start="2022-01", end="2026-10")
    assert len(events) >= 7
    q1_2025 = next(event for event in events if event.period == "Q1_2025")
    assert q1_2025.confidence == "normal"
    assert q1_2025.surprise == pytest.approx(0.655, abs=0.01)


@pytest.mark.requires_extracted
def test_load_earnings_events() -> None:
    events = load_earnings_events(start="2022-01", end="2026-10")
    assert len(events) >= 18
    q1_2022 = next(event for event in events if event.period == "Q1_2022")
    assert q1_2022.confidence == "guidance"
    assert q1_2022.surprise == pytest.approx(0.011, abs=0.005)
    nine_2026 = next(event for event in events if event.period == "9M_2026")
    assert nine_2026.confidence == "normal"


@pytest.mark.requires_extracted
@pytest.mark.skipif(not INDEX_READY, reason="benchmark index data missing")
def test_fundamental_replay_end_to_end(tmp_path: Path) -> None:
    from finval.replay.fundamental_runner import run_fundamental_replay

    result = run_fundamental_replay(
        "002594",
        "earnings",
        start="2025-01",
        end="2026-10",
        out=tmp_path,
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
