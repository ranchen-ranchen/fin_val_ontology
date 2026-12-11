"""Tests for the conditional market-implied expectations analysis."""
from __future__ import annotations

import pytest

from finval.analysis.implied_expectations import (
    _discount_fcf,
    build_implied_expectations,
)

pytestmark = pytest.mark.requires_extracted


@pytest.fixture(scope="module")
def result() -> dict:
    return build_implied_expectations()


def test_implied_profit_identity(result: dict) -> None:
    for market in result["markets"].values():
        for row in market["implied_profit"]:
            assert row["implied_np_yi"] == pytest.approx(
                market["market_cap_yi"] / row["exit_pe"]
            )
            assert row["implied_eps"] == pytest.approx(
                market["price"] / row["exit_pe"]
            )


def test_scenario_weights_sum_to_one(result: dict) -> None:
    for market in result["markets"].values():
        for row in market["scenario_mix"]:
            total = row["bear"] + row["base"] + row["bull"]
            assert total == pytest.approx(1.0)
            assert min(row["bear"], row["base"], row["bull"]) >= -1e-12


def test_implied_roe_formula(result: dict) -> None:
    g = result["assumptions"]["perpetual_growth"]
    for market in result["markets"].values():
        pb = market["pb"]
        for key, value in market["implied_roe"].items():
            coe = int(key.removeprefix("coe_")) / 100.0
            assert value == pytest.approx(g + pb * (coe - g))


def test_reverse_dcf_reproduces_enterprise_value(result: dict) -> None:
    fcf = [row["fcf_yi"] for row in result["fcf_path"]]
    assumptions = result["assumptions"]
    for market in result["markets"].values():
        dcf = market["reverse_dcf"]
        scaled = [cash * dcf["fcf_scale"] for cash in fcf]
        ev = _discount_fcf(
            scaled, assumptions["wacc"], assumptions["terminal_growth"]
        )
        assert ev == pytest.approx(market["ev_yi"], rel=1e-4)


def test_cli_json(capsys: pytest.CaptureFixture[str]) -> None:
    import json

    from finval.cli import main

    assert main(["implied-expectations", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["company"] == "002594"
    assert "A股（全部按A价）" in payload["markets"]
