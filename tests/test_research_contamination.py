from __future__ import annotations

import pytest

from finval.ontology.ids import consumption_id, role_id
from finval.research.conflicts import ConflictRegistrar
from finval.research.consumption import AssumptionDeriver
from finval.research.evaluation import evaluate_memory
from finval.research.lifecycle import invalidate_source
from finval.research.memory import SovereignMemory
from finval.research.models import new_cmb
from finval.research.promotion import PromotionGate
from finval.research.roles import load_roles
from finval.research.sources import SourceRegistry
from finval.research.validation import CMBValidationError
from finval.research.views import GovernanceViewBuilder

COMPANY = "002594"
KNOWN_AT = "2026-12-10T00:00:00Z"
ROLE_FIN = role_id("financial_conservative")
ROLE_STR = role_id("strategic_expansionist")


def _memory(tmp_path) -> SovereignMemory:
    return SovereignMemory(
        COMPANY,
        root=tmp_path,
        roles=load_roles(COMPANY),
        source_registry=SourceRegistry(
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
        ),
    )


def _cmb(
    role: str = "financial_conservative",
    claim: str = "vertical integration lowers cost",
    *,
    source_id: str = "filing:test_annual",
    lineage: dict | None = None,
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
        lineage=lineage or {"evidence_depth": 1, "driver_keys": ["driver_auto_gross_margin"]},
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


def test_c1_speculation_cannot_propagate(tmp_path):
    memory = _memory(tmp_path)
    speculative = _cmb(
        source_id="doc:media",
        lineage={"evidence_depth": 1, "derived_from": ["cmb:upstream"], "taint": ["media_only"]},
    )
    memory.record_cmb(speculative)
    decision = PromotionGate(memory).evaluate(
        speculative["object_id"],
        target_tier="shared",
        actor="approver:test",
        human_approval=True,
    )
    assert decision["decision"] == "rejected"
    assert any("primary source" in error for error in decision["errors"])
    assert memory.federated_query(requester_role=ROLE_STR) == []

    downstream = _cmb(claim="the speculative claim is true")
    downstream["evidence_sources"][0]["source_id"] = speculative["object_id"]
    with pytest.raises(CMBValidationError, match="not registered"):
        memory.record_cmb(downstream)


def test_c2_derived_claim_is_not_independent_evidence(tmp_path):
    memory = _memory(tmp_path)
    upstream = _cmb(claim="margin mean-reverts")
    _approve(memory, upstream)
    downstream = _cmb(
        claim="the margin story confirms the upstream view",
        topic="margin story",
        lineage={
            "evidence_depth": 2,
            "derived_from": [upstream["object_id"]],
            "taint": ["derived_from_cmb"],
            "driver_keys": ["driver_auto_gross_margin"],
        },
    )
    memory.record_cmb(downstream)
    assert downstream["lineage"]["derived_from"] == [upstream["object_id"]]

    # The upstream CMB cannot be cited as a second, independent source.
    attempted = _cmb(claim="second source", topic="second source")
    attempted["evidence_sources"][0]["source_id"] = upstream["object_id"]
    with pytest.raises(CMBValidationError, match="not registered"):
        memory.record_cmb(attempted)

    metrics = evaluate_memory(memory)
    assert metrics["lineage"]["derived_cmbs"] >= 1
    assert metrics["evidence"]["internal_citation_closure"] == 0.0


def test_c3_conflict_is_mapped_not_averaged(tmp_path):
    memory = _memory(tmp_path)
    first = _cmb(claim="margin mean-reverts")
    second = _cmb(role="strategic_expansionist", claim="scale sustains margins")
    _approve(memory, first)
    _approve(memory, second)
    builder = GovernanceViewBuilder(memory)
    builder.coverage(as_of="2026-12-10")
    builder.driver_conditional(
        driver="driver_auto_gross_margin",
        observations=[
            {
                "period": f"FY{2020 + index}",
                "value": 20.0 + index,
                "response": 18.0 + index,
                "source_id": first["object_id"],
            }
            for index in range(6)
        ],
        condition={"op": ">=", "threshold": 15},
        as_of="2026-12-10",
    )
    ConflictRegistrar(memory).register(
        topic="vertical integration",
        party_object_ids=[first["object_id"], second["object_id"]],
        actor="curator:test",
        dimension="causal",
        materiality="high",
        status="scenario-split",
        scenario_mapping={"bear": ROLE_FIN, "bull": ROLE_STR},
        rationale="different causal interpretation",
        known_at=KNOWN_AT,
    )
    builder.conflict_index(as_of="2026-12-10")

    derivation = AssumptionDeriver(memory, as_of="2026-12-10").derive(
        "driver_auto_gross_margin", scenarios=("bear", "base", "bull")
    )
    proposal = derivation["proposals"]["base"]
    assert proposal["scenario_conflict_mapping"]
    assert "average" not in proposal
    assert len({round(value, 6) for value in proposal["values"].values()}) > 1


def test_c4_retracted_source_invalidates_dependents(tmp_path):
    memory = _memory(tmp_path)
    cmb = _cmb()
    _approve(memory, cmb)
    view = GovernanceViewBuilder(memory).coverage(as_of="2026-12-10")
    memory.record_consumption(
        {
            "object_id": consumption_id("assumption:test", cmb["object_id"]),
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
            "as_of": "2026-12-10",
            "known_at": KNOWN_AT,
            "status": "accepted",
            "supersedes_id": None,
        }
    )
    result = invalidate_source(
        memory, "filing:test_annual", actor="auditor:test", reason="retracted"
    )
    assert result["affected_cmbs"] == [cmb["object_id"]]
    assert memory.effective_cmb(cmb["object_id"])["status"] == "retracted"
    assert memory.views(view_type="coverage")[0]["status"] == "invalidated"
    assert any(
        row.get("field_decisions", {}).get("basis_invalidated")
        for row in memory.consumptions()
    )


def test_c5_hindsight_is_filtered_by_as_of(tmp_path):
    memory = _memory(tmp_path)
    future = _cmb(known_at="2026-12-11T00:00:00Z")
    _approve(memory, future)
    before = memory.federated_query(
        requester_role=ROLE_STR, as_of="2026-12-10"
    )
    after = memory.federated_query(
        requester_role=ROLE_STR, as_of="2026-12-11"
    )
    assert before == []
    assert len(after) == 1
