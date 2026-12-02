from __future__ import annotations

import pytest

from finval.model.forecast import forecast_scenario, forecast_tables


@pytest.mark.parametrize("scenario", ["base", "bear", "bull"])
def test_scenario_balances_and_cash_flows(ds, scenario):
    result = forecast_scenario(ds, scenario)
    tables = forecast_tables(result, ds)
    for _, row in tables["checks"].iterrows():
        assert abs(row["balance_delta"]) < 1.0
        assert abs(row["cash_flow_delta"]) < 1.0
    for _, row in tables["cf"].iterrows():
        total = (
            row["operating_cash_flow"]
            + row["investing_cash_flow"]
            + row["financing_cash_flow"]
            + row["fx_effect_on_cash"]
        )
        assert abs(total - row["net_change_in_cash"]) < 1.0
        assert abs(row["cash_begin"] + row["net_change_in_cash"] - row["cash_end"]) < 1.0


def test_base_2026_anchor(ds):
    tables = forecast_tables(forecast_scenario(ds, "base"), ds)
    fy26 = tables["is"].set_index("period").loc["FY2026E"]
    # 9M actual revenue 5,663.0亿元 plus Q4E; sanity range rather than a precise
    # target so scenario calibration can evolve.
    assert 780_000_000 < fy26["revenue"] < 850_000_000
    assert 25_000_000 < fy26["net_profit_parent"] < 45_000_000


def test_base_terminal_year_positive(ds):
    tables = forecast_tables(forecast_scenario(ds, "base"), ds)
    fy30 = tables["is"].set_index("period").loc["FY2030E"]
    assert fy30["revenue"] > 0
    assert fy30["net_profit_parent"] > 0
    assert fy30["gross_margin"] > 0.15


def test_bear_worse_than_base(ds):
    base = forecast_tables(forecast_scenario(ds, "base"), ds)["is"].set_index("period")
    bear = forecast_tables(forecast_scenario(ds, "bear"), ds)["is"].set_index("period")
    assert bear.loc["FY2030E", "net_profit_parent"] < base.loc["FY2030E", "net_profit_parent"]
