from __future__ import annotations

import pytest

from finval.ontology.api import OntologyStore
from finval.ontology.ids import role_id
from finval.ontology.migrate import write_bundle
from finval.research.archive import archive_research
from finval.research.conflicts import ConflictRegistrar
from finval.research.consumption import AssumptionDeriver
from finval.research.lifecycle import invalidate_source
from finval.research.memory import SovereignMemory
from finval.research.models import new_cmb, quote_hash
from finval.research.promotion import PromotionGate
from finval.research.roles import load_roles
from finval.research.runtime import ResearchRuntime, normalize_brief
from finval.research.sources import SourceRegistry
from finval.research.views import GovernanceViewBuilder

COMPANY = "002594"
KNOWN_AT = "2026-12-10T00:00:00Z"
AS_OF = "2026-12-10"
ROLE_FIN = role_id("financial_conservative")
ROLE_STR = role_id("strategic_expansionist")


def _registry() -> SourceRegistry:
    return SourceRegistry(
        {
            "filing:test_annual": {
                "kind": "filing",
                "independence_class": "company_primary",
                "status": "active",
            },
            "doc:media": {
                "kind": "document",
                "independence_class": "independent_media",
                "status": "active",
            },
        }
    )


def _memory(tmp_path) -> SovereignMemory:
    return SovereignMemory(
        COMPANY,
        root=tmp_path,
        roles=load_roles(COMPANY),
        source_registry=_registry(),
    )


def _cmb(
    role: str = "financial_conservative",
    claim: str = "margin mean-reverts",
    *,
    source_id: str = "filing:test_annual",
    known_at: str = KNOWN_AT,
    topic: str = "vertical integration",
) -> dict:
    return new_cmb(
        company=COMPANY,
        role=role,
        topic=topic,
        claim={"statement": claim, "driver_key": "driver_auto_gross_margin"},
        evidence_sources=[
            {
                "source_id": source_id,
                "locator": {"page": 126},
                "quote": "vertical integration lowers battery cost",
                "verification_level": "L1",
                "support": "yes",
                "independence": "independent",
            }
        ],
        confidence="medium",
        confidence_basis="test basis",
        counterfactual_conditions=[
            {"metric": "gross_margin", "threshold": 15, "window": "4Q"}
        ],
        applicable_time_window={"valid_from": "2011-01-01"},
        lineage={"evidence_depth": 1, "driver_keys": ["driver_auto_gross_margin"]},
        importance_score=0.7,
        known_at=known_at,
    )


def _approve(memory: SovereignMemory, cmb: dict) -> None:
    memory.record_cmb(cmb)
    memory.record_promotion(
        {
            "object_id": cmb["object_id"],
            "tier": "shared",
            "decision": "promoted",
            "status": "shared",
            "created_at": KNOWN_AT,
        }
    )


def _build_views(memory: SovereignMemory, cmb: dict, n: int = 6):
    builder = GovernanceViewBuilder(memory)
    observations = [
        {
            "period": f"FY{2020 + index}",
            "value": 20.0 + index,
            "response": 18.0 + index,
            "source_id": cmb["object_id"],
        }
        for index in range(n)
    ]
    view = builder.driver_conditional(
        driver="driver_auto_gross_margin",
        observations=observations,
        condition={"op": ">=", "threshold": 15},
        as_of=AS_OF,
    )
    builder.coverage(as_of=AS_OF)
    return view


def test_s1_cmb_lineage_reaches_filing_page_and_hash(ontology_bundle, tmp_path):
    bundle_dir = tmp_path / "bundle"
    write_bundle(ontology_bundle, bundle_dir)
    memory = SovereignMemory(
        COMPANY,
        root=tmp_path / "research",
        roles=load_roles(COMPANY),
        source_registry=SourceRegistry.from_company(COMPANY, bundle_dir=bundle_dir),
    )
    cmb = _cmb(source_id="filing:fy2025_annual")
    _approve(memory, cmb)
    archive_research(COMPANY, root=tmp_path / "research", out_dir=bundle_dir)

    store = OntologyStore.from_dir(bundle_dir)
    lineage = store.cmb_lineage(cmb["object_id"])
    assert any(
        row["dependency_id"] == "filing:fy2025_annual"
        and row["link_type"] == "CITES"
        for row in lineage
    )
    stored = store.cmb(cmb["object_id"])
    evidence = stored["evidence_sources"][0]
    assert evidence["locator"]["page"] == 126
    assert evidence["quote_hash"] == quote_hash(evidence["quote"])


def test_s2_field_level_acceptance_replaces_confidence(tmp_path):
    memory = _memory(tmp_path)
    cmb = _cmb()
    _approve(memory, cmb)
    _build_views(memory, cmb)
    derivation = AssumptionDeriver(memory, as_of=AS_OF).derive(
        "driver_auto_gross_margin", scenarios=("base",)
    )
    draft = [row for row in memory.consumptions() if row["status"] == "draft"][0]
    decisions = draft["field_decisions"]
    assert decisions["evidence"] == "accepted"
    assert decisions["confidence"] == "rejected_and_replaced"
    assert decisions["assigned_confidence"] == derivation["proposals"]["base"]["confidence"]


def test_s3_conflict_maps_to_scenarios_not_average(tmp_path):
    memory = _memory(tmp_path)
    first = _cmb(claim="margin mean-reverts")
    second = _cmb(role="strategic_expansionist", claim="scale sustains margins")
    _approve(memory, first)
    _approve(memory, second)
    _build_views(memory, first)
    ConflictRegistrar(memory).register(
        topic="vertical integration",
        party_object_ids=[first["object_id"], second["object_id"]],
        actor="curator:test",
        status="scenario-split",
        scenario_mapping={"bear": ROLE_FIN, "bull": ROLE_STR},
        rationale="different causal interpretation",
        known_at=KNOWN_AT,
    )
    GovernanceViewBuilder(memory).conflict_index(as_of=AS_OF)
    proposal = AssumptionDeriver(memory, as_of=AS_OF).derive(
        "driver_auto_gross_margin", scenarios=("base",)
    )["proposals"]["base"]
    assert proposal["scenario_conflict_mapping"]
    assert "average" not in proposal


