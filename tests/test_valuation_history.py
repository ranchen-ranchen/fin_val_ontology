from __future__ import annotations

import pandas as pd
import pytest

from finval.analysis.valuation_history import (
    build_valuation_history,
    shares_on,
    ttm_np,
)
from finval.normalize.dataset import load_dataset

pytestmark = pytest.mark.requires_extracted


@pytest.fixture(scope="module")
def hist():
    return build_valuation_history("002594")


def test_share_schedule():
    assert shares_on("2022-01-01") == 2_911_142_855
    assert shares_on("2024-05-09") == 2_911_142_855
    assert shares_on("2024-05-10") == 2_909_265_855
    assert shares_on("2025-03-10") == 2_909_265_855
    assert shares_on("2025-03-11") == 3_039_065_855
    assert shares_on("2025-07-28") == 3_039_065_855
    assert shares_on("2025-07-29") == 9_117_197_565


def test_ttm_net_profit(ds):
    assert ttm_np(ds, "H1_2022") == pytest.approx(5_466_896.0)
    assert ttm_np(ds, "FY2023") == pytest.approx(30_040_811.0)
    assert ttm_np(ds, "9M_2026") == pytest.approx(31_630_827.0)


def test_semi_annual_table(hist):
    semi = hist["semi"]
    assert len(semi) == 10
    first = semi.iloc[0]
    cur = semi.iloc[-1]
    assert first["pe"] == pytest.approx(177.585, rel=1e-3)
    assert first["pb"] == pytest.approx(10.049, rel=1e-3)
    assert cur["pe"] == pytest.approx(22.013, rel=1e-3)
    assert cur["pb"] == pytest.approx(2.617, rel=1e-3)
    assert cur["ttm_np_yi"] == pytest.approx(316.308, rel=1e-3)
    assert hist["stats"]["pe_median"] == pytest.approx(24.314, rel=1e-3)


def test_event_counts_and_sources(hist):
    events = hist["events"]
    assert (events["type"] == "财报").sum() == 19
    assert (events["type"] == "指引").sum() == 8
    assert (events["type"] == "政策").sum() == 12
    assert (events["type"] == "利率").sum() == 8
    assert events["source"].astype(str).str.len().min() > 0
    assert events["pe_jump_1d"].notna().all()


def test_guidance_events_are_negative(hist):
    guide = hist["events"][hist["events"]["type"] == "指引"]
    assert (guide["pe_jump_1d"] < 0).all()
    assert guide["pe_jump_1d"].median() == pytest.approx(-0.1845, abs=0.005)


def test_split_is_mechanical(hist):
    split = hist["events"][hist["events"]["title"].str.contains("3倍拆股")].iloc[0]
    assert bool(split["mechanical"])
    assert split["eps_revision"] == pytest.approx(-2 / 3, abs=0.002)
    assert abs(split["pe_jump_1d"]) < 0.02


def test_rate_and_policy_are_smaller_than_earnings(hist):
    events = hist["events"]
    earn = events[(events["type"] == "财报") & (~events["mechanical"])]
    rate = events[events["type"] == "利率"]
    policy = events[events["type"] == "政策"]
    assert abs(rate["pe_jump_1d"].median()) < abs(earn["pe_jump_1d"].median())
    assert abs(policy["pe_jump_1d"].median()) < abs(earn["pe_jump_1d"].median())


def test_quarterly_table_covers_full_sample(hist):
    q = hist["quarterly"]
    assert q["period"].iloc[0] == "FY2021"
    assert q["period"].iloc[-1] == "9M_2026"
    assert len(q) == 20
