from __future__ import annotations

import pytest
import yaml

from finval.research.documents import DocumentStore
from finval.research.source_plan import load_source_plan


def test_source_plan_loads_and_ingests_available_entries(tmp_path):
    source_path = tmp_path / "src" / "local.txt"
    source_path.parent.mkdir(parents=True, exist_ok=True)
    source_path.write_text(
        "Vertical integration lowers battery cost.", encoding="utf-8"
    )
    plan_path = tmp_path / "sources.yaml"
    plan_path.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "company": "002594",
                "sources": [
                    {
                        "source_id": "doc:local-doc",
                        "kind": "document",
                        "source_type": "interview",
                        "local_path": str(source_path),
                        "independence_class": "independent_media",
                        "status": "available",
                    },
                    {
                        "source_id": "doc:pending-doc",
                        "kind": "document",
                        "source_type": "media",
                        "status": "pending",
                    },
                ],
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    plan = load_source_plan(plan_path)
    assert len(plan["sources"]) == 2
    assert plan["sources"][1]["kind"] == "document"

    store = DocumentStore("002594", root=tmp_path / "research")
    results = store.ingest_plan(plan)
    statuses = {row["source_id"]: row["status"] for row in results}
    assert statuses["doc:local-doc"] == "ingested"
    assert statuses["doc:pending-doc"] == "pending"
    assert len(store.list()) == 1

    again = store.ingest_plan(plan)
    duplicate = next(
        row for row in again if row["source_id"] == "doc:local-doc"
    )
    assert duplicate["duplicate"] is True
    assert len(store.list()) == 1


def test_real_source_plan_has_filings_and_pending_documents():
    plan = load_source_plan(company="002594")
    assert plan["sources"]
    kinds = {row["kind"] for row in plan["sources"]}
    assert "filing" in kinds
    assert "document" in kinds
    assert any(row["status"] == "pending" for row in plan["sources"])
    assert len(plan["sources"]) == 23
    assert sum(1 for row in plan["sources"] if row["status"] == "available") == 18
    assert sum(1 for row in plan["sources"] if row["status"] == "pending") == 5


def test_source_plan_rejects_missing_source_id(tmp_path):
    plan_path = tmp_path / "bad.yaml"
    plan_path.write_text(
        yaml.safe_dump({"sources": [{"source_type": "media"}]}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="source_id"):
        load_source_plan(plan_path)
