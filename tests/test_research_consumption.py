from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest

from finval.cli import build_parser
from finval.ontology.actions import ActionService
from finval.ontology.api import OntologyStore
from finval.ontology.ids import role_id
from finval.ontology.migrate import write_bundle
from finval.paths import ROOT
from finval.research.archive import archive_research
from finval.research.conflicts import ConflictRegistrar
from finval.research.consumption import (
    AssumptionDeriver,
    ResearchProposalError,
    latest_scenario_ids,
    validate_research_proposal,
)
from finval.research.memory import SovereignMemory
from finval.research.models import new_cmb
from finval.research.roles import load_roles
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
            }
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
) -> dict:
    return new_cmb(
        company=COMPANY,
        role=role,
        topic="vertical integration",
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


def _views(memory: SovereignMemory, cmb: dict, *, n: int = 6):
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
    coverage = builder.coverage(as_of=AS_OF)
    return view, coverage


def test_derive_conditional_assumption_and_draft_consumption(tmp_path):
    memory = _memory(tmp_path)
    cmb = _cmb()
    _approve(memory, cmb)
    view, _ = _views(memory, cmb, n=6)
    deriver = AssumptionDeriver(memory, as_of=AS_OF)
    result = deriver.derive("driver_auto_gross_margin", period="FY2027E", scenarios=("base",))
    proposal = result["proposals"]["base"]

    assert result["status"] == "proposed"
    assert result["coverage_count"] == 1
    assert proposal["value"] == pytest.approx(20.5)
    assert proposal["values"] == {
        "bear": pytest.approx(18.5),
        "base": pytest.approx(20.5),
        "bull": pytest.approx(22.5),
    }
    assert proposal["confidence"] == "medium"
    assert proposal["low_sample"] is False
    assert "gross_margin" in proposal["falsifier"]
    assert proposal["citations"][0]["view_id"] == view["object_id"]
    assert proposal["citations"][0]["cmb_ids"] == [cmb["object_id"]]

    drafts = [row for row in memory.consumptions() if row["status"] == "draft"]
    assert len(drafts) == 1
    decisions = drafts[0]["field_decisions"]
    assert decisions["confidence"] == "rejected_and_replaced"
    assert decisions["assigned_confidence"] == "medium"
    assert decisions["assigned_value"] == pytest.approx(20.5)
    assert drafts[0]["resulting_assumption_id"] is None


def test_derive_cross_driver_assumption_requires_matching_response_driver(tmp_path):
    memory = _memory(tmp_path)
    cmb = _cmb()
    _approve(memory, cmb)
    builder = GovernanceViewBuilder(memory)
    observations = [
        {
            "period": f"FY{2020 + index}",
            "value": 20.0 + index,
            "response": 10.0 + index,
            "source_id": cmb["object_id"],
        }
        for index in range(6)
    ]
    view = builder.driver_conditional(
        driver="driver_auto_gross_margin",
        response_driver="driver_capex_pct_revenue",
        observations=observations,
        condition={"op": ">=", "threshold": 15},
        as_of=AS_OF,
    )
    builder.coverage(as_of=AS_OF)
    deriver = AssumptionDeriver(memory, as_of=AS_OF)
    result = deriver.derive(
        "driver_capex_pct_revenue",
        condition_driver="driver_auto_gross_margin",
        period="FY2027E",
        scenarios=("base",),
    )
    proposal = result["proposals"]["base"]
    assert result["condition_driver"] == "driver_auto_gross_margin"
    assert proposal["driver"] == "driver_capex_pct_revenue"
    assert proposal["condition_driver"] == "driver_auto_gross_margin"
    assert proposal["condition"]["metric"] == "driver_auto_gross_margin"
    assert proposal["value"] == pytest.approx(12.5)
    assert proposal["values"] == {
        "bear": pytest.approx(14.5),
        "base": pytest.approx(12.5),
        "bull": pytest.approx(10.5),
    }
    assert proposal["unit"] == "%"
    assert proposal["citations"][0]["view_id"] == view["object_id"]

    mismatch = deriver.derive(
        "driver_auto_gross_margin",
        condition_driver="driver_auto_gross_margin",
        period="FY2027E",
        scenarios=("base",),
    )
    assert mismatch["status"] == "insufficient_coverage"
    assert "no driver_conditional view" in mismatch["reason"]


def test_low_sample_view_produces_low_confidence(tmp_path):
    memory = _memory(tmp_path)
    cmb = _cmb()
    _approve(memory, cmb)
    _views(memory, cmb, n=3)
    result = AssumptionDeriver(memory, as_of=AS_OF).derive(
        "driver_auto_gross_margin", scenarios=("base",)
    )
    proposal = result["proposals"]["base"]
    assert proposal["low_sample"] is True
    assert proposal["confidence"] == "low"
    assert proposal["value"] == pytest.approx(19.0)
    assert proposal["values"]["bear"] == pytest.approx(18.0)
    assert proposal["values"]["bull"] == pytest.approx(20.0)


def test_missing_view_is_insufficient_coverage(tmp_path):
    memory = _memory(tmp_path)
    result = AssumptionDeriver(memory, as_of=AS_OF).derive(
        "driver_auto_gross_margin", scenarios=("base",)
    )
    assert result["status"] == "insufficient_coverage"
    assert result["proposals"] == {}
    assert memory.consumptions() == []


def test_conflict_mapping_is_attached_not_averaged(tmp_path):
    memory = _memory(tmp_path)
    first = _cmb(claim="margin mean-reverts")
    second = _cmb(role="strategic_expansionist", claim="scale sustains margins")
    _approve(memory, first)
    _approve(memory, second)
    _views(memory, first, n=6)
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
    GovernanceViewBuilder(memory).conflict_index(as_of=AS_OF)

    result = AssumptionDeriver(memory, as_of=AS_OF).derive(
        "driver_auto_gross_margin", scenarios=("bear", "base", "bull")
    )
    proposal = result["proposals"]["base"]
    assert proposal["conflict_ids"]
    assert proposal["scenario_conflict_mapping"]
    assert list(proposal["scenario_conflict_mapping"].values())[0] == {
        "bear": ROLE_FIN,
        "bull": ROLE_STR,
    }
    assert proposal["confidence"] == "medium"


def test_proposal_validation_rejects_bad_values(tmp_path):
    memory = _memory(tmp_path)
    cmb = _cmb()
    _approve(memory, cmb)
    _views(memory, cmb, n=6)
    proposal = AssumptionDeriver(memory, as_of=AS_OF).derive(
        "driver_auto_gross_margin", scenarios=("base",)
    )["proposals"]["base"]

    bad = dict(proposal)
    bad["value"] = 999
    with pytest.raises(ResearchProposalError, match="outside driver range"):
        validate_research_proposal(bad, memory=memory)

    bad = dict(proposal)
    bad["falsifier"] = ""
    with pytest.raises(ResearchProposalError, match="falsifier"):
        validate_research_proposal(bad, memory=memory)

    bad = dict(proposal)
    bad["low_sample"] = True
    bad["confidence"] = "high"
    with pytest.raises(ResearchProposalError, match="low_sample"):
        validate_research_proposal(bad, memory=memory)


def test_apply_integrates_with_action_service_and_archive(ontology_bundle, tmp_path):
    bundle_dir = tmp_path / "bundle"
    research_root = tmp_path / "research"
    write_bundle(ontology_bundle, bundle_dir)
    registry = SourceRegistry.from_company(COMPANY, bundle_dir=bundle_dir)
    memory = SovereignMemory(
        COMPANY,
        root=research_root,
        roles=load_roles(COMPANY),
        source_registry=registry,
    )
    cmb = _cmb(source_id="filing:fy2025_annual")
    _approve(memory, cmb)
    _views(memory, cmb, n=6)

    store = OntologyStore.from_dir(bundle_dir)
    service = ActionService(store=store, out_dir=bundle_dir / "actions")
    scenario_ids = latest_scenario_ids(store)
    assert scenario_ids["base"] == "scenario:base:v1"

    deriver = AssumptionDeriver(memory, as_of=AS_OF)
    derivation = deriver.derive(
        "driver_auto_gross_margin", period="FY2027E", scenarios=("base",)
    )
    result = deriver.apply(
        derivation,
        service,
        scenario_ids=scenario_ids,
        actor="analyst:research",
        reason="P5 test",
        approve=True,
        publish=True,
    )
    applied = result["applied"][0]
    assert applied["new_scenario_id"] == "scenario:base:v2"
    assert applied["assumption_id"].startswith("assumption:")
    assert applied["approval"] is not None
    assert applied["publication"] is not None

    applied_assumptions = [
        row
        for row in store.typed["assumption"]
        if row["scenario_id"] == applied["new_scenario_id"]
        and row["metric_key"] == "driver_auto_gross_margin"
        and row["period"] == "FY2027E"
    ]
    assert len(applied_assumptions) == 1
    assert float(applied_assumptions[0]["value"]) == pytest.approx(20.5)

    accepted = [row for row in memory.consumptions() if row["status"] == "accepted"]
    assert len(accepted) == 1
    assert accepted[0]["resulting_assumption_id"] == applied["assumption_id"]
    assert accepted[0]["cmb_id"] == cmb["object_id"]
    actions = [row["action_type"] for row in memory.action_log()]
    assert "ConsumeCMB" in actions

    archived = archive_research(COMPANY, root=research_root, out_dir=bundle_dir)
    assert archived["counts"]["consumptions"] >= 2
    assert archived["counts"]["cmbs"] == 1

    tool = ROOT / "tools" / "ontology_pglite"
    if shutil.which("node") is None or not (tool / "node_modules").exists():
        pytest.skip("run `npm install` in tools/ontology_pglite first")
    check_path = tmp_path / "pglite_check.json"
    safe_env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("ANTHROPIC_", "CLAUDE_", "DEEPSEEK_", "OPENAI_"))
    }
    completed = subprocess.run(
        ["node", str(tool / "load_and_check.mjs"), str(bundle_dir), str(check_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        env=safe_env,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    report = json.loads(check_path.read_text(encoding="utf-8"))
    assert report["passed"] is True
    assert report["research"]["present"] is True
    assert report["research"]["passed"] is True
    assert report["research"]["counts"]["consumptions"] == 2
    names = {check["name"] for check in report["research"]["checks"]}
    assert "research:consumption_chain" in names


def test_research_consume_cli_emits_derivation(tmp_path, capsys):
    memory = _memory(tmp_path)
    cmb = _cmb()
    _approve(memory, cmb)
    _views(memory, cmb, n=6)

    args = build_parser().parse_args(
        [
            "research-consume",
            "--root",
            str(tmp_path),
            "--driver",
            "driver_auto_gross_margin",
            "--period",
            "FY2027E",
            "--scenario",
            "base",
        ]
    )
    assert args.func(args) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "proposed"
    assert payload["proposals"]["base"]["value"] == pytest.approx(20.5)
    assert payload["proposals"]["base"]["confidence"] == "medium"
