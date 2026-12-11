from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest

from finval.ontology.ids import consumption_id, role_id
from finval.ontology.migrate import write_bundle
from finval.paths import ROOT
from finval.research.archive import archive_research
from finval.research.conflicts import ConflictRegistrar
from finval.research.memory import SovereignMemory
from finval.research.models import new_cmb
from finval.research.promotion import PromotionGate
from finval.research.roles import load_roles
from finval.research.sources import SourceRegistry
from finval.research.views import GovernanceViewBuilder

pytestmark = pytest.mark.requires_extracted

COMPANY = "002594"
KNOWN_AT = "2026-12-10T00:00:00Z"
ROLE_FIN = role_id("financial_conservative")
ROLE_STR = role_id("strategic_expansionist")
TOOL = ROOT / "tools" / "ontology_pglite"


def _cmb(role: str, claim: str) -> dict:
    return new_cmb(
        company=COMPANY,
        role=role,
        topic="vertical integration",
        claim={"statement": claim, "driver_key": "driver_auto_gross_margin"},
        evidence_sources=[
            {
                "source_id": "filing:fy2025_annual",
                "locator": {"page": 126},
                "quote": "垂直整合",
                "verification_level": "L1",
                "support": "yes",
                "independence": "independent",
            }
        ],
        confidence="medium",
        confidence_basis="annual report",
        counterfactual_conditions=[
            {"metric": "gross_margin", "threshold": 15, "window": "4Q"}
        ],
        applicable_time_window={"valid_from": "2011-01-01"},
        lineage={"evidence_depth": 1, "driver_keys": ["driver_auto_gross_margin"]},
        importance_score=0.7,
        known_at=KNOWN_AT,
    )


def test_archive_research_round_trips_into_pglite(ontology_bundle, tmp_path):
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

    first = _cmb("financial_conservative", "margins mean-revert")
    second = _cmb("strategic_expansionist", "scale sustains margins")
    memory.record_cmb(first)
    memory.record_cmb(second)
    gate = PromotionGate(memory)
    for cmb in (first, second):
        decision = gate.evaluate(
            cmb["object_id"],
            target_tier="shared",
            actor="approver:test",
            human_approval=True,
        )
        assert decision["decision"] == "promoted"

    conflict = ConflictRegistrar(memory).register(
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
    coverage = builder.coverage(as_of="2026-12-10")
    driver_view = builder.driver_conditional(
        driver="driver_auto_gross_margin",
        observations=[
            {
                "period": f"FY{2020 + index}",
                "value": 20.0 + index,
                "response": 8.0 + index * 0.5,
                "source_id": first["object_id"],
            }
            for index in range(6)
        ],
        condition={"op": ">=", "threshold": 15},
        as_of="2026-12-10",
    )
    conflict_view = builder.conflict_index(as_of="2026-12-10")

    consume_id = consumption_id("assumption:none", first["object_id"])
    memory.record_consumption(
        {
            "object_id": consume_id,
            "version": 1,
            "consumer_role": "valuation_agent:test",
            "cmb_id": first["object_id"],
            "view_id": coverage["object_id"],
            "field_decisions": {"evidence": "accepted", "confidence": "qualified"},
            "resulting_assumption_id": None,
            "conditions": [],
            "rationale": "draft consumption for archive test",
            "as_of": "2026-12-10",
            "known_at": KNOWN_AT,
            "status": "draft",
            "supersedes_id": None,
        }
    )

    result = archive_research(COMPANY, root=research_root, out_dir=bundle_dir)
    counts = result["counts"]
    assert counts["cmbs"] == 2
    assert counts["conflicts"] == 1
    assert counts["views"] == 3
    assert counts["consumptions"] == 1
    assert counts["actions"] >= 5
    assert counts["cmbs_by_status"] == {"shared": 2}

    # Re-archiving must replace research projections, not duplicate them.
    second_run = archive_research(COMPANY, root=research_root, out_dir=bundle_dir)
    assert second_run["counts"]["objects"] == counts["objects"]
    assert second_run["counts"]["links"] == counts["links"]
    object_ids = [
        json.loads(line)["object_id"]
        for line in (bundle_dir / "objects.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(object_ids) == len(set(object_ids))
    link_keys = [
        (
            row["from_object_id"],
            row["link_type"],
            row["to_object_id"],
        )
        for row in (
            json.loads(line)
            for line in (bundle_dir / "links.jsonl").read_text(encoding="utf-8").splitlines()
        )
    ]
    assert len(link_keys) == len(set(link_keys))

    if shutil.which("node") is None or not (TOOL / "node_modules").exists():
        pytest.skip("run `npm install` in tools/ontology_pglite first")
    check_path = tmp_path / "pglite_check.json"
    safe_env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("ANTHROPIC_", "CLAUDE_", "DEEPSEEK_", "OPENAI_"))
    }
    completed = subprocess.run(
        ["node", str(TOOL / "load_and_check.mjs"), str(bundle_dir), str(check_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        env=safe_env,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    report = json.loads(check_path.read_text(encoding="utf-8"))
    assert report["passed"] is True
    research = report["research"]
    assert research["present"] is True
    assert research["passed"] is True
    assert research["counts"]["cmbs"] == 2
    assert research["counts"]["conflicts"] == 1
    assert research["counts"]["views"] == 3
    assert research["counts"]["consumptions"] == 1
    names = {check["name"] for check in research["checks"]}
    for name in (
        "research:cmb_evidence_coverage",
        "research:shared_cmb_primary_source",
        "research:conflict_parties",
        "research:scenario_split_mapping",
        "research:consumption_chain",
        "research:view_inputs",
        "research:action_types_known",
        "research:cmb_lineage_function",
    ):
        assert name in names