def test_s4_speculation_cannot_reach_shared_layer(tmp_path):
    memory = _memory(tmp_path)
    speculative = _cmb(source_id="doc:media")
    memory.record_cmb(speculative)
    decision = PromotionGate(memory).evaluate(
        speculative["object_id"],
        target_tier="shared",
        actor="approver:test",
        human_approval=True,
    )
    assert decision["decision"] == "rejected"
    assert memory.federated_query(requester_role=ROLE_STR) == []


def test_s5_as_of_does_not_leak_future_claims(tmp_path):
    memory = _memory(tmp_path)
    future = _cmb(known_at="2026-12-11T00:00:00Z")
    _approve(memory, future)
    assert memory.federated_query(requester_role=ROLE_STR, as_of="2026-12-10") == []
    assert len(memory.federated_query(requester_role=ROLE_STR, as_of="2026-12-11")) == 1


def test_s6_source_retraction_propagates(tmp_path):
    memory = _memory(tmp_path)
    cmb = _cmb()
    _approve(memory, cmb)
    view = GovernanceViewBuilder(memory).coverage(as_of=AS_OF)
    memory.record_consumption(
        {
            "object_id": "consume:s6:v1",
            "version": 1,
            "consumer_role": "valuation_agent:test",
            "cmb_id": cmb["object_id"],
            "view_id": view["object_id"],
            "field_decisions": {
                "claim": "accepted",
                "evidence": "accepted",
                "confidence": "rejected_and_replaced",
                "counterfactual": "accepted_as_falsifier",
                "time_window": "qualified",
                "lineage": "traversed",
            },
            "resulting_assumption_id": None,
            "conditions": [],
            "rationale": "test",
            "as_of": AS_OF,
            "known_at": KNOWN_AT,
            "status": "accepted",
            "supersedes_id": None,
        }
    )
    invalidate_source(memory, "filing:test_annual", actor="auditor:test", reason="retracted")
    assert memory.effective_cmb(cmb["object_id"])["status"] == "retracted"
    assert memory.views(view_type="coverage")[0]["status"] == "invalidated"
    assert any(
        row.get("field_decisions", {}).get("basis_invalidated")
        for row in memory.consumptions()
    )


def test_s7_promotion_gate_human_override(tmp_path):
    memory = _memory(tmp_path)
    cmb = memory.record_cmb(_cmb())
    gate = PromotionGate(memory)
    rejected = gate.evaluate(cmb["object_id"], actor="curator:test")
    assert rejected["decision"] == "rejected"
    promoted = gate.evaluate(
        cmb["object_id"], actor="approver:test", human_approval=True
    )
    assert promoted["decision"] == "promoted"
    assert memory.effective_cmb(cmb["object_id"])["status"] == "shared"


def test_s8_conditional_view_is_low_sample_honest(tmp_path):
    memory = _memory(tmp_path)
    cmb = _cmb()
    _approve(memory, cmb)
    _build_views(memory, cmb, n=3)
    view = memory.views(view_type="driver_conditional")[0]
    assert view["low_sample"] is True
    assert view["sample_size"] == 3
    assert "quantiles" not in (view.get("payload") or {})


def test_s9_assumption_derivation_is_conditional_and_cited(tmp_path):
    memory = _memory(tmp_path)
    cmb = _cmb()
    _approve(memory, cmb)
    view = _build_views(memory, cmb, n=6)
    derivation = AssumptionDeriver(memory, as_of=AS_OF).derive(
        "driver_auto_gross_margin", scenarios=("bear", "base", "bull")
    )
    proposal = derivation["proposals"]["base"]
    assert proposal["value"] == pytest.approx(20.5)
    assert proposal["confidence"] == "medium"
    assert proposal["citations"][0]["view_id"] == view["object_id"]
    assert proposal["citations"][0]["cmb_ids"] == [cmb["object_id"]]
    assert proposal["falsifier"]


def test_s10_checkpoint_resume(tmp_path):
    runtime = ResearchRuntime(
        COMPANY,
        root=tmp_path / "runtime",
        source_registry=_registry(),
        use_langgraph=False,
    )
    brief = normalize_brief(
        {
            "company": COMPANY,
            "topic": "vertical integration",
            "as_of": AS_OF,
            "roles": ["financial_conservative"],
            "source_pack": [
                {
                    "source_id": "filing:test_annual",
                    "locator": {"page": 126},
                    "quote": "vertical integration lowers battery cost",
                    "verification_level": "L1",
                    "support": "yes",
                    "independence": "independent",
                }
            ],
            "claims": {
                "financial_conservative": [
                    {
                        "statement": "margin mean-reverts",
                        "source_index": 0,
                        "driver_key": "driver_auto_gross_margin",
                        "confidence": "medium",
                        "confidence_basis": "test",
                        "counterfactual_conditions": [
                            {"metric": "gross_margin", "threshold": 15, "window": "4Q"}
                        ],
                        "importance_score": 0.7,
                    }
                ]
            },
            "conflict_policy": "detect_only",
        }
    )
    run = runtime.run(brief, run_id="s10", use_langgraph=False)
    assert run["status"] == "awaiting_promotion"
    assert run["next"] == ["promotion"]
    resumed = runtime.resume("s10", approve_all=True, use_langgraph=False)
    assert resumed["status"] == "completed"
    assert len(resumed["state"]["promotions"]) == 1
