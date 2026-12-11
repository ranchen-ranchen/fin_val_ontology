"""Research brief normalization.

A brief is the unit of independent research work: company, topic, questions,
personas, a shared source pack, and per-persona claim seeds.  The source pack
is the only evidence surface a persona may cite; the runtime validates every
citation against the source registry before a CMB is recorded.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from finval.research.models import utc_now

DEFAULT_VALID_FROM = "2011-01-01"


def load_brief(path: str | Path) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return normalize_brief(data)


def normalize_brief(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("research brief must be an object")
    company = str(data.get("company") or "002594").removeprefix("company:")
    topic = str(data.get("topic") or "").strip()
    if not topic:
        raise ValueError("brief.topic is required")
    roles = data.get("roles") or []
    if not isinstance(roles, list) or not roles:
        raise ValueError("brief.roles must be a non-empty list")
    source_pack = data.get("source_pack") or []
    if not isinstance(source_pack, list) or not source_pack:
        raise ValueError("brief.source_pack must be a non-empty list")
    normalized_sources = []
    for index, source in enumerate(source_pack):
        if not isinstance(source, dict):
            raise ValueError(f"source_pack[{index}] must be an object")
        source_id = str(source.get("source_id") or "").strip()
        if not source_id:
            raise ValueError(f"source_pack[{index}].source_id is required")
        if not source.get("locator"):
            raise ValueError(f"source_pack[{index}].locator is required")
        if not str(source.get("quote") or "").strip():
            raise ValueError(f"source_pack[{index}].quote is required")
        row = dict(source)
        row["source_id"] = source_id
        row.setdefault("verification_level", "L1")
        row.setdefault("support", "yes")
        row.setdefault("independence", "independent")
        normalized_sources.append(row)
    claims = data.get("claims") or {}
    if not isinstance(claims, dict):
        raise ValueError("brief.claims must be an object keyed by role")
    normalized_claims = {}
    for key, rows in claims.items():
        if not isinstance(rows, list):
            raise ValueError(f"brief.claims[{key!r}] must be a list")
        normalized_claims[str(key)] = [dict(row) for row in rows if isinstance(row, dict)]
    as_of = str(data.get("as_of") or utc_now()[:10])
    known_at = str(data.get("known_at") or f"{as_of}T00:00:00Z")
    return {
        "run_id": data.get("run_id"),
        "company": company,
        "topic": topic,
        "as_of": as_of,
        "known_at": known_at,
        "valid_from": str(data.get("valid_from") or DEFAULT_VALID_FROM),
        "questions": list(data.get("questions") or []),
        "roles": [str(role) for role in roles],
        "source_pack": normalized_sources,
        "claims": normalized_claims,
        "conflict_policy": str(data.get("conflict_policy") or "auto_register"),
        "review_access": bool(data.get("review_access", False)),
        "promotion_decisions": dict(data.get("promotion_decisions") or {}),
        "notes": data.get("notes"),
    }
