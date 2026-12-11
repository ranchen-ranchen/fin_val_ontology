from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest

from finval.ontology.api import OntologyStore
from finval.ontology.migrate import write_bundle
from finval.paths import ROOT
from finval.research.archive import archive_research
from finval.research.documents import DocumentStore
from finval.research.memory import SovereignMemory
from finval.research.models import new_cmb
from finval.research.promotion import PromotionGate
from finval.research.roles import load_roles
from finval.research.verification import RuleBasedSupportJudge, verify_cmb

COMPANY = "002594"
KNOWN_AT = "2026-12-10T00:00:00Z"
TOOL = ROOT / "tools" / "ontology_pglite"


def _doc(
    store: DocumentStore,
    name: str,
    text: str,
    *,
    independence: str = "independent_media",
) -> dict:
    path = store.root / "src" / f"{name}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return store.add_path(
        path,
        doc_id=name,
        source_type="interview",
        independence_class=independence,
    )


def _memory(store: DocumentStore) -> SovereignMemory:
    return SovereignMemory(
        COMPANY,
        root=store.root,
        roles=load_roles(COMPANY),
        source_registry=store.to_source_registry(),
    )


def _cmb(
    documents: list[dict],
    *,
    claim: str = "vertical integration lowers battery cost",
    quote: str = "Vertical integration lowers battery cost.",
    quotes: list[str] | None = None,
    corroboration: bool = False,
    topic: str = "vertical integration",
) -> dict:
    claim_obj = {"statement": claim}
    if corroboration:
        claim_obj["corroboration_required"] = True
    evidence = [
        {
            "source_id": document["object_id"],
            "locator": {"paragraph": 1},
            "quote": quotes[index] if quotes else quote,
            "verification_level": "L1",
            "support": "yes",
            "independence": "independent",
        }
        for index, document in enumerate(documents)
    ]
    return new_cmb(
        company=COMPANY,
        role="financial_conservative",
        topic=topic,
        claim=claim_obj,
        evidence_sources=evidence,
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


def test_l1_l2_l3_single_source(tmp_path):
    store = DocumentStore(COMPANY, root=tmp_path)
    document = _doc(
        store,
        "primary",
        "Vertical integration lowers battery cost.",
        independence="company_primary",
    )
    memory = _memory(store)
    cmb = _cmb([document])
    memory.record_cmb(cmb)
    result = verify_cmb(
        memory, cmb, documents=store, registry=store.to_source_registry()
    )
    assert result["status"] == "verified"
    assert result["l1_pass"] == 1
    assert result["l2_verdicts"] == {"supports": 1}
    assert result["independent_source_count"] == 1
    assert result["corroboration_status"] == "single_source"
    rows = memory.verifications_for(cmb["object_id"])
    assert len(rows) == 1
    assert rows[0]["l1_status"] == "pass"
    assert rows[0]["l2_verdict"] == "supports"
    assert rows[0]["l3_class"] == "independent"
    assert any(
        action["action_type"] == "VerifyEvidence"
        for action in memory.action_log()
    )


def test_numeric_claim_with_matching_table_numbers_supports(tmp_path):
    store = DocumentStore(COMPANY, root=tmp_path)
    document = _doc(
        store,
        "table",
        "Inventory 138,420,580,000.00 116,036,237,000.00",
        independence="company_primary",
    )
    memory = _memory(store)
    cmb = _cmb(
        [document],
        claim="Inventory was 138,420,580,000.00 and prior 116,036,237,000.00",
        quote="Inventory 138,420,580,000.00 116,036,237,000.00",
        topic="inventory",
    )
    memory.record_cmb(cmb)
    result = verify_cmb(
        memory, cmb, documents=store, registry=store.to_source_registry()
    )
    assert result["l2_verdicts"] == {"supports": 1}
    assert result["status"] == "verified"


def test_l2_does_not_treat_bu_tong_or_bu_duan_as_negation():
    judge = RuleBasedSupportJudge()
    claim = {"statement": "垂直整合能够压缩供应链成本"}
    quote = (
        "垂直整合能够压缩供应链成本，并为不同价位车型提供方案；"
        "技术不断迭代，未来仍有降本空间。"
    )
    result = judge.judge(claim, quote, "")
    assert result["verdict"] == "supports"


def test_l2_not_supporting_and_contradicts(tmp_path):
    store = DocumentStore(COMPANY, root=tmp_path)
    cost = _doc(store, "cost", "Vertical integration lowers battery cost.")
    margin = _doc(store, "margin", "Gross margin will fall in 2027.")
    memory = _memory(store)

    unsupported = _cmb(
        [cost],
        claim="Revenue will double next year.",
        quote="Vertical integration lowers battery cost.",
        topic="revenue",
    )
    memory.record_cmb(unsupported)
    first = verify_cmb(
        memory, unsupported, documents=store, registry=store.to_source_registry()
    )
    assert first["l2_verdicts"] == {"not_supporting": 1}
    assert first["status"] == "failed"

    contradicted = _cmb(
        [margin],
        claim="Gross margin will rise in 2027.",
        quote="Gross margin will fall in 2027.",
        topic="margin",
    )
    memory.record_cmb(contradicted)
    second = verify_cmb(
        memory, contradicted, documents=store, registry=store.to_source_registry()
    )
    assert second["l2_verdicts"] == {"contradicts": 1}
    assert second["l2_contradictions"] == 1


def test_independent_roots_corroborate(tmp_path):
    store = DocumentStore(COMPANY, root=tmp_path)
    first = _doc(
        store,
        "first",
        "Vertical integration lowers battery cost.",
        independence="company_primary",
    )
    second = _doc(
        store,
        "second",
        "The company makes its own batteries, so battery cost is lower than peers.",
        independence="independent_media",
    )
    memory = _memory(store)
    cmb = _cmb(
        [first, second],
        quotes=[
            "Vertical integration lowers battery cost.",
            "The company makes its own batteries, so battery cost is lower than peers.",
        ],
        corroboration=True,
    )
    memory.record_cmb(cmb)
    result = verify_cmb(
        memory, cmb, documents=store, registry=store.to_source_registry()
    )
    assert result["independent_source_count"] == 2
    assert result["corroboration_status"] == "corroborated"
    decision = PromotionGate(memory, require_verification=True).evaluate(
        cmb["object_id"],
        target_tier="shared",
        actor="approver:test",
        human_approval=True,
    )
    assert decision["decision"] == "promoted"
    assert decision["verification"]["independent_source_count"] == 2


def test_syndicated_reprints_are_one_root(tmp_path):
    store = DocumentStore(COMPANY, root=tmp_path)
    original = _doc(
        store,
        "original",
        "Vertical integration lowers battery cost significantly. "
        "The company expanded capacity in 2024 and 2025.",
        independence="company_primary",
    )
    reprint = _doc(
        store,
        "reprint",
        "Vertical integration lowers battery cost significantly. "
        "The company expanded capacity in 2024 and 2025. "
        "Reprinted by another outlet.",
        independence="independent_media",
    )
    assert reprint["root_source_id"] == original["object_id"]
    memory = _memory(store)
    cmb = _cmb(
        [original, reprint],
        claim="vertical integration lowers battery cost significantly",
        quote="Vertical integration lowers battery cost significantly.",
        corroboration=True,
    )
    memory.record_cmb(cmb)
    result = verify_cmb(
        memory, cmb, documents=store, registry=store.to_source_registry()
    )
    assert result["independent_source_count"] == 1
    assert result["corroboration_status"] == "single_source"
    decision = PromotionGate(memory, require_verification=True).evaluate(
        cmb["object_id"],
        target_tier="shared",
        actor="approver:test",
        human_approval=True,
    )
    assert decision["decision"] == "rejected"
    assert any("independent roots" in error for error in decision["errors"])


def test_promotion_requires_verification(tmp_path):
    store = DocumentStore(COMPANY, root=tmp_path)
    document = _doc(
        store,
        "primary",
        "Vertical integration lowers battery cost.",
        independence="company_primary",
    )
    memory = _memory(store)
    cmb = _cmb([document])
    memory.record_cmb(cmb)
    gate = PromotionGate(memory, require_verification=True)
    missing = gate.evaluate(
        cmb["object_id"], actor="approver:test", human_approval=True
    )
    assert missing["decision"] == "rejected"
    assert any("missing verification" in error for error in missing["errors"])

    verify_cmb(memory, cmb, documents=store, registry=store.to_source_registry())
    promoted = gate.evaluate(
        cmb["object_id"], actor="approver:test", human_approval=True
    )
    assert promoted["decision"] == "promoted"
    assert promoted["verification"]["l1_all_pass"] is True


def test_promotion_rejects_l2_contradiction(tmp_path):
    store = DocumentStore(COMPANY, root=tmp_path)
    document = _doc(
        store,
        "margin",
        "Gross margin will fall in 2027.",
        independence="company_primary",
    )
    memory = _memory(store)
    cmb = _cmb(
        [document],
        claim="Gross margin will rise in 2027.",
        quote="Gross margin will fall in 2027.",
        topic="margin",
    )
    memory.record_cmb(cmb)
    result = verify_cmb(
        memory, cmb, documents=store, registry=store.to_source_registry()
    )
    assert result["l2_contradictions"] == 1
    decision = PromotionGate(memory, require_verification=True).evaluate(
        cmb["object_id"],
        target_tier="shared",
        actor="approver:test",
        human_approval=True,
    )
    assert decision["decision"] == "rejected"
    assert any("contradiction" in error for error in decision["errors"])


def test_verification_is_versioned(tmp_path):
    store = DocumentStore(COMPANY, root=tmp_path)
    document = _doc(
        store,
        "primary",
        "Vertical integration lowers battery cost.",
        independence="company_primary",
    )
    memory = _memory(store)
    cmb = _cmb([document])
    memory.record_cmb(cmb)
    first = verify_cmb(
        memory, cmb, documents=store, registry=store.to_source_registry()
    )
    second = verify_cmb(
        memory, cmb, documents=store, registry=store.to_source_registry()
    )
    assert first["verifications"] != second["verifications"]
    latest = memory.verifications_for(cmb["object_id"])
    assert len(latest) == 1
    assert latest[0]["version"] == 2
    assert latest[0]["supersedes_id"] == first["verifications"][0]
    all_rows = memory.verifications(
        cmb_id=cmb["object_id"], include_all_versions=True
    )
    assert len(all_rows) == 2


def test_archive_mirrors_verification_and_pglite_passes(ontology_bundle, tmp_path):
    bundle_dir = tmp_path / "bundle"
    research_root = tmp_path / "research"
    write_bundle(ontology_bundle, bundle_dir)
    store = DocumentStore(COMPANY, root=research_root)
    document = _doc(
        store,
        "primary",
        "Vertical integration lowers battery cost.",
        independence="company_primary",
    )
    memory = _memory(store)
    cmb = _cmb([document])
    memory.record_cmb(cmb)
    verify_cmb(memory, cmb, documents=store, registry=store.to_source_registry())
    decision = PromotionGate(memory, require_verification=True).evaluate(
        cmb["object_id"],
        target_tier="shared",
        actor="approver:test",
        human_approval=True,
    )
    assert decision["decision"] == "promoted"
    archive_research(COMPANY, root=research_root, out_dir=bundle_dir)

    store_after = OntologyStore.from_dir(bundle_dir)
    link = next(
        row
        for row in store_after.links
        if row["from_object_id"] == cmb["object_id"]
        and row["link_type"] == "CITES"
    )
    verification = link["properties"]["verification"]
    assert verification["l1_status"] == "pass"
    assert verification["l2_verdict"] == "supports"
    assert verification["l3_class"] == "independent"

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
    assert report["research"]["present"] is True
    assert report["research"]["passed"] is True
    names = {check["name"] for check in report["research"]["checks"]}
    assert "research:verification_l1_pass" in names
    assert "research:verification_l2_support" in names
    assert "research:verification_l3_known" in names
