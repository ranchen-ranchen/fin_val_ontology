from __future__ import annotations

import re
from pathlib import Path

from finval.ontology.models import LINK_TYPES, OBJECT_TYPES
from finval.paths import ROOT

SCHEMA = ROOT / "docs" / "ontology" / "schema.sql"


def _sql() -> str:
    return SCHEMA.read_text(encoding="utf-8")


def test_schema_file_exists_and_declares_version():
    sql = _sql()
    assert "schema_version" in sql
    assert "0.5.0" in sql
    assert sql.count("$$") % 2 == 0


def test_all_object_types_are_seeded():
    sql = _sql()
    for object_type in OBJECT_TYPES:
        assert f"('{object_type}'," in sql
    assert sql.count("create table") == 31


def test_all_link_types_are_seeded_and_as_of_is_a_property():
    sql = _sql()
    for link_type in LINK_TYPES:
        assert f"('{link_type}'," in sql
    assert "'AS_OF'," in sql
    assert re.search(
        r"\('AS_OF',\s+'\{Valuation\}',\s+'\{Date\}',\s+'N:1',\s+false,",
        sql,
    )


def test_core_tables_and_read_models_exist():
    sql = _sql()
    for table in (
        "ontology_object",
        "ontology_object_version",
        "ontology_link",
        "company",
        "security",
        "segment",
        "filing",
        "fact",
        "metric_definition",
        "metric_value",
        "event",
        "scenario",
        "assumption",
        "valuation",
        "ontology_action_log",
        "framework_snapshot",
        "consensus_snapshot",
        "event_assessment",
        "trade_record",
        "replay_action_log",
        "document",
        "research_role",
        "research_session",
        "cognitive_block",
        "research_view",
        "conflict",
        "consumption_record",
        "research_action_log",
    ):
        assert f"create table {table} (" in sql
    for view in (
        "v_object_current",
        "v_fact_detail",
        "v_metric_latest",
        "v_event_impact",
        "v_valuation_detail",
        "v_replay_timeline",
        "v_cmb_current",
        "v_cmb_evidence",
        "v_conflict_index",
        "v_research_view_latest",
        "v_consumption_lineage",
    ):
        assert f"create view {view} as" in sql
    assert "ontology_objects_as_of" in sql
    assert "ontology_metric_lineage" in sql
    assert "ontology_replay_timeline" in sql
    assert "ontology_cmb_lineage" in sql


def test_research_event_types_are_allowed_by_the_event_table():
    sql = _sql()
    for event_type in (
        "product",
        "capacity",
        "financing",
        "governance",
        "partnership",
        "crisis",
        "market_entry",
    ):
        assert f"'{event_type}'" in sql


def test_facts_are_immutable_and_unique_per_filing_cell():
    sql = _sql()
    assert "unique (filing_id, statement, account_key, period, column_role)" in sql
    assert "source_page" in sql
    assert "assertion_type in ('observed', 'derived', 'estimated', 'not_disclosed')" in sql


def test_bitemporal_columns_and_version_chain_exist():
    sql = _sql()
    for column in (
        "valid_from",
        "valid_to",
        "known_at",
        "recorded_at",
        "supersedes_version",
        "supersedes_id",
    ):
        assert column in sql
    assert "check (supersedes_version is null or supersedes_version < version)" in sql


def test_scenario_approval_and_valuation_publication_guards():
    sql = _sql()
    assert "status in ('draft', 'submitted', 'approved', 'published', 'superseded')" in sql
    assert "status in ('draft', 'submitted') and approved_by is null" in sql
    assert "status in ('approved', 'published') and approved_by is not null" in sql
    assert "or status = 'superseded'" in sql
    assert "status in ('published', 'superseded') and published_at is not null" in sql


def test_typed_object_type_triggers_cover_every_typed_table():
    sql = _sql()
    triggers = {
        "company": "Company",
        "security": "Security",
        "segment": "Segment",
        "filing": "Filing",
        "fact": "Fact",
        "metric_value": "Metric",
        "event": "Event",
        "scenario": "Scenario",
        "assumption": "Assumption",
        "valuation": "Valuation",
        "document": "Document",
        "research_role": "ResearchRole",
        "research_session": "ResearchSession",
        "cognitive_block": "CognitiveBlock",
        "research_view": "ResearchView",
        "conflict": "Conflict",
        "consumption_record": "ConsumptionRecord",
    }
    for table, object_type in triggers.items():
        assert f"on {table}\nfor each row execute function ontology_enforce_typed_object_type('{object_type}')" in sql


def test_link_endpoint_validation_is_installed():
    sql = _sql()
    assert "ontology_validate_link_endpoints" in sql
    assert "not (v_from_type = any (v_from_types))" in sql
    assert "not (v_to_type = any (v_to_types))" in sql
    assert "trg_ontology_link_endpoints" in sql


def test_compute_functions_are_declared():
    sql = _sql()
    for function in (
        "ontology_objects_as_of",
        "ontology_metric_lineage",
        "ontology_ttm",
        "ontology_event_impact",
        "ontology_valuation",
        "ontology_replay_timeline",
        "ontology_cmb_lineage",
    ):
        assert f"function {function}" in sql
    assert sql.count("create or replace function") == 11


def test_schema_path_is_under_docs_ontology():
    assert SCHEMA == Path(ROOT) / "docs" / "ontology" / "schema.sql"
