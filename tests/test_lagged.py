from __future__ import annotations

import copy

import pytest

from finval.analysis.lagged import build_lagged_analysis, items_table
from finval.extract.lagged_notes import load_lagged_notes

pytestmark = pytest.mark.requires_extracted


@pytest.fixture(scope="module")
def lagged():
    return build_lagged_analysis("002594")


def test_key_amounts(lagged):
    items = {row["key"]: row for row in lagged["items"]}
    assert items["cip"]["amount"] == 79_180_613
    assert items["inventory"]["amount"] == 221_577_509
    assert items["contract_liabilities"]["amount"] == 92_946_398
    assert items["capital_commitments"]["amount"] == 35_335_193
    assert items["debt_1y"]["amount"] == 43_315_983
    assert items["endorsed_notes"]["amount"] == 107_037_477


def test_cip_pipeline(lagged):
    cip = lagged["cip"]
    assert cip["remaining_budget"] == pytest.approx(76_953_275.03, rel=1e-6)
    assert cip["conversion_ratio"] == pytest.approx(0.484404, rel=1e-4)
    assert cip["q3_total"] == 79_180_613
    assert lagged["ratios"]["cip_da_10y"] == pytest.approx(7_918_061.3, rel=1e-5)


def test_days_and_liquidity(lagged):
    r = lagged["ratios"]
    assert r["dio"] == pytest.approx(131.094, rel=1e-4)
    assert r["cl_days"] == pytest.approx(44.807, rel=1e-3)
    assert r["liquidity_coverage_q3"] == pytest.approx(1.65582, rel=1e-4)
    assert r["liquidity_coverage_fy2025"] == pytest.approx(2.82214, rel=1e-4)
    assert r["warranty_to_revenue_h1"] == pytest.approx(0.052726, rel=1e-3)


def test_items_table_contains_directions(lagged):
    df = items_table(lagged)
    assert "现金已投入，未转固/未生产" in set(df["方向"])
    assert "现金已收到，收入未确认" in set(df["方向"])
    assert any("订单 backlog" in f["title"] for f in lagged["findings"])


def test_missing_note_details_degrade_to_na(monkeypatch):
    notes = copy.deepcopy(load_lagged_notes("002594"))
    notes["filings"]["h1_2026"]["notes"]["long_term_prepaid"] = {
        "error": "missing pdf"
    }
    notes["filings"]["h1_2026"]["notes"]["deferred_income"] = {
        "error": "missing pdf"
    }
    monkeypatch.setattr(
        "finval.analysis.lagged.extract_lagged_notes", lambda code: notes
    )
    result = build_lagged_analysis("002594")
    assert result["ratios"]["lt_prepaid_years"] is None
    items = {row["key"]: row for row in result["items"]}
    assert "n/a" in items["long_term_prepaid"]["timing"]
    assert "n/a" in items["deferred_income"]["timing"]
