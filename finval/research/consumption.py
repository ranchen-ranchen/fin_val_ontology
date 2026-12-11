"""Valuation consumption: derive conditional assumptions from views.

The valuation agent is an assumption derivator, not a research summarizer.  It
queries narrow governance views, turns them into conditional driver values for
bear/base/bull, records field-level consumption decisions, and applies the
result through the existing audited Scenario/Assumption action service.
"""
from __future__ import annotations

import math
from typing import Any, Iterable

from finval.config import load_driver_registry
from finval.llm.validation import DRIVER_RANGES, UNIT_RANGES
from finval.ontology.ids import consumption_id
from finval.research.memory import SovereignMemory
from finval.research.models import utc_now
from finval.research.validation import find_driver_keys

# Drivers where a higher value is bullish (bear takes the low end) or bearish
# (bear takes the high end).  Unknown drivers are treated as neutral and use
# the median for every scenario; the caller can override at apply time.
DRIVER_DIRECTION: dict[str, str] = {
    "driver_auto_gross_margin": "positive",
    "driver_electronics_gross_margin": "positive",
    "driver_volume_growth": "positive",
    "driver_asp_growth": "positive",
    "driver_auto_revenue_per_vehicle": "positive",
    "driver_capex_pct_revenue": "negative",
    "driver_dso": "negative",
    "driver_dio": "negative",
}

SCENARIOS = {"bear", "base", "bull"}
PERIOD_OK = lambda period: period == "Q4_2026" or (
    period.startswith("FY") and period.endswith("E")
)


class ResearchProposalError(ValueError):
    def __init__(self, message: str, errors: list[str] | None = None) -> None:
        super().__init__(message)
        self.errors = errors or [message]


def validate_research_proposal(
    proposal: dict[str, Any],
    *,
    registry: dict[str, dict[str, Any]] | None = None,
    memory: SovereignMemory | None = None,
) -> dict[str, Any]:
    registry = registry or load_driver_registry()
    errors: list[str] = []
    driver = str(proposal.get("driver") or proposal.get("metric_key") or "")
    meta = registry.get(driver)
    if meta is None:
        errors.append(f"unknown scenario driver: {driver!r}")
    condition_driver = str(proposal.get("condition_driver") or "")
    if condition_driver and condition_driver not in registry:
        errors.append(f"unknown condition driver: {condition_driver!r}")
    condition_metric = str(
        (proposal.get("condition") or {}).get("metric") or ""
    )
    if (
        condition_driver
        and condition_metric
        and condition_metric != condition_driver
    ):
        errors.append(
            f"condition metric {condition_metric!r} does not match "
            f"condition_driver {condition_driver!r}"
        )
    period = str(proposal.get("period") or "")
    if not PERIOD_OK(period):
        errors.append(f"unsupported period: {period!r}")
    scenario = str(proposal.get("scenario") or "")
    if scenario not in SCENARIOS:
        errors.append(f"scenario must be one of {sorted(SCENARIOS)}")
    unit = str(proposal.get("unit") or "")
    expected_unit = (meta or {}).get("unit")
    if not unit:
        errors.append("unit is required")
    elif expected_unit and unit != expected_unit:
        errors.append(f"unit {unit!r} does not match registry unit {expected_unit!r}")
    try:
        value = float(proposal.get("value"))
    except (TypeError, ValueError):
        errors.append("value must be numeric")
        value = None
    else:
        if not math.isfinite(value):
            errors.append("value must be finite")
        elif driver in DRIVER_RANGES:
            low, high = DRIVER_RANGES[driver]
            if not low <= value <= high:
                errors.append(f"value {value} outside driver range [{low}, {high}]")
        elif unit in UNIT_RANGES:
            low, high = UNIT_RANGES[unit]
            if not low <= value <= high:
                errors.append(f"value {value} outside unit range [{low}, {high}]")
    values = proposal.get("values") or {}
    for key, item in values.items():
        try:
            number = float(item)
        except (TypeError, ValueError):
            errors.append(f"values[{key}] must be numeric")
        else:
            if not math.isfinite(number):
                errors.append(f"values[{key}] must be finite")
    if not str(proposal.get("falsifier") or "").strip():
        errors.append("falsifier is required")
    confidence = str(proposal.get("confidence") or "")
    if confidence not in {"low", "medium", "high"}:
        errors.append("confidence must be low/medium/high")
    if proposal.get("low_sample") and confidence == "high":
        errors.append("low_sample proposals cannot claim high confidence")
    citations = proposal.get("citations")
    if not isinstance(citations, list) or not citations:
        errors.append("at least one view/CMB citation is required")
    else:
        for index, citation in enumerate(citations):
            if not isinstance(citation, dict):
                errors.append(f"citations[{index}] must be an object")
                continue
            view_id = citation.get("view_id")
            cmb_ids = citation.get("cmb_ids")
            if not view_id and not cmb_ids:
                errors.append(f"citations[{index}] needs view_id or cmb_ids")
            if view_id and memory is not None and memory.view(str(view_id)) is None:
                errors.append(f"citations[{index}] unknown view: {view_id}")
            if isinstance(cmb_ids, list):
                for cmb_id in cmb_ids:
                    if memory is not None and memory.get_cmb(str(cmb_id)) is None:
                        errors.append(
                            f"citations[{index}] unknown CMB: {cmb_id}"
                        )
    if errors:
        raise ResearchProposalError(
            f"research proposal failed validation: {errors[0]}", errors
        )
    return proposal


