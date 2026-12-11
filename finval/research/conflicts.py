"""Explicit conflict registration (ADR-004).  No averaging, no auto-merge."""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable

from finval.ontology.ids import conflict_id
from finval.ontology.models import (
    CONFLICT_DIMENSIONS,
    CONFLICT_MATERIALITIES,
    CONFLICT_STATUSES,
)
from finval.research.memory import SovereignMemory
from finval.research.models import utc_now
from finval.research.validation import cmb_fingerprint


class ConflictRegistrar:
    def __init__(self, memory: SovereignMemory) -> None:
        self.memory = memory

    def detect(self, *, topic: str | None = None) -> list[dict[str, Any]]:
        """Return candidate conflict pairs; registration stays explicit."""
        groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for cmb in self.memory.current_cmbs():
            if topic and cmb.get("topic") != topic:
                continue
            groups[(str(cmb.get("company")), str(cmb.get("topic")))].append(cmb)
        candidates = []
        for (company, group_topic), rows in sorted(groups.items()):
            for index, first in enumerate(rows):
                for second in rows[index + 1 :]:
                    if cmb_fingerprint(first) == cmb_fingerprint(second):
                        continue
                    candidates.append(
                        {
                            "company": company,
                            "topic": group_topic,
                            "party_object_ids": [
                                first["object_id"],
                                second["object_id"],
                            ],
                            "claims": [first.get("claim"), second.get("claim")],
                            "dimensions": ["causal"],
                        }
                    )
        return candidates

    def register(
        self,
        *,
        topic: str,
        party_object_ids: Iterable[str],
        actor: str,
        dimension: str = "causal",
        materiality: str = "medium",
        status: str = "open",
        scenario_mapping: dict[str, Any] | None = None,
        rationale: str = "",
        reviewer: str | None = None,
        known_at: str | None = None,
    ) -> dict[str, Any]:
        if isinstance(party_object_ids, str):
            raise ValueError("party_object_ids must be a list, not a string")
        parties = [str(item) for item in party_object_ids if str(item or "").strip()]
        if len(set(parties)) < 2:
            raise ValueError("a conflict requires at least two distinct parties")
        for party in parties:
            if self.memory.get_cmb(party) is None:
                raise KeyError(f"unknown conflict party: {party}")
        if dimension not in CONFLICT_DIMENSIONS:
            raise ValueError(f"unknown conflict dimension: {dimension!r}")
        if materiality not in CONFLICT_MATERIALITIES:
            raise ValueError(f"unknown conflict materiality: {materiality!r}")
        if status not in CONFLICT_STATUSES:
            raise ValueError(f"unknown conflict status: {status!r}")
        if scenario_mapping is not None and not isinstance(scenario_mapping, dict):
            raise ValueError("scenario_mapping must be an object")
        if status == "scenario-split" and not scenario_mapping:
            raise ValueError("scenario-split conflicts require scenario_mapping")
        known_at = known_at or utc_now()
        date = known_at[:10]
        existing = [
            row
            for row in self.memory.conflicts(topic=topic)
            if str(row.get("known_at") or "")[:10] == date
        ]
        version = max(
            (int(row.get("version", 1)) for row in existing), default=0
        ) + 1
        object_id = conflict_id(
            self.memory.company, topic, date, version
        )
        row = {
            "object_id": object_id,
            "version": version,
            "company": self.memory.company,
            "topic": topic,
            "dimension": dimension,
            "materiality": materiality,
            "status": status,
            "resolution_policy": (
                "scenario branches, no averaging"
                if status == "scenario-split"
                else "facts resolved by primary evidence"
            ),
            "scenario_mapping": dict(scenario_mapping or {}),
            "party_object_ids": parties,
            "rationale": rationale,
            "known_at": known_at,
            "reviewer": reviewer or actor,
        }
        self.memory.record_conflict(row)
        return row

    def resolve(
        self,
        conflict_object_id: str,
        *,
        status: str,
        actor: str,
        rationale: str = "",
        known_at: str | None = None,
    ) -> dict[str, Any]:
        row = next(
            (
                item
                for item in self.memory.conflicts()
                if item.get("object_id") == conflict_object_id
            ),
            None,
        )
        if row is None:
            raise KeyError(f"unknown conflict: {conflict_object_id}")
        return self.register(
            topic=str(row.get("topic")),
            party_object_ids=row.get("party_object_ids") or [],
            actor=actor,
            dimension=str(row.get("dimension")),
            materiality=str(row.get("materiality")),
            status=status,
            scenario_mapping=row.get("scenario_mapping") or {},
            rationale=rationale or str(row.get("rationale") or ""),
            reviewer=actor,
            known_at=known_at,
        )
