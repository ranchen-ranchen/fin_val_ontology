from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from finval.review.dashboard import build_review_dashboard
from finval.review.engine import (
    build_cards,
    build_distributions,
    event_reaction,
    run_review,
    summarize,
)
from finval.review.promotion import promote_card


def _frame(periods: int = 240) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    dates = pd.bdate_range("2022-01-03", periods=periods)
    market = rng.normal(0.0, 0.010, periods)
    sector = rng.normal(0.0, 0.012, periods)
    noise = rng.normal(0.0, 0.002, periods)
    stock = 0.8 * market + 0.4 * sector + noise
    stock[200] += 0.10
    volume = np.full(periods, 1000.0)
    volume[200:206] = 3000.0
    frame = pd.DataFrame(
        {
            "stock_ret": stock,
            "market_ret": market,
            "sector_ret": sector,
            "volume": volume,
        },
        index=dates,
    )
    frame["close_adj"] = (1.0 + frame["stock_ret"]).cumprod() * 100.0
    frame["market_close"] = (1.0 + frame["market_ret"]).cumprod() * 4000.0
    frame["sector_close"] = (1.0 + frame["sector_ret"]).cumprod() * 3000.0
    frame["volume_20"] = frame["volume"].rolling(20).mean().shift(1)
    return frame


def _event(reaction: str = "2022-10-10") -> dict:
    return {
        "event_id": "event:test:earnings:1",
        "event_type": "earnings",
        "direction": "positive",
        "title": "test earnings",
        "summary": "test",
        "announce_date": reaction,
        "reaction_date": reaction,
        "market_regime": "risk_on",
        "liquidity_bucket": "high_turnover",
        "fragile": False,
    }


def test_event_reaction_market_sector_and_volume():
    frame = _frame()
    event = _event(str(frame.index[200].date()))
    reaction = event_reaction(frame, event)
    assert reaction is not None
    car0 = reaction["horizons"]["0"]
    assert car0["raw"] > 0.07
    assert car0["ar_market"] > 0.07
    assert car0["ar_sector"] > 0.07
    assert "ar_adjusted" not in car0
    assert car0["volume_ratio"] == pytest.approx(3.0)
    assert reaction["horizons"]["5"]["volume_ratio"] == pytest.approx(3.0)
    assert reaction["benchmark_signs"]["ar_sector"] == "positive"
    assert reaction["fragile"] is False
    # Estimation window must end before the event.
    assert reaction["model"]["train_end"] < reaction["reaction_date"]


def test_summarize_is_descriptive_only():
    stats = summarize([-0.03, -0.01, 0.0, 0.02, 0.05])
    assert stats["n"] == 5
    assert stats["low_sample"] is False
    assert stats["positive_share"] == pytest.approx(0.4)
    assert stats["p50"] == pytest.approx(0.0)
    assert "median_ci90" not in stats
    small = summarize([0.01, 0.02])
    assert small["low_sample"] is True


def _reaction(index: int, car: float, volume_ratio: float = 2.0) -> dict:
    horizons = {
        str(h): {
            "raw": car,
            "ar_market": car,
            "ar_sector": car,
            "volume_ratio": volume_ratio,
            "truncated": False,
        }
        for h in (0, 1, 5, 20)
    }
    return {
        "event_id": f"event:{index}",
        "event_type": "earnings",
        "direction": "negative",
        "title": f"event {index}",
        "summary": "",
        "reaction_date": (
            pd.Timestamp("2024-01-01") + pd.DateOffset(months=index)
        ).strftime("%Y-%m-%d"),
        "market_regime": "risk_on" if index % 2 else "risk_off",
        "liquidity_bucket": "high_turnover" if index % 2 else "low_turnover",
        "horizons": horizons,
        "benchmark_signs": {
            "raw": "positive" if car > 0 else "negative",
            "ar_market": "positive" if car > 0 else "negative",
            "ar_sector": "positive" if car > 0 else "negative",
        },
        "fragile": False,
    }


def test_distributions_and_cards_have_logic_chain_and_counterexamples():
    reactions = [_reaction(i, -0.02, 2.0) for i in range(5)]
    reactions.append(_reaction(5, 0.03, 0.5))
    distributions = build_distributions(reactions)
    primary = next(
        row
        for row in distributions
        if row["event_type"] == "earnings" and row["direction"] == "negative"
    )
    assert primary["n"] == 6
    assert primary["low_sample"] is False
    assert primary["stats"]["price"]["5"]["n"] == 6
    assert primary["stats"]["volume"]["5"]["n"] == 6
    assert primary["stats"]["volume"]["5"]["median"] == pytest.approx(2.0)
    cards = build_cards("002594", reactions, distributions, [])
    assert len(cards) == 1
    card = cards[0]
    assert card["status"] == "documented"
    assert card["market_reaction"]["price"]["stats"]["n"] == 6
    assert card["market_reaction"]["volume"]["stats"]["median"] == pytest.approx(2.0)
    assert card["logic_chain"][0]["node"] == "event"
    assert card["logic_chain"][-1]["node"] == "market_reaction"
    assert card["assumptions"]
    assert card["mechanisms"][0]["role"] == "primary"
    assert card["counterexamples"]
    assert "hypothesis_test" not in card
    assert "multiple_testing" not in card
    assert "hypotheses" not in card
    assert card["promotion"]["eligible_for_human_approval"] is True


