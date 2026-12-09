from __future__ import annotations

from collections import Counter

import pytest

from finval.ontology.mapping import (
    COMPANY_ID,
    SECURITY_A,
    SECURITY_H,
    SEGMENT_AUTO,
    SEGMENT_ELECTRONICS,
)
from finval.ontology.models import LINK_ENDPOINTS
from finval.ontology.registry import load_metric_registry

pytestmark = pytest.mark.requires_extracted


def _metric_index(bundle):
    return {
        (row["metric_key"], row["as_of"], row.get("scope") or ""): row
        for row in bundle.typed["metric_value"]
    }


def _event_scope(bundle, date: str, event_type: str | None = None) -> str:
    event = next(
        row
        for row in bundle.typed["event"]
        if row["announce_date"] == date
        and (event_type is None or row["event_type"] == event_type)
    )
    return f"event:{event['event_key']}"


def _object_index(bundle):
    return {obj["object_id"]: obj for obj in bundle.objects}


def test_bundle_parity_passes(ontology_bundle):
    assert ontology_bundle.parity["passed"], [
        check for check in ontology_bundle.parity["checks"] if not check["passed"]
    ]
    assert len(ontology_bundle.parity["checks"]) >= 25


def test_object_and_link_counts(ontology_bundle):
    assert ontology_bundle.counts["objects_by_type"] == {
        "Assumption": 378,
        "Company": 1,
        "Event": 51,
        "Fact": 4513,
        "Filing": 43,
        "Metric": 1289,
        "Scenario": 3,
        "Security": 2,
        "Segment": 2,
        "Valuation": 3,
    }
    assert ontology_bundle.counts["links_by_type"] == {
        "AFFECTS": 102,
        "ASSUMES": 378,
        "DERIVED_FROM": 1368,
        "HAS_IMPACT": 714,
        "HAS_SECURITY": 2,
        "HAS_SEGMENT": 2,
        "SOURCED_FROM": 4513,
        "TARGETS": 378,
        "USES": 27,
    }
    assert ontology_bundle.counts["typed"]["fact"] == 4513
    assert ontology_bundle.counts["typed"]["event"] == 51
    assert ontology_bundle.counts["typed"]["assumption"] == 378


def test_core_objects(ontology_bundle):
    objects = _object_index(ontology_bundle)
    assert objects[COMPANY_ID]["object_type"] == "Company"
    assert objects[SECURITY_A]["properties"]["share_class"] == "A"
    assert objects[SECURITY_H]["properties"]["share_class"] == "H"
    assert objects[SEGMENT_AUTO]["properties"]["segment_key"] == "auto"
    assert objects[SEGMENT_ELECTRONICS]["properties"]["segment_key"] == "electronics"


def test_ids_and_links_are_unique_and_typed(ontology_bundle):
    object_ids = [obj["object_id"] for obj in ontology_bundle.objects]
    assert len(object_ids) == len(set(object_ids))
    link_keys = [
        (link["from_object_id"], link["link_type"], link["to_object_id"], link["version"])
        for link in ontology_bundle.links
    ]
    assert len(link_keys) == len(set(link_keys))
    object_types = {obj["object_id"]: obj["object_type"] for obj in ontology_bundle.objects}
    for link in ontology_bundle.links:
        assert link["from_object_id"] != link["to_object_id"]
        allowed_from, allowed_to = LINK_ENDPOINTS[link["link_type"]]
        assert object_types[link["from_object_id"]] in allowed_from
        assert object_types[link["to_object_id"]] in allowed_to


