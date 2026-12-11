"""Source retraction and invalidation propagation (ADR-008).

A retracted source demotes every CMB that cites it, invalidates views built on
those CMBs, and rejects accepted consumption records whose basis is now gone.
The original records stay in the append-only ledgers.
"""
from __future__ import annotations

from typing import Any

from finval.ontology.ids import research_view_id
from finval.research.memory import SovereignMemory
from finval.research.models import utc_now
from finval.research.promotion import PromotionGate


def invalidate_source(
    memory: SovereignMemory,
    source_id: str,
    *,
    actor: str,
    reason: str = "",
    target_status: str = "retracted",
) -> dict[str, Any]:
    gate = PromotionGate(memory)
    affected = [
        cmb
        for cmb in memory.current_cmbs()
        if any(
            str(evidence.get("source_id")) == str(source_id)
            for evidence in (cmb.get("evidence_sources") or [])
        )
    ]
    affected_ids = {cmb["object_id"] for cmb in affected}
    demoted = []
    for cmb in affected:
        try:
            decision = gate.demote(
                cmb["object_id"],
                actor=actor,
                reason=reason or f"source retracted: {source_id}",
                target_status=target_status,
            )
            demoted.append(
                {
                    "cmb_id": cmb["object_id"],
                    "decision": decision.get("decision"),
                    "status": decision.get("status"),
                }
            )
        except Exception as exc:  # noqa: BLE001 - keep the invalidation moving
            demoted.append(
                {
                    "cmb_id": cmb["object_id"],
                    "decision": "error",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )

    invalidated_views = []
    for view in memory.views():
        inputs = {str(item) for item in (view.get("inputs") or [])}
        if not (inputs & affected_ids or str(source_id) in inputs):
            continue
        if view.get("status") == "invalidated":
            continue
        version = int(view.get("version", 1)) + 1
        new_view = dict(view)
        new_view["object_id"] = research_view_id(
            memory.company,
            str(view.get("view_type")),
            str(view.get("view_key")),
            str(view.get("as_of")),
            version,
        )
        new_view["version"] = version
        new_view["status"] = "invalidated"
        new_view["known_at"] = utc_now()
        new_view["supersedes_id"] = view["object_id"]
        new_view["uncertainty"] = {
            **(view.get("uncertainty") or {}),
            "invalidated_by": source_id,
            "invalidated_reason": reason,
        }
        memory.record_view(new_view)
        invalidated_views.append(new_view["object_id"])

    invalidated_view_ids = set(invalidated_views)
    invalidated_view_ids.update(
        row["object_id"]
        for row in memory.views(include_all_versions=True)
        if row.get("status") == "invalidated"
    )
    existing_consumption_ids = {
        row.get("object_id") for row in memory.consumptions()
    }
    invalidated_consumptions = []
    for record in memory.consumptions():
        if record.get("status") != "accepted":
            continue
        if not (
            record.get("cmb_id") in affected_ids
            or record.get("view_id") in invalidated_view_ids
        ):
            continue
        new_id = f"{record['object_id']}:invalidated"
        if new_id in existing_consumption_ids:
            continue
        new_record = dict(record)
        new_record["object_id"] = new_id
        new_record["status"] = "rejected"
        new_record["known_at"] = utc_now()
        new_record["supersedes_id"] = record["object_id"]
        new_record["field_decisions"] = {
            **(record.get("field_decisions") or {}),
            "basis_invalidated": True,
            "invalidated_by": source_id,
        }
        new_record["rationale"] = (
            f"basis invalidated by source retraction: {source_id}; {reason}"
        )
        memory.record_consumption(new_record)
        existing_consumption_ids.add(new_id)
        invalidated_consumptions.append(new_id)

    memory.rebuild_shared()
    return {
        "source_id": source_id,
        "affected_cmbs": sorted(affected_ids),
        "demoted": demoted,
        "invalidated_views": sorted(invalidated_views),
        "invalidated_consumptions": sorted(invalidated_consumptions),
    }
