"""Archive research memory into the ontology bundle.

The archive merges research objects/links into the existing bundle files and
writes the research typed projections consumed by the PGlite research block.
Only shared/approved (and explicitly disputed) CMBs leave the sovereign layer.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from finval.ontology.models import (
    DOCUMENT_SOURCE_TYPES,
    RESEARCH_ACTION_TYPES,
    SOURCE_INDEPENDENCE_CLASSES,
)
from finval.paths import DATA_DIR
from finval.research.memory import SovereignMemory
from finval.research.models import utc_now
from finval.research.sources import SourceRegistry
from finval.research.validation import find_driver_keys, primary_source_count

RESEARCH_OBJECT_TYPES = {
    "Document",
    "CognitiveBlock",
    "ResearchRole",
    "ResearchSession",
    "Conflict",
    "ConsumptionRecord",
    "ResearchView",
}
RESEARCH_LINK_TYPES = {
    "CITES",
    "ABOUT",
    "PRODUCED_BY",
    "CONFLICT_PARTY",
    "CONFLICT_OVER",
    "BASIS_OF",
    "INFORMED_BY",
    "VIEW_USES",
    "INVALIDATES",
}
ARCHIVE_STATUSES = {"shared", "approved", "disputed"}


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8").strip()
    return [json.loads(line) for line in text.splitlines()] if text else []


def _write_jsonl(path: Path, rows: Iterable[dict[str, Any]], key) -> int:
    materialized = sorted(rows, key=key)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in materialized:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    return len(materialized)


def _object_row(
    object_id: str,
    object_type: str,
    version: int,
    display_name: str,
    properties: dict[str, Any],
    *,
    known_at: str,
    valid_from: str | None = None,
    valid_to: str | None = None,
) -> dict[str, Any]:
    recorded_at = utc_now()
    return {
        "object_id": object_id,
        "object_type": object_type,
        "version": int(version),
        "display_name": display_name,
        "properties": properties,
        "valid_from": valid_from,
        "valid_to": valid_to,
        "known_at": known_at,
        "recorded_at": recorded_at,
        "recorded_by": "system:research_archive",
        "supersedes_version": None,
        "change_reason": "research archive",
        "created_at": recorded_at,
        "created_by": "system:research_archive",
    }


def _link_row(
    from_object_id: str,
    link_type: str,
    to_object_id: str,
    *,
    known_at: str,
    properties: dict[str, Any] | None = None,
    valid_from: str | None = None,
    source_id: str | None = None,
    confidence: float | None = None,
) -> dict[str, Any]:
    return {
        "from_object_id": from_object_id,
        "link_type": link_type,
        "to_object_id": to_object_id,
        "properties": properties or {},
        "source_id": source_id,
        "confidence": confidence,
        "valid_from": valid_from,
        "valid_to": None,
        "known_at": known_at,
        "recorded_at": utc_now(),
        "recorded_by": "system:research_archive",
        "version": 1,
    }


def _sanitize_supersedes(rows: list[dict[str, Any]]) -> None:
    """Drop version pointers to rows that are not in this archive."""
    ids = {row["object_id"] for row in rows}
    for row in rows:
        supersedes = row.get("supersedes_id")
        if supersedes and supersedes not in ids:
            row["supersedes_id"] = None


def _order_consumptions(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Topologically order consumption rows so self-FKs insert cleanly."""
    remaining = {row["object_id"]: row for row in rows}
    ordered: list[dict[str, Any]] = []
    while remaining:
        ready = [
            row
            for row in remaining.values()
            if not row.get("supersedes_id")
            or row["supersedes_id"] not in remaining
        ]
        if not ready:
            ready = list(remaining.values())
        for row in sorted(ready, key=lambda item: item["object_id"]):
            ordered.append(row)
            remaining.pop(row["object_id"], None)
    return ordered


