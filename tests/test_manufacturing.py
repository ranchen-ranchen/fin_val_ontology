from __future__ import annotations

import pytest

from finval.analysis.manufacturing import build_manufacturing_analysis

pytestmark = pytest.mark.requires_extracted


@pytest.fixture(scope="module")
def man():
    return build_manufacturing_analysis("002594")


def test_volume_table(man):
    v = man["volumes"]
    row = v[v["period"] == "2026年1-10月"].iloc[0]
    assert row["production_wan"] == pytest.approx(362.7050, rel=1e-4)
    assert row["sales_wan"] == pytest.approx(362.1744, rel=1e-4)
    assert row["gap_wan"] == pytest.approx(0.5306, abs=0.01)
    assert row["sales_yoy"] == pytest.approx(-0.0216, abs=1e-4)
    assert row["export_wan"] == pytest.approx(151.3154, rel=1e-3)
    assert row["export_share"] == pytest.approx(0.4178, abs=0.001)


def test_inventory_table(man):
    inv = man["inventory"]
    q3 = inv[inv["period"] == "2026Q3"].iloc[0]
    h1 = inv[inv["period"] == "2026H1"].iloc[0]
    assert q3["inventory_yi"] == pytest.approx(2215.775, rel=1e-3)
    assert q3["dio"] == pytest.approx(131.094, rel=1e-3)
    assert h1["finished_goods_yi"] == pytest.approx(1077.028, rel=1e-3)
    assert h1["provision_yi"] == pytest.approx(50.528, rel=1e-3)


def test_segment_table(man):
    seg = man["segments"]
    row = seg[seg["period"] == "2026H1"].iloc[0]
    assert row["auto_gm"] == pytest.approx(0.2233, rel=1e-3)
    assert row["electronics_gm"] == pytest.approx(0.0504, rel=1e-3)
    assert row["consolidated_gm"] == pytest.approx(0.188473, rel=1e-3)
    assert row["auto_revenue_per_vehicle_wan"] == pytest.approx(15.225, rel=1e-3)


def test_capex_and_roe(man):
    capex = man["capex"]
    row = capex[capex["period"] == "2026Q1-3"].iloc[0]
    assert row["capex_yi"] == pytest.approx(873.79, rel=1e-3)
    assert row["fcf_yi"] == pytest.approx(-329.09, rel=1e-3)
    assert row["roic_ex_cash"] == pytest.approx(0.08146, rel=1e-3)
    roe = man["roe"]
    last = roe.iloc[-1]
    assert last["roe"] == pytest.approx(0.116625, rel=1e-3)
    assert man["findings"]
