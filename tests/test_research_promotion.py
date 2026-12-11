from __future__ import annotations

import pytest

from finval.ontology.ids import role_id
from finval.research.conflicts import ConflictRegistrar
from finval.research.memory import SovereignMemory
from finval.research.models import new_cmb
from finval.research.promotion import PromotionGate
from finval.research.roles import load_roles
from finval.research.sources import SourceRegistry

COMPANY = "002594"
KNOWN_AT = "2026-12-10T00:00:00Z"
ROLE_FIN = role_id("financial_conservative")
ROLE_STR = role_id("strategic_expansionist")
ROLE_GOV = role_id("governance_skeptic")


def _registry(*, retracted: bool = False) -> SourceRegistry:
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
            "doc:retracted": {
                "kind": "document",
                "independence_class": "company_primary",
                "status": "retracted" if retracted else "active",
            },
        }
    )


def _memory(tmp_path, *, registry: SourceRegistry | None = None) -> SovereignMemory:
    return SovereignMemory(
        COMPANY,
        root=tmp_path,
        roles=load_roles(COMPANY),
        source_registry=registry or _registry(),
    )


def _cmb(
    *,
    role: str = "financial_conservative",
    topic: str = "vertical integration",
    claim: str = "vertical integration lowers battery cost",
    source_id: str = "filing:test_annual",
    importance: float = 0.7,
    known_at: str = KNOWN_AT,
    lineage: dict | None = None,
) -> dict:
    return new_cmb(
        company=COMPANY,
        role=role,
        topic=topic,
        claim={"statement": claim},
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
            {"metric": "gross_margin", "threshold": 0.15, "window": "4Q"}
        ],
        applicable_time_window={"valid_from": "2011-01-01"},
        lineage=lineage or {"evidence_depth": 1},
        importance_score=importance,
        known_at=known_at,
    )


def _grant_independent_access(memory: SovereignMemory, object_id: str) -> None:
    for requester in (ROLE_STR, ROLE_GOV):
        memory.record_access(
            requester,
            object_id,
            producer_role=ROLE_FIN,
            purpose="review",
        )


def test_shared_requires_primary_source_even_with_human_approval(tmp_path):
    memory = _memory(tmp_path)
    cmb = _cmb(source_id="doc:media")
    memory.record_cmb(cmb)
    decision = PromotionGate(memory).evaluate(
        cmb["object_id"],
        target_tier="shared",
        actor="approver:test",
        human_approval=True,
    )
    assert decision["decision"] == "rejected"
    assert any("primary source" in error for error in decision["errors"])


def test_social_promotion_requires_two_independent_accesses(tmp_path):
    memory = _memory(tmp_path)
    cmb = memory.record_cmb(_cmb())
    gate = PromotionGate(memory)
    rejected = gate.evaluate(cmb["object_id"], actor="curator:test")
    assert rejected["decision"] == "rejected"
    assert any("independent access" in error for error in rejected["errors"])

    _grant_independent_access(memory, cmb["object_id"])
    promoted = gate.evaluate(cmb["object_id"], actor="curator:test")
    assert promoted["decision"] == "promoted"
    assert promoted["access_count"] == 2
    assert memory.effective_cmb(cmb["object_id"])["status"] == "shared"


def test_social_promotion_respects_importance_threshold(tmp_path):
    memory = _memory(tmp_path)
    cmb = memory.record_cmb(_cmb(importance=0.3))
    _grant_independent_access(memory, cmb["object_id"])
    decision = PromotionGate(memory).evaluate(cmb["object_id"], actor="curator:test")
    assert decision["decision"] == "rejected"
    assert any("importance" in error for error in decision["errors"])


def test_approved_requires_human_approval(tmp_path):
    memory = _memory(tmp_path)
    cmb = memory.record_cmb(_cmb())
    gate = PromotionGate(memory)
    rejected = gate.evaluate(
        cmb["object_id"], target_tier="approved", actor="approver:test"
    )
    assert rejected["decision"] == "rejected"
    assert any("human approval" in error for error in rejected["errors"])
    promoted = gate.evaluate(
        cmb["object_id"],
        target_tier="approved",
        actor="approver:test",
        human_approval=True,
    )
    assert promoted["decision"] == "promoted"
    assert memory.effective_cmb(cmb["object_id"])["status"] == "approved"


def test_open_factual_conflict_blocks_promotion(tmp_path):
    memory = _memory(tmp_path)
    first = memory.record_cmb(_cmb(claim="margins mean-revert"))
    second = memory.record_cmb(
        _cmb(role="strategic_expansionist", claim="scale sustains margins")
    )
    ConflictRegistrar(memory).register(
        topic="vertical integration",
        party_object_ids=[first["object_id"], second["object_id"]],
        actor="curator:test",
        dimension="factual",
        status="open",
        rationale="same event, different facts",
        known_at=KNOWN_AT,
    )
    decision = PromotionGate(memory).evaluate(
        first["object_id"],
        target_tier="shared",
        actor="approver:test",
        human_approval=True,
    )
    assert decision["decision"] == "rejected"
    assert any("factual conflict" in error for error in decision["errors"])


def test_retracted_source_blocks_promotion(tmp_path):
    memory = _memory(tmp_path)
    cmb = memory.record_cmb(_cmb(source_id="doc:retracted"))
    memory.source_registry = _registry(retracted=True)
    decision = PromotionGate(memory).evaluate(
        cmb["object_id"], actor="approver:test", human_approval=True
    )
    assert decision["decision"] == "rejected"
    assert any("retracted" in error for error in decision["errors"])


def test_demotion_removes_from_shared_projection(tmp_path):
    memory = _memory(tmp_path)
    cmb = memory.record_cmb(_cmb())
    gate = PromotionGate(memory)
    gate.evaluate(
        cmb["object_id"], target_tier="shared", actor="approver:test", human_approval=True
    )
    assert len(memory.federated_query(requester_role=ROLE_STR)) == 1

    gate.demote(cmb["object_id"], actor="approver:test", reason="source retracted")
    assert memory.effective_cmb(cmb["object_id"])["status"] == "retracted"
    assert memory.federated_query(requester_role=ROLE_STR) == []
    shared = (tmp_path / "shared" / "cmb.jsonl").read_text(encoding="utf-8").strip()
    assert shared == ""


def test_conflict_detection_and_scenario_split(tmp_path):
    memory = _memory(tmp_path)
    first = memory.record_cmb(_cmb(claim="margins mean-revert"))
    second = memory.record_cmb(
        _cmb(role="strategic_expansionist", claim="scale sustains margins")
    )
    registrar = ConflictRegistrar(memory)
    candidates = registrar.detect(topic="vertical integration")
    assert len(candidates) == 1
    assert set(candidates[0]["party_object_ids"]) == {
        first["object_id"],
        second["object_id"],
    }

    with pytest.raises(ValueError, match="scenario_mapping"):
        registrar.register(
            topic="vertical integration",
            party_object_ids=[first["object_id"], second["object_id"]],
            actor="curator:test",
            status="scenario-split",
            known_at=KNOWN_AT,
        )

    conflict = registrar.register(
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
    assert conflict["status"] == "scenario-split"
    assert len(memory.conflicts(status="scenario-split")) == 1
    actions = memory.action_log()
    assert any(row["action_type"] == "RegisterConflict" for row in actions)
