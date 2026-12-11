from __future__ import annotations

from finval.ontology.api import OntologyStore
from finval.ontology.ids import cmb_id, conflict_id, consumption_id, research_view_id
from finval.ontology.models import (
    CMB_STATUSES,
    CONFLICT_DIMENSIONS,
    CONFLICT_STATUSES,
    LINK_TYPES,
    OBJECT_TYPES,
    RESEARCH_ACTION_TYPES,
    RESEARCH_VIEW_TYPES,
)


def _object(object_id: str, object_type: str, known_at: str) -> dict:
    return {
        "object_id": object_id,
        "object_type": object_type,
        "version": 1,
        "display_name": object_id,
        "properties": {},
        "valid_from": "2026-12-10",
        "valid_to": None,
        "known_at": known_at,
        "recorded_at": known_at,
        "recorded_by": "test",
        "supersedes_version": None,
        "change_reason": None,
        "created_at": known_at,
        "created_by": "test",
    }


def _cmb(
    object_id: str,
    role: str,
    status: str,
    known_at: str,
    topic: str = "vertical integration",
) -> dict:
    return {
        "object_id": object_id,
        "version": 1,
        "company_id": "company:BYD",
        "scope": "company",
        "topic": topic,
        "claim_type": "strategic",
        "claim": {"subject": "BYD", "predicate": "vertical integration"},
        "evidence_sources": [],
        "confidence": "medium",
        "confidence_basis": "two primary sources",
        "counterfactual_conditions": [],
        "valid_from": "2011-01-01",
        "valid_to": None,
        "regime_conditions": [],
        "producer_role_id": role,
        "lineage": {"evidence_depth": 2},
        "status": status,
        "promotion_tier": status if status in ("private", "candidate", "shared", "approved") else "candidate",
        "importance_score": 0.7,
        "known_at": known_at,
        "schema_version": "1",
        "source_contract_version": "1",
        "supersedes_id": None,
    }


