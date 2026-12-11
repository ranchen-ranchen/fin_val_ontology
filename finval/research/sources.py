"""Source registry for research evidence.

The registry intentionally accepts either an ontology bundle directory
(``filings.jsonl`` + ``documents.jsonl``) or an explicit source map for tests.
It answers three questions the promotion gate needs: does the source exist, is
it primary, and has it been retracted.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from finval.paths import DATA_DIR, research_dir


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8").strip()
    return [json.loads(line) for line in text.splitlines()] if text else []


class SourceRegistry:
    def __init__(self, sources: dict[str, dict[str, Any]] | None = None) -> None:
        self.sources = dict(sources or {})

    @classmethod
    def from_company(
        cls,
        code: str = "002594",
        *,
        bundle_dir: str | Path | None = None,
        research_root: str | Path | None = None,
    ) -> "SourceRegistry":
        root = Path(bundle_dir) if bundle_dir else DATA_DIR / "ontology" / code
        docs_root = (
            Path(research_root) if research_root else research_dir(code)
        )
        sources: dict[str, dict[str, Any]] = {}
        for row in _read_jsonl(root / "filings.jsonl"):
            sources[row["object_id"]] = {
                "kind": "filing",
                "independence_class": "company_primary",
                "status": "active",
            }
        for row in _read_jsonl(root / "documents.jsonl"):
            sources[row["object_id"]] = {
                "kind": "document",
                "independence_class": row.get("independence_class")
                or "derivative",
                "status": row.get("status") or "active",
                "root_source_id": row.get("root_source_id"),
                "parent_doc_id": row.get("parent_doc_id"),
                "content_hash": row.get("content_hash"),
                "canonical_url": row.get("canonical_url"),
                "source_type": row.get("source_type"),
                "publisher": row.get("publisher"),
            }
        # Research documents may live beside the sovereign stores before the
        # ontology archive is rebuilt.
        for row in _read_jsonl(docs_root / "documents.jsonl"):
            sources[row["object_id"]] = {
                "kind": "document",
                "independence_class": row.get("independence_class")
                or "derivative",
                "status": row.get("status") or "active",
                "root_source_id": row.get("root_source_id"),
                "parent_doc_id": row.get("parent_doc_id"),
                "content_hash": row.get("content_hash"),
                "canonical_url": row.get("canonical_url"),
                "source_type": row.get("source_type"),
                "publisher": row.get("publisher"),
            }
        return cls(sources)

    @property
    def known_ids(self) -> set[str]:
        return set(self.sources)

    def exists(self, source_id: str) -> bool:
        return source_id in self.sources

    def independence(self, source_id: str) -> str | None:
        return self.sources.get(source_id, {}).get("independence_class")

    def is_primary(self, source_id: str) -> bool:
        if source_id in self.sources:
            return self.independence(source_id) in {
                "company_primary",
                "regulator_primary",
            }
        return str(source_id).startswith("filing:")

    def is_retracted(self, source_id: str) -> bool:
        return self.sources.get(source_id, {}).get("status") == "retracted"

    def as_dict(self) -> dict[str, dict[str, Any]]:
        return {key: dict(value) for key, value in self.sources.items()}