def _normalize_document(
    row: dict[str, Any], company_id: str
) -> dict[str, Any] | None:
    object_id = str(row.get("object_id") or "")
    if not object_id.startswith("doc:"):
        doc_key = str(row.get("doc_id") or "").strip()
        if not doc_key:
            return None
        object_id = f"doc:{doc_key.removeprefix('doc:')}"
    source_type = str(row.get("source_type") or "media")
    if source_type not in DOCUMENT_SOURCE_TYPES:
        source_type = "media"
    independence = str(row.get("independence_class") or "derivative")
    if independence not in SOURCE_INDEPENDENCE_CLASSES:
        independence = "derivative"
    if not row.get("url") and not row.get("local_path"):
        return None
    status = str(row.get("status") or "active")
    if status not in {"active", "retracted"}:
        status = "active"
    return {
        "object_id": object_id,
        "version": int(row.get("version", 1)),
        "company_id": company_id,
        "doc_id": object_id.removeprefix("doc:"),
        "source_type": source_type,
        "publisher": row.get("publisher"),
        "published_at": row.get("published_at"),
        "retrieved_at": row.get("retrieved_at"),
        "url": row.get("url"),
        "canonical_url": row.get("canonical_url"),
        "local_path": row.get("local_path"),
        "sha256": row.get("sha256"),
        "content_hash": row.get("content_hash"),
        "parent_doc_id": row.get("parent_doc_id"),
        "root_source_id": row.get("root_source_id"),
        "author": row.get("author"),
        "access_method": row.get("access_method") or "manual",
        "ocr_quality": row.get("ocr_quality") or "unknown",
        "snapshot_at": row.get("snapshot_at"),
        "text_path": row.get("text_path"),
        "language": row.get("language") or "zh",
        "independence_class": independence,
        "quality_tier": row.get("quality_tier") if row.get("quality_tier") in {"A", "B", "C"} else "B",
        "license_flag": row.get("license_flag") if row.get("license_flag") in {"local_only", "redistributable", "unknown"} else "unknown",
        "status": status,
        "supersedes_id": row.get("supersedes_id"),
    }


def _normalize_role(role: dict[str, Any]) -> dict[str, Any]:
    return {
        "object_id": role["role_id"],
        "version": int(role.get("role_version", 1)),
        "slug": role.get("slug") or role["role_id"].split(":")[1],
        "name": role.get("name") or role["role_id"],
        "mandate": role.get("mandate") or "",
        "perspective": role.get("perspective"),
        "source_preferences": list(role.get("source_preferences") or []),
        "priors": dict(role.get("priors") or {}),
        "status": role.get("status") or "active",
        "supersedes_id": None,
    }


def _cmb_row(
    cmb: dict[str, Any], company_id: str, status: str
) -> dict[str, Any]:
    window = cmb.get("applicable_time_window") or {}
    return {
        "object_id": cmb["object_id"],
        "version": int(cmb.get("version", 1)),
        "company_id": company_id,
        "scope": cmb.get("scope") or "company",
        "topic": cmb.get("topic") or "",
        "claim_type": cmb.get("claim_type") or "strategic",
        "claim": cmb.get("claim") or {},
        "evidence_sources": cmb.get("evidence_sources") or [],
        "confidence": cmb.get("confidence") or "low",
        "confidence_basis": cmb.get("confidence_basis") or "",
        "counterfactual_conditions": cmb.get("counterfactual_conditions") or [],
        "valid_from": window.get("valid_from"),
        "valid_to": window.get("valid_to"),
        "regime_conditions": window.get("regime_conditions") or [],
        "producer_role_id": cmb.get("producer_role_id"),
        "lineage": cmb.get("lineage") or {},
        "status": status,
        "promotion_tier": cmb.get("promotion_tier") or "private",
        "importance_score": cmb.get("importance_score"),
        "known_at": cmb.get("known_at") or utc_now(),
        "schema_version": cmb.get("schema_version") or "1",
        "source_contract_version": cmb.get("source_contract_version") or "1",
        "supersedes_id": cmb.get("supersedes_id"),
    }