def _store() -> OntologyStore:
    cmb_fin = cmb_id(
        "BYD", "financial_conservative", "vertical integration", "2026-12-10"
    )
    cmb_str = cmb_id(
        "BYD", "strategic_expansionist", "vertical integration", "2026-12-10"
    )
    cmb_private = cmb_id(
        "BYD", "financial_conservative", "margin mean reversion", "2026-12-10"
    )
    cmb_future = cmb_id(
        "BYD", "strategic_expansionist", "future claim", "2026-12-11"
    )
    conflict = conflict_id("BYD", "vertical integration", "2026-12-10")
    view = research_view_id(
        "BYD", "driver_conditional", "driver_auto_gross_margin", "2026-12-10"
    )
    assumption = "assumption:base:v1:segment:BYD:auto:auto_gross_margin:FY2027"
    consume = consumption_id(assumption, cmb_fin)

    objects = [
        _object("company:BYD", "Company", "2026-12-10T00:00:00Z"),
        _object("filing:fy2025_annual", "Filing", "2026-03-28T00:00:00Z"),
        _object("doc:interview_1", "Document", "2026-06-01T00:00:00Z"),
        _object("metric:revenue:2026-06-30:v1", "Metric", "2026-08-29T00:00:00Z"),
        _object("role:financial_conservative", "ResearchRole", "2026-12-10T00:00:00Z"),
        _object("role:strategic_expansionist", "ResearchRole", "2026-12-10T00:00:00Z"),
        _object(cmb_fin, "CognitiveBlock", "2026-12-10T00:00:00Z"),
        _object(cmb_str, "CognitiveBlock", "2026-12-10T00:00:00Z"),
        _object(cmb_private, "CognitiveBlock", "2026-12-10T00:00:00Z"),
        _object(cmb_future, "CognitiveBlock", "2026-12-11T00:00:00Z"),
        _object(conflict, "Conflict", "2026-12-10T00:00:00Z"),
        _object(view, "ResearchView", "2026-12-10T00:00:00Z"),
        _object(assumption, "Assumption", "2026-12-10T00:00:00Z"),
        _object(consume, "ConsumptionRecord", "2026-12-10T00:00:00Z"),
    ]
    links = [
        {
            "from_object_id": cmb_fin,
            "link_type": "CITES",
            "to_object_id": "filing:fy2025_annual",
            "properties": {"page": 126, "quote": "垂直整合", "verification_level": "L1"},
            "version": 1,
        },
        {
            "from_object_id": cmb_fin,
            "link_type": "CITES",
            "to_object_id": "doc:interview_1",
            "properties": {"paragraph": 3, "quote": "cost advantage", "verification_level": "L1"},
            "version": 1,
        },
        {
            "from_object_id": cmb_fin,
            "link_type": "ABOUT",
            "to_object_id": "metric:revenue:2026-06-30:v1",
            "properties": {"driver_key": "driver_auto_gross_margin"},
            "version": 1,
        },
        {
            "from_object_id": cmb_str,
            "link_type": "DERIVED_FROM",
            "to_object_id": cmb_fin,
            "properties": {},
            "version": 1,
        },
        {
            "from_object_id": conflict,
            "link_type": "CONFLICT_PARTY",
            "to_object_id": cmb_fin,
            "properties": {},
            "version": 1,
        },
        {
            "from_object_id": conflict,
            "link_type": "CONFLICT_PARTY",
            "to_object_id": cmb_str,
            "properties": {},
            "version": 1,
        },
        {
            "from_object_id": view,
            "link_type": "VIEW_USES",
            "to_object_id": cmb_fin,
            "properties": {},
            "version": 1,
        },
        {
            "from_object_id": consume,
            "link_type": "BASIS_OF",
            "to_object_id": assumption,
            "properties": {},
            "version": 1,
        },
    ]
    typed = {
        "company": [],
        "security": [],
        "segment": [],
        "filing": [{"object_id": "filing:fy2025_annual"}],
        "fact": [],
        "metric_value": [],
        "event": [],
        "scenario": [],
        "valuation": [],
        "assumption": [{"object_id": assumption}],
        "document": [
            {
                "object_id": "doc:interview_1",
                "independence_class": "independent_media",
                "source_type": "interview",
            }
        ],
        "research_role": [
            {
                "object_id": "role:financial_conservative",
                "perspective": "downside and margin mean reversion",
            },
            {
                "object_id": "role:strategic_expansionist",
                "perspective": "growth and product cycle",
            },
        ],
        "research_session": [],
        "cognitive_block": [
            _cmb(cmb_fin, "role:financial_conservative", "approved", "2026-12-10T00:00:00Z"),
            _cmb(cmb_str, "role:strategic_expansionist", "shared", "2026-12-10T00:00:00Z"),
            _cmb(cmb_private, "role:financial_conservative", "private", "2026-12-10T00:00:00Z", topic="margin mean reversion"),
            _cmb(cmb_future, "role:strategic_expansionist", "shared", "2026-12-11T00:00:00Z", topic="future claim"),
        ],
        "research_view": [
            {
                "object_id": view,
                "version": 1,
                "company_id": "company:BYD",
                "view_type": "driver_conditional",
                "view_key": "driver_auto_gross_margin",
                "as_of": "2026-12-10",
                "known_at": "2026-12-10T00:00:00Z",
                "method_version": "1",
                "inputs": [cmb_fin],
                "sample_size": 6,
                "low_sample": False,
                "uncertainty": {},
                "payload": {},
                "status": "fresh",
            }
        ],
        "conflict": [
            {
                "object_id": conflict,
                "version": 1,
                "company_id": "company:BYD",
                "topic": "vertical integration",
                "dimension": "causal",
                "materiality": "high",
                "status": "scenario-split",
                "resolution_policy": "scenario branches, no averaging",
                "scenario_mapping": {"bear": "financial_conservative", "bull": "strategic_expansionist"},
                "rationale": "different causal interpretation",
                "known_at": "2026-12-10T00:00:00Z",
                "reviewer": "curator:test",
            }
        ],
        "consumption_record": [
            {
                "object_id": consume,
                "version": 1,
                "consumer_role": "valuation_agent:v1",
                "cmb_id": cmb_fin,
                "view_id": None,
                "field_decisions": {
                    "evidence": "accepted",
                    "confidence": "rejected_and_replaced",
                },
                "resulting_assumption_id": assumption,
                "conditions": ["domestic market"],
                "rationale": "accept evidence, replace confidence",
                "as_of": "2026-12-10",
                "known_at": "2026-12-10T00:00:00Z",
                "status": "accepted",
            }
        ],
    }
    return OntologyStore(
        objects=objects,
        object_versions={},
        links=links,
        typed=typed,
        metric_definitions=[],
    )


