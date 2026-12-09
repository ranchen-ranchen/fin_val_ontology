from __future__ import annotations

import pytest

from finval.analysis.valuation import build_valuation

pytestmark = pytest.mark.requires_extracted


@pytest.fixture(scope="module")
def val():
    return build_valuation("002594")


def test_prices_and_premium(val):
    assert val["prices"]["a"] == pytest.approx(76.14)
    assert val["prices"]["h_hkd"] == pytest.approx(59.25)
    assert val["prices"]["h_cny"] == pytest.approx(50.323, rel=1e-4)
    assert val["prices"]["premium"] == pytest.approx(0.513, rel=1e-3)


def test_multiples(val):
    m = val["multiples"]
    assert m.loc[0, "P/E TTM"] == pytest.approx(21.946, rel=1e-3)
    assert m.loc[0, "P/B（2026Q3）"] == pytest.approx(2.609, rel=1e-3)
    assert m.loc[1, "P/E TTM"] == pytest.approx(14.505, rel=1e-3)
    assert m.loc[1, "P/B（2026Q3）"] == pytest.approx(1.725, rel=1e-3)
    assert m.loc[2, "P/E TTM"] == pytest.approx(18.940, rel=1e-3)


def test_implied_roe(val):
    imp = val["implied"]
    assert imp.loc[0, "隐含ROE（COE 10%, g 3%）"] == pytest.approx(0.2126, rel=1e-3)
    assert imp.loc[1, "隐含ROE（COE 10%, g 3%）"] == pytest.approx(0.1508, rel=1e-3)


def test_terminal_pe_and_returns(val):
    assert val["implied_terminal_pe"]["A股（全部按A价）"] == pytest.approx(13.83, rel=1e-3)
    assert val["implied_terminal_pe"]["H股（全部按H价）"] == pytest.approx(9.14, rel=1e-3)
    er = val["expected_returns"]
    a12 = er[(er["口径"] == "A股（全部按A价）") & (er["退出P/E（2030E）"] == "12x")].iloc[0]
    assert a12["含股息年化回报"] == pytest.approx(-0.030, abs=0.002)


def test_scenarios(val):
    s = val["scenarios"]
    base30 = s[(s["情景"] == "基准") & (s["期间"] == "FY2030E")].iloc[0]
    assert base30["EPS（元）"] == pytest.approx(5.50, rel=1e-3)
    assert base30["15x"] == pytest.approx(82.56, rel=1e-3)
