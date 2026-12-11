from __future__ import annotations

from pathlib import Path

from finval.research.dashboard import build_dashboard, build_data
from finval.research.documents import DocumentStore
from finval.research.memory import SovereignMemory
from finval.research.models import new_cmb
from finval.research.promotion import PromotionGate
from finval.research.verification import verify_cmb
from finval.research.views import GovernanceViewBuilder

COMPANY = "002594"
KNOWN_AT = "2026-12-10T00:00:00Z"


def _prepare(tmp_path) -> tuple[DocumentStore, SovereignMemory, dict]:
    store = DocumentStore(COMPANY, root=tmp_path)
    path = tmp_path / "src" / "primary.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("Vertical integration lowers battery cost.", encoding="utf-8")
    document = store.add_path(
        path,
        doc_id="primary",
        source_type="annual_report",
        independence_class="company_primary",
    )
    memory = SovereignMemory(COMPANY, root=tmp_path)
    cmb = new_cmb(
        company=COMPANY,
        role="financial_conservative",
        topic="vertical integration",
        claim={
            "statement": "Vertical integration lowers battery cost.",
            "driver_key": "driver_auto_gross_margin",
        },
        evidence_sources=[
            {
                "source_id": document["object_id"],
                "locator": {"paragraph": 1},
                "quote": "Vertical integration lowers battery cost.",
                "verification_level": "L1",
                "support": "yes",
                "independence": "independent",
            }
        ],
        confidence="medium",
        confidence_basis="dashboard test",
        counterfactual_conditions=[
            {"metric": "gross_margin", "threshold": 15, "window": "4Q"}
        ],
        applicable_time_window={"valid_from": "2011-01-01"},
        lineage={"evidence_depth": 1, "driver_keys": ["driver_auto_gross_margin"]},
        importance_score=0.7,
        known_at=KNOWN_AT,
    )
    memory.record_cmb(cmb)
    verify_cmb(memory, cmb, documents=store)
    decision = PromotionGate(memory, require_verification=True).evaluate(
        cmb["object_id"],
        target_tier="shared",
        actor="approver:test",
        human_approval=True,
    )
    assert decision["decision"] == "promoted"
    builder = GovernanceViewBuilder(memory)
    builder.coverage(as_of="2026-12-10")
    builder.conflict_index(as_of="2026-12-10")
    return store, memory, cmb


def test_unified_dashboard_data_and_html(tmp_path):
    _store, memory, cmb = _prepare(tmp_path)
    data = build_data(
        COMPANY,
        root=tmp_path,
        bundle_dir=tmp_path / "missing-bundle",
        pglite_path=tmp_path / "missing-pglite.json",
    )
    summary = data["summary"]
    assert summary["documents"] == 1
    assert summary["cmbs"] == 1
    assert summary["shared_cmbs"] == 1
    assert summary["evidence_rows"] == 1
    assert summary["l1_pass"] == 1
    assert summary["promoted"] == 1
    assert summary["views"] == 2
    assert summary["pglite_passed"] is False

    workflow_titles = [stage["title"] for stage in data["workflow"]]
    assert workflow_titles[0] == "来源契约"
    assert "估值消费" in workflow_titles
    agent_ids = {row["id"] for row in data["agents"]}
    assert "evidence_auditor" in agent_ids
    assert "valuation_agent" in agent_ids
    assert data["cmbs"][0]["object_id"] == cmb["object_id"]
    assert data["cmbs"][0]["evidence"][0]["l1_status"] == "pass"

    result = build_dashboard(
        COMPANY,
        root=tmp_path,
        bundle_dir=tmp_path / "missing-bundle",
        out=tmp_path / "research_dashboard.html",
    )
    html = Path(result["html"]).read_text(encoding="utf-8")
    assert "全工作流示意图" in html
    assert "Agent 工作台" in html
    assert "CMB 浏览器" in html
    assert "证据核验账本" in html
    assert "估值消费链" in html
    assert cmb["object_id"] in html
    assert "__DATA__" not in html
    assert "<script src=" not in html
    assert "cdn." not in html
    assert result["summary"]["cmbs"] == 1
