from __future__ import annotations

from pathlib import Path

import pytest

from finval.ontology.models import ASSERTION_TYPES
from finval.ontology.registry import _validate, load_metric_registry
from finval.paths import CONFIG_DIR


@pytest.fixture(scope="module")
def registry():
    return load_metric_registry()


def _valid_metric(**overrides):
    metric = {
        "key": "a",
        "label": "A",
        "unit": "亿元",
        "grain": "company_period",
        "assertion_type": "derived",
        "formula": "1",
        "source": "test",
    }
    metric.update(overrides)
    return metric


def _data(*metrics):
    return {"version": 1, "owner": "valuation", "status": "draft", "metrics": list(metrics)}


def _validate_data(data):
    return _validate(data, Path("test_registry.yaml"))


def test_registry_metadata(registry):
    assert registry.version == 2
    assert registry.owner == "valuation"
    assert registry.status == "draft"
    assert len(registry.metrics) == 38


def test_expected_valuation_metrics_are_registered(registry):
    expected = {
        "revenue_ttm",
        "net_profit_parent_ttm",
        "parent_equity",
        "shares_total",
        "price_a",
        "price_h_cny",
        "market_cap_a",
        "market_cap_blended",
        "eps_ttm",
        "bvps",
        "pe_ttm_a",
        "pe_ttm_h",
        "pb_a",
        "pb_h",
        "implied_roe_a",
        "ah_premium",
        "event_price_1d",
        "event_price_5d",
        "event_price_20d",
        "event_pe_jump_1d",
        "event_pe_jump_5d",
        "event_pe_jump_20d",
        "event_pb_jump_1d",
        "event_mc_change_yi",
        "event_mc_change_5d_yi",
        "event_mc_change_20d_yi",
        "scenario_revenue",
        "scenario_net_profit_parent",
        "scenario_eps",
        "scenario_value",
    }
    assert expected <= set(registry.metrics)


def test_all_definitions_have_required_fields_and_valid_values(registry):
    for key, metric in registry.metrics.items():
        assert metric.key == key
        assert metric.label
        assert metric.unit
        assert metric.grain
        assert metric.formula
        assert metric.source
        assert metric.assertion_type in ASSERTION_TYPES
        assert all(dep in registry.metrics for dep in metric.depends_on_metrics)
        assert key not in metric.depends_on_metrics


def test_topological_order_places_dependencies_first(registry):
    order = registry.topological_order()
    assert sorted(order) == registry.keys()
    position = {key: index for index, key in enumerate(order)}
    for key, metric in registry.metrics.items():
        for dependency in metric.depends_on_metrics:
            assert position[dependency] < position[key]


def test_registry_source_file_is_the_loader_default(registry):
    path = CONFIG_DIR / "ontology" / "metric_registry.yaml"
    assert path.exists()
    assert path.name == "metric_registry.yaml"
    assert registry.metrics["pe_ttm_a"].unit == "x"
    assert registry.metrics["price_a"].unit == "元"


def test_rejects_duplicate_metric_keys():
    with pytest.raises(ValueError, match="duplicate metric key"):
        _validate_data(_data(_valid_metric(), _valid_metric()))


def test_rejects_unknown_dependency():
    with pytest.raises(ValueError, match="unknown metric dependencies"):
        _validate_data(_data(_valid_metric(depends_on_metrics=["missing"])))


def test_rejects_dependency_cycle():
    with pytest.raises(ValueError, match="cycle"):
        _validate_data(
            _data(
                _valid_metric(key="a", depends_on_metrics=["b"]),
                _valid_metric(key="b", depends_on_metrics=["a"]),
            )
        )


def test_rejects_self_dependency():
    with pytest.raises(ValueError, match="depends on itself"):
        _validate_data(_data(_valid_metric(depends_on_metrics=["a"])))


def test_rejects_invalid_assertion_type():
    with pytest.raises(ValueError, match="invalid assertion_type"):
        _validate_data(_data(_valid_metric(assertion_type="audited")))


def test_rejects_invalid_metric_key():
    with pytest.raises(ValueError, match="invalid metric key"):
        _validate_data(_data(_valid_metric(key="PE-TTM")))


def test_rejects_invalid_registry_status():
    data = _data(_valid_metric())
    data["status"] = "published"
    with pytest.raises(ValueError, match="invalid registry status"):
        _validate_data(data)


def test_rejects_missing_required_field():
    metric = _valid_metric()
    metric.pop("formula")
    with pytest.raises(ValueError, match="missing formula"):
        _validate_data(_data(metric))


def test_rejects_empty_metric_list():
    with pytest.raises(ValueError, match="non-empty list"):
        _validate_data(_data())
