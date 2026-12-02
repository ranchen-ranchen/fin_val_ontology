"""Ontology MVP package for the BYD valuation + event vertical slice.

The package is intentionally narrow: vocabulary, deterministic IDs and the
metric registry.  Database access and migration live in later steps.
"""
from __future__ import annotations

from finval.ontology.ids import (
    assumption_id,
    company_id,
    event_id,
    fact_id,
    filing_id,
    metric_id,
    scenario_id,
    security_id,
    segment_id,
    slug,
    valuation_id,
)
from finval.ontology.models import (
    ACTION_TYPES,
    ASSERTION_TYPES,
    EVENT_STATUSES,
    EVENT_TYPES,
    FUNCTION_TYPES,
    LINK_ENDPOINTS,
    LINK_TYPES,
    OBJECT_TYPES,
    SCENARIO_STATUSES,
    VALUATION_STATUSES,
    Link,
    OntologyObject,
)
from finval.ontology.registry import (
    DEFAULT_PATH,
    MetricDefinition,
    MetricRegistry,
    load_metric_registry,
)

__all__ = [
    "ACTION_TYPES",
    "ASSERTION_TYPES",
    "DEFAULT_PATH",
    "EVENT_STATUSES",
    "EVENT_TYPES",
    "FUNCTION_TYPES",
    "LINK_ENDPOINTS",
    "LINK_TYPES",
    "OBJECT_TYPES",
    "SCENARIO_STATUSES",
    "VALUATION_STATUSES",
    "Link",
    "MetricDefinition",
    "MetricRegistry",
    "OntologyObject",
    "assumption_id",
    "company_id",
    "event_id",
    "fact_id",
    "filing_id",
    "load_metric_registry",
    "metric_id",
    "scenario_id",
    "security_id",
    "segment_id",
    "slug",
    "valuation_id",
]
