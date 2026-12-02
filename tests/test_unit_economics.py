from __future__ import annotations

import pytest

from finval.analysis.unit_economics import (
    plant_payback,
    revenue_bridge,
    segment_bridge,
    unit_economics_table,
)


@pytest.fixture(scope="module")
def unit(ds):
    return unit_economics_table(ds).set_index("period")


def test_per_vehicle_fy2025(unit):
    assert unit.loc["FY2025", "auto_revenue_per_vehicle"] == pytest.approx(140.935286, rel=1e-6)
    assert unit.loc["FY2025", "auto_gp_per_vehicle"] == pytest.approx(28.872253, rel=1e-6)
    assert unit.loc["FY2025", "auto_pbt_per_vehicle"] == pytest.approx(6.174412, rel=1e-5)


def test_h1_2026_per_vehicle(unit):
    assert unit.loc["H1_2026", "auto_revenue_per_vehicle"] == pytest.approx(152.247544, rel=1e-6)
    assert unit.loc["H1_2026", "auto_gp_per_vehicle"] == pytest.approx(33.993745, rel=1e-6)
    assert unit.loc["H1_2026", "volume"] == 1_808_511


def test_h1_revenue_bridge(ds):
    bridge = revenue_bridge(ds, "H1_2026", "H1_2025")
    assert bridge["volume_effect"] == pytest.approx(-47_567_945.82, rel=1e-5)
    assert bridge["price_mix_effect"] == pytest.approx(20_403_032.82, rel=1e-5)
    assert bridge["volume_effect"] + bridge["price_mix_effect"] == pytest.approx(
        bridge["revenue_change"], abs=1.0
    )


def test_segment_bridge(ds):
    bridge = segment_bridge(ds, "FY2025")
    assert bridge["auto_pbt"] + bridge["electronics_pbt"] + bridge["unallocated_pbt"] == pytest.approx(
        bridge["consolidated_pbt"], abs=1.0
    )


def test_plant_payback(ds):
    plant = plant_payback(ds)
    assert plant["capex_per_unit_capacity"] == pytest.approx(29.64096, rel=1e-4)
    assert plant["payback_cash_profit"] == pytest.approx(2.0087, rel=1e-3)
