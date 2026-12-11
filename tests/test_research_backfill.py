from __future__ import annotations

from finval.research.backfill import backfill, render_markdown, write_report
from finval.research.documents import DocumentStore
from finval.research.memory import SovereignMemory
from finval.research.models import new_cmb
from finval.research.roles import load_roles

COMPANY = "002594"
KNOWN_AT = "2026-12-10T00:00:00Z"


def _doc(store: DocumentStore) -> dict:
    path = store.root / "src" / "primary.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "Vertical integration lowers battery cost.", encoding="utf-8"
    )
    return store.add_path(
        path,
        doc_id="primary",
        source_type="interview",
        independence_class="company_primary",
    )


def _memory(store: DocumentStore) -> SovereignMemory:
    return SovereignMemory(
        COMPANY,
        root=store.root,
        roles=load_roles(COMPANY),
        source_registry=store.to_source_registry(),
    )


def _cmb(
    document: dict,
    *,
    quote: str,
    topic: str,
    claim: str = "vertical integration lowers battery cost",
) -> dict:
    return new_cmb(
        company=COMPANY,
        role="financial_conservative",
        topic=topic,
        claim={"statement": claim},
        evidence_sources=[
            {
                "source_id": document["object_id"],
                "locator": {"paragraph": 1},
                "quote": quote,
                "verification_level": "L1",
                "support": "yes",
                "independence": "independent",
            }
        ],
        confidence="medium",
        confidence_basis="test",
        counterfactual_conditions=[
            {"metric": "gross_margin", "threshold": 15, "window": "4Q"}
        ],
        applicable_time_window={"valid_from": "2011-01-01"},
        lineage={"evidence_depth": 1},
        importance_score=0.7,
        known_at=KNOWN_AT,
    )


def test_backfill_reports_pass_and_failure(tmp_path):
    store = DocumentStore(COMPANY, root=tmp_path)
    document = _doc(store)
    memory = _memory(store)
    memory.record_cmb(
        _cmb(
            document,
            quote="Vertical integration lowers battery cost.",
            topic="good",
        )
    )
    memory.record_cmb(
        _cmb(
            document,
            claim="Revenue will double next year.",
            quote="Vertical integration lowers battery cost.",
            topic="bad",
        )
    )
    payload = backfill(
        memory, documents=store, registry=store.to_source_registry()
    )
    summary = payload["summary"]
    assert summary["total"] == 2
    assert summary["verified"] == 1
    assert summary["failed"] == 1
    assert summary["l1_pass"] == 2
    assert summary["l2_verdicts"]["supports"] == 1
    assert summary["l2_verdicts"]["not_supporting"] == 1
    assert summary["single_source"] == 1

    markdown = render_markdown(payload)
    assert "# 研究证据回填报告" in markdown
    assert "不是投资收益回测" in markdown

    paths = write_report(payload, tmp_path / "report")
    assert (tmp_path / "report" / "backfill.json").exists()
    assert (tmp_path / "report" / "backfill.md").exists()
    assert paths["json"].endswith("backfill.json")
