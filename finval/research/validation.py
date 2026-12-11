"""Strict CMB validation and promotion scoring."""
from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any

from finval.llm.citations import normalize_text
from finval.ontology.models import (
    CLAIM_TYPES,
    CMB_PROMOTION_TIERS,
    CMB_STATUSES,
    EVIDENCE_VERIFICATION_LEVELS,
)
from finval.research.models import normalize_cmb
from finval.research.sources import SourceRegistry

CONFIDENCE_LEVELS = {"low", "medium", "high"}
SUPPORT_LEVELS = {"yes", "partial", "no"}


class CMBValidationError(ValueError):
    def __init__(self, message: str, errors: list[str] | None = None) -> None:
        super().__init__(message)
        self.errors = errors or [message]


def _text(value: Any) -> str:
    return str(value or "").strip()


def _parse_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    text = str(value).strip()
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _parse_timestamp(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _locator_ok(locator: Any) -> bool:
    if isinstance(locator, str):
        return bool(locator.strip())
    if not isinstance(locator, dict):
        return False
    return any(
        locator.get(key) not in (None, "")
        for key in ("page", "paragraph", "section", "table", "timestamp", "cell")
    )


def _counterfactual_observable(condition: Any) -> bool:
    if not isinstance(condition, dict) or not condition:
        return False
    has_subject = any(
        condition.get(key) not in (None, "")
        for key in ("observable", "metric", "indicator", "signal")
    )
    has_boundary = any(
        condition.get(key) not in (None, "")
        for key in ("threshold", "window", "condition", "expected", "comparison")
    )
    return has_subject and has_boundary


def find_driver_keys(cmb: dict[str, Any]) -> list[str]:
    keys: list[str] = []
    claim = cmb.get("claim") or {}
    lineage = cmb.get("lineage") or {}
    for container, field in (
        (cmb, "driver_key"),
        (cmb, "driver_keys"),
        (claim, "driver_key"),
        (claim, "driver_keys"),
        (lineage, "driver_key"),
        (lineage, "driver_keys"),
    ):
        value = container.get(field)
        if isinstance(value, str) and value.strip():
            keys.append(value.strip())
        elif isinstance(value, list):
            keys.extend(str(item).strip() for item in value if str(item).strip())
    return sorted(set(keys))


def primary_source_count(
    cmb: dict[str, Any],
    source_registry: SourceRegistry | None = None,
) -> int:
    registry = source_registry or SourceRegistry()
    count = 0
    for evidence in cmb.get("evidence_sources") or []:
        if not isinstance(evidence, dict):
            continue
        if evidence.get("support") == "no":
            continue
        if evidence.get("verification_level") not in EVIDENCE_VERIFICATION_LEVELS:
            continue
        source_id = _text(evidence.get("source_id"))
        if not source_id:
            continue
        if registry.sources:
            if not registry.exists(source_id) or registry.is_retracted(source_id):
                continue
            if not registry.is_primary(source_id):
                continue
        elif not source_id.startswith("filing:"):
            continue
        count += 1
    return count


def score_importance(
    cmb: dict[str, Any],
    *,
    driver_relevance: float | None = None,
    novelty: float | None = None,
    impact: float | None = None,
    conflict_salience: float | None = None,
) -> float:
    """Weighted 0-1 importance score (ADR-003).

    An explicit ``importance_score`` on the CMB wins.  Otherwise the score is
    a transparent rubric; it is a governance aid, not a research conclusion.
    """
    explicit = cmb.get("importance_score")
    if explicit is not None:
        return max(0.0, min(1.0, float(explicit)))
    evidence = [
        item for item in cmb.get("evidence_sources") or [] if isinstance(item, dict)
    ]
    if evidence:
        verified = sum(
            1
            for item in evidence
            if item.get("verification_level") in EVIDENCE_VERIFICATION_LEVELS
            and item.get("support") in {"yes", "partial"}
        )
        evidence_strength = verified / len(evidence)
    else:
        evidence_strength = 0.0
    relevance = (
        driver_relevance
        if driver_relevance is not None
        else (1.0 if find_driver_keys(cmb) else 0.5)
    )
    novelty = 0.5 if novelty is None else novelty
    impact = 0.5 if impact is None else impact
    salience = 0.5 if conflict_salience is None else conflict_salience
    score = (
        0.30 * relevance
        + 0.25 * evidence_strength
        + 0.15 * novelty
        + 0.20 * impact
        + 0.10 * salience
    )
    return max(0.0, min(1.0, score))


def validate_cmb(
    cmb: dict[str, Any],
    *,
    company: str | None = None,
    roles: dict[str, dict[str, Any]] | None = None,
    source_registry: SourceRegistry | None = None,
    require_primary: bool = False,
) -> dict[str, Any]:
    """Validate one CMB and return a normalized, JSON-safe copy."""
    try:
        out = normalize_cmb(cmb)
    except ValueError as exc:
        raise CMBValidationError(
            f"CMB normalisation failed: {exc}", [f"normalize: {exc}"]
        ) from exc
    errors: list[str] = []

    object_id = _text(out.get("object_id"))
    if not object_id.startswith("cmb:"):
        errors.append("object_id must start with 'cmb:'")
    try:
        version = int(out.get("version"))
        if version < 1:
            errors.append("version must be positive")
    except (TypeError, ValueError):
        errors.append("version must be an integer")

    if company is not None and _text(out.get("company")) != str(company).removeprefix("company:"):
        errors.append(f"company must be {company!r}")

    producer_role = out.get("producer_role") or {}
    role_id_value = _text(producer_role.get("role_id") or out.get("producer_role_id"))
    if not role_id_value.startswith("role:"):
        errors.append("producer_role.role_id must start with 'role:'")
    if roles is not None:
        role = roles.get(role_id_value)
        if role is None:
            errors.append(f"unknown producer role: {role_id_value}")
        elif role.get("status") == "retired":
            errors.append(f"producer role is retired: {role_id_value}")

    claim = out.get("claim") or {}
    if not _text(claim.get("statement")):
        errors.append("claim.statement is required")
    if out.get("claim_type") not in CLAIM_TYPES:
        errors.append(f"claim_type must be one of {sorted(CLAIM_TYPES)}")

    evidence = out.get("evidence_sources") or []
    if not isinstance(evidence, list) or not evidence:
        errors.append("at least one evidence source is required")
        evidence = []
    for index, item in enumerate(evidence):
        prefix = f"evidence_sources[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} must be an object")
            continue
        source_id = _text(item.get("source_id"))
        if not source_id:
            errors.append(f"{prefix}.source_id is required")
        if not _locator_ok(item.get("locator")):
            errors.append(f"{prefix}.locator is required")
        quote = _text(item.get("quote"))
        if len(normalize_text(quote)) < 4:
            errors.append(f"{prefix}.quote is required")
        if item.get("verification_level") not in EVIDENCE_VERIFICATION_LEVELS:
            errors.append(
                f"{prefix}.verification_level must be one of "
                f"{sorted(EVIDENCE_VERIFICATION_LEVELS)}"
            )
        if item.get("support") not in SUPPORT_LEVELS:
            errors.append(f"{prefix}.support must be one of {sorted(SUPPORT_LEVELS)}")
        if not _text(item.get("independence")):
            errors.append(f"{prefix}.independence is required")
        quote_hash = _text(item.get("quote_hash"))
        if quote_hash and len(quote_hash) != 64:
            errors.append(f"{prefix}.quote_hash must be a sha256 hex digest")
        if source_registry is not None and source_registry.sources:
            if source_id and not source_registry.exists(source_id):
                errors.append(f"{prefix}.source_id is not registered: {source_id}")
            if source_id and source_registry.is_retracted(source_id):
                errors.append(f"{prefix}.source_id is retracted: {source_id}")

    if out.get("confidence") not in CONFIDENCE_LEVELS:
        errors.append(f"confidence must be one of {sorted(CONFIDENCE_LEVELS)}")
    if not _text(out.get("confidence_basis")):
        errors.append("confidence_basis is required")

    conditions = out.get("counterfactual_conditions") or []
    if not isinstance(conditions, list) or not conditions:
        errors.append("at least one counterfactual condition is required")
        conditions = []
    for index, condition in enumerate(conditions):
        if not _counterfactual_observable(condition):
            errors.append(
                f"counterfactual_conditions[{index}] must be observable "
                "(metric/observable + threshold/window/condition)"
            )

    time_window = out.get("applicable_time_window") or {}
    valid_from = _parse_date(time_window.get("valid_from"))
    valid_to = _parse_date(time_window.get("valid_to"))
    if valid_from is None:
        errors.append("applicable_time_window.valid_from is required (YYYY-MM-DD)")
    if valid_to is not None and valid_from is not None and valid_to < valid_from:
        errors.append("applicable_time_window.valid_to must be >= valid_from")
    if not isinstance(time_window.get("regime_conditions", []), list):
        errors.append("applicable_time_window.regime_conditions must be a list")

    if _parse_timestamp(out.get("known_at")) is None:
        errors.append("known_at must be an ISO timestamp")

    lineage = out.get("lineage") or {}
    if not isinstance(lineage, dict):
        errors.append("lineage must be an object")
    else:
        if not isinstance(lineage.get("derived_from", []), list):
            errors.append("lineage.derived_from must be a list")
        depth = lineage.get("evidence_depth", 0)
        if not isinstance(depth, int) or depth < 0:
            errors.append("lineage.evidence_depth must be a non-negative integer")
        if not isinstance(lineage.get("taint", []), list):
            errors.append("lineage.taint must be a list")

    if out.get("status") not in CMB_STATUSES:
        errors.append(f"status must be one of {sorted(CMB_STATUSES)}")
    if out.get("promotion_tier") not in CMB_PROMOTION_TIERS:
        errors.append(
            f"promotion_tier must be one of {sorted(CMB_PROMOTION_TIERS)}"
        )
    importance = out.get("importance_score")
    if importance is not None:
        try:
            importance = float(importance)
        except (TypeError, ValueError):
            errors.append("importance_score must be numeric")
        else:
            if not 0.0 <= importance <= 1.0:
                errors.append("importance_score must be between 0 and 1")

    if not _text(out.get("schema_version")):
        errors.append("schema_version is required")
    if not _text(out.get("source_contract_version")):
        errors.append("source_contract_version is required")

    if require_primary and primary_source_count(out, source_registry) < 1:
        errors.append("at least one primary source is required")

    if errors:
        raise CMBValidationError(f"CMB failed validation: {errors[0]}", errors)
    return out


def cmb_fingerprint(cmb: dict[str, Any]) -> str:
    """Stable fingerprint of the claim + time window for conflict detection."""
    payload = {
        "claim": cmb.get("claim") or {},
        "valid_from": (cmb.get("applicable_time_window") or {}).get("valid_from"),
        "valid_to": (cmb.get("applicable_time_window") or {}).get("valid_to"),
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)