def _latest_view(
    memory: SovereignMemory,
    view_type: str,
    view_key: str,
    as_of: str,
) -> dict[str, Any] | None:
    rows = memory.views(view_type=view_type, view_key=view_key, as_of=as_of)
    return rows[0] if rows else None


def _format_falsifier(conditions: Iterable[dict[str, Any]]) -> str:
    for condition in conditions:
        if not isinstance(condition, dict):
            continue
        text = str(condition.get("condition") or "").strip()
        if text:
            return text
        observable = (
            condition.get("observable")
            or condition.get("metric")
            or condition.get("indicator")
        )
        threshold = condition.get("threshold")
        window = condition.get("window")
        if observable:
            parts = [str(observable)]
            if threshold is not None:
                parts.append(f"crosses {threshold}")
            if window:
                parts.append(f"within {window}")
            return " ".join(parts)
    return (
        "driver_conditional sample falls below the minimum or the observed "
        "range widens materially"
    )


def _confidence(sample_size: int, low_sample: bool) -> str:
    if low_sample or sample_size < 5:
        return "low"
    if sample_size >= 10:
        return "high"
    return "medium"


def latest_scenario_ids(store: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for name in ("base", "bear", "bull"):
        rows = [
            row
            for row in store.typed.get("scenario", [])
            if row.get("name") == name and row.get("status") != "superseded"
        ]
        if not rows:
            continue
        chosen = max(
            rows,
            key=lambda row: (
                int(row.get("scenario_version", 1)),
                row.get("object_id", ""),
            ),
        )
        out[name] = chosen["object_id"]
    return out


class AssumptionDeriver:
    def __init__(
        self,
        memory: SovereignMemory,
        *,
        as_of: str | None = None,
        registry: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.memory = memory
        self.as_of = as_of or utc_now()[:10]
        self.registry = registry or load_driver_registry()

    def _conflicts_for_driver(self, driver: str) -> list[dict[str, Any]]:
        index = _latest_view(self.memory, "conflict_index", "all", self.as_of)
        if not index:
            return []
        return [
            row
            for row in (index.get("payload") or {}).get("conflicts") or []
            if driver in (row.get("drivers") or [])
        ]

    def derive(
        self,
        driver: str,
        *,
        condition_driver: str | None = None,
        period: str = "FY2027E",
        scenarios: Iterable[str] = ("bear", "base", "bull"),
    ) -> dict[str, Any]:
        condition_driver = condition_driver or driver
        if driver not in self.registry:
            raise KeyError(f"unknown scenario driver: {driver!r}")
        if condition_driver not in self.registry:
            raise KeyError(f"unknown condition driver: {condition_driver!r}")
        requested = tuple(scenarios)
        for scenario in requested:
            if scenario not in SCENARIOS:
                raise ValueError(f"unknown scenario: {scenario!r}")
        # Cross-driver views are keyed ``condition->response`` so multiple
        # response variables can coexist.  Fall back to the legacy condition
        # key for views written before the response_driver semantics.
        view_keys = (
            [condition_driver]
            if condition_driver == driver
            else [f"{condition_driver}->{driver}", condition_driver]
        )
        view = None
        for view_key in view_keys:
            view = _latest_view(
                self.memory, "driver_conditional", view_key, self.as_of
            )
            if view is not None:
                break
        coverage = _latest_view(self.memory, "coverage", "all", self.as_of)
        coverage_count = (
            int(
                ((coverage.get("payload") or {}).get("by_driver") or {}).get(
                    driver, 0
                )
            )
            if coverage
            else 0
        )
        if view is None:
            return {
                "status": "insufficient_coverage",
                "driver": driver,
                "condition_driver": condition_driver,
                "period": period,
                "reason": "no driver_conditional view",
                "coverage_count": coverage_count,
                "proposals": {},
                "consumption_ids": {},
            }
        payload = view.get("payload") or {}
        view_response_driver = str(
            payload.get("response_driver") or condition_driver
        )
        if view_response_driver != driver:
            return {
                "status": "insufficient_coverage",
                "driver": driver,
                "condition_driver": condition_driver,
                "period": period,
                "reason": (
                    f"view response_driver {view_response_driver!r} does not "
                    f"match requested driver {driver!r}"
                ),
                "view_id": view.get("object_id"),
                "coverage_count": coverage_count,
                "proposals": {},
                "consumption_ids": {},
            }
        sample_size = int(view.get("sample_size") or 0)
        low_sample = bool(view.get("low_sample"))
        quantiles = payload.get("quantiles")
        if quantiles:
            base = float(quantiles["p50"])
            low_value = float(quantiles["p10"])
            high_value = float(quantiles["p90"])
        elif payload.get("median") is not None and payload.get("range"):
            base = float(payload["median"])
            low_value = float(payload["range"][0])
            high_value = float(payload["range"][1])
        else:
            return {
                "status": "insufficient_coverage",
                "driver": driver,
                "condition_driver": condition_driver,
                "period": period,
                "reason": "view has no quantitative or qualitative range",
                "coverage_count": coverage_count,
                "proposals": {},
                "consumption_ids": {},
            }

        direction = DRIVER_DIRECTION.get(driver, "neutral")
        if direction == "positive":
            bear, bull = low_value, high_value
        elif direction == "negative":
            bear, bull = high_value, low_value
        else:
            bear = bull = base
        values = {"bear": bear, "base": base, "bull": bull}

        conflicts = self._conflicts_for_driver(driver)
        conflict_ids = [
            str(row.get("object_id"))
            for row in conflicts
            if row.get("object_id")
        ]
        scenario_conflict_mapping = {
            str(row.get("object_id")): row.get("scenario_mapping") or {}
            for row in conflicts
            if row.get("status") == "scenario-split" and row.get("object_id")
        }
        cmb_ids = [
            str(item)
            for item in (view.get("inputs") or [])
            if str(item).startswith("cmb:")
        ]
        counterfactuals: list[dict[str, Any]] = []
        for cmb_id in cmb_ids:
            cmb = self.memory.get_cmb(cmb_id) or {}
            counterfactuals.extend(cmb.get("counterfactual_conditions") or [])
        falsifier = _format_falsifier(counterfactuals)
        confidence = _confidence(sample_size, low_sample)
        if conflicts and confidence == "high":
            confidence = "medium"
        unit = str((self.registry.get(driver) or {}).get("unit") or "")
        condition = payload.get("condition") or {}
        horizon = payload.get("horizon")
        citations = [
            {
                "view_id": view["object_id"],
                "view_version": view.get("version", 1),
                "cmb_ids": cmb_ids,
                "sample_size": sample_size,
                "low_sample": low_sample,
                "conflict_ids": conflict_ids,
            }
        ]
        rationale = (
            f"Derived from {view['object_id']} (n={sample_size}, "
            f"low_sample={low_sample}); condition_driver={condition_driver}; "
            f"response_driver={driver}; condition={condition}; "
            f"coverage={coverage_count}; conflicts={conflict_ids or 'none'}"
        )
        proposals: dict[str, dict[str, Any]] = {}
        consumption_ids: dict[str, str] = {}
        for scenario in requested:
            value = values[scenario]
            proposal = {
                "proposal_id": (
                    f"proposal:{driver}:{period}:{scenario}:{view['object_id']}"
                ),
                "driver": driver,
                "metric_key": driver,
                "condition_driver": condition_driver,
                "period": period,
                "scenario": scenario,
                "value": value,
                "values": values,
                "unit": unit,
                "confidence": confidence,
                "research_confidence": confidence,
                "rationale": rationale,
                "falsifier": falsifier,
                "citations": citations,
                "cmb_ids": cmb_ids,
                "view_id": view["object_id"],
                "sample_size": sample_size,
                "low_sample": low_sample,
                "condition": condition,
                "horizon": horizon,
                "conflict_ids": conflict_ids,
                "scenario_conflict_mapping": scenario_conflict_mapping,
                "coverage_count": coverage_count,
            }
            validate_research_proposal(
                proposal, registry=self.registry, memory=self.memory
            )
            consumption_object_id = consumption_id(
                f"proposal:{driver}:{period}:{scenario}",
                view["object_id"],
            )
            consumption = {
                "object_id": consumption_object_id,
                "version": 1,
                "consumer_role": "valuation_agent:research_deriver:v1",
                "cmb_id": cmb_ids[0] if cmb_ids else None,
                "view_id": view["object_id"],
                "field_decisions": {
                    "claim": "accepted",
                    "evidence": "accepted",
                    "confidence": "rejected_and_replaced",
                    "counterfactual": "accepted_as_falsifier",
                    "time_window": "qualified",
                    "producer_role": "recorded_as_perspective",
                    "lineage": "traversed",
                    "low_sample": low_sample,
                    "scenario": scenario,
                    "assigned_confidence": confidence,
                    "assigned_value": value,
                    "direction": direction,
                    "conflict_ids": conflict_ids,
                },
                "resulting_assumption_id": None,
                "conditions": [
                    {
                        "driver": driver,
                        "condition_driver": condition_driver,
                        "condition": condition,
                        "horizon": horizon,
                        "scenario_conflict_mapping": scenario_conflict_mapping,
                    }
                ],
                "rationale": rationale,
                "as_of": self.as_of,
                "known_at": utc_now(),
                "status": "draft",
                "supersedes_id": None,
            }
            self.memory.record_consumption(consumption)
            proposals[scenario] = proposal
            consumption_ids[scenario] = consumption_object_id
        return {
            "status": "proposed",
            "driver": driver,
            "condition_driver": condition_driver,
            "period": period,
            "as_of": self.as_of,
            "values": values,
            "view_id": view["object_id"],
            "conflicts": conflicts,
            "coverage_count": coverage_count,
            "proposals": proposals,
            "consumption_ids": consumption_ids,
        }

    def apply(
        self,
        derivation: dict[str, Any],
        action_service: Any,
        *,
        scenario_ids: dict[str, str],
        actor: str,
        reason: str = "",
        approve: bool = False,
        publish: bool = False,
    ) -> dict[str, Any]:
        if derivation.get("status") != "proposed":
            raise ValueError(
                f"cannot apply derivation with status {derivation.get('status')!r}"
            )
        results = []
        for scenario, proposal in (derivation.get("proposals") or {}).items():
            scenario_id = scenario_ids.get(scenario)
            if not scenario_id:
                raise KeyError(f"no scenario id for {scenario!r}")
            change = {
                "metric_key": proposal["metric_key"],
                "period": proposal["period"],
                "value": proposal["value"],
                "proposal_id": proposal["proposal_id"],
                "citations": proposal["citations"],
                "rationale": proposal["rationale"],
                "falsifier": proposal["falsifier"],
            }
            update = action_service.update_assumptions_batch(
                scenario_id,
                [change],
                actor=actor,
                role="analyst",
                reason=reason,
                agent={
                    "name": "research_assumption_deriver",
                    "version": "1",
                    "view_id": proposal["view_id"],
                },
            )
            new_scenario_id = update["new_scenario_id"]
            assumptions = [
                row
                for row in action_service.store.typed["assumption"]
                if row.get("scenario_id") == new_scenario_id
                and row.get("metric_key") == proposal["metric_key"]
                and row.get("period") == proposal["period"]
            ]
            if len(assumptions) != 1:
                raise RuntimeError(
                    "expected exactly one applied assumption for "
                    f"{new_scenario_id}/{proposal['metric_key']}/{proposal['period']}"
                )
            assumption = assumptions[0]
            consumption_object_id = consumption_id(
                assumption["object_id"], proposal["view_id"]
            )
            consumption = {
                "object_id": consumption_object_id,
                "version": 1,
                "consumer_role": "valuation_agent:research_deriver:v1",
                "cmb_id": (
                    proposal["cmb_ids"][0] if proposal.get("cmb_ids") else None
                ),
                "view_id": proposal["view_id"],
                "field_decisions": {
                    "claim": "accepted",
                    "evidence": "accepted",
                    "confidence": "rejected_and_replaced",
                    "counterfactual": "accepted_as_falsifier",
                    "time_window": "qualified",
                    "producer_role": "recorded_as_perspective",
                    "lineage": "traversed",
                    "scenario": scenario,
                    "assigned_confidence": proposal["confidence"],
                    "assigned_value": proposal["value"],
                    "falsifier": proposal["falsifier"],
                    "conflict_ids": proposal.get("conflict_ids") or [],
                },
                "resulting_assumption_id": assumption["object_id"],
                "conditions": [
                    {
                        "driver": proposal["driver"],
                        "condition_driver": proposal.get("condition_driver"),
                        "condition": proposal.get("condition"),
                        "horizon": proposal.get("horizon"),
                    }
                ],
                "rationale": proposal["rationale"],
                "as_of": derivation["as_of"],
                "known_at": utc_now(),
                "status": "accepted",
                "supersedes_id": derivation["consumption_ids"].get(scenario),
            }
            self.memory.record_consumption(consumption)
            approval = None
            publication = None
            if approve:
                approval = action_service.approve_scenario(
                    new_scenario_id, actor=actor, reason=reason
                )
            if publish:
                publication = action_service.publish_scenario_valuation(
                    new_scenario_id, actor=actor, reason=reason
                )
            results.append(
                {
                    "scenario": scenario,
                    "previous_scenario_id": scenario_id,
                    "new_scenario_id": new_scenario_id,
                    "assumption_id": assumption["object_id"],
                    "consumption_id": consumption_object_id,
                    "proposal_id": proposal["proposal_id"],
                    "approval": approval,
                    "publication": publication,
                }
            )
        return {
            "driver": derivation["driver"],
            "condition_driver": derivation.get("condition_driver"),
            "period": derivation["period"],
            "applied": results,
        }
