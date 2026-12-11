from __future__ import annotations

import json

import pytest

from finval.ontology.ids import role_id
from finval.research.memory import SovereignMemory
from finval.research.models import new_cmb
from finval.research.roles import load_roles
from finval.research.sources import SourceRegistry
from finval.research.validation import CMBValidationError

COMPANY = "002594"
KNOWN_AT = "2026-12-10T00:00:00Z"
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
    *,
    role: str = "financial_conservative",
    topic: str = "vertical integration",
    claim: str = "vertical integration lowers battery cost",
    source_id: str = "filing:test_annual",
    importance: float = 0.7,
    known_at: str = KNOWN_AT,
    driver_key: str | None = "driver_auto_gross_margin",
    evidence: list[dict] | None = None,
    lineage: dict | None = None,
) -> dict:
    claim_obj = {"statement": claim}
    if driver_key:
        claim_obj["driver_key"] = driver_key
    evidence_sources = (
        evidence
        if evidence is not None
        else [
            {
                "source_id": source_id,
                "locator": {"page": 126},
                "quote": "vertical integration lowers battery cost",
                "verification_level": "L1",
                "support": "yes",
                "independence": "independent",
            }
        ]
    )
    return new_cmb(
        company=COMPANY,
        role=role,
        topic=topic,
        claim=claim_obj,
        evidence_sources=evidence_sources,
        confidence="medium",
        confidence_basis="two primary sources",
        counterfactual_conditions=[
            {"metric": "gross_margin", "threshold": 0.15, "window": "4Q"}
        ],
        applicable_time_window={"valid_from": "2011-01-01"},
        lineage=lineage or {"evidence_depth": 1},
        importance_score=importance,
        known_at=known_at,
        perspective="conservative",
    )


def test_two_roles_write_independent_partitions(tmp_path):
    memory = _memory(tmp_path)
    fin = memory.record_cmb(_cmb(role="financial_conservative"))
    strategic = memory.record_cmb(
        _cmb(role="strategic_expansionist", claim="scale sustains the cost advantage")
    )

    assert fin["object_id"].startswith("cmb:002594:financial-conservative:")
    assert strategic["object_id"].startswith("cmb:002594:strategic-expansionist:")
    assert len(memory.cmb_records(ROLE_FIN)) == 1
    assert len(memory.cmb_records(ROLE_STR)) == 1
    assert (
        tmp_path / "roles" / "financial-conservative" / "cmb.jsonl"
    ).exists()
    assert (
        tmp_path / "roles" / "strategic-expansionist" / "cmb.jsonl"
    ).exists()


def test_role_cannot_write_into_another_partition(tmp_path):
    memory = _memory(tmp_path)
    cmb = _cmb(role="strategic_expansionist")
    cmb["producer_role"]["role_id"] = ROLE_FIN
    cmb["producer_role_id"] = ROLE_FIN
    with pytest.raises(ValueError, match="must match producer role"):
        memory.record_cmb(cmb)


def test_append_only_rejects_duplicate_object_id(tmp_path):
    memory = _memory(tmp_path)
    cmb = _cmb()
    memory.record_cmb(cmb)
    with pytest.raises(ValueError, match="already recorded"):
        memory.record_cmb(cmb)


def test_validation_rejects_missing_evidence(tmp_path):
    memory = _memory(tmp_path)
    cmb = _cmb(evidence=[])
    with pytest.raises(CMBValidationError, match="evidence"):
        memory.record_cmb(cmb)


def test_validation_rejects_unobservable_counterfactual(tmp_path):
    memory = _memory(tmp_path)
    cmb = _cmb()
    cmb["counterfactual_conditions"] = [{"note": "feels wrong"}]
    with pytest.raises(CMBValidationError, match="observable"):
        memory.record_cmb(cmb)


def test_validation_rejects_unknown_source(tmp_path):
    memory = _memory(tmp_path)
    cmb = _cmb(source_id="doc:not_registered")
    with pytest.raises(CMBValidationError, match="not registered"):
        memory.record_cmb(cmb)