def test_fact_citations_and_unit_conversion(ontology_bundle):
    facts = ontology_bundle.typed["fact"]
    assert len(facts) == 4513
    assert all(fact["source_page"] and fact["source_page"] > 0 for fact in facts)
    assert all(fact["source_label"] for fact in facts)
    assert all(len(fact["properties"]["pdf_sha256"]) == 64 for fact in facts)
    worst = max(
        abs(fact["value"] * fact["unit_multiplier"] - fact["properties"]["value_kyuan"])
        for fact in facts
    )
    assert worst <= 1e-6
    units = Counter(fact["unit"] for fact in facts)
    assert units == {"元": 2315, "千元": 2198}
    assert Counter(fact["column_role"] for fact in facts) == {"current": 2263, "prior": 2250}


def test_filing_type_mapping(ontology_bundle):
    filings = ontology_bundle.typed["filing"]
    assert Counter(row["doc_type"] for row in filings) == {
        "annual": 4,
        "semi_annual": 5,
        "q1": 5,
        "q3": 5,
        "monthly": 24,
    }
    assert all(len(row["sha256"] or "") == 64 for row in filings)
    assert all(row["source_url"] for row in filings)


def test_bitemporal_known_at_for_financial_metrics(ontology_bundle):
    objects = _object_index(ontology_bundle)
    assert objects["metric:net_profit_parent_ttm:2026-06-30:v1"]["known_at"] == "2026-08-29T00:00:00Z"
    assert objects["metric:pe_ttm_a:2026-06-30:v1"]["known_at"] == "2026-08-29T00:00:00Z"
    assert objects["metric:net_profit_parent_ttm:2025-12-31:v1"]["known_at"] == "2026-03-28T00:00:00Z"
    assert objects["metric:price_a:2026-06-30:v1"]["known_at"] == "2026-06-30T00:00:00Z"
    assert objects["metric:net_profit_parent_ttm:2026-12-01:v1"]["known_at"] == "2026-12-01T00:00:00Z"


def test_metric_values_and_units(ontology_bundle):
    index = _metric_index(ontology_bundle)
    event_scope = _event_scope(ontology_bundle, "2022-04-19")
    assert index[("implied_roe_a", "2026-12-01", "")]["value"] == pytest.approx(21.264310, rel=1e-5)
    assert index[("pe_ttm_a", "2026-12-01", "")]["value"] == pytest.approx(21.946420, rel=1e-5)
    assert index[("pb_a", "2026-12-01", "")]["value"] == pytest.approx(2.609187, rel=1e-5)
    assert index[("event_price_1d", "2022-04-19", event_scope)]["value"] == pytest.approx(-1.2579, rel=1e-4)
    assert index[("event_price_5d", "2022-04-19", event_scope)]["value"] == pytest.approx(-4.0227, rel=1e-4)
    assert index[("event_price_20d", "2022-04-19", event_scope)]["value"] == pytest.approx(20.5587, rel=1e-4)
    assert index[("event_pe_jump_1d", "2022-04-19", event_scope)]["value"] == pytest.approx(-16.6568, rel=1e-4)
    assert index[("event_pe_jump_20d", "2022-04-19", event_scope)]["value"] == pytest.approx(1.7575, rel=1e-4)
    assert index[("event_mc_change_5d_yi", "2022-04-19", event_scope)]["value"] == pytest.approx(-286.7476, rel=1e-5)
    assert index[("event_mc_change_20d_yi", "2022-04-19", event_scope)]["value"] == pytest.approx(1465.4693, rel=1e-5)
    assert index[("event_pb_jump_1d", "2022-04-19", event_scope)]["value"] == pytest.approx(-1.2579, rel=1e-4)
    assert index[("market_cap_a", "2026-12-01", "")]["value"] == pytest.approx(6941.834, rel=1e-5)
    assert index[("shares_total", "2026-12-01", "")]["unit"] == "亿股"
    assert index[("shares_total", "2026-12-01", "")]["value"] == pytest.approx(91.17197565, rel=1e-9)