def test_low_sample_is_warning_not_significance_gate():
    reactions = [_reaction(i, -0.02, 2.0) for i in range(3)]
    distributions = build_distributions(reactions)
    cards = build_cards("002594", reactions, distributions, [])
    card = cards[0]
    assert card["condition"]["sample"]["low_sample"] is True
    assert card["status"] == "documented"
    assert any("低样本" in item for item in card["promotion"]["warnings"])
    assert "q_value" not in card


def _promotable_card(card_id: str = "card:test") -> dict:
    return {
        "card_id": card_id,
        "version": 1,
        "status": "documented",
        "event_type": "earnings",
        "direction": "negative",
        "condition": {"sample": {"n": 8, "low_sample": False}},
        "market_reaction": {
            "price": {"stats": {"n": 8, "median": -0.02}},
            "volume": {"stats": {"n": 8, "median": 1.5}},
            "observed_pattern": {"summary": "价格负向；成交量放大"},
        },
        "logic_chain": [
            {"step": 1, "node": "event", "statement": "event"},
            {"step": 2, "node": "information", "statement": "information"},
            {"step": 3, "node": "mechanism", "statement": "mechanism"},
            {"step": 4, "node": "market_reaction", "statement": "reaction"},
        ],
        "assumptions": [{"assumption_id": "A1", "statement": "test"}],
        "mechanisms": [{"mechanism_id": "M1", "role": "primary", "statement": "test"}],
        "counterexample_search": {"scope": "all", "found": 1},
        "counterexamples": [{"event_id": "e1"}],
        "promotion": {
            "eligible_for_human_approval": True,
            "blocking_reasons": [],
            "warnings": [],
            "human_approval_required": True,
            "auto_approved": False,
        },
    }


def test_card_promotion_requires_human_and_appends_version(tmp_path):
    review = tmp_path / "review"
    review.mkdir()
    (review / "cards.jsonl").write_text(
        json.dumps(_promotable_card()) + "\n", encoding="utf-8"
    )
    rejected = promote_card(
        review, "card:test", actor="reviewer", human_approval=False
    )
    assert rejected["decision"] == "rejected"
    approved = promote_card(
        review, "card:test", actor="reviewer", human_approval=True, reason="ok"
    )
    assert approved["decision"] == "approved"
    assert "q_value" not in approved
    assert "p_value" not in approved
    rows = [
        json.loads(line)
        for line in (review / "cards.jsonl").read_text().splitlines()
    ]
    assert len(rows) == 2
    assert rows[-1]["status"] == "approved"
    assert rows[-1]["version"] == 2
    assert rows[-1]["supersedes_version"] == 1
    assert (review / "card_promotions.jsonl").exists()


def test_review_dashboard_from_run_dir(tmp_path):
    run_dir = tmp_path / "review"
    run_dir.mkdir()
    (run_dir / "run.json").write_text(
        json.dumps(
            {
                "generated_at": "2026-12-11T00:00:00Z",
                "events": 1,
                "cards": 1,
                "factor_model": {"model_id": "test"},
                "notes": ["not a causal effect"],
            }
        ),
        encoding="utf-8",
    )
    reaction = _reaction(0, -0.02)
    (run_dir / "events.jsonl").write_text(
        json.dumps(reaction) + "\n", encoding="utf-8"
    )
    card = _promotable_card("card:test")
    card["claim"] = {
        "statement": "test claim",
        "causal_status": "candidate",
        "identification": "test",
    }
    card["market_reaction"].update(
        {
            "price_proxy": "market + industry adjusted",
            "volume_proxy": "volume / baseline",
            "price": {
                "stats": summarize([-0.02, -0.01, 0.01]),
                "regime_split": {},
                "liquidity_split": {},
            },
            "volume": {
                "stats": {**summarize([1.2, 1.5, 0.9]), "above_baseline_share": 2 / 3},
                "regime_split": {},
                "liquidity_split": {},
            },
            "observed_pattern": {"summary": "价格负向；成交量放大"},
        }
    )
    card["decision_guidance"] = {
        "usage": "case record",
        "human_review": "required",
        "invalidation": "counterexample",
    }
    card["lineage"] = {"event_ids": ["e1"], "cmb_ids": []}
    (run_dir / "cards.jsonl").write_text(
        json.dumps(card) + "\n", encoding="utf-8"
    )
    result = build_review_dashboard(run_dir, out=run_dir / "review_dashboard.html")
    html = Path(result["html"]).read_text(encoding="utf-8")
    assert "复盘 Agent" in html
    assert "逻辑链" in html
    assert "成交量反应" in html
    assert "反例" in html
    assert "card:test" in html
    assert "Benjamini" not in html
    assert "BH q" not in html
    assert "Walk-forward" not in html
    assert "__CARDS__" not in html


@pytest.mark.requires_extracted
def test_real_review_run(tmp_path):
    result = run_review("002594", out_dir=tmp_path / "review")
    assert result["summary"]["events"] == 51
    assert result["summary"]["cards"] >= 5
    assert result["summary"]["documented_cards"] == result["summary"]["cards"]
    assert "backtest" not in result["summary"]
    assert (tmp_path / "review" / "cards.jsonl").exists()
    cards = [
        json.loads(line)
        for line in (tmp_path / "review" / "cards.jsonl").read_text().splitlines()
    ]
    for card in cards:
        assert card["logic_chain"]
        assert card["assumptions"]
        assert card["mechanisms"]
        assert card["market_reaction"]["volume"]["stats"]["n"] > 0
