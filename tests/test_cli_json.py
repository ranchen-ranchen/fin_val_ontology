from __future__ import annotations

import json

import pytest

from finval.cli import build_parser, main

pytestmark = pytest.mark.requires_extracted


def test_parser_exposes_json_and_overrides_flags():
    args = build_parser().parse_args(
        ["forecast", "--json", "--overrides", "overrides.json"]
    )
    assert args.json is True
    assert args.overrides == "overrides.json"
    assert build_parser().parse_args(["analyze", "--json"]).json is True
    assert build_parser().parse_args(["valuation", "--json"]).json is True
    assert build_parser().parse_args(["valuation-history", "--json"]).json is True


def test_analyze_json(capsys):
    assert main(["analyze", "--company", "002594", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["company"] == "002594"
    assert len(payload["metrics"]) == 8
    assert payload["diagnostics"]


def test_forecast_json_with_flat_overrides(tmp_path, capsys):
    overrides = tmp_path / "overrides.json"
    overrides.write_text(
        json.dumps([{"metric": "volume_growth", "period": "FY2027E", "value": -1}]),
        encoding="utf-8",
    )
    assert (
        main(
            [
                "forecast",
                "--company",
                "002594",
                "--scenario",
                "base",
                "--overrides",
                str(overrides),
                "--json",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["overrides_applied"][0]["applied_value"] == -0.01
    rows = {row["period"]: row for row in payload["tables"]["is"]}
    assert rows["FY2027E"]["net_profit_parent"] == pytest.approx(
        34_982_319.26194, rel=1e-9
    )
    assert abs(payload["tables"]["checks"][-1]["balance_delta"]) < 1e-5


def test_valuation_and_history_json(capsys):
    assert main(["valuation", "--company", "002594", "--json"]) == 0
    valuation = json.loads(capsys.readouterr().out)
    assert len(valuation["valuation"]["multiples"]) == 3
    assert valuation["valuation"]["findings"]

    assert main(["valuation-history", "--company", "002594", "--json"]) == 0
    history = json.loads(capsys.readouterr().out)
    assert len(history["valuation_history"]["semi"]) == 10
    assert len(history["valuation_history"]["events"]) == 51
