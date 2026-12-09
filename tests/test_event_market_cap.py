from __future__ import annotations

import pytest

from finval.analysis.event_market_cap import build_event_market_cap
from finval.analysis.valuation_history import build_valuation_history

pytestmark = pytest.mark.requires_extracted


@pytest.fixture(scope="module")
def mc():
    hist = build_valuation_history("002594")
    return build_event_market_cap(hist)


def test_market_cap_bridge_identities(mc):
    events = mc["events"]
    assert (
        events["mc_change_yi"]
        - events["price_effect_yi"]
        - events["share_effect_yi"]
    ).abs().max() < 1e-6
    assert (
        events["mc_change_yi"]
        - events["fundamental_effect_yi"]
        - events["rerating_effect_yi"]
    ).abs().max() < 1e-6


def test_split_is_mechanical_market_cap(mc):
    split = mc["events"][mc["events"]["title"].str.contains("拆股")].iloc[0]
    assert abs(split["mc_change_pct"]) < 0.02
    assert split["price_effect_yi"] < -6000
    assert split["share_effect_yi"] > 6000
    assert abs(split["price_effect_yi"] + split["share_effect_yi"] - split["mc_change_yi"]) < 1e-6


def test_placement_completion_is_financing(mc):
    place = mc["events"][mc["events"]["title"].str.contains("配售完成")].iloc[0]
    assert place["mc_change_yi"] > 400
    assert place["share_effect_yi"] > 400
    assert place["price_effect_yi"] < 0


def test_event_market_cap_summary(mc):
    summary = mc["summary"]
    assert set(summary["type"]) == {"财报", "指引", "政策", "利率", "公告"}
    earn = summary[summary["type"] == "财报"].iloc[0]
    assert earn["median_abs_mc_yi"] == pytest.approx(220.6, rel=1e-3)
    assert len(mc["largest"]) == 12
    assert mc["findings"]
