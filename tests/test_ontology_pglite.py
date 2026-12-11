from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest

from finval.paths import ROOT

pytestmark = pytest.mark.requires_extracted

TOOL = ROOT / "tools" / "ontology_pglite"


@pytest.mark.skipif(
    shutil.which("node") is None or not (TOOL / "node_modules").exists(),
    reason="run `npm install` in tools/ontology_pglite first",
)
def test_pglite_schema_load_and_acceptance_queries(ontology_bundle, tmp_path):
    # Build an isolated bundle + action ledger so the test does not mutate or
    # depend on the demo ledger in data/ontology/002594/actions.
    from finval.ontology.actions import ActionService
    from finval.ontology.api import OntologyStore
    from finval.ontology.migrate import write_bundle

    write_bundle(ontology_bundle, tmp_path)
    store = OntologyStore.from_dir(tmp_path)
    service = ActionService(store=store, out_dir=tmp_path / "actions")
    update = service.update_assumption(
        "scenario:base:v1",
        "driver_auto_gross_margin",
        "FY2027E",
        22.5,
        actor="analyst:test",
        reason="pglite integration test",
        created_at="2026-12-02T01:00:00Z",
    )
    service.approve_scenario(
        update["new_scenario_id"],
        actor="approver:test",
        created_at="2026-12-02T01:05:00Z",
    )
    service.publish_scenario_valuation(
        update["new_scenario_id"],
        actor="approver:test",
        created_at="2026-12-02T01:10:00Z",
    )
    # Publish a second version so the first published valuation becomes
    # ``superseded``; the loader must preserve its published_at (the check
    # constraint requires a timestamp for superseded rows).
    second = service.update_assumption(
        update["new_scenario_id"],
        "driver_auto_gross_margin",
        "FY2027E",
        22.6,
        actor="analyst:test",
        reason="pglite integration test v2",
        created_at="2026-12-02T02:00:00Z",
    )
    service.approve_scenario(
        second["new_scenario_id"],
        actor="approver:test",
        created_at="2026-12-02T02:05:00Z",
    )
    service.publish_scenario_valuation(
        second["new_scenario_id"],
        actor="approver:test",
        created_at="2026-12-02T02:10:00Z",
    )

    check_path = tmp_path / "pglite_check.json"
    # Do not hand Claude/LLM credentials to a third-party node process.
    safe_env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("ANTHROPIC_", "CLAUDE_", "DEEPSEEK_", "OPENAI_"))
    }
    result = subprocess.run(
        ["node", str(TOOL / "load_and_check.mjs"), str(tmp_path), str(check_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        env=safe_env,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    report = json.loads(check_path.read_text(encoding="utf-8"))
    assert report["passed"] is True
    assert report["known_gaps"] == []
    assert len(report["checks"]) == 32
    assert sum(1 for check in report["checks"] if check["passed"]) == 32
    assert report["counts"]["action_log"] == 6
    assert report["counts"]["scenarios"] == 5
    assert report["counts"]["valuations"] == 5
    assert report["counts"]["objects"] > 6_000
    assert report["counts"]["links"] > 7_000
    names = {check["name"] for check in report["checks"]}
    assert "fact_value_parity_kyuan" in names
    assert "ttm_function_h1_2026" in names
    assert "ttm_function_no_lookahead" in names
    assert "event_impact_function_rows" in names
    assert "valuation_function_rows" in names
    assert "acceptance_q1_h1_2026_windows" in names
    assert "acceptance_q4_split_is_mechanical" in names


def _append_jsonl(path, rows):
    with path.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def _research_object(object_id: str, object_type: str) -> dict:
    known_at = "2026-12-10T00:00:00Z"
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
        "recorded_by": "test:research",
        "supersedes_version": None,
        "change_reason": None,
        "created_at": known_at,
        "created_by": "test:research",
    }


def _research_link(from_id: str, link_type: str, to_id: str, properties=None) -> dict:
    known_at = "2026-12-10T00:00:00Z"
    return {
        "from_object_id": from_id,
        "link_type": link_type,
        "to_object_id": to_id,
        "properties": properties or {},
        "source_id": None,
        "confidence": None,
        "valid_from": "2026-12-10",
        "valid_to": None,
        "known_at": known_at,
        "recorded_at": known_at,
        "recorded_by": "test:research",
        "version": 1,
    }


@pytest.mark.skipif(
    shutil.which("node") is None or not (TOOL / "node_modules").exists(),
    reason="run `npm install` in tools/ontology_pglite first",
)
def test_pglite_research_layer_checks(ontology_bundle, tmp_path):
    from finval.ontology.ids import (
        cmb_id,
        conflict_id,
        consumption_id,
        document_id,
        research_session_id,
        research_view_id,
        role_id,
    )
    from finval.ontology.migrate import write_bundle

    write_bundle(ontology_bundle, tmp_path)

    filing_id = ontology_bundle.typed["filing"][0]["object_id"]
    assumption_id = ontology_bundle.typed["assumption"][0]["object_id"]
    role_fin = role_id("financial_conservative")
    role_str = role_id("strategic_expansionist")
    session = research_session_id(
        "BYD", "financial_conservative", "vertical integration", "2026-12-10"
    )
    cmb_fin = cmb_id(
        "BYD", "financial_conservative", "vertical integration", "2026-12-10"
    )
    cmb_str = cmb_id(
        "BYD", "strategic_expansionist", "vertical integration", "2026-12-10"
    )
    doc = document_id("test_interview_2026")
    conflict = conflict_id("BYD", "vertical integration", "2026-12-10")
    view = research_view_id(
        "BYD", "driver_conditional", "driver_auto_gross_margin", "2026-12-10"
    )
    consume = consumption_id(assumption_id, cmb_fin)
    known_at = "2026-12-10T00:00:00Z"

    objects = [
        _research_object(role_fin, "ResearchRole"),
        _research_object(role_str, "ResearchRole"),
        _research_object(session, "ResearchSession"),
        _research_object(cmb_fin, "CognitiveBlock"),
        _research_object(cmb_str, "CognitiveBlock"),
        _research_object(doc, "Document"),
        _research_object(conflict, "Conflict"),
        _research_object(view, "ResearchView"),
        _research_object(consume, "ConsumptionRecord"),
    ]
    links = [
        _research_link(cmb_fin, "CITES", filing_id, {"page": 126, "quote": "垂直整合"}),
        _research_link(cmb_fin, "CITES", doc, {"paragraph": 3, "quote": "cost advantage"}),
        _research_link(
            cmb_fin,
            "ABOUT",
            "company:BYD",
            {"driver_key": "driver_auto_gross_margin"},
        ),
        _research_link(cmb_fin, "PRODUCED_BY", session),
        _research_link(cmb_str, "CITES", filing_id, {"page": 130, "quote": "规模效应"}),
        _research_link(cmb_str, "ABOUT", "company:BYD"),
        _research_link(conflict, "CONFLICT_PARTY", cmb_fin),
        _research_link(conflict, "CONFLICT_PARTY", cmb_str),
        _research_link(conflict, "CONFLICT_OVER", "company:BYD"),
        _research_link(view, "VIEW_USES", cmb_fin),
        _research_link(view, "VIEW_USES", cmb_str),
        _research_link(consume, "BASIS_OF", assumption_id),
        _research_link(assumption_id, "INFORMED_BY", consume),
    ]

    role_rows = [
        {
            "object_id": role_fin,
            "version": 1,
            "slug": "financial-conservative",
            "name": "财务保守派",
            "mandate": "downside and margin mean reversion",
            "perspective": "conservative",
            "source_preferences": [],
            "priors": {},
            "status": "active",
            "supersedes_id": None,
        },
        {
            "object_id": role_str,
            "version": 1,
            "slug": "strategic-expansionist",
            "name": "战略扩张派",
            "mandate": "growth and product cycle",
            "perspective": "expansionary",
            "source_preferences": [],
            "priors": {},
            "status": "active",
            "supersedes_id": None,
        },
    ]
    session_rows = [
        {
            "object_id": session,
            "version": 1,
            "company_id": "company:BYD",
            "role_id": role_fin,
            "topic": "vertical integration",
            "questions": ["does vertical integration lower cost?"],
            "plan": {},
            "sources": [doc, filing_id],
            "evidence": [],
            "alternatives": [],
            "counter_evidence": [],
            "conclusion": {},
            "open_questions": [],
            "model": "test",
            "prompt_version": "v1",
            "transcript_path": None,
            "status": "completed",
            "known_at": known_at,
            "supersedes_id": None,
        }
    ]
    cmb_rows = [
        {
            "object_id": cmb_fin,
            "version": 1,
            "company_id": "company:BYD",
            "scope": "company",
            "topic": "vertical integration",
            "claim_type": "strategic",
            "claim": {"statement": "vertical integration lowers battery cost"},
            "evidence_sources": [],
            "confidence": "high",
            "confidence_basis": "two primary sources",
            "counterfactual_conditions": [{"metric": "gross_margin", "threshold": 15}],
            "valid_from": "2011-01-01",
            "valid_to": None,
            "regime_conditions": [],
            "producer_role_id": role_fin,
            "lineage": {"evidence_depth": 1},
            "status": "approved",
            "promotion_tier": "approved",
            "importance_score": 0.8,
            "known_at": known_at,
            "schema_version": "1",
            "source_contract_version": "1",
            "supersedes_id": None,
        },
        {
            "object_id": cmb_str,
            "version": 1,
            "company_id": "company:BYD",
            "scope": "company",
            "topic": "vertical integration",
            "claim_type": "strategic",
            "claim": {"statement": "scale effects sustain the cost advantage"},
            "evidence_sources": [],
            "confidence": "medium",
            "confidence_basis": "one primary source",
            "counterfactual_conditions": [{"metric": "volume_growth", "threshold": 0}],
            "valid_from": "2011-01-01",
            "valid_to": None,
            "regime_conditions": [],
            "producer_role_id": role_str,
            "lineage": {"evidence_depth": 1},
            "status": "shared",
            "promotion_tier": "shared",
            "importance_score": 0.65,
            "known_at": known_at,
            "schema_version": "1",
            "source_contract_version": "1",
            "supersedes_id": None,
        },
    ]
    document_rows = [
        {
            "object_id": doc,
            "version": 1,
            "company_id": "company:BYD",
            "doc_id": "test_interview_2026",
            "source_type": "interview",
            "publisher": "test",
            "published_at": "2026-06-01",
            "retrieved_at": known_at,
            "url": "https://example.invalid/interview",
            "local_path": None,
            "sha256": None,
            "canonical_url": None,
            "content_hash": None,
            "parent_doc_id": None,
            "root_source_id": doc,
            "author": None,
            "access_method": "manual",
            "ocr_quality": "unknown",
            "snapshot_at": None,
            "text_path": None,
            "language": "zh",
            "independence_class": "independent_media",
            "quality_tier": "B",
            "license_flag": "local_only",
            "status": "active",
            "supersedes_id": None,
        }
    ]
    view_rows = [
        {
            "object_id": view,
            "version": 1,
            "company_id": "company:BYD",
            "view_type": "driver_conditional",
            "view_key": "driver_auto_gross_margin",
            "as_of": "2026-12-10",
            "known_at": known_at,
            "method_version": "1",
            "inputs": [cmb_fin, cmb_str],
            "sample_size": 6,
            "low_sample": False,
            "uncertainty": {},
            "payload": {},
            "status": "fresh",
            "supersedes_id": None,
        }
    ]
    conflict_rows = [
        {
            "object_id": conflict,
            "version": 1,
            "company_id": "company:BYD",
            "topic": "vertical integration",
            "dimension": "causal",
            "materiality": "high",
            "status": "scenario-split",
            "resolution_policy": "scenario branches, no averaging",
            "scenario_mapping": {
                "bear": "financial-conservative",
                "bull": "strategic-expansionist",
            },
            "rationale": "different causal interpretation",
            "known_at": known_at,
            "reviewer": "curator:test",
            "supersedes_id": None,
        }
    ]
    consumption_rows = [
        {
            "object_id": consume,
            "version": 1,
            "consumer_role": "valuation_agent:v1",
            "cmb_id": cmb_fin,
            "view_id": view,
            "field_decisions": {
                "evidence": "accepted",
                "confidence": "rejected_and_replaced",
            },
            "resulting_assumption_id": assumption_id,
            "conditions": ["domestic market"],
            "rationale": "accept evidence, replace confidence",
            "as_of": "2026-12-10",
            "known_at": known_at,
            "status": "accepted",
            "supersedes_id": None,
        }
    ]
    action_rows = [
        {
            "action_type": "RecordCMB",
            "actor": "researcher:test",
            "actor_role": "researcher",
            "input": {},
            "output_object_id": cmb_fin,
            "status": "succeeded",
            "reason": "test",
            "run_id": "test",
        },
        {
            "action_type": "RegisterConflict",
            "actor": "curator:test",
            "actor_role": "curator",
            "input": {},
            "output_object_id": conflict,
            "status": "succeeded",
            "reason": "test",
            "run_id": "test",
        },
        {
            "action_type": "ConsumeCMB",
            "actor": "valuation:test",
            "actor_role": "valuation_agent",
            "input": {},
            "output_object_id": consume,
            "status": "succeeded",
            "reason": "test",
            "run_id": "test",
        },
    ]

    for row in action_rows:
        row["created_at"] = known_at

    _append_jsonl(tmp_path / "objects.jsonl", objects)
    _append_jsonl(tmp_path / "links.jsonl", links)
    _append_jsonl(tmp_path / "documents.jsonl", document_rows)
    _append_jsonl(tmp_path / "research_roles.jsonl", role_rows)
    _append_jsonl(tmp_path / "research_sessions.jsonl", session_rows)
    _append_jsonl(tmp_path / "cognitive_blocks.jsonl", cmb_rows)
    _append_jsonl(tmp_path / "research_views.jsonl", view_rows)
    _append_jsonl(tmp_path / "conflicts.jsonl", conflict_rows)
    _append_jsonl(tmp_path / "consumption_records.jsonl", consumption_rows)
    _append_jsonl(tmp_path / "research_action_log.jsonl", action_rows)

    check_path = tmp_path / "pglite_check.json"
    safe_env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("ANTHROPIC_", "CLAUDE_", "DEEPSEEK_", "OPENAI_"))
    }
    result = subprocess.run(
        ["node", str(TOOL / "load_and_check.mjs"), str(tmp_path), str(check_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        env=safe_env,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    report = json.loads(check_path.read_text(encoding="utf-8"))
    assert report["passed"] is True
    assert report["research"]["present"] is True
    assert report["research"]["passed"] is True
    assert report["research"]["counts"]["cmbs"] == 2
    names = {check["name"] for check in report["research"]["checks"]}
    assert "research:cmb_evidence_coverage" in names
    assert "research:shared_cmb_primary_source" in names
    assert "research:conflict_parties" in names
    assert "research:scenario_split_mapping" in names
    assert "research:consumption_chain" in names
    assert "research:view_inputs" in names
    assert "research:cmb_lineage_function" in names