def test_research_vocabulary_is_registered():
    for object_type in (
        "Document",
        "CognitiveBlock",
        "ResearchRole",
        "ResearchSession",
        "Conflict",
        "ConsumptionRecord",
        "ResearchView",
    ):
        assert object_type in OBJECT_TYPES
    for link_type in (
        "CITES",
        "ABOUT",
        "PRODUCED_BY",
        "CONFLICT_PARTY",
        "CONFLICT_OVER",
        "BASIS_OF",
        "INFORMED_BY",
        "VIEW_USES",
        "INVALIDATES",
    ):
        assert link_type in LINK_TYPES
    assert "approved" in CMB_STATUSES
    assert "scenario-split" in CONFLICT_STATUSES
    assert "causal" in CONFLICT_DIMENSIONS
    assert "driver_conditional" in RESEARCH_VIEW_TYPES
    assert "RecordCMB" in RESEARCH_ACTION_TYPES
    assert "ApproveAssumption" in RESEARCH_ACTION_TYPES


def test_federated_query_filters_and_enriches():
    store = _store()
    rows = store.federated_cmbs(
        requester_role="valuation_agent:v1",
        target_roles=["role:financial_conservative", "role:strategic_expansionist"],
        statuses=("shared", "approved"),
        as_of="2026-12-10",
    )
    assert len(rows) == 2
    assert {row["producer_role"] for row in rows} == {
        "role:financial_conservative",
        "role:strategic_expansionist",
    }
    assert all(row["trust_tier"] in ("shared", "approved") for row in rows)
    assert all("perspective" in row for row in rows)
    assert len(store.access_log) == 2
    assert all(
        entry["requester_role"] == "valuation_agent:v1" for entry in store.access_log
    )


def test_federated_query_respects_as_of():
    store = _store()
    rows = store.federated_cmbs(
        requester_role="valuation_agent:v1",
        as_of="2026-12-09",
    )
    assert rows == []


def test_cmb_lineage_traverses_evidence_and_upstream():
    store = _store()
    cmb_fin = cmb_id(
        "BYD", "financial_conservative", "vertical integration", "2026-12-10"
    )
    lineage = store.cmb_lineage(cmb_fin)
    dependencies = {row["dependency_id"]: row for row in lineage}
    assert "filing:fy2025_annual" in dependencies
    assert dependencies["filing:fy2025_annual"]["link_type"] == "CITES"
    assert "doc:interview_1" in dependencies
    assert dependencies["doc:interview_1"]["object_type"] == "Document"


def test_conflict_view_and_consumption_queries():
    store = _store()
    conflicts = store.conflicts(status="scenario-split")
    assert len(conflicts) == 1
    assert conflicts[0]["materiality"] == "high"

    views = store.research_views(view_type="driver_conditional")
    assert len(views) == 1
    assert views[0]["sample_size"] == 6
    assert views[0]["low_sample"] is False

    cmb_fin = cmb_id(
        "BYD", "financial_conservative", "vertical integration", "2026-12-10"
    )
    consumptions = store.consumptions(cmb_id=cmb_fin, status="accepted")
    assert len(consumptions) == 1
    assert consumptions[0]["field_decisions"]["confidence"] == "rejected_and_replaced"


def test_research_as_of_excludes_future_claims():
    store = _store()
    visible = store.research_as_of("2026-12-10T23:59:59Z")
    topics = {row["topic"] for row in visible}
    assert "future claim" not in topics
    assert "vertical integration" in topics
