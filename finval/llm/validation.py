"""Strict validation for LLM-proposed scenario assumptions.

The compiler may propose; it may not silently inject.  Every proposal must
pass driver/period/unit/range checks and, when enabled, citation verification
before it can be reviewed for application.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from finval.config import load_driver_registry
from finval.llm.citations import CitationVerifier, normalize_text

PROPOSAL_PERIODS = ("Q4_2026", "FY2027E", "FY2028E", "FY2029E", "FY2030E")
CONFIDENCE_LEVELS = {"low", "medium", "high"}

UNIT_RANGES: dict[str, tuple[float, float]] = {
    "%": (-100.0, 100.0),
    "天": (0.0, 3650.0),
    "亿元": (-10000.0, 10000.0),
    "千元/辆": (0.0, 10000.0),
}

DRIVER_RANGES: dict[str, tuple[float, float]] = {
    "driver_volume_growth": (-100.0, 500.0),
    "driver_nov_dec_volume_growth": (-100.0, 500.0),
    "driver_other_revenue_growth": (-100.0, 500.0),
    "driver_electronics_revenue_growth": (-100.0, 500.0),
    "driver_asp_growth": (-50.0, 50.0),
    "driver_auto_gross_margin": (-50.0, 60.0),
    "driver_electronics_gross_margin": (-50.0, 60.0),
    "driver_tax_rate": (0.0, 60.0),
    "driver_dividend_payout": (0.0, 100.0),
    "driver_minority_share": (0.0, 100.0),
    "driver_interest_rate": (0.0, 30.0),
    "driver_deposit_rate": (0.0, 30.0),
    "driver_capex_pct_revenue": (0.0, 100.0),
    "driver_da_pct_revenue": (0.0, 100.0),
    "driver_min_cash_pct_revenue": (0.0, 50.0),
    "driver_dso": (0.0, 1000.0),
    "driver_dio": (0.0, 1000.0),
    "driver_dpo": (0.0, 1000.0),
    "driver_contract_liability_days": (0.0, 1000.0),
    "driver_auto_revenue_per_vehicle": (0.0, 10000.0),
    "driver_investment_income": (-1000.0, 1000.0),
}


class ProposalValidationError(ValueError):
    def __init__(self, message: str, errors: list[str] | None = None) -> None:
        super().__init__(message)
        self.errors = errors or [message]


def _as_dict(proposal: Any) -> dict[str, Any]:
    if is_dataclass(proposal):
        return asdict(proposal)
    if isinstance(proposal, dict):
        return dict(proposal)
    raise TypeError(f"proposal must be a dict or dataclass, got {type(proposal).__name__}")


def canonical_metric_key(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    return text if text.startswith("driver_") else f"driver_{text}"


def _range_for(metric_key: str, unit: str) -> tuple[float, float]:
    if metric_key in DRIVER_RANGES:
        return DRIVER_RANGES[metric_key]
    return UNIT_RANGES.get(unit, (-1e12, 1e12))


def _normalize_confidence(raw: Any) -> str:
    """Accept low/medium/high or a numeric 0..1 confidence from an LLM."""
    if isinstance(raw, bool):
        return ""
    if isinstance(raw, str):
        text = raw.strip().lower()
        if text in CONFIDENCE_LEVELS:
            return text
        try:
            value = float(text)
        except ValueError:
            return text
    elif isinstance(raw, (int, float)):
        value = float(raw)
    else:
        return str(raw or "").strip().lower()
    if not math.isfinite(value):
        return ""
    if value >= 0.66:
        return "high"
    if value >= 0.33:
        return "medium"
    return "low"


def _proposal_id(
    company: str | None,
    metric_key: str,
    period: str,
    value: float,
    unit: str,
    citations: list[dict[str, Any]],
) -> str:
    payload = json.dumps(
        {
            "company": company,
            "metric_key": metric_key,
            "period": period,
            "value": value,
            "unit": unit,
            "citations": citations,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return "proposal:" + hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]


def _normalize_citation(citation: Any) -> tuple[dict[str, Any] | None, list[str]]:
    errors: list[str] = []
    if not isinstance(citation, dict):
        return None, ["citation must be an object"]
    filing_id = citation.get("filing_id") or citation.get("doc_id")
    if not filing_id:
        errors.append("citation needs filing_id")
    raw_page = citation.get("page")
    try:
        page = int(raw_page)
    except (TypeError, ValueError):
        errors.append("citation page must be an integer")
        page = 0
    if page < 1:
        errors.append("citation page must be 1-based")
    quote = citation.get("quote")
    if not isinstance(quote, str) or len(normalize_text(quote)) < 4:
        errors.append("citation quote must be a non-empty source sentence")
        quote = ""
    if errors:
        return None, errors
    return {
        "filing_id": str(filing_id),
        "page": page,
        "quote": quote.strip(),
    }, []


def validate_proposal(
    proposal: Any,
    *,
    company: str | None = None,
    registry: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Validate one proposal and return a normalized, JSON-safe dict.

    Raises :class:`ProposalValidationError` with all discovered errors.
    """
    data = _as_dict(proposal)
    registry = registry or load_driver_registry()
    errors: list[str] = []

    metric_key = canonical_metric_key(
        data.get("driver") or data.get("metric_key") or data.get("metric")
    )
    if not metric_key:
        errors.append("driver is required")
    meta = registry.get(metric_key)
    if metric_key and meta is None:
        errors.append(f"unknown scenario driver: {metric_key}")
    driver = metric_key[len("driver_") :] if metric_key.startswith("driver_") else metric_key

    period = str(data.get("period") or "").strip()
    if period not in PROPOSAL_PERIODS:
        errors.append(
            f"period must be one of {list(PROPOSAL_PERIODS)}, got {period!r}"
        )

    unit = str(data.get("unit") or "").strip()
    expected_unit = (meta or {}).get("unit")
    if not unit:
        errors.append("unit is required")
    elif expected_unit and unit != expected_unit:
        errors.append(f"unit {unit!r} does not match registry unit {expected_unit!r}")
    effective_unit = unit or str(expected_unit or "")

    value: float | None = None
    try:
        value = float(data.get("value"))
    except (TypeError, ValueError):
        errors.append("value must be numeric")
    else:
        if not math.isfinite(value):
            errors.append("value must be finite")
        elif metric_key:
            low, high = _range_for(metric_key, effective_unit)
            if not low <= value <= high:
                errors.append(f"value {value} outside allowed range [{low}, {high}]")

    rationale = str(data.get("rationale") or "").strip()
    if not rationale:
        errors.append("rationale is required")
    falsifier = str(data.get("falsifier") or "").strip()
    if not falsifier:
        errors.append("falsifier is required")
    confidence = _normalize_confidence(data.get("confidence"))
    if confidence not in CONFIDENCE_LEVELS:
        errors.append(f"confidence must be one of {sorted(CONFIDENCE_LEVELS)}")

    citations_raw = data.get("citations")
    citations: list[dict[str, Any]] = []
    if not isinstance(citations_raw, list) or not citations_raw:
        errors.append("at least one citation is required")
    else:
        for index, citation in enumerate(citations_raw):
            normalized, citation_errors = _normalize_citation(citation)
            errors.extend(f"citations[{index}]: {err}" for err in citation_errors)
            if normalized is not None:
                citations.append(normalized)

    if errors:
        raise ProposalValidationError(
            f"proposal failed validation: {errors[0]}", errors
        )
    assert value is not None
    return {
        "proposal_id": _proposal_id(
            company, metric_key, period, value, effective_unit, citations
        ),
        "company": company,
        "driver": driver,
        "metric_key": metric_key,
        "period": period,
        "value": value,
        "unit": effective_unit,
        "rationale": rationale,
        "citations": citations,
        "falsifier": falsifier,
        "confidence": confidence,
    }


