"""Tests for the replay decision-chain HTML visualization."""
from __future__ import annotations

import json
import re
from pathlib import Path

from finval.replay.visualize import build_replay_visual


def _record(*, traded: bool = True) -> dict:
    return {
        "as_of": "2025-03-04",
        "company": "002594",
        "event_type": "monthly",
        "event": {
            "period": "2025-02",
            "title": "2025年2月产销快报",
            "announce_date": "2025-03-03",
            "actual_sales": 322846.0,
            "expected_sales": 186439.0,
            "expected_low": 184630.0,
            "expected_high": 188248.0,
            "confidence": "normal",
            "confidence_reason": "actual outside expectation range",
            "surprise": 0.7316,
            "pdf_page": 1,
        },
        "framework": {
            "latest_report": "9M_2024",
            "latest_report_date": "2024-10-31",
            "ttm_np_yi": 339.1,
            "pe_ttm": 30.9,
            "pb": 6.74,
        },
        "consensus": {
            "price": 360.21,
            "shares": 2909265855.0,
            "market_cap_yi": 10479.5,
            "pe_ttm": 30.9,
            "pb": 6.74,
            "implied_roe": 0.50,
            "implied_np_2030_yi": {"12x": 873.3},
        },
        "impact": {
            "delta_np_yi": 41.19,
            "exit_pe": 12.0,
            "delta_value_yi": 494.23,
        },
        "reaction": {
            "pre_price": 118.39,
            "reaction_price": 113.26,
            "actual_delta_mc_yi": -454.09,
            "actual_abnormal_mc_yi": -444.65,
            "ratio": -0.92,
            "raw_ratio": -0.93,
            "stock_return": -0.0433,
            "market_return": -0.0010,
            "abnormal_market": -0.0424,
            "abnormal_sector": -0.0301,
        },
        "assessment": {
            "label": "sign_mismatch",
            "reason": "market moved against the surprise direction",
        },
        "decision": {
            "trade": traded,
            "reason": "positive volume surprise under-reacted" if traded else "signal not actionable",
            "entry_day": "2025-03-05",
            "entry_price": 116.3,
        },
        "trade": (
            {
                "executed": True,
                "direction": "long",
                "entry_day": "2025-03-05",
                "entry_price": 116.3,
                "exit_day": "2025-03-20",
                "exit_price": 120.0,
                "exit_reason": "target",
                "holding_days": 11,
                "position_value": 10.0,
                "trade_return": 0.0318,
                "pnl": 0.318,
                "equity_before": 100.0,
                "equity_after": 100.318,
            }
            if traded
            else None
        ),
        "postmortem": {
            "outcome": "win" if traded else "no_trade",
            "attribution": "signal_worked" if traded else "no_trade",
            "lessons": "test",
        },
    }


def _write_run(root: Path, *, traded: bool = True) -> Path:
    run = root / ("trade_run" if traded else "no_trade_run")
    run.mkdir(parents=True)
    summary = {
        "run_id": run.name,
        "company": "002594",
        "event_type": "monthly",
        "start": "2025-02",
        "end": "2025-02",
        "assumptions": {
            "persistence_months": 3,
            "exit_pe": 12.0,
            "min_surprise": 0.01,
            "max_ratio": 0.70,
            "position_pct": 0.10,
            "stop_pct": 0.08,
            "target_pct": 0.12,
            "max_hold_days": 20,
            "cost": 0.002,
        },
        "metrics": {
            "events": 1,
            "signals": 1 if traded else 0,
            "trades": 1 if traded else 0,
            "wins": 1 if traded else 0,
            "losses": 0,
            "hit_rate": 1.0 if traded else 0.0,
            "total_return": 0.00318 if traded else 0.0,
            "benchmark_return": -0.01,
            "excess_return": 0.01318 if traded else 0.01,
            "max_drawdown": -0.01,
            "exposure": 0.5 if traded else 0.0,
            "avg_abs_surprise": 0.7316,
        },
    }
    (run / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False), encoding="utf-8"
    )
    (run / "reasoning.jsonl").write_text(
        json.dumps(_record(traded=traded), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return run


def _charts(page: str) -> dict:
    match = re.search(r"const CHARTS = (\{.*?\});\nconst CONFIG", page, re.S)
    assert match, "embedded chart JSON not found"
    return json.loads(match.group(1))


def test_visualization_contains_flow_charts_and_table(tmp_path: Path) -> None:
    run = _write_run(tmp_path)
    result = build_replay_visual(run)
    page = Path(result["path"]).read_text(encoding="utf-8")
    assert result["events"] == 1
    assert result["trades"] == 1
    assert "交易事件全链路" in page
    assert "从事件到结果" in page
    assert page.count('<tr data-group=') == 1
    charts = _charts(page)
    for mode in ("light", "dark"):
        for chart in ("chart-events", "chart-consensus", "chart-gap", "chart-trade"):
            assert chart in charts[mode]
    for token in (
        "__BODY__",
        "__CHARTS_LIGHT__",
        "__CHARTS_DARK__",
        "__PLOTLYJS__",
        "__TITLE__",
    ):
        assert token not in page


def test_visualization_handles_no_trade(tmp_path: Path) -> None:
    run = _write_run(tmp_path, traded=False)
    result = build_replay_visual(run)
    page = Path(result["path"]).read_text(encoding="utf-8")
    assert result["trades"] == 0
    assert "没有触发交易" in page
    charts = _charts(page)
    assert "chart-trade" not in charts["light"]
