"""CMB construction and normalization.

A CMB has seven business fields (claim, evidence, confidence, counterfactual,
time window, producer role, lineage) plus a governance envelope.  Storage uses
``object_id`` equal to the CMB ID so the row can be exported to the ontology
``cognitive_block`` table without remapping.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from finval.llm.citations import normalize_text
from finval.ontology.ids import cmb_id, role_id

SEVEN_FIELDS = (
    "claim",
    "evidence_sources",
    "confidence",
    "counterfactual_conditions",
    "applicable_time_window",
    "producer_role",
    "lineage",
)

ENVELOPE_FIELDS = (
    "object_id",
    "version",
    "company",
    "scope",
    "topic",
    "claim_type",
    "confidence_basis",
    "status",
    "promotion_tier",
    "importance_score",
    "known_at",
    "schema_version",
    "source_contract_version",
    "supersedes_id",
)


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def quote_hash(quote: str) -> str:
    return hashlib.sha256(normalize_text(quote).encode("utf-8")).hexdigest()


def normalize_claim(claim: Any) -> dict[str, Any]:
    if isinstance(claim, str):
        return {"statement": claim.strip()}
    if not isinstance(claim, dict):
        raise ValueError("claim must be a string or object")
    out = dict(claim)
    if not out.get("statement"):
        for key in ("text", "claim", "description"):
            value = out.get(key)
            if isinstance(value, str) and value.strip():
                out["statement"] = value.strip()
                break
    return out


def normalize_evidence_sources(evidence: Any) -> list[dict[str, Any]]:
    if not isinstance(evidence, list):
        raise ValueError("evidence_sources must be a list")
    out = []
    for item in evidence:
        if not isinstance(item, dict):
            raise ValueError("each evidence source must be an object")
        row = dict(item)
        if row.get("quote") and not row.get("quote_hash"):
            row["quote_hash"] = quote_hash(str(row["quote"]))
        out.append(row)
    return out


def _role_id(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError("role is required")
    return text if text.startswith("role:") else role_id(text)


def _role_slug(role_id_value: str) -> str:
    parts = role_id_value.split(":")
    return parts[1] if len(parts) > 1 else role_id_value


def _date_part(value: str | None) -> str:
    return (value or utc_now())[:10]


def new_cmb(
    *,
    company: str,
    role: str,
    topic: str,
    claim: Any,
    evidence_sources: list[dict[str, Any]],
    confidence: str,
    counterfactual_conditions: list[dict[str, Any]],
    applicable_time_window: dict[str, Any] | None = None,
    lineage: dict[str, Any] | None = None,
    claim_type: str = "strategic",
    scope: str = "company",
    status: str = "private",
    promotion_tier: str = "private",
    importance_score: float | None = None,
    known_at: str | None = None,
    version: int = 1,
    supersedes_id: str | None = None,
    schema_version: str = "1",
    source_contract_version: str = "1",
    confidence_basis: str = "",
    perspective: str | None = None,
    date: str | None = None,
) -> dict[str, Any]:
    """Build a normalized CMB dict with a deterministic ``object_id``."""
    known_at = known_at or utc_now()
    company_key = str(company).removeprefix("company:")
    role_id_value = _role_id(role)
    role_slug = _role_slug(role_id_value)
    object_id = cmb_id(
        company_key,
        role_slug,
        topic,
        _date_part(date or known_at),
        version,
    )
    time_window = {
        "valid_from": _date_part(known_at),
        "valid_to": None,
        "regime_conditions": [],
    }
    time_window.update(applicable_time_window or {})
    lineage_data = {
        "derived_from": [],
        "method": "agent_research",
        "evidence_depth": 0,
        "independence_flags": [],
        "taint": [],
    }
    lineage_data.update(lineage or {})
    producer_role = {
        "role_id": role_id_value,
        "role_version": 1,
        "perspective": perspective,
    }
    return {
        "object_id": object_id,
        "version": version,
        "company": company_key,
        "scope": scope,
        "topic": str(topic).strip(),
        "claim_type": claim_type,
        "claim": normalize_claim(claim),
        "evidence_sources": normalize_evidence_sources(evidence_sources),
        "confidence": confidence,
        "confidence_basis": confidence_basis,
        "counterfactual_conditions": list(counterfactual_conditions),
        "applicable_time_window": time_window,
        "producer_role": producer_role,
        "producer_role_id": role_id_value,
        "lineage": lineage_data,
        "status": status,
        "promotion_tier": promotion_tier,
        "importance_score": importance_score,
        "known_at": known_at,
        "schema_version": schema_version,
        "source_contract_version": source_contract_version,
        "supersedes_id": supersedes_id,
    }


def normalize_cmb(cmb: dict[str, Any]) -> dict[str, Any]:
    """Return a normalized copy; does not validate business rules."""
    if not isinstance(cmb, dict):
        raise ValueError("CMB must be an object")
    out = dict(cmb)
    if "object_id" not in out and "cmb_id" in out:
        out["object_id"] = out["cmb_id"]
    if "cmb_id" in out and "object_id" in out and out["cmb_id"] != out["object_id"]:
        raise ValueError("cmb_id and object_id disagree")
    out.setdefault("version", 1)
    out.setdefault("company", "")
    out.setdefault("scope", "company")
    out.setdefault("topic", "")
    out.setdefault("claim_type", "strategic")
    out["claim"] = normalize_claim(out.get("claim", ""))
    out["evidence_sources"] = normalize_evidence_sources(
        out.get("evidence_sources", [])
    )
    out.setdefault("confidence", "low")
    out.setdefault("confidence_basis", "")
    out.setdefault("counterfactual_conditions", [])
    time_window = {
        "valid_from": _date_part(out.get("known_at")),
        "valid_to": None,
        "regime_conditions": [],
    }
    time_window.update(out.get("applicable_time_window") or {})
    out["applicable_time_window"] = time_window
    producer_role = out.get("producer_role") or {}
    if isinstance(producer_role, str):
        producer_role = {"role_id": _role_id(producer_role), "role_version": 1}
    producer_role.setdefault("role_version", 1)
    out["producer_role"] = producer_role
    if not out.get("producer_role_id") and producer_role.get("role_id"):
        out["producer_role_id"] = producer_role["role_id"]
    lineage_data = {
        "derived_from": [],
        "method": "agent_research",
        "evidence_depth": 0,
        "independence_flags": [],
        "taint": [],
    }
    lineage_data.update(out.get("lineage") or {})
    out["lineage"] = lineage_data
    out.setdefault("status", "private")
    out.setdefault("promotion_tier", "private")
    out.setdefault("importance_score", None)
    out.setdefault("known_at", utc_now())
    out.setdefault("schema_version", "1")
    out.setdefault("source_contract_version", "1")
    out.setdefault("supersedes_id", None)
    return out
