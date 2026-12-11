"""Curated source plan loading."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from finval.paths import CONFIG_DIR


def load_source_plan(
    path: str | Path | None = None,
    *,
    company: str = "002594",
) -> dict[str, Any]:
    source = (
        Path(path)
        if path
        else CONFIG_DIR / "research" / company / "sources.yaml"
    )
    if not source.exists():
        raise FileNotFoundError(source)
    data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    sources = data.get("sources")
    if not isinstance(sources, list):
        raise ValueError(f"{source}: sources must be a list")
    normalized = []
    for index, item in enumerate(sources):
        if not isinstance(item, dict):
            raise ValueError(f"{source}: sources[{index}] must be an object")
        source_id = str(item.get("source_id") or "").strip()
        if not source_id:
            raise ValueError(f"{source}: sources[{index}].source_id is required")
        row = dict(item)
        row["source_id"] = source_id
        row.setdefault("kind", "filing" if source_id.startswith("filing:") else "document")
        row.setdefault("status", "pending")
        normalized.append(row)
    return {
        "path": str(source),
        "version": int(data.get("version", 1)),
        "company": str(data.get("company") or company),
        "source_contract_version": str(
            data.get("source_contract_version") or "1"
        ),
        "sources": normalized,
    }
