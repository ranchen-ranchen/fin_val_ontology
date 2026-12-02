from __future__ import annotations

import json

import pytest

from finval.agent.overrides import (
    load_driver_registry,
    load_override_file,
    resolve_overrides,
)
from finval.model.forecast import load_scenario


@pytest.fixture()
def base_config():
    return load_scenario("base")


def test_nested_overrides_deep_merge_without_mutation(base_config):
    original = base_config["years"]["2027"]["volume_growth"]
    merged, applied = resolve_overrides(
        base_config, {"years": {"2027": {"volume_growth": -0.01}}}
    )
    assert merged["years"]["2027"]["volume_growth"] == -0.01
    assert base_config["years"]["2027"]["volume_growth"] == original
    assert merged["years"]["2027"]["auto_gross_margin"] == base_config["years"]["2027"]["auto_gross_margin"]
    assert applied == [{"mode": "nested", "paths": ["years"]}]


def test_nested_override_normalizes_yaml_integer_years(base_config):
    merged, _ = resolve_overrides(
        base_config, {"years": {2027: {"volume_growth": -0.01}}}
    )
    assert merged["years"]["2027"]["volume_growth"] == -0.01
    assert 2027 not in merged["years"]


def test_flat_percentage_override_uses_percentage_points(base_config):
    merged, applied = resolve_overrides(
        base_config,
        [{"metric": "volume_growth", "period": "FY2027E", "value": -1}],
    )
    assert merged["years"]["2027"]["volume_growth"] == pytest.approx(-0.01)
    assert applied[0]["metric_key"] == "driver_volume_growth"
    assert applied[0]["unit"] == "%"
    assert applied[0]["applied_value"] == pytest.approx(-0.01)


def test_flat_override_accepts_driver_prefix_and_year(base_config):
    merged, applied = resolve_overrides(
        base_config,
        [{"driver": "driver_volume_growth", "period": "2027", "value": 5}],
    )
    assert merged["years"]["2027"]["volume_growth"] == pytest.approx(0.05)
    assert applied[0]["period"] == "2027"


def test_flat_override_days_are_not_divided(base_config):
    merged, applied = resolve_overrides(
        base_config,
        [{"metric": "dio", "period": "FY2028E", "value": 100}],
    )
    assert merged["years"]["2028"]["dio"] == 100
    assert applied[0]["unit"] == "天"
    assert applied[0]["applied_value"] == 100


def test_wrapper_overrides_list(base_config):
    merged, applied = resolve_overrides(
        base_config,
        {"overrides": [{"metric": "volume_growth", "period": "FY2027E", "value": 4}]},
    )
    assert merged["years"]["2027"]["volume_growth"] == pytest.approx(0.04)
    assert applied[0]["mode"] == "flat"


def test_unknown_driver_and_period_are_rejected(base_config):
    with pytest.raises(ValueError):
        resolve_overrides(
            base_config,
            [{"metric": "not_a_driver", "period": "FY2027E", "value": 1}],
        )
    with pytest.raises(ValueError):
        resolve_overrides(
            base_config,
            [{"metric": "volume_growth", "period": "H1_2027", "value": 1}],
        )
    with pytest.raises(KeyError):
        resolve_overrides(
            base_config,
            [{"metric": "volume_growth", "period": "FY2031E", "value": 1}],
        )


def test_driver_registry_has_expected_units():
    registry = load_driver_registry()
    assert len(registry) == 28
    assert registry["driver_volume_growth"]["unit"] == "%"
    assert registry["driver_dio"]["unit"] == "天"
    assert registry["driver_investment_income"]["unit"] == "亿元"


def test_load_override_file_json_and_yaml(tmp_path):
    json_path = tmp_path / "overrides.json"
    json_path.write_text(
        json.dumps([{"metric": "volume_growth", "period": "FY2027E", "value": -1}]),
        encoding="utf-8",
    )
    assert load_override_file(json_path)[0]["value"] == -1

    yaml_path = tmp_path / "overrides.yaml"
    yaml_path.write_text(
        'years:\n  "2027":\n    volume_growth: -0.01\n', encoding="utf-8"
    )
    assert load_override_file(yaml_path)["years"]["2027"]["volume_growth"] == -0.01
