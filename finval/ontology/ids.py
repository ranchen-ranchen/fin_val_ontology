"""Deterministic, human-readable IDs for the ontology MVP.

Business IDs are stable and readable; display names can change without
changing the ID.  Append-only records (facts, metrics, valuations) include a
version or as-of component so a new calculation never overwrites an old one.
"""
from __future__ import annotations

import hashlib
import re


_NON_ASCII = re.compile(r"[^a-z0-9]+")


def _slug(value: str) -> str:
    raw = (value or "").strip().lower()
    # A mixed title such as "2026年半年度报告" would otherwise collapse to
    # "2026" and collide with every other report from that year.  If the input
    # contains any non-ASCII character, hash the whole title instead.
    if any(ord(ch) > 127 for ch in raw):
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]
    slug = _NON_ASCII.sub("-", raw).strip("-")
    if slug:
        return slug
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]


def slug(value: str) -> str:
    """Public stable slug used for event keys and other human-readable IDs."""
    return _slug(value)


def company_id(name: str = "BYD") -> str:
    return f"company:{_slug(name).upper()}"


def security_id(ticker: str) -> str:
    return f"security:{ticker.strip().upper()}"


def segment_id(company: str, segment: str) -> str:
    company_key = company.removeprefix("company:")
    return f"segment:{company_key}:{_slug(segment)}"


def filing_id(doc_id: str) -> str:
    return f"filing:{doc_id.removeprefix('filing:')}"


def fact_id(
    filing: str,
    statement: str,
    account_key: str,
    period: str,
    column_role: str,
) -> str:
    return f"fact:{filing.removeprefix('filing:')}:{statement}:{account_key}:{period}:{column_role}"


def metric_id(
    key: str,
    as_of: str,
    version: int = 1,
    scope: str | None = None,
) -> str:
    """Metric ID with an optional scope for event/scenario-valued metrics.

    Unscoped series keep the original ``metric:{key}:{as_of}:v{n}`` form.
    Event metrics use ``event:{event_key}`` and scenario outputs use
    ``scenario:{scenario_id}`` so two events on the same date, or two scenarios
    on the same date, cannot collide.
    """
    suffix = f":{scope}" if scope else ""
    return f"metric:{key}:{as_of}{suffix}:v{version}"


def event_id(date: str, event_type: str, slug_or_title: str) -> str:
    return f"event:{date}:{event_type}:{_slug(slug_or_title)}"


def scenario_id(name: str, version: int = 1) -> str:
    return f"scenario:{_slug(name)}:v{version}"


def assumption_id(scenario: str, target: str, metric_key: str, period: str) -> str:
    return f"assumption:{scenario.removeprefix('scenario:')}:{target}:{metric_key}:{period}"


def valuation_id(security: str, scenario: str, as_of: str) -> str:
    sec = security.removeprefix("security:")
    sc = scenario.removeprefix("scenario:")
    return f"valuation:{sec}:{sc}:{as_of}"
