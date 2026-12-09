from __future__ import annotations

import pytest

from finval.cli import build_parser

pytestmark = pytest.mark.requires_extracted


def test_as_of_respects_known_at(ontology_store):
    objects = ontology_store.as_of("2026-07-01T00:00:00Z")
    assert len(objects) > 5000
    assert "company:BYD" not in objects  # catalog snapshot is known later
    assert "metric:net_profit_parent_ttm:2026-06-30:v1" not in objects
    assert "metric:price_a:2026-06-30:v1" in objects


def test_ttm_function_and_no_lookahead(ontology_store):
    assert ontology_store.ttm("H1_2026", "net_profit_parent") == pytest.approx(29_433_897.0)
    assert ontology_store.ttm("FY2025", "net_profit_parent") == pytest.approx(32_619_022.0)
    assert ontology_store.ttm("H1_2026", "net_profit_parent", known_at="2026-07-01T00:00:00Z") is None


def test_metric_lineage(ontology_store):
    lineage = ontology_store.lineage("metric:pe_ttm_a:2026-06-30:v1")
    ids = {row["dependency_id"] for row in lineage}
    metric_ids = {item for item in ids if item.startswith("metric:")}
    fact_ids = {item for item in ids if item.startswith("fact:")}
    assert metric_ids == {
        "metric:market_cap_a:2026-06-30:v1",
        "metric:net_profit_parent_ttm:2026-06-30:v1",
        "metric:price_a:2026-06-30:v1",
        "metric:shares_total:2026-06-30:v1",
    }
    assert fact_ids == {
        "fact:fy2025_annual:is:net_profit_parent:FY2025:current",
        "fact:h1_2025:is:net_profit_parent:H1_2025:current",
        "fact:h1_2026:is:net_profit_parent:H1_2026:current",
    }
    assert max(row["depth"] for row in lineage) == 2


def test_event_impact(ontology_store):
    event = ontology_store.event_by_date("2026-08-29", "earnings")
    impact = ontology_store.event_impact(event["object_id"])
    assert len(impact["metrics"]) == 14
    assert impact["metrics"]["event_price_20d"]["value"] == pytest.approx(-11.1568, rel=1e-4)
    assert impact["metrics"]["event_mc_change_yi"]["value"] == pytest.approx(-375.6285, rel=1e-4)
    assert impact["metrics"]["event_price_effect_yi"]["value"] == pytest.approx(-375.6285, rel=1e-4)
    assert impact["metrics"]["event_price_20d"]["truncated"] is False


def test_as_of_hides_future_event_windows(ontology_store):
    metric_id = "metric:event_price_20d:2026-08-29:event:18b57aa0:v1"
    assert metric_id not in ontology_store.as_of("2026-09-01T00:00:00Z")
    assert metric_id in ontology_store.as_of("2026-10-01T00:00:00Z")


def test_event_impact_exposes_truncated_windows(ontology_store):
    event = ontology_store.event_by_date("2026-11-24")
    metric = ontology_store.event_impact(event["object_id"])["metrics"]["event_price_20d"]
    assert metric["truncated"] is True
    assert metric["window_end"] == "2026-12-01"


def test_valuation_lookup(ontology_store):
    row = ontology_store.valuation("security:002594.SZ", "scenario:base:v1", "2026-12-01")
    assert row is not None
    assert row["pe"] == pytest.approx(18.583199, rel=1e-6)
    assert row["pb"] == pytest.approx(2.609187, rel=1e-6)
    assert row["status"] == "draft"


def test_scenario_rollforward_matches_migrated_inputs(ontology_store):
    result = ontology_store.scenario_rollforward("scenario:base:v1", {})
    assert result["periods"]["FY2027E"]["net_profit_parent_yi"] == pytest.approx(373.554313, rel=1e-6)
    assert result["periods"]["FY2027E"]["eps"] == pytest.approx(4.097249, rel=1e-6)
    assert result["periods"]["FY2030E"]["net_profit_parent_yi"] == pytest.approx(501.834779, rel=1e-6)
    assert result["checks"]["max_balance_delta"] < 1e-5
    assert result["checks"]["max_cash_flow_delta"] < 1e-5


def test_acceptance_q3_volume_shock(ontology_store):
    result = ontology_store.acceptance("q3")
    fy2027 = result["periods"]["FY2027E"]
    fy2030 = result["periods"]["FY2030E"]
    assert fy2027["base_net_profit_parent_yi"] == pytest.approx(373.554313, rel=1e-6)
    assert fy2027["shock_net_profit_parent_yi"] == pytest.approx(349.823193, rel=1e-6)
    assert fy2027["delta_net_profit_parent_yi"] == pytest.approx(-23.731120, rel=1e-6)
    assert fy2027["delta_value_at_exit_pe"] == pytest.approx(-3.904345, rel=1e-6)
    assert fy2030["delta_net_profit_parent_yi"] == pytest.approx(-30.725316, rel=1e-6)
    assert result["shock_checks"]["max_balance_delta"] < 1e-5


def test_acceptance_q1_q2_q4(ontology_store):
    q1 = ontology_store.acceptance("q1")
    assert set(q1["metrics"]) == {
        "event_price_1d",
        "event_price_5d",
        "event_price_20d",
        "event_pe_jump_1d",
        "event_pe_jump_5d",
        "event_pe_jump_20d",
    }
    assert q1["metrics"]["event_pe_jump_20d"]["value"] == pytest.approx(-16.8475, rel=1e-4)

    q2 = ontology_store.acceptance("q2")
    assert len(q2["metrics"]) == 7
    assert q2["metrics"]["event_share_effect_yi"]["value"] == pytest.approx(0.0, abs=1e-6)

    q4 = ontology_store.acceptance("q4")
    assert q4["mechanical"] is True
    assert q4["metrics"]["event_price_1d"]["value"] == pytest.approx(-66.9377, rel=1e-4)
    assert q4["metrics"]["event_share_effect_yi"]["value"] == pytest.approx(6772.254351, rel=1e-6)


def test_acceptance_q5_is_explicitly_unavailable(ontology_store):
    q5 = ontology_store.acceptance("q5")
    assert q5["available"] is False
    assert "Assumption" in q5["reason"]


def test_cli_parser_exposes_ontology_query():
    args = build_parser().parse_args(["ontology-query", "--question", "q3"])
    assert args.command == "ontology-query"
    assert args.question == "q3"
    assert args.func.__name__ == "cmd_ontology_query"
