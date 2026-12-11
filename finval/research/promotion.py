"""Promotion gate skeleton (ADR-003).

Hard blocks are schema, primary source, retracted source and open factual
conflict.  Social promotion additionally requires an importance threshold and
at least two independent access roles.  Human approval can override the social
thresholds but not the hard blocks.
"""
from __future__ import annotations

from typing import Any

from finval.research.memory import SovereignMemory
from finval.research.models import utc_now
from finval.research.sources import SourceRegistry
from finval.research.validation import (
    CMBValidationError,
    primary_source_count,
    score_importance,
    validate_cmb,
)
from finval.research.verification import verification_summary


class PromotionGate:
    def __init__(
        self,
        memory: SovereignMemory,
        *,
        min_importance: float = 0.60,
        min_independent_access: int = 2,
        source_registry: SourceRegistry | None = None,
        require_verification: bool = False,
    ) -> None:
        self.memory = memory
        self.min_importance = float(min_importance)
        self.min_independent_access = int(min_independent_access)
        self.source_registry = source_registry or memory.source_registry
        self.require_verification = bool(require_verification)

    def _rejected(
        self,
        object_id: str,
        *,
        target_tier: str,
        actor: str,
        errors: list[str],
        verification: dict[str, Any] | None = None,
        **metrics: Any,
    ) -> dict[str, Any]:
        record = {
            "promotion_id": f"promotion:{object_id}:{target_tier}:{utc_now()}",
            "object_id": object_id,
            "tier": target_tier,
            "decision": "rejected",
            "status": "rejected",
            "errors": list(errors),
            "importance_score": metrics.get("importance_score"),
            "access_count": metrics.get("access_count", 0),
            "primary_sources": metrics.get("primary_sources", 0),
            "human_approval": metrics.get("human_approval", False),
            "verification": verification,
            "actor": actor,
            "created_at": utc_now(),
        }
        self.memory.record_promotion(record)
        self.memory.record_action(
            "PromoteCMB",
            actor=actor,
            actor_role="approver",
            input={"object_id": object_id, "tier": target_tier},
            output_object_id=object_id,
            status="rejected",
            reason="; ".join(errors),
        )
        return record

    def evaluate(
        self,
        object_id: str,
        *,
        target_tier: str = "shared",
        actor: str,
        reason: str = "",
        human_approval: bool = False,
    ) -> dict[str, Any]:
        if target_tier not in {"shared", "approved"}:
            raise ValueError("target_tier must be 'shared' or 'approved'")
        cmb = self.memory.get_cmb(object_id)
        if cmb is None:
            return self._rejected(
                object_id,
                target_tier=target_tier,
                actor=actor,
                errors=[f"CMB not found: {object_id}"],
            )
        effective = self.memory.effective_cmb(object_id)
        if effective is not None and effective.get("status") in {
            "retracted",
            "superseded",
        }:
            return self._rejected(
                object_id,
                target_tier=target_tier,
                actor=actor,
                errors=[
                    f"CMB is {effective.get('status')}; it cannot be re-promoted"
                ],
            )
        try:
            cmb = validate_cmb(
                cmb,
                company=self.memory.company,
                roles=self.memory.roles,
                source_registry=self.source_registry,
            )
        except CMBValidationError as exc:
            return self._rejected(
                object_id,
                target_tier=target_tier,
                actor=actor,
                errors=exc.errors,
            )

        role = self.memory.roles.get(cmb.get("producer_role_id") or "")
        if role is None or role.get("status") != "active":
            return self._rejected(
                object_id,
                target_tier=target_tier,
                actor=actor,
                errors=["producer role is not active"],
            )

        verification = None
        if self.require_verification:
            verification = verification_summary(
                self.memory, cmb, registry=self.source_registry
            )
            verification_errors: list[str] = []
            if verification["missing_sources"]:
                verification_errors.append(
                    "missing verification for sources: "
                    f"{verification['missing_sources']}"
                )
            if not verification["l1_all_pass"]:
                verification_errors.append("not all citations pass L1")
            if verification["l2_support_count"] < 1:
                verification_errors.append("no citation has L2 support")
            if verification["l2_contradiction_count"] > 0:
                verification_errors.append("L2 contradiction present")
            if (
                verification["corroboration_required"]
                and verification["independent_source_count"] < 2
            ):
                verification_errors.append(
                    "corroboration requires at least two independent roots"
                )
            if verification_errors:
                return self._rejected(
                    object_id,
                    target_tier=target_tier,
                    actor=actor,
                    errors=verification_errors,
                    verification=verification,
                )

        primary = primary_source_count(cmb, self.source_registry)
        retracted = [
            evidence.get("source_id")
            for evidence in cmb.get("evidence_sources") or []
            if self.source_registry.is_retracted(
                str(evidence.get("source_id") or "")
            )
        ]
        conflict = self.memory.open_factual_conflict(object_id)
        access = self.memory.access_count(
            object_id, exclude_role=cmb.get("producer_role_id")
        )
        importance = score_importance(cmb)

        errors: list[str] = []
        if primary < 1:
            errors.append("shared/approved CMB requires at least one primary source")
        if retracted:
            errors.append(f"retracted source(s): {sorted(set(retracted))}")
        if conflict is not None:
            errors.append(
                f"open factual conflict: {conflict.get('object_id')}"
            )
        if target_tier == "approved" and not human_approval:
            errors.append("approved tier requires human approval")
        if target_tier == "shared" and not human_approval:
            if importance < self.min_importance:
                errors.append(
                    f"importance {importance:.2f} below threshold "
                    f"{self.min_importance:.2f}"
                )
            if access < self.min_independent_access:
                errors.append(
                    f"independent access {access} below threshold "
                    f"{self.min_independent_access}"
                )

        if errors:
            return self._rejected(
                object_id,
                target_tier=target_tier,
                actor=actor,
                errors=errors,
                importance_score=importance,
                access_count=access,
                primary_sources=primary,
                human_approval=human_approval,
                verification=verification,
            )

        record = {
            "promotion_id": f"promotion:{object_id}:{target_tier}:{utc_now()}",
            "object_id": object_id,
            "tier": target_tier,
            "decision": "promoted",
            "status": target_tier,
            "errors": [],
            "reason": reason,
            "importance_score": importance,
            "access_count": access,
            "primary_sources": primary,
            "human_approval": human_approval,
            "verification": verification,
            "actor": actor,
            "created_at": utc_now(),
        }
        self.memory.record_promotion(record)
        self.memory.record_action(
            "PromoteCMB",
            actor=actor,
            actor_role="approver",
            input={"object_id": object_id, "tier": target_tier},
            output_object_id=object_id,
            reason=reason,
        )
        return record

    def demote(
        self,
        object_id: str,
        *,
        actor: str,
        reason: str,
        target_status: str = "retracted",
    ) -> dict[str, Any]:
        if target_status not in {"retracted", "superseded", "private", "disputed"}:
            raise ValueError(
                "target_status must be retracted/superseded/private/disputed"
            )
        if self.memory.get_cmb(object_id) is None:
            raise KeyError(f"CMB not found: {object_id}")
        record = {
            "promotion_id": f"demotion:{object_id}:{utc_now()}",
            "object_id": object_id,
            "tier": "private",
            "decision": "demoted",
            "status": target_status,
            "target_status": target_status,
            "errors": [],
            "reason": reason,
            "actor": actor,
            "created_at": utc_now(),
        }
        self.memory.record_promotion(record)
        self.memory.record_action(
            "DemoteCMB",
            actor=actor,
            actor_role="approver",
            input={"object_id": object_id, "target_status": target_status},
            output_object_id=object_id,
            reason=reason,
        )
        return record
