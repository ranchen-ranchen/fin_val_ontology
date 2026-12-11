"""Typed state for the research runtime graph."""
from __future__ import annotations

from typing import Any, TypedDict


class ResearchState(TypedDict, total=False):
    run_id: str
    company: str
    topic: str
    brief: dict[str, Any]
    status: str
    persona_results: dict[str, list[str]]
    cmb_ids: list[str]
    errors: list[dict[str, Any]]
    candidate_conflicts: list[dict[str, Any]]
    conflict_ids: list[str]
    promotion_decisions: dict[str, dict[str, Any]]
    promotions: list[dict[str, Any]]
    checkpoint: str