def test_malformed_cmb_is_wrapped_as_validation_error(tmp_path):
    memory = _memory(tmp_path)
    cmb = _cmb()
    cmb["evidence_sources"] = "not-a-list"
    with pytest.raises(CMBValidationError, match="normalisation"):
        memory.record_cmb(cmb)


def test_unknown_action_type_is_rejected(tmp_path):
    memory = _memory(tmp_path)
    with pytest.raises(ValueError, match="unknown research action"):
        memory.record_action("NotACMB", actor="test:actor")


def test_private_cmb_is_not_returned_by_default_federation(tmp_path):
    memory = _memory(tmp_path)
    cmb = memory.record_cmb(_cmb())
    rows = memory.federated_query(
        requester_role=ROLE_STR,
        as_of="2026-12-10",
    )
    assert rows == []
    assert memory.access_log() == []
    assert len(memory.current_cmbs()) == 1
    assert cmb["object_id"] == memory.get_cmb(cmb["object_id"])["object_id"]


def test_promoted_cmb_is_visible_with_producer_metadata(tmp_path):
    from finval.research.promotion import PromotionGate

    memory = _memory(tmp_path)
    cmb = memory.record_cmb(_cmb())
    gate = PromotionGate(memory)
    decision = gate.evaluate(
        cmb["object_id"], target_tier="shared", actor="approver:test", human_approval=True
    )
    assert decision["decision"] == "promoted"
    assert memory.effective_cmb(cmb["object_id"])["status"] == "shared"
    shared_rows = [
        json.loads(line)
        for line in (tmp_path / "shared" / "cmb.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(shared_rows) == 1

    rows = memory.federated_query(
        requester_role=ROLE_STR,
        as_of="2026-12-10",
        purpose="test query",
    )
    assert len(rows) == 1
    assert rows[0]["producer_role"] == ROLE_FIN
    assert rows[0]["trust_tier"] == "shared"
    assert rows[0]["perspective"] == "conservative"
    assert rows[0]["driver_keys"] == ["driver_auto_gross_margin"]
    assert len(memory.access_log()) == 1
    assert memory.access_count(cmb["object_id"], exclude_role=ROLE_FIN) == 1


def test_federation_as_of_filters_future_claims(tmp_path):
    from finval.research.promotion import PromotionGate

    memory = _memory(tmp_path)
    cmb = memory.record_cmb(_cmb(known_at="2026-12-11T00:00:00Z"))
    PromotionGate(memory).evaluate(
        cmb["object_id"], target_tier="shared", actor="approver:test", human_approval=True
    )
    before = memory.federated_query(
        requester_role=ROLE_STR, as_of="2026-12-10"
    )
    after = memory.federated_query(
        requester_role=ROLE_STR, as_of="2026-12-11"
    )
    assert before == []
    assert len(after) == 1


def test_status_counts_and_action_log(tmp_path):
    memory = _memory(tmp_path)
    memory.record_cmb(_cmb())
    status = memory.status()
    assert status["cmbs"] == 1
    assert status["shared_cmbs"] == 0
    actions = memory.action_log()
    assert [row["action_type"] for row in actions] == ["RecordCMB"]


def test_record_consumption_is_idempotent_by_object_id(tmp_path):
    memory = _memory(tmp_path)
    record = {
        "object_id": "consume:test:v1",
        "version": 1,
        "consumer_role": "valuation_agent:test",
        "cmb_id": None,
        "view_id": "view:test:v1",
        "field_decisions": {},
        "resulting_assumption_id": None,
        "conditions": [],
        "rationale": "test",
        "as_of": "2026-12-10",
        "known_at": KNOWN_AT,
        "status": "draft",
        "supersedes_id": None,
    }
    first = memory.record_consumption(record)
    second = memory.record_consumption(dict(record))
    assert first["object_id"] == second["object_id"]
    assert len(memory.consumptions()) == 1
