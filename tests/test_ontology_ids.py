from __future__ import annotations

import re

from finval.ontology.ids import (
    assumption_id,
    company_id,
    event_id,
    fact_id,
    filing_id,
    metric_id,
    scenario_id,
    security_id,
    segment_id,
    valuation_id,
)
from finval.ontology.models import OBJECT_TYPES


def test_company_and_security_ids():
    assert company_id("BYD") == "company:BYD"
    assert company_id("BYD") == company_id("byd")
    assert security_id("002594.sz") == "security:002594.SZ"
    assert security_id("01211.HK") == "security:01211.HK"


def test_segment_ids_are_ascii_or_hashed():
    assert segment_id("BYD", "auto") == "segment:BYD:auto"
    assert segment_id("company:BYD", "auto") == "segment:BYD:auto"
    chinese = segment_id("BYD", "汽车")
    assert chinese.startswith("segment:BYD:")
    assert re.fullmatch(r"segment:BYD:[0-9a-f]{8}", chinese)
    assert chinese != segment_id("BYD", "电子")


def test_filing_and_fact_ids():
    assert filing_id("fy2025_annual") == "filing:fy2025_annual"
    assert filing_id("filing:fy2025_annual") == "filing:fy2025_annual"
    assert (
        fact_id("filing:fy2025_annual", "income_statement", "revenue", "FY2025", "current")
        == "fact:fy2025_annual:income_statement:revenue:FY2025:current"
    )
    # A restatement is a different Filing, therefore a different Fact ID.
    assert (
        fact_id("filing:fy2024_annual_restated", "income_statement", "revenue", "FY2024", "current")
        != fact_id("filing:fy2024_annual", "income_statement", "revenue", "FY2024", "current")
    )


def test_metric_and_event_ids():
    assert metric_id("pe_ttm_a", "2026-09-30") == "metric:pe_ttm_a:2026-09-30:v1"
    assert metric_id("pe_ttm_a", "2026-09-30", 2) == "metric:pe_ttm_a:2026-09-30:v2"
    assert (
        metric_id("event_price_1d", "2026-08-29", scope="event:abc123")
        == "metric:event_price_1d:2026-08-29:event:abc123:v1"
    )
    assert (
        metric_id("scenario_eps", "2030-12-31", scope="scenario:base:v1")
        == "metric:scenario_eps:2030-12-31:scenario:base:v1:v1"
    )
    assert (
        event_id("2026-08-29", "earnings", "H1 2026")
        == "event:2026-08-29:earnings:h1-2026"
    )


def test_chinese_event_titles_use_stable_short_hash():
    first = event_id("2026-08-29", "earnings", "2026年半年度报告")
    second = event_id("2026-08-29", "earnings", "2026年半年度报告")
    other = event_id("2026-08-29", "earnings", "2026年第三季度报告")
    assert first == second
    assert re.fullmatch(r"event:2026-08-29:earnings:[0-9a-f]{8}", first)
    assert first != other


def test_scenario_assumption_and_valuation_ids():
    assert scenario_id("Base Case") == "scenario:base-case:v1"
    assert scenario_id("Base Case", 3) == "scenario:base-case:v3"
    assert (
        assumption_id(
            "scenario:base:v1",
            "segment:BYD:auto",
            "auto_gross_margin",
            "FY2027",
        )
        == "assumption:base:v1:segment:BYD:auto:auto_gross_margin:FY2027"
    )
    assert (
        valuation_id("security:002594.SZ", "scenario:base:v1", "2026-09-30")
        == "valuation:002594.SZ:base:v1:2026-09-30"
    )


def test_every_object_type_has_a_prefix_in_the_id_helpers():
    prefixes = {meta["id_prefix"] for meta in OBJECT_TYPES.values()}
    assert prefixes == {
        "company",
        "security",
        "segment",
        "filing",
        "fact",
        "metric",
        "event",
        "scenario",
        "assumption",
        "valuation",
    }
    samples = {
        "company": company_id(),
        "security": security_id("002594.SZ"),
        "segment": segment_id("BYD", "auto"),
        "filing": filing_id("fy2025_annual"),
        "fact": fact_id("filing:fy2025_annual", "bs", "cash", "FY2025", "current"),
        "metric": metric_id("price_a", "2026-09-30"),
        "event": event_id("2026-08-29", "earnings", "H1 2026"),
        "scenario": scenario_id("base"),
        "assumption": assumption_id("scenario:base:v1", "segment:BYD:auto", "asp", "FY2027"),
        "valuation": valuation_id("security:002594.SZ", "scenario:base:v1", "2026-09-30"),
    }
    for prefix, sample in samples.items():
        assert sample.startswith(prefix + ":")
