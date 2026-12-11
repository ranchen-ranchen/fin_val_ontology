from __future__ import annotations

from finval.ontology.ids import role_id
from finval.research.conflicts import ConflictRegistrar
from finval.research.evaluation import evaluate_memory, render_markdown, write_report
from finval.research.memory import SovereignMemory
from finval.research.models import new_cmb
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


def _cmb(role: str, claim: str) -> dict:
    return new_cmb(
        company=COMPANY,
        role=role,
        topic="vertical integration",
        claim={"statement": claim, "driver_key": "driver_auto_gross_margin"},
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


def _verification(
    cmb: dict,
    source_id: str,
    root: str,
    status: str,
    *,
    roots: int,
) -> dict:
    return {
        "object_id": f"verification:{cmb['object_id']}:{source_id}:v1",
        "cmb_id": cmb["object_id"],
        "source_id": source_id,
        "version": 1,
        "status": "verified",
        "l1_status": "pass",
        "l2_verdict": "supports",
        "l3_root_source_id": root,
        "l3_signals": {
            "corroboration_status": status,
            "independent_source_count": roots,
        },
    }


def test_corroboration_status_counts_cmbs_not_evidence_rows(tmp_path):
    memory = _memory(tmp_path)
    first = _cmb("financial_conservative", "first claim")
    second = _cmb("strategic_expansionist", "second claim")
    memory.record_cmb(first)
    memory.record_cmb(second)
    for index in range(2):
        memory.record_verification(
            _verification(
                first,
                f"source:{index}",
                f"root:{index}",
                "corroborated",
                roots=2,
            )
        )
    memory.record_verification(
        _verification(second, "source:single", "root:single", "single_source", roots=1)
    )

    metrics = evaluate_memory(memory)
    assert metrics["verifications"]["total"] == 3
    assert metrics["verifications"]["independent_roots_distribution"] == {1: 1, 2: 1}
    assert metrics["verifications"]["corroboration_status"] == {
        "corroborated": 1,
        "single_source": 1,
    }


def test_evaluate_memory_metrics(tmp_path):
    memory = _memory(tmp_path)
    first = _cmb("financial_conservative", "margin mean-reverts")
    second = _cmb("strategic_expansionist", "scale sustains margins")
    _approve(memory, first)
    _approve(memory, second)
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
    builder.conflict_index(as_of="2026-12-10")
    memory.record_consumption(
        {
            "object_id": "consume:test:v1",
            "version": 1,
            "consumer_role": "valuation_agent:test",
            "cmb_id": first["object_id"],
            "view_id": memory.views(view_type="coverage")[0]["object_id"],
            "field_decisions": {
                "claim": "accepted",
                "evidence": "accepted",
                "confidence": "rejected_and_replaced",
                "counterfactual": "accepted_as_falsifier",
                "time_window": "qualified",
                "lineage": "traversed",
            },
            "resulting_assumption_id": "assumption:test",
            "conditions": [],
            "rationale": "test",
            "as_of": "2026-12-10",
            "known_at": KNOWN_AT,
            "status": "accepted",
            "supersedes_id": None,
        }
    )

    metrics = evaluate_memory(memory)
    assert metrics["cmbs"]["total"] == 2
    assert metrics["cmbs"]["effective"] == 2
    assert metrics["cmbs"]["by_status"] == {"shared": 2}
    assert metrics["evidence"]["citations"] == 2
    assert metrics["evidence"]["primary_rate"] == 1.0
    assert metrics["lineage"]["derived_cmbs"] == 0
    assert metrics["promotions"]["promoted"] == 2
    assert metrics["conflicts"]["total"] == 1
    assert metrics["conflicts"]["scenario_splits"] == 1
    assert metrics["views"]["by_type"] == {
        "conflict_index": 1,
        "coverage": 1,
        "driver_conditional": 1,
    }
    assert metrics["consumptions"]["accepted"] == 1
    assert metrics["consumptions"]["field_complete_rate"] == 1.0
    assert metrics["actions"]["by_type"]["ConsumeCMB"] == 1

    markdown = render_markdown(metrics)
    assert "# 研究记忆层评估报告" in markdown
    assert "一手比例" in markdown
    assert "不是投资收益回测" in markdown

    paths = write_report(metrics, tmp_path / "report")
    assert (tmp_path / "report" / "evaluation.json").exists()
    assert (tmp_path / "report" / "evaluation.md").exists()
    assert paths["json"].endswith("evaluation.json")