def archive_research(
    company: str = "002594",
    *,
    root: str | Path | None = None,
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    company = str(company).removeprefix("company:")
    memory = SovereignMemory(company, root=root)
    out = Path(out_dir) if out_dir else DATA_DIR / "ontology" / company
    out.mkdir(parents=True, exist_ok=True)
    warnings: list[str] = []

    core_objects = _read_jsonl(out / "objects.jsonl")
    core_links = _read_jsonl(out / "links.jsonl")
    companies = _read_jsonl(out / "companies.jsonl")
    filings = _read_jsonl(out / "filings.jsonl")
    assumptions = _read_jsonl(out / "assumptions.jsonl")
    # Applied valuation updates live in actions/assumptions.jsonl; accepted
    # consumption records must be able to point at those assumption IDs.
    action_assumptions = _read_jsonl(out / "actions" / "assumptions.jsonl")
    metric_values = _read_jsonl(out / "metric_values.jsonl")
    facts = _read_jsonl(out / "facts.jsonl")
    events = _read_jsonl(out / "events.jsonl")
    if not companies:
        warnings.append(
            "companies.jsonl missing; run `python -m finval ontology-migrate` first"
        )
    company_id = companies[0]["object_id"] if companies else "company:BYD"
    filing_ids = {row["object_id"] for row in filings}
    assumption_ids = {row["object_id"] for row in assumptions}
    assumption_ids.update(
        row["object_id"] for row in action_assumptions if row.get("object_id")
    )
    known_core_ids = {row.get("object_id") for row in core_objects}
    known_core_ids.update(filing_ids)
    known_core_ids.update(assumption_ids)
    known_core_ids.update(row.get("object_id") for row in facts)
    known_core_ids.update(row.get("object_id") for row in events)
    metric_by_key: dict[str, dict[str, Any]] = {}
    for row in metric_values:
        key = row.get("metric_key")
        if not key:
            continue
        existing = metric_by_key.get(key)
        if existing is None or str(row.get("as_of") or "") > str(
            existing.get("as_of") or ""
        ):
            metric_by_key[key] = row

    new_objects: list[dict[str, Any]] = []
    new_links: list[dict[str, Any]] = []
    typed_documents: list[dict[str, Any]] = []
    typed_roles: list[dict[str, Any]] = []
    typed_cmbs: list[dict[str, Any]] = []
    typed_conflicts: list[dict[str, Any]] = []
    typed_views: list[dict[str, Any]] = []
    typed_consumptions: list[dict[str, Any]] = []
    typed_actions: list[dict[str, Any]] = []

    # Roles and documents first: CMBs reference them.
    for role in memory.roles.values():
        typed = _normalize_role(role)
        typed_roles.append(typed)
        new_objects.append(
            _object_row(
                typed["object_id"],
                "ResearchRole",
                typed["version"],
                typed["name"],
                {
                    "slug": typed["slug"],
                    "perspective": typed["perspective"],
                    "status": typed["status"],
                },
                known_at=utc_now(),
            )
        )

    seen_documents = set()
    for row in memory.documents():
        typed = _normalize_document(row, company_id)
        if typed is None:
            warnings.append(
                f"document skipped (missing URL/local_path or doc_id): {row.get('object_id') or row.get('doc_id')}"
            )
            continue
        if typed["object_id"] in seen_documents:
            continue
        seen_documents.add(typed["object_id"])
        typed_documents.append(typed)
        new_objects.append(
            _object_row(
                typed["object_id"],
                "Document",
                typed["version"],
                typed["doc_id"],
                {
                    "source_type": typed["source_type"],
                    "independence_class": typed["independence_class"],
                    "status": typed["status"],
                },
                known_at=typed.get("retrieved_at") or utc_now(),
                valid_from=typed.get("published_at"),
            )
        )
    document_ids = {row["object_id"] for row in typed_documents}
    source_ids = set(filing_ids) | document_ids
    source_registry = SourceRegistry(
        {
            **{
                source_id: {
                    "kind": "filing",
                    "independence_class": "company_primary",
                    "status": "active",
                }
                for source_id in filing_ids
            },
            **{
                row["object_id"]: {
                    "kind": "document",
                    "independence_class": row["independence_class"],
                    "status": row["status"],
                }
                for row in typed_documents
            },
        }
    )

    # CMBs: only effective shared/approved/disputed rows leave the sovereign layer.
    for cmb in memory.effective_cmbs():
        status = str(cmb.get("status") or "")
        if status not in ARCHIVE_STATUSES:
            continue
        object_id = cmb.get("object_id")
        if not object_id:
            continue
        role_id_value = cmb.get("producer_role_id")
        if role_id_value not in {row["object_id"] for row in typed_roles}:
            warnings.append(f"CMB skipped (unknown role): {object_id}")
            continue
        evidence = [
            item
            for item in cmb.get("evidence_sources") or []
            if str(item.get("source_id") or "") in source_ids
        ]
        if not evidence:
            warnings.append(f"CMB skipped (no resolvable evidence): {object_id}")
            continue
        if status in {"shared", "approved"} and primary_source_count(
            cmb, source_registry
        ) < 1:
            warnings.append(f"CMB skipped (no primary source): {object_id}")
            continue
        typed = _cmb_row(cmb, company_id, status)
        typed_cmbs.append(typed)
        verifications_by_source: dict[str, dict[str, Any]] = {}
        for verification in memory.verifications_for(object_id):
            source_id = str(verification.get("source_id") or "")
            existing = verifications_by_source.get(source_id)
            if existing is None or int(verification.get("version", 1)) > int(
                existing.get("version", 1)
            ):
                verifications_by_source[source_id] = verification
        window = cmb.get("applicable_time_window") or {}
        new_objects.append(
            _object_row(
                typed["object_id"],
                "CognitiveBlock",
                typed["version"],
                str((typed["claim"] or {}).get("statement") or typed["topic"])[:120],
                {
                    "topic": typed["topic"],
                    "status": status,
                    "confidence": typed["confidence"],
                    "producer_role_id": typed["producer_role_id"],
                },
                known_at=typed["known_at"],
                valid_from=typed.get("valid_from"),
                valid_to=typed.get("valid_to"),
            )
        )
        for item in evidence:
            source_id = str(item.get("source_id"))
            verification = verifications_by_source.get(source_id)
            properties = {
                "page": (item.get("locator") or {}).get("page")
                if isinstance(item.get("locator"), dict)
                else None,
                "paragraph": (item.get("locator") or {}).get("paragraph")
                if isinstance(item.get("locator"), dict)
                else None,
                "quote": item.get("quote"),
                "verification_level": item.get("verification_level"),
                "support": item.get("support"),
                "independence": item.get("independence"),
            }
            if verification is not None:
                properties["verification"] = {
                    "object_id": verification.get("object_id"),
                    "version": verification.get("version"),
                    "l1_status": verification.get("l1_status"),
                    "l2_verdict": verification.get("l2_verdict"),
                    "l3_class": verification.get("l3_class"),
                    "l3_root_source_id": verification.get("l3_root_source_id"),
                    "status": verification.get("status"),
                    "checked_at": verification.get("checked_at"),
                }
            new_links.append(
                _link_row(
                    typed["object_id"],
                    "CITES",
                    source_id,
                    known_at=typed["known_at"],
                    valid_from=window.get("valid_from"),
                    source_id=typed["object_id"],
                    properties=properties,
                )
            )
        if company_id in known_core_ids:
            new_links.append(
                _link_row(
                    typed["object_id"],
                    "ABOUT",
                    company_id,
                    known_at=typed["known_at"],
                    valid_from=window.get("valid_from"),
                )
            )
        for driver_key in find_driver_keys(cmb):
            metric = metric_by_key.get(driver_key)
            if metric and metric.get("object_id") in known_core_ids:
                new_links.append(
                    _link_row(
                        typed["object_id"],
                        "ABOUT",
                        metric["object_id"],
                        known_at=typed["known_at"],
                        valid_from=window.get("valid_from"),
                        properties={"driver_key": driver_key},
                    )
                )

    archived_cmb_ids = {row["object_id"] for row in typed_cmbs}
    object_id_set = set(known_core_ids) | {row["object_id"] for row in typed_roles}
    object_id_set |= document_ids | archived_cmb_ids

    # Conflicts: only those with at least two archived parties.
    for conflict in memory.conflicts():
        parties = [
            str(party)
            for party in (conflict.get("party_object_ids") or [])
            if str(party) in archived_cmb_ids
        ]
        if len(set(parties)) < 2:
            warnings.append(
                f"conflict skipped (<2 archived parties): {conflict.get('object_id')}"
            )
            continue
        if conflict.get("status") == "scenario-split" and not (
            conflict.get("scenario_mapping") or {}
        ):
            warnings.append(
                f"conflict skipped (scenario-split without mapping): {conflict.get('object_id')}"
            )
            continue
        typed = {
            "object_id": conflict["object_id"],
            "version": int(conflict.get("version", 1)),
            "company_id": company_id,
            "topic": conflict.get("topic") or "",
            "dimension": conflict.get("dimension") or "causal",
            "materiality": conflict.get("materiality") or "medium",
            "status": conflict.get("status") or "open",
            "resolution_policy": conflict.get("resolution_policy"),
            "scenario_mapping": conflict.get("scenario_mapping") or {},
            "rationale": conflict.get("rationale"),
            "known_at": conflict.get("known_at") or utc_now(),
            "reviewer": conflict.get("reviewer"),
            "supersedes_id": conflict.get("supersedes_id"),
        }
        typed_conflicts.append(typed)
        object_id_set.add(typed["object_id"])
        new_objects.append(
            _object_row(
                typed["object_id"],
                "Conflict",
                typed["version"],
                f"{typed['topic']} / {typed['dimension']}",
                {
                    "status": typed["status"],
                    "materiality": typed["materiality"],
                    "party_count": len(parties),
                },
                known_at=typed["known_at"],
            )
        )
        for party in sorted(set(parties)):
            new_links.append(
                _link_row(
                    typed["object_id"],
                    "CONFLICT_PARTY",
                    party,
                    known_at=typed["known_at"],
                )
            )
        if company_id in known_core_ids:
            new_links.append(
                _link_row(
                    typed["object_id"],
                    "CONFLICT_OVER",
                    company_id,
                    known_at=typed["known_at"],
                )
            )

    # Governance views.
    view_ids = set()
    for view in memory.views():
        inputs = list(view.get("inputs") or [])
        view_type = str(view.get("view_type") or "")
        if view_type in {
            "driver_conditional",
            "event_response",
            "assumption_prior",
        } and not inputs:
            warnings.append(f"view skipped (empty inputs): {view.get('object_id')}")
            continue
        typed = {
            "object_id": view["object_id"],
            "version": int(view.get("version", 1)),
            "company_id": company_id,
            "view_type": view_type,
            "view_key": view.get("view_key") or "",
            "as_of": view.get("as_of") or utc_now()[:10],
            "known_at": view.get("known_at") or utc_now(),
            "method_version": view.get("method_version") or "1",
            "inputs": inputs,
            "sample_size": view.get("sample_size"),
            "low_sample": bool(view.get("low_sample")),
            "uncertainty": view.get("uncertainty") or {},
            "payload": view.get("payload") or {},
            "status": view.get("status") or "fresh",
            "supersedes_id": view.get("supersedes_id"),
        }
        typed_views.append(typed)
        view_ids.add(typed["object_id"])
        object_id_set.add(typed["object_id"])
        new_objects.append(
            _object_row(
                typed["object_id"],
                "ResearchView",
                typed["version"],
                f"{typed['view_type']}:{typed['view_key']}",
                {
                    "view_type": typed["view_type"],
                    "view_key": typed["view_key"],
                    "as_of": typed["as_of"],
                    "sample_size": typed["sample_size"],
                    "low_sample": typed["low_sample"],
                },
                known_at=typed["known_at"],
            )
        )
        for input_id in sorted(set(inputs)):
            if input_id in object_id_set:
                new_links.append(
                    _link_row(
                        typed["object_id"],
                        "VIEW_USES",
                        input_id,
                        known_at=typed["known_at"],
                    )
                )

    # Consumption records: only accepted records with a resolvable assumption.
    for record in memory.consumptions():
        object_id = record.get("object_id")
        if not object_id:
            warnings.append("consumption record skipped (missing object_id)")
            continue
        cmb_id = record.get("cmb_id")
        view_id = record.get("view_id")
        if cmb_id and cmb_id not in archived_cmb_ids:
            warnings.append(
                f"consumption record skipped (CMB not archived): {object_id}"
            )
            continue
        if view_id and view_id not in view_ids:
            warnings.append(
                f"consumption record skipped (view not archived): {object_id}"
            )
            continue
        if not cmb_id and not view_id:
            warnings.append(
                f"consumption record skipped (no CMB/view): {object_id}"
            )
            continue
        assumption_id = record.get("resulting_assumption_id")
        if record.get("status") == "accepted" and assumption_id not in assumption_ids:
            warnings.append(
                f"consumption record skipped (assumption not in core): {object_id}"
            )
            continue
        typed = {
            "object_id": object_id,
            "version": int(record.get("version", 1)),
            "consumer_role": record.get("consumer_role") or "valuation:unknown",
            "cmb_id": cmb_id,
            "view_id": view_id,
            "field_decisions": record.get("field_decisions") or {},
            "resulting_assumption_id": assumption_id,
            "conditions": record.get("conditions") or [],
            "rationale": record.get("rationale"),
            "as_of": record.get("as_of") or utc_now()[:10],
            "known_at": record.get("known_at") or utc_now(),
            "status": record.get("status") or "draft",
            "supersedes_id": record.get("supersedes_id"),
        }
        typed_consumptions.append(typed)
        object_id_set.add(typed["object_id"])
        new_objects.append(
            _object_row(
                typed["object_id"],
                "ConsumptionRecord",
                typed["version"],
                f"consume:{typed['cmb_id'] or typed['view_id']}",
                {
                    "consumer_role": typed["consumer_role"],
                    "status": typed["status"],
                },
                known_at=typed["known_at"],
                valid_from=typed["as_of"],
            )
        )
        for target in (assumption_id, cmb_id, view_id):
            if target and target in object_id_set:
                new_links.append(
                    _link_row(
                        typed["object_id"],
                        "BASIS_OF",
                        target,
                        known_at=typed["known_at"],
                        valid_from=typed["as_of"],
                        properties={"field_decisions": typed["field_decisions"]},
                    )
                )
        if assumption_id in assumption_ids:
            new_links.append(
                _link_row(
                    assumption_id,
                    "INFORMED_BY",
                    typed["object_id"],
                    known_at=typed["known_at"],
                    valid_from=typed["as_of"],
                )
            )

    # Action ledger.
    for row in memory.action_log():
        action_type = row.get("action_type")
        if action_type not in RESEARCH_ACTION_TYPES:
            warnings.append(f"action skipped (unknown type): {action_type}")
            continue
        typed_actions.append(
            {
                "action_type": action_type,
                "actor": row.get("actor") or "unknown",
                "actor_role": row.get("actor_role") or "system",
                "input": row.get("input") or {},
                "output_object_id": row.get("output_object_id"),
                "status": row.get("status") or "succeeded",
                "reason": row.get("reason"),
                "run_id": row.get("run_id"),
                "created_at": row.get("created_at") or utc_now(),
            }
        )

    # Version pointers must resolve within this archive; otherwise the typed
    # tables' self-FKs would reject rows whose prior version stayed private.
    _sanitize_supersedes(typed_documents)
    _sanitize_supersedes(typed_roles)
    _sanitize_supersedes(typed_cmbs)
    _sanitize_supersedes(typed_conflicts)
    _sanitize_supersedes(typed_views)
    _sanitize_supersedes(typed_consumptions)
    ordered_consumptions = _order_consumptions(typed_consumptions)
    consumption_order = {
        row["object_id"]: index
        for index, row in enumerate(ordered_consumptions)
    }

    # Merge with the core bundle; research objects/links are replaced wholesale.
    merged_objects = [
        row
        for row in core_objects
        if row.get("object_type") not in RESEARCH_OBJECT_TYPES
    ] + new_objects
    merged_links = [
        row
        for row in core_links
        if row.get("link_type") not in RESEARCH_LINK_TYPES
    ] + new_links
    _write_jsonl(out / "objects.jsonl", merged_objects, lambda row: row["object_id"])
    _write_jsonl(
        out / "links.jsonl",
        merged_links,
        lambda row: (
            row["from_object_id"],
            row["link_type"],
            row["to_object_id"],
        ),
    )
    typed_files = {
        "documents.jsonl": (typed_documents, lambda row: row["object_id"]),
        "research_roles.jsonl": (typed_roles, lambda row: row["object_id"]),
        "research_sessions.jsonl": ([], lambda row: row["object_id"]),
        "cognitive_blocks.jsonl": (typed_cmbs, lambda row: row["object_id"]),
        "research_views.jsonl": (typed_views, lambda row: row["object_id"]),
        "conflicts.jsonl": (typed_conflicts, lambda row: row["object_id"]),
        "consumption_records.jsonl": (
            ordered_consumptions,
            lambda row: consumption_order[row["object_id"]],
        ),
        "research_action_log.jsonl": (
            typed_actions,
            lambda row: (
                row.get("created_at") or "",
                row.get("action_type") or "",
            ),
        ),
    }
    file_rows = {}
    for name, (rows, key) in typed_files.items():
        file_rows[name] = _write_jsonl(out / name, rows, key)

    counts = {
        "documents": len(typed_documents),
        "roles": len(typed_roles),
        "cmbs": len(typed_cmbs),
        "conflicts": len(typed_conflicts),
        "views": len(typed_views),
        "consumptions": len(typed_consumptions),
        "actions": len(typed_actions),
        "objects": len(merged_objects),
        "links": len(merged_links),
        "objects_added": len(new_objects),
        "links_added": len(new_links),
        "cmbs_by_status": dict(
            sorted(Counter(row["status"] for row in typed_cmbs).items())
        ),
    }
    manifest = {
        "company": company,
        "generated_at": utc_now(),
        "research_root": str(memory.root),
        "out_dir": str(out),
        "counts": counts,
        "files": file_rows,
        "warnings": warnings,
    }
    (out / "research_archive.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return {"out_dir": str(out), "counts": counts, "warnings": warnings}
