from __future__ import annotations

import pytest

from finval.ontology.ids import consumption_id, role_id
from finval.research.evaluation import evaluate_memory
from finval.research.lifecycle import invalidate_source
from finval.research.memory import SovereignMemory
from finval.research.models import new_cmb
from finval.research.promotion import PromotionGate
from finval.research.roles import load_roles
from finval.research.sources import SourceRegistry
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
                }
            }
        ),
    )


def _cmb() -> dict:
    return new_cmb(
        company=COMPANY,
        role="financial_conservative",
        topic="vertical integration",
        claim={"statement": "margin mean-reverts", "driver_key": "driver_auto_gross_margin"},
        evidence_sources=[
            {
                "source_id": "filing:test_annual",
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
        known_at=KNOWN_AT,
    )


def _setup(tmp_path):
    memory = _memory(tmp_path)
    cmb = _cmb()
    memory.record_cmb(cmb)
    PromotionGate(memory).evaluate(
        cmb["object_id"],
        target_tier="shared",
        actor="approver:test",
        human_approval=True,
    )
    view = GovernanceViewBuilder(memory).coverage(as_of="2026-12-10")
    consume_id = consumption_id("assumption:test", cmb["object_id"])
    memory.record_consumption(
        {
            "object_id": consume_id,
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
            "rationale": "test consumption",
            "as_of": "2026-12-10",
            "known_at": KNOWN_AT,
            "status": "accepted",
            "supersedes_id": None,
        }
    )
    return memory, cmb, view, consume_id


def test_source_retraction_invalidates_cmbs_views_and_consumption(tmp_path):
    memory, cmb, view, consume_id = _setup(tmp_path)
    result = invalidate_source(
        memory,
        "filing:test_annual",
        actor="auditor:test",
        reason="source retracted by issuer",
    )
    assert result["affected_cmbs"] == [cmb["object_id"]]
    assert result["invalidated_views"]
    assert result["invalidated_consumptions"]

    effective = memory.effective_cmb(cmb["object_id"])
    assert effective["status"] == "retracted"
    assert memory.federated_query(requester_role=ROLE_STR) == []

    latest_view = memory.views(view_type="coverage")[0]
    assert latest_view["status"] == "invalidated"
    assert latest_view["supersedes_id"] == view["object_id"]

    consumptions = memory.consumptions()
    old = [row for row in consumptions if row["object_id"] == consume_id][0]
    new = [row for row in consumptions if row["object_id"].endswith(":invalidated")][0]
    assert old["status"] == "accepted"
    assert new["status"] == "rejected"
    assert new["supersedes_id"] == consume_id
    assert new["field_decisions"]["basis_invalidated"] is True

    actions = [row["action_type"] for row in memory.action_log()]
    assert "DemoteCMB" in actions
    metrics = evaluate_memory(memory)
    assert metrics["consumptions"]["basis_invalidated"] == 1
    assert metrics["views"]["invalidated"] == 1

    repromotion = PromotionGate(memory).evaluate(
        cmb["object_id"],
        target_tier="shared",
        actor="approver:test",
        human_approval=True,
    )
    assert repromotion["decision"] == "rejected"
    assert any("retracted" in error for error in repromotion["errors"])


def test_unrelated_source_retraction_does_not_invalidate(tmp_path):
    memory, cmb, view, _ = _setup(tmp_path)
    result = invalidate_source(
        memory,
        "filing:other",
        actor="auditor:test",
        reason="unrelated",
    )
    assert result["affected_cmbs"] == []
    assert result["invalidated_views"] == []
    assert memory.effective_cmb(cmb["object_id"])["status"] == "shared"
    assert memory.views(view_type="coverage")[0]["object_id"] == view["object_id"]