def test_metric_definitions_match_registries(ontology_bundle):
    from finval.ontology.mapping import DRIVER_REGISTRY_PATH

    registry = load_metric_registry()
    driver_registry = load_metric_registry(DRIVER_REGISTRY_PATH)
    assert len(ontology_bundle.metric_definitions) == 66
    assert {row["metric_key"] for row in ontology_bundle.metric_definitions} == (
        set(registry.keys()) | set(driver_registry.keys())
    )
    assert len(driver_registry.metrics) == 28
    assert all(row["status"] == "draft" for row in ontology_bundle.metric_definitions)
    assert all(row["definition_version"] == 1 for row in ontology_bundle.metric_definitions)


def test_scenario_drivers_are_assumptions(ontology_bundle):
    rows = [
        row
        for row in ontology_bundle.typed["assumption"]
        if row["scenario_id"] == "scenario:base:v1"
        and row["metric_key"] == "driver_auto_gross_margin"
        and row["period"] == "FY2027E"
    ]
    assert len(rows) == 1
    row = rows[0]
    assert row["value"] == pytest.approx(21.5)
    assert row["unit"] == "%"
    assert row["method"] == "model"
    assert row["supersedes_id"] is None
    objects = _object_index(ontology_bundle)
    assert objects[row["target_object_id"]]["object_type"] == "Metric"
    assert objects[row["target_object_id"]]["properties"]["scenario_driver"] is True
    scenario_links = [
        link
        for link in ontology_bundle.links
        if link["from_object_id"] == "scenario:base:v1"
        and link["link_type"] == "ASSUMES"
    ]
    target_links = [
        link
        for link in ontology_bundle.links
        if link["from_object_id"] == row["object_id"]
        and link["link_type"] == "TARGETS"
    ]
    assert len(scenario_links) == 126
    assert len(target_links) == 1


def test_events_are_typed_and_sourced(ontology_bundle):
    events = ontology_bundle.typed["event"]
    assert Counter(row["event_type"] for row in events) == {
        "earnings": 19,
        "guidance": 8,
        "policy": 12,
        "rate": 8,
        "corporate": 4,
    }
    assert all(row["source_url"] for row in events)
    assert sum(1 for row in events if row["source_filing_id"]) == 19
    assert sum(1 for row in events if row["mechanical"]) == 1


def test_event_metric_links_cover_all_events(ontology_bundle):
    event_ids = {row["object_id"] for row in ontology_bundle.typed["event"]}
    impact_counts = Counter(
        link["from_object_id"]
        for link in ontology_bundle.links
        if link["link_type"] == "HAS_IMPACT"
    )
    assert set(impact_counts) == event_ids
    assert set(impact_counts.values()) == {14}


def test_scenario_outputs_are_scoped_metrics(ontology_bundle):
    index = _metric_index(ontology_bundle)
    row = index[("scenario_eps", "2030-12-31", "scenario:base:v1")]
    assert row["value"] == pytest.approx(5.504266, rel=1e-6)
    assert row["inputs"]["scenario_name"] == "base"
    assert row["period"] == "FY2030E"
    rows = [
        item
        for item in ontology_bundle.typed["metric_value"]
        if item["metric_key"].startswith("scenario_")
    ]
    assert len(rows) == 24
    scopes = {item["scope"] for item in rows}
    assert scopes == {
        "scenario:base:v1",
        "scenario:bear:v1",
        "scenario:bull:v1",
    }
    assert len({item["object_id"] for item in rows}) == len(rows)


def test_event_metrics_are_scoped_by_event(ontology_bundle):
    rows = [
        item
        for item in ontology_bundle.typed["metric_value"]
        if item["metric_key"] == "event_price_1d"
        and item["as_of"] == "2026-08-29"
    ]
    assert len(rows) == 1
    assert rows[0]["scope"] == "event:18b57aa0"
    assert rows[0]["object_id"] == (
        "metric:event_price_1d:2026-08-29:event:18b57aa0:v1"
    )


