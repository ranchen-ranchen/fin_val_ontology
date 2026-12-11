"""Load curated real-quote CMB seeds and record them into sovereign memory."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from finval.paths import CONFIG_DIR
from finval.research.memory import SovereignMemory
from finval.research.models import new_cmb
from finval.research.roles import find_role, load_roles


def load_seed(
    path: str | Path | None = None,
    *,
    company: str = "002594",
) -> dict[str, Any]:
    source = (
        Path(path)
        if path
        else CONFIG_DIR / "research" / company / "seed_cmbs.yaml"
    )
    if not source.exists():
        raise FileNotFoundError(source)
    data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    items = data.get("cmbs")
    if not isinstance(items, list) or not items:
        raise ValueError(f"{source}: cmbs must be a non-empty list")
    normalized = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"{source}: cmbs[{index}] must be an object")
        for field in ("role", "topic", "claim"):
            if not str(item.get(field) or "").strip():
                raise ValueError(f"{source}: cmbs[{index}].{field} is required")
        evidence = item.get("evidence")
        if evidence is None:
            for field in ("source_id", "quote"):
                if not str(item.get(field) or "").strip():
                    raise ValueError(
                        f"{source}: cmbs[{index}].{field} is required "
                        "when evidence is not provided"
                    )
        else:
            if not isinstance(evidence, list) or not evidence:
                raise ValueError(
                    f"{source}: cmbs[{index}].evidence must be a non-empty list"
                )
            for evidence_index, row in enumerate(evidence):
                if not isinstance(row, dict):
                    raise ValueError(
                        f"{source}: cmbs[{index}].evidence[{evidence_index}] "
                        "must be an object"
                    )
                for field in ("source_id", "quote"):
                    if not str(row.get(field) or "").strip():
                        raise ValueError(
                            f"{source}: cmbs[{index}].evidence"
                            f"[{evidence_index}].{field} is required"
                        )
        normalized.append(dict(item))
    return {
        "path": str(source),
        "version": int(data.get("version", 1)),
        "company": str(data.get("company") or company),
        "known_at": str(data.get("known_at") or "2026-12-10T00:00:00Z"),
        "valid_from": str(data.get("valid_from") or "2011-01-01"),
        "cmbs": normalized,
    }


def build_seed_cmbs(
    data: dict[str, Any],
    roles: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    roles = roles or load_roles(str(data.get("company") or "002594"))
    cmbs = []
    for item in data.get("cmbs") or []:
        role = find_role(roles, str(item["role"]))
        if role is None:
            raise KeyError(f"unknown role: {item['role']!r}")
        claim = {"statement": str(item["claim"]).strip()}
        if item.get("driver_key"):
            claim["driver_key"] = str(item["driver_key"])
        if item.get("corroboration_required"):
            claim["corroboration_required"] = True
        driver_keys = (
            [str(item["driver_key"])] if item.get("driver_key") else []
        )
        if item.get("evidence"):
            evidence_sources = [
                {
                    "source_id": str(evidence["source_id"]),
                    "locator": evidence.get("locator") or {},
                    "quote": str(evidence["quote"]),
                    "verification_level": str(
                        evidence.get("verification_level") or "L1"
                    ),
                    "support": str(evidence.get("support") or "yes"),
                    "independence": str(
                        evidence.get("independence") or "independent"
                    ),
                }
                for evidence in item["evidence"]
            ]
        else:
            evidence_sources = [
                {
                    "source_id": str(item["source_id"]),
                    "locator": item.get("locator") or {},
                    "quote": str(item["quote"]),
                    "verification_level": "L1",
                    "support": "yes",
                    "independence": "independent",
                }
            ]
        cmbs.append(
            new_cmb(
                company=str(data.get("company") or "002594"),
                role=role["role_id"],
                topic=str(item["topic"]),
                claim=claim,
                evidence_sources=evidence_sources,
                confidence=str(item.get("confidence") or "medium"),
                confidence_basis=str(
                    item.get("confidence_basis") or "curated source"
                ),
                counterfactual_conditions=item.get("counterfactual_conditions")
                or [
                    {
                        "observable": "management_guidance",
                        "condition": "guidance withdrawn or materially cut",
                        "window": "next reporting period",
                    }
                ],
                applicable_time_window={
                    "valid_from": str(
                        item.get("valid_from") or data.get("valid_from")
                    ),
                    "valid_to": item.get("valid_to"),
                },
                lineage={
                    "evidence_depth": 1,
                    "driver_keys": driver_keys,
                },
                claim_type=str(item.get("claim_type") or "strategic"),
                importance_score=item.get("importance_score"),
                known_at=str(item.get("known_at") or data.get("known_at")),
                perspective=role.get("perspective"),
                date=str(item.get("date") or data.get("known_at"))[:10],
            )
        )
    return cmbs


def seed_cmbs(
    memory: SovereignMemory,
    data: dict[str, Any],
    *,
    actor: str = "curator:seed",
) -> list[dict[str, Any]]:
    results = []
    for item, cmb in zip(data.get("cmbs") or [], build_seed_cmbs(data, memory.roles)):
        try:
            row = memory.record_cmb(cmb, actor=actor)
            results.append(
                {
                    "key": item.get("key"),
                    "status": "recorded",
                    "object_id": row["object_id"],
                }
            )
        except Exception as exc:  # noqa: BLE001 - report per seed
            results.append(
                {
                    "key": item.get("key"),
                    "status": "error",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
    return results
