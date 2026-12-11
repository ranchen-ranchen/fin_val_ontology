"""Sovereign research memory and read-only federation.

Each research role owns a write-only-to-itself JSONL partition.  Governance
reads across partitions, records promotion/conflict decisions in its own
ledger, and materialises the shared layer as a read-only projection.  The
source CMB is never mutated: effective status comes from the latest promotion
record, which keeps the audit chain append-only.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from finval.ontology.models import RESEARCH_ACTION_TYPES
from finval.paths import research_dir
from finval.research.models import utc_now
from finval.research.roles import find_role, load_roles, role_slug
from finval.research.sources import SourceRegistry
from finval.research.validation import find_driver_keys, validate_cmb

_VERSION_SUFFIX = re.compile(r":v\d+$")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8").strip()
    return [json.loads(line) for line in text.splitlines()] if text else []


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def _write_jsonl_atomic(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    count = 0
    with temp.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            count += 1
    os.replace(temp, path)
    return count


def _ts(value: str | None) -> datetime:
    if not value:
        return datetime.min.replace(tzinfo=timezone.utc)
    text = str(value)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def logical_key(object_id: str) -> str:
    """Drop the trailing ``:vN`` so versions share a logical key."""
    return _VERSION_SUFFIX.sub("", str(object_id or ""))


class SovereignMemory:
    def __init__(
        self,
        company: str = "002594",
        *,
        root: str | Path | None = None,
        roles: dict[str, dict[str, Any]] | None = None,
        source_registry: SourceRegistry | None = None,
    ) -> None:
        self.company = str(company).removeprefix("company:")
        self.root = Path(root) if root else research_dir(self.company)
        self.roles = roles or load_roles(self.company)
        self.source_registry = source_registry or SourceRegistry.from_company(
            self.company, research_root=self.root
        )
        self.roles_dir = self.root / "roles"
        self.governance_dir = self.root / "governance"
        self.shared_dir = self.root / "shared"
        for path in (self.roles_dir, self.governance_dir, self.shared_dir):
            path.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Paths and low-level IO
    # ------------------------------------------------------------------

    def role_dir(self, role: str) -> Path:
        resolved = find_role(self.roles, role)
        slug = role_slug(resolved["role_id"]) if resolved else role_slug(role)
        return self.roles_dir / slug

    def _cmb_path(self, role: str) -> Path:
        return self.role_dir(role) / "cmb.jsonl"

    def _governance_path(self, name: str) -> Path:
        return self.governance_dir / name

    # ------------------------------------------------------------------
    # Sovereign write path
    # ------------------------------------------------------------------

    def record_cmb(
        self,
        cmb: dict[str, Any],
        *,
        actor: str | None = None,
    ) -> dict[str, Any]:
        validated = validate_cmb(
            cmb,
            company=self.company,
            roles=self.roles,
            source_registry=self.source_registry,
        )
        role = find_role(
            self.roles, validated.get("producer_role_id") or ""
        )
        if role is None:
            raise ValueError(
                f"unknown research role: {validated.get('producer_role_id')!r}"
            )
        role_id_value = role["role_id"]
        validated["producer_role_id"] = role_id_value
        validated["producer_role"]["role_id"] = role_id_value
        expected_prefix = f"cmb:{self.company}:{role_slug(role_id_value)}:"
        if not str(validated["object_id"]).startswith(expected_prefix):
            raise ValueError(
                "CMB object_id must match producer role and company: "
                f"expected prefix {expected_prefix!r}"
            )
        path = self._cmb_path(role_id_value)
        for existing in _read_jsonl(path):
            if existing.get("object_id") == validated["object_id"]:
                raise ValueError(
                    f"CMB already recorded: {validated['object_id']}; "
                    "create a new version with supersedes_id"
                )
        _append_jsonl(path, validated)
        self.record_action(
            "RecordCMB",
            actor=actor or role_id_value,
            actor_role="researcher",
            input={"topic": validated.get("topic")},
            output_object_id=validated["object_id"],
            reason="sovereign memory append",
        )
        return validated

    # ------------------------------------------------------------------
    # Read paths
    # ------------------------------------------------------------------

    def cmb_records(self, role: str | None = None) -> list[dict[str, Any]]:
        if role is not None:
            resolved = find_role(self.roles, role)
            if resolved is None:
                return []
            return _read_jsonl(self._cmb_path(resolved["role_id"]))
        rows: list[dict[str, Any]] = []
        for role_id_value in self.roles:
            rows.extend(_read_jsonl(self._cmb_path(role_id_value)))
        return rows

    def current_cmbs(self, role: str | None = None) -> list[dict[str, Any]]:
        """Latest version per logical CMB key."""
        latest: dict[str, dict[str, Any]] = {}
        for row in self.cmb_records(role):
            key = logical_key(row.get("object_id", ""))
            existing = latest.get(key)
            if existing is None or int(row.get("version", 1)) > int(
                existing.get("version", 1)
            ):
                latest[key] = row
        return sorted(
            latest.values(),
            key=lambda row: (row.get("known_at") or "", row.get("object_id") or ""),
        )

    def get_cmb(self, object_id: str) -> dict[str, Any] | None:
        exact = [
            row
            for row in self.cmb_records()
            if row.get("object_id") == object_id
        ]
        if exact:
            return max(exact, key=lambda row: int(row.get("version", 1)))
        key = logical_key(object_id)
        matches = [
            row
            for row in self.cmb_records()
            if logical_key(row.get("object_id", "")) == key
        ]
        if not matches:
            return None
        return max(matches, key=lambda row: int(row.get("version", 1)))

    # ------------------------------------------------------------------
    # Promotion projection and federation
    # ------------------------------------------------------------------

    def promotions(self) -> list[dict[str, Any]]:
        return _read_jsonl(self._governance_path("promotions.jsonl"))

    def record_promotion(self, decision: dict[str, Any]) -> dict[str, Any]:
        row = dict(decision)
        row.setdefault("created_at", utc_now())
        _append_jsonl(self._governance_path("promotions.jsonl"), row)
        self.rebuild_shared()
        return row

    def _latest_promotion_by_object(self) -> dict[str, dict[str, Any]]:
        latest: dict[str, dict[str, Any]] = {}
        for row in self.promotions():
            object_id = str(row.get("object_id") or "")
            if object_id:
                latest[object_id] = row
        return latest

    def effective_cmbs(self) -> list[dict[str, Any]]:
        promotions = self._latest_promotion_by_object()
        out = []
        for row in self.current_cmbs():
            effective = dict(row)
            decision = promotions.get(row.get("object_id", ""))
            if decision:
                if decision.get("decision") == "promoted":
                    effective["status"] = decision.get("tier", "shared")
                    effective["promotion_tier"] = decision.get("tier", "shared")
                elif decision.get("decision") == "demoted":
                    effective["status"] = decision.get(
                        "target_status", "retracted"
                    )
                    effective["promotion_tier"] = "private"
                effective["promotion"] = decision
            out.append(effective)
        return out

    def effective_cmb(self, object_id: str) -> dict[str, Any] | None:
        for row in self.effective_cmbs():
            if row.get("object_id") == object_id:
                return row
        return None

    def rebuild_shared(self) -> int:
        rows = [
            row
            for row in self.effective_cmbs()
            if row.get("status") in {"shared", "approved"}
        ]
        return _write_jsonl_atomic(self.shared_dir / "cmb.jsonl", rows)

    def record_access(
        self,
        requester_role: str,
        target_cmb_id: str,
        *,
        producer_role: str | None = None,
        purpose: str = "",
    ) -> dict[str, Any]:
        row = {
            "requester_role": requester_role,
            "target_cmb_id": target_cmb_id,
            "producer_role": producer_role,
            "purpose": purpose,
            "created_at": utc_now(),
        }
        _append_jsonl(self._governance_path("federated_access.jsonl"), row)
        return row

    def access_log(self) -> list[dict[str, Any]]:
        return _read_jsonl(self._governance_path("federated_access.jsonl"))

    def access_count(
        self,
        object_id: str,
        *,
        exclude_role: str | None = None,
    ) -> int:
        requesters = set()
        for row in self.access_log():
            if row.get("target_cmb_id") != object_id:
                continue
            requester = row.get("requester_role")
            if not requester:
                continue
            if requester == row.get("producer_role"):
                continue
            if exclude_role and requester == exclude_role:
                continue
            requesters.add(requester)
        return len(requesters)

    def federated_query(
        self,
        *,
        requester_role: str,
        target_roles: list[str] | None = None,
        statuses: tuple[str, ...] = ("shared", "approved"),
        topic: str | None = None,
        driver: str | None = None,
        as_of: str | None = None,
        max_results: int = 50,
        purpose: str = "",
    ) -> list[dict[str, Any]]:
        if target_roles:
            resolved_roles: set[str] = set()
            for value in target_roles:
                role = find_role(self.roles, value)
                if role is None:
                    raise ValueError(f"unknown target role: {value!r}")
                resolved_roles.add(role["role_id"])
        else:
            resolved_roles = set()

        cutoff = _ts(as_of) if as_of else None
        rows = []
        for row in self.effective_cmbs():
            if row.get("status") not in statuses:
                continue
            if resolved_roles and row.get("producer_role_id") not in resolved_roles:
                continue
            if topic and row.get("topic") != topic:
                continue
            if driver and driver not in find_driver_keys(row):
                continue
            if cutoff is not None and _ts(row.get("known_at")) > cutoff:
                continue
            rows.append(row)
        rows.sort(
            key=lambda row: (row.get("known_at") or "", row.get("object_id") or ""),
            reverse=True,
        )
        rows = rows[: max(1, min(int(max_results), 200))]
        enriched = []
        for row in rows:
            role = self.roles.get(row.get("producer_role_id") or "", {})
            item = dict(row)
            item["producer_role"] = row.get("producer_role_id")
            item["perspective"] = role.get("perspective")
            item["trust_tier"] = row.get("status")
            item["evidence_depth"] = (row.get("lineage") or {}).get(
                "evidence_depth"
            )
            item["driver_keys"] = find_driver_keys(row)
            enriched.append(item)
            self.record_access(
                requester_role,
                row["object_id"],
                producer_role=row.get("producer_role_id"),
                purpose=purpose,
            )
        return enriched

    # ------------------------------------------------------------------
    # Conflicts and action ledger
    # ------------------------------------------------------------------

    def conflicts(
        self,
        *,
        status: str | Iterable[str] | None = None,
        topic: str | None = None,
        dimension: str | None = None,
    ) -> list[dict[str, Any]]:
        wanted = None
        if isinstance(status, str):
            wanted = {status}
        elif status is not None:
            wanted = set(status)
        rows = []
        for row in _read_jsonl(self._governance_path("conflicts.jsonl")):
            if wanted is not None and row.get("status") not in wanted:
                continue
            if topic and row.get("topic") != topic:
                continue
            if dimension and row.get("dimension") != dimension:
                continue
            rows.append(row)
        return rows

    def record_conflict(self, conflict: dict[str, Any]) -> dict[str, Any]:
        row = dict(conflict)
        row.setdefault("created_at", utc_now())
        _append_jsonl(self._governance_path("conflicts.jsonl"), row)
        self.record_action(
            "RegisterConflict",
            actor=str(row.get("reviewer") or "curator:system"),
            actor_role="curator",
            input={"topic": row.get("topic"), "parties": row.get("party_object_ids")},
            output_object_id=row.get("object_id"),
            reason=str(row.get("rationale") or ""),
        )
        return row

    def open_factual_conflict(self, object_id: str) -> dict[str, Any] | None:
        for row in self.conflicts(
            status=("open", "evidence-needed"), dimension="factual"
        ):
            if object_id in (row.get("party_object_ids") or []):
                return row
        return None

    def record_action(
        self,
        action_type: str,
        *,
        actor: str,
        actor_role: str = "system",
        input: dict[str, Any] | None = None,
        output_object_id: str | None = None,
        status: str = "succeeded",
        reason: str = "",
        run_id: str | None = None,
    ) -> dict[str, Any]:
        if action_type not in RESEARCH_ACTION_TYPES:
            raise ValueError(f"unknown research action type: {action_type!r}")
        if status not in {"succeeded", "failed", "rejected"}:
            raise ValueError(f"unknown action status: {status!r}")
        row = {
            "action_type": action_type,
            "actor": actor,
            "actor_role": actor_role,
            "input": input or {},
            "output_object_id": output_object_id,
            "status": status,
            "reason": reason,
            "run_id": run_id,
            "created_at": utc_now(),
        }
        _append_jsonl(self._governance_path("action_log.jsonl"), row)
        return row

    def action_log(self) -> list[dict[str, Any]]:
        return _read_jsonl(self._governance_path("action_log.jsonl"))

    # ------------------------------------------------------------------
    # Governance views and valuation consumption records
    # ------------------------------------------------------------------

    def record_view(self, view: dict[str, Any]) -> dict[str, Any]:
        row = dict(view)
        row.setdefault("created_at", utc_now())
        existing = {
            item.get("object_id") for item in self.views(include_all_versions=True)
        }
        if row.get("object_id") in existing:
            raise ValueError(f"view already recorded: {row.get('object_id')}")
        _append_jsonl(self._governance_path("views.jsonl"), row)
        return row

    def views(
        self,
        *,
        view_type: str | None = None,
        view_key: str | None = None,
        as_of: str | None = None,
        status: str | None = None,
        include_all_versions: bool = False,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        rows = []
        for row in _read_jsonl(self._governance_path("views.jsonl")):
            if view_type and row.get("view_type") != view_type:
                continue
            if view_key and row.get("view_key") != view_key:
                continue
            if status and row.get("status") != status:
                continue
            if as_of and str(row.get("as_of") or "") > as_of:
                continue
            rows.append(row)
        if not include_all_versions:
            latest: dict[str, dict[str, Any]] = {}
            for row in rows:
                key = logical_key(row.get("object_id", ""))
                existing = latest.get(key)
                if existing is None or int(row.get("version", 1)) > int(
                    existing.get("version", 1)
                ):
                    latest[key] = row
            rows = list(latest.values())
        rows.sort(
            key=lambda row: (
                row.get("as_of") or "",
                row.get("view_type") or "",
                row.get("view_key") or "",
            ),
            reverse=True,
        )
        return rows[: max(1, min(int(limit), 200))]

    def view(self, object_id: str) -> dict[str, Any] | None:
        matches = [
            row
            for row in _read_jsonl(self._governance_path("views.jsonl"))
            if row.get("object_id") == object_id
        ]
        if matches:
            return max(matches, key=lambda row: int(row.get("version", 1)))
        key = logical_key(object_id)
        matches = [
            row
            for row in _read_jsonl(self._governance_path("views.jsonl"))
            if logical_key(row.get("object_id", "")) == key
        ]
        if not matches:
            return None
        return max(matches, key=lambda row: int(row.get("version", 1)))

    def record_consumption(self, record: dict[str, Any]) -> dict[str, Any]:
        row = dict(record)
        row.setdefault("created_at", utc_now())
        # Deriving the same view twice must not create duplicate object IDs;
        # the archive and PGlite loader treat object_id as a primary key.
        for existing in self.consumptions():
            if existing.get("object_id") == row.get("object_id"):
                return existing
        _append_jsonl(self._governance_path("consumption_records.jsonl"), row)
        self.record_action(
            "ConsumeCMB",
            actor=str(row.get("consumer_role") or "valuation:unknown"),
            actor_role="valuation_agent",
            input={
                "cmb_id": row.get("cmb_id"),
                "view_id": row.get("view_id"),
            },
            output_object_id=row.get("object_id"),
            reason=str(row.get("rationale") or ""),
        )
        return row

    def consumptions(self) -> list[dict[str, Any]]:
        return _read_jsonl(self._governance_path("consumption_records.jsonl"))

    def documents(self) -> list[dict[str, Any]]:
        return _read_jsonl(self.root / "documents.jsonl")

    # ------------------------------------------------------------------
    # Evidence verification ledger
    # ------------------------------------------------------------------

    def record_verification(self, record: dict[str, Any]) -> dict[str, Any]:
        row = dict(record)
        row.setdefault("created_at", utc_now())
        _append_jsonl(
            self._governance_path("evidence_verifications.jsonl"), row
        )
        self.record_action(
            "VerifyEvidence",
            actor=str(row.get("checker_id") or "auditor:unknown"),
            actor_role=str(row.get("checker_type") or "auditor"),
            input={
                "cmb_id": row.get("cmb_id"),
                "source_id": row.get("source_id"),
                "locator": row.get("locator"),
            },
            output_object_id=row.get("object_id"),
            reason=str(row.get("l2_rationale") or row.get("l1_reason") or ""),
        )
        return row

    def verifications(
        self,
        *,
        cmb_id: str | None = None,
        include_all_versions: bool = False,
    ) -> list[dict[str, Any]]:
        rows = [
            row
            for row in _read_jsonl(
                self._governance_path("evidence_verifications.jsonl")
            )
            if not cmb_id or row.get("cmb_id") == cmb_id
        ]
        if include_all_versions:
            return rows
        latest: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        for row in rows:
            key = (
                str(row.get("cmb_id") or ""),
                str(row.get("source_id") or ""),
                str(row.get("locator_hash") or ""),
                str(row.get("quote_hash") or ""),
            )
            existing = latest.get(key)
            if existing is None or int(row.get("version", 1)) > int(
                existing.get("version", 1)
            ):
                latest[key] = row
        return list(latest.values())

    def verifications_for(self, cmb_id: str) -> list[dict[str, Any]]:
        return self.verifications(cmb_id=cmb_id)

    def status(self) -> dict[str, Any]:
        effective = self.effective_cmbs()
        return {
            "company": self.company,
            "root": str(self.root),
            "roles": sorted(self.roles),
            "cmbs": len(self.current_cmbs()),
            "cmbs_by_status": dict(
                sorted(Counter(row.get("status") for row in effective).items())
            ),
            "promotions": len(self.promotions()),
            "conflicts": len(self.conflicts()),
            "views": len(self.views()),
            "consumptions": len(self.consumptions()),
            "verifications": len(self.verifications()),
            "actions": len(self.action_log()),
            "federated_access": len(self.access_log()),
            "shared_cmbs": len(
                [row for row in effective if row.get("status") in {"shared", "approved"}]
            ),
        }