def validate_proposals(
    proposals: list[Any],
    *,
    company: str | None = None,
    verify_citations: bool = False,
    verifier: CitationVerifier | None = None,
) -> dict[str, Any]:
    """Validate a batch, detect duplicates, and optionally verify citations."""
    registry = load_driver_registry()
    valid: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    seen: dict[tuple[str, str], int] = {}

    for index, proposal in enumerate(proposals):
        try:
            normalized = validate_proposal(
                proposal, company=company, registry=registry
            )
        except ProposalValidationError as exc:
            rejected.append(
                {
                    "index": index,
                    "errors": exc.errors,
                    "proposal": _as_dict(proposal),
                }
            )
            continue
        key = (normalized["metric_key"], normalized["period"])
        if key in seen:
            rejected.append(
                {
                    "index": index,
                    "errors": [
                        f"duplicate proposal for {key[0]} {key[1]} "
                        f"(first at index {seen[key]})"
                    ],
                    "proposal": _as_dict(proposal),
                }
            )
            continue
        seen[key] = index
        valid.append(normalized)

    if verify_citations and valid:
        verifier = verifier or CitationVerifier(company or "002594")
        remaining: list[dict[str, Any]] = []
        citation_ok = 0
        for normalized in valid:
            checks = [verifier.verify(citation) for citation in normalized["citations"]]
            citation_ok += sum(1 for check in checks if check["ok"])
            failures = [check for check in checks if not check["ok"]]
            if failures:
                rejected.append(
                    {
                        "index": seen[(normalized["metric_key"], normalized["period"])],
                        "errors": [
                            f"citation {check['filing_id']} p{check['page']}: {check['reason']}"
                            for check in failures
                        ],
                        "proposal": normalized,
                        "citation_checks": checks,
                    }
                )
            else:
                normalized = {**normalized, "citation_checks": checks}
                remaining.append(normalized)
        valid = remaining
    else:
        citation_ok = 0

    by_driver: dict[str, int] = {}
    by_confidence: dict[str, int] = {}
    for item in valid:
        by_driver[item["driver"]] = by_driver.get(item["driver"], 0) + 1
        by_confidence[item["confidence"]] = by_confidence.get(item["confidence"], 0) + 1

    return {
        "company": company,
        "valid": valid,
        "rejected": rejected,
        "summary": {
            "total": len(proposals),
            "valid": len(valid),
            "rejected": len(rejected),
            "citations_verified": bool(verify_citations),
            "citation_checks_passed": citation_ok,
            "by_driver": dict(sorted(by_driver.items())),
            "by_confidence": dict(sorted(by_confidence.items())),
        },
    }


def load_proposal_file(path: str | Path) -> tuple[list[Any], dict[str, Any]]:
    """Load a proposal file; returns ``(proposals, metadata)``."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        proposals = data.get("proposals")
        if not isinstance(proposals, list):
            raise ValueError("proposal file object must contain a 'proposals' array")
        metadata = {key: value for key, value in data.items() if key != "proposals"}
        return proposals, metadata
    if isinstance(data, list):
        return data, {}
    raise ValueError("proposal file must be a JSON array or an object with 'proposals'")


def write_proposal_file(
    path: str | Path,
    proposals: list[Any],
    *,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Write proposals as strict JSON (no NaN/Infinity)."""
    from finval.serialization import to_jsonable

    rows = [to_jsonable(_as_dict(proposal)) for proposal in proposals]
    payload = {"proposals": rows, **(metadata or {})}
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(
            to_jsonable(payload),
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
        + "\n",
        encoding="utf-8",
    )