def test_acceptance_q2_h1_2026_event_windows(ontology_bundle):
    index = _metric_index(ontology_bundle)
    events = [
        row
        for row in ontology_bundle.typed["event"]
        if row["announce_date"] == "2026-08-29" and row["event_type"] == "earnings"
    ]
    assert len(events) == 1
    event_scope = f"event:{events[0]['event_key']}"
    expected = {
        "event_price_1d": -4.4627,
        "event_price_5d": -6.2933,
        "event_price_20d": -11.1568,
        "event_pe_jump_1d": -10.5821,
        "event_pe_jump_5d": -12.2955,
        "event_pe_jump_20d": -16.8475,
        "event_mc_change_yi": -375.62854,
        "event_mc_change_5d_yi": -529.709179,
        "event_mc_change_20d_yi": -939.071349,
    }
    for key, value in expected.items():
        assert index[(key, "2026-08-29", event_scope)]["value"] == pytest.approx(value, rel=1e-4)


def test_event_window_metrics_become_known_at_window_end(ontology_bundle):
    objects = _object_index(ontology_bundle)
    assert (
        objects["metric:event_price_1d:2026-08-29:event:18b57aa0:v1"]["known_at"]
        == "2026-08-31T00:00:00Z"
    )
    assert (
        objects["metric:event_price_5d:2026-08-29:event:18b57aa0:v1"]["known_at"]
        == "2026-09-07T00:00:00Z"
    )
    assert (
        objects["metric:event_price_20d:2026-08-29:event:18b57aa0:v1"]["known_at"]
        == "2026-09-29T00:00:00Z"
    )


def test_truncated_event_windows_are_marked(ontology_bundle):
    events = [
        row
        for row in ontology_bundle.typed["event"]
        if row["announce_date"] == "2026-11-24"
    ]
    assert len(events) == 1
    assert events[0]["properties"]["truncated_20d"] is True
    index = _metric_index(ontology_bundle)
    metric = index[
        ("event_price_20d", "2026-11-24", f"event:{events[0]['event_key']}")
    ]
    assert metric["inputs"]["truncated"] is True
    assert metric["inputs"]["window_end"] == "2026-12-01"
    metric_id = metric["object_id"]
    impact_link = next(
        link
        for link in ontology_bundle.links
        if link["link_type"] == "HAS_IMPACT" and link["to_object_id"] == metric_id
    )
    assert impact_link["properties"]["truncated"] is True
    assert impact_link["known_at"] == "2026-12-01T00:00:00Z"


def test_acceptance_q4_split_is_mechanical(ontology_bundle):
    index = _metric_index(ontology_bundle)
    split = [
        row
        for row in ontology_bundle.typed["event"]
        if row["announce_date"] == "2025-07-29" and row["mechanical"]
    ]
    assert len(split) == 1
    event_scope = f"event:{split[0]['event_key']}"
    assert index[("event_price_1d", "2025-07-29", event_scope)]["value"] == pytest.approx(-66.9377, rel=1e-4)
    assert index[("event_share_effect_yi", "2025-07-29", event_scope)]["value"] == pytest.approx(6772.254351, rel=1e-6)
    assert index[("event_pe_jump_1d", "2025-07-29", event_scope)]["value"] == pytest.approx(-0.8131, rel=1e-3)


def test_scenarios_and_valuations(ontology_bundle):
    scenarios = {row["name"]: row for row in ontology_bundle.typed["scenario"]}
    assert set(scenarios) == {"base", "bear", "bull"}
    assert all(row["status"] == "approved" for row in scenarios.values())
    assert all(row["approved_by"] == "system:migration" for row in scenarios.values())
    assert scenarios["base"]["drivers"]["q4_2026"]["auto_gross_margin"] == pytest.approx(0.215)
    assert set(scenarios["base"]["drivers"]["years"]) == {"2027", "2028", "2029", "2030"}

    valuations = {row["scenario_id"]: row for row in ontology_bundle.typed["valuation"]}
    assert set(valuations) == {
        "scenario:base:v1",
        "scenario:bear:v1",
        "scenario:bull:v1",
    }
    base = valuations["scenario:base:v1"]
    assert base["status"] == "draft"
    assert base["pe"] == pytest.approx(18.583199, rel=1e-6)
    assert base["implied_roe"] == pytest.approx(0.212643, rel=1e-5)
    assert base["expected_return"] == pytest.approx(0.020456, rel=1e-4)
    assert base["inputs"]["periods"]["FY2030E"]["eps"] == pytest.approx(5.504266, rel=1e-6)


def test_records_match_schema_columns(ontology_bundle):
    expected = {
        "company": {"object_id", "version", "legal_name", "industry", "reporting_currency", "fiscal_year_end", "status"},
        "security": {"object_id", "version", "company_id", "ticker", "exchange", "currency", "share_class", "listed_date", "status"},
        "segment": {"object_id", "version", "company_id", "segment_key", "name", "segment_type"},
        "filing": {"object_id", "version", "company_id", "doc_id", "doc_type", "period", "announce_date", "title", "source_url", "sha256", "file_path", "unit", "page_count", "supersedes_id"},
        "fact": {"object_id", "version", "filing_id", "statement", "account_key", "account_label", "period", "column_role", "value", "unit", "unit_multiplier", "source_page", "source_label", "assertion_type", "supersedes_id", "properties"},
        "metric_value": {"object_id", "version", "metric_key", "definition_version", "as_of", "period", "scope", "value", "unit", "assertion_type", "inputs", "formula_hash", "computed_at", "supersedes_id"},
        "event": {"object_id", "version", "company_id", "event_key", "event_type", "announce_date", "effective_date", "market_reaction_date", "title", "source_url", "source_filing_id", "status", "mechanical", "direction", "summary", "properties"},
        "scenario": {"object_id", "version", "company_id", "name", "scenario_version", "status", "as_of", "owner", "currency", "drivers", "approved_by", "approved_at", "supersedes_id"},
        "valuation": {"object_id", "version", "security_id", "scenario_id", "as_of", "price", "shares", "market_cap", "pe", "pb", "implied_roe", "expected_return", "status", "published_at", "inputs", "supersedes_id"},
        "assumption": {"object_id", "version", "scenario_id", "target_object_id", "metric_key", "metric_definition_version", "period", "value", "unit", "method", "confidence", "owner", "rationale", "supersedes_id"},
    }
    for table, columns in expected.items():
        assert ontology_bundle.typed[table], table
        for row in ontology_bundle.typed[table]:
            assert columns <= set(row), (table, columns - set(row))
    definition_columns = {
        "metric_key", "definition_version", "label", "unit", "grain",
        "assertion_type", "formula", "depends_on_metrics", "inputs",
        "source", "description", "status", "effective_from",
    }
    for row in ontology_bundle.metric_definitions:
        assert definition_columns <= set(row)
    object_columns = {
        "object_id", "object_type", "version", "display_name", "properties",
        "valid_from", "valid_to", "known_at", "recorded_at", "recorded_by",
        "supersedes_version", "change_reason", "created_at", "created_by",
    }
    for row in ontology_bundle.objects:
        assert object_columns <= set(row)
    link_columns = {
        "from_object_id", "link_type", "to_object_id", "properties", "source_id",
        "confidence", "valid_from", "valid_to", "known_at", "recorded_at",
        "recorded_by", "version",
    }
    for row in ontology_bundle.links:
        assert link_columns <= set(row)


def test_sources_are_hashed(ontology_bundle):
    expected = {
        "config/ontology/metric_registry.yaml",
        "config/events/002594_events.yaml",
        "config/scenarios/base.yaml",
        "data/catalog/002594_filings.json",
        "data/extracted/002594/facts.csv",
        "data/market/002594_quote.json",
        "docs/ontology/schema.sql",
    }
    assert expected <= set(ontology_bundle.sources)
    assert all(len(value) == 64 for value in ontology_bundle.sources.values())
