"""Governance views: precomputed, versioned and low-sample honest.

Views are the only research surface the valuation layer should query.  They
aggregate approved/shared CMBs and evidence into narrow structures
(driver conditional distributions, event response functions, conflict indexes,
coverage) so the valuation agent never re-reads sovereign memory end to end.
"""
from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from typing import Any

from finval.ontology.ids import research_view_id
from finval.research.memory import SovereignMemory
from finval.research.models import utc_now
from finval.research.validation import find_driver_keys

MIN_SAMPLE = 5


def _quantiles(values: list[float]) -> dict[str, float] | None:
    if not values:
        return None
    ordered = sorted(float(value) for value in values)

    def percentile(p: float) -> float:
        if len(ordered) == 1:
            return ordered[0]
        position = (len(ordered) - 1) * p
        lower = int(position)
        upper = min(lower + 1, len(ordered) - 1)
        fraction = position - lower
        return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction

    return {"p10": percentile(0.10), "p50": percentile(0.50), "p90": percentile(0.90)}


def _compare(value: float, op: str, threshold: float) -> bool:
    if op == ">=":
        return value >= threshold
    if op == ">":
        return value > threshold
    if op == "<=":
        return value <= threshold
    if op == "<":
        return value < threshold
    if op == "==":
        return value == threshold
    raise ValueError(f"unsupported condition operator: {op!r}")


def _within(row: dict[str, Any], as_of: str) -> bool:
    known = str(row.get("known_at") or "")
    return not known or known[:10] <= as_of


class GovernanceViewBuilder:
    def __init__(
        self,
        memory: SovereignMemory,
        *,
        min_sample: int = MIN_SAMPLE,
    ) -> None:
        self.memory = memory
        self.min_sample = int(min_sample)

    def _next_version(self, view_type: str, view_key: str, as_of: str) -> int:
        versions = [
            int(row.get("version", 1))
            for row in self.memory.views(include_all_versions=True, limit=200)
            if row.get("view_type") == view_type
            and row.get("view_key") == view_key
            and row.get("as_of") == as_of
        ]
        return max(versions, default=0) + 1

    def _persist(self, view: dict[str, Any]) -> dict[str, Any]:
        return self.memory.record_view(view)

    def _row(
        self,
        *,
        view_type: str,
        view_key: str,
        as_of: str,
        inputs: list[str],
        sample_size: int,
        low_sample: bool,
        uncertainty: dict[str, Any],
        payload: dict[str, Any],
        method_version: str = "1",
    ) -> dict[str, Any]:
        as_of = as_of or utc_now()[:10]
        version = self._next_version(view_type, view_key, as_of)
        return {
            "object_id": research_view_id(
                self.memory.company, view_type, view_key, as_of, version
            ),
            "version": version,
            "company": self.memory.company,
            "view_type": view_type,
            "view_key": view_key,
            "as_of": as_of,
            "known_at": utc_now(),
            "method_version": method_version,
            "inputs": sorted(set(inputs)),
            "sample_size": int(sample_size),
            "low_sample": bool(low_sample),
            "uncertainty": uncertainty,
            "payload": payload,
            "status": "fresh",
            "supersedes_id": None,
        }

    # ------------------------------------------------------------------
    # View builders
    # ------------------------------------------------------------------

    def driver_conditional(
        self,
        *,
        driver: str,
        observations: list[dict[str, Any]],
        condition: dict[str, Any] | None = None,
        horizon: str = "1Y",
        as_of: str | None = None,
        inputs: list[str] | None = None,
        method_version: str = "1",
        response_driver: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(observations, list):
            raise ValueError("observations must be a list")
        as_of = as_of or utc_now()[:10]
        condition = dict(condition or {"op": ">=", "threshold": 0.0})
        op = str(condition.get("op") or ">=")
        threshold = float(condition.get("threshold", 0.0))
        selected = []
        for observation in observations:
            if not isinstance(observation, dict):
                continue
            if not _within(observation, as_of):
                continue
            value = observation.get("value")
            if value is None:
                continue
            if _compare(float(value), op, threshold):
                selected.append(observation)
        responses = [
            float(item["response"])
            for item in selected
            if item.get("response") is not None
        ]
        n = len(responses)
        low_sample = n < self.min_sample
        payload: dict[str, Any] = {
            "condition": {"metric": driver, "op": op, "threshold": threshold},
            "response_driver": response_driver or driver,
            "horizon": horizon,
            "n": n,
            "observations": [
                {
                    "period": item.get("period"),
                    "value": item.get("value"),
                    "response": item.get("response"),
                }
                for item in selected
            ],
        }
        if n == 0:
            payload["note"] = "no observations match the condition"
        elif low_sample:
            payload["note"] = (
                f"n={n} < min_sample={self.min_sample}; qualitative range only"
            )
            payload["range"] = [min(responses), max(responses)]
            payload["median"] = statistics.median(responses)
        else:
            payload["quantiles"] = _quantiles(responses)
            payload["mean"] = statistics.mean(responses)
            payload["range"] = [min(responses), max(responses)]
        derived_inputs = inputs
        if derived_inputs is None:
            derived_inputs = sorted(
                {
                    str(item.get("source_id"))
                    for item in selected
                    if item.get("source_id")
                }
            )
        view_key = driver
        if response_driver and response_driver != driver:
            view_key = f"{driver}->{response_driver}"
        view = self._row(
            view_type="driver_conditional",
            view_key=view_key,
            as_of=as_of,
            inputs=derived_inputs or [f"driver:{driver}"],
            sample_size=n,
            low_sample=low_sample,
            uncertainty={
                "min_sample": self.min_sample,
                "method": "empirical_conditional_range",
                "quantiles_available": not low_sample and n > 0,
            },
            payload=payload,
            method_version=method_version,
        )
        return self._persist(view)

    def event_response(
        self,
        *,
        event_class: str,
        observations: list[dict[str, Any]],
        trigger: str | None = None,
        response_var: str = "response",
        as_of: str | None = None,
        inputs: list[str] | None = None,
        method_version: str = "1",
    ) -> dict[str, Any]:
        if not isinstance(observations, list):
            raise ValueError("observations must be a list")
        as_of = as_of or utc_now()[:10]
        selected = [item for item in observations if _within(item, as_of)]
        lags = [
            float(item["lag"])
            for item in selected
            if item.get("lag") is not None
        ]
        magnitudes = [
            float(item.get("magnitude", item.get("response")))
            for item in selected
            if item.get("magnitude", item.get("response")) is not None
        ]
        n = len(selected)
        low_sample = n < self.min_sample
        payload: dict[str, Any] = {
            "event_class": event_class,
            "trigger": trigger,
            "response_var": response_var,
            "n": n,
            "observations": [
                {
                    "event_id": item.get("event_id"),
                    "lag": item.get("lag"),
                    "magnitude": item.get("magnitude", item.get("response")),
                }
                for item in selected
            ],
        }
        if low_sample:
            payload["note"] = (
                f"n={n} < min_sample={self.min_sample}; qualitative range only"
            )
            payload["lag_range"] = [min(lags), max(lags)] if lags else None
            payload["lag_median"] = statistics.median(lags) if lags else None
            payload["magnitude_range"] = (
                [min(magnitudes), max(magnitudes)] if magnitudes else None
            )
            payload["magnitude_median"] = (
                statistics.median(magnitudes) if magnitudes else None
            )
        else:
            payload["lag_quantiles"] = _quantiles(lags)
            payload["lag_median"] = statistics.median(lags) if lags else None
            payload["magnitude_quantiles"] = _quantiles(magnitudes)
            payload["magnitude_median"] = (
                statistics.median(magnitudes) if magnitudes else None
            )
        derived_inputs = inputs
        if derived_inputs is None:
            derived_inputs = sorted(
                {
                    str(item.get("source_id"))
                    for item in selected
                    if item.get("source_id")
                }
            )
        view = self._row(
            view_type="event_response",
            view_key=event_class,
            as_of=as_of,
            inputs=derived_inputs or [f"event_class:{event_class}"],
            sample_size=n,
            low_sample=low_sample,
            uncertainty={
                "min_sample": self.min_sample,
                "method": "empirical_lag_magnitude",
                "quantiles_available": not low_sample and n > 0,
            },
            payload=payload,
            method_version=method_version,
        )
        return self._persist(view)

    def conflict_index(
        self,
        *,
        topic: str | None = None,
        as_of: str | None = None,
        inputs: list[str] | None = None,
        method_version: str = "1",
    ) -> dict[str, Any]:
        as_of = as_of or utc_now()[:10]
        conflicts = [
            row
            for row in self.memory.conflicts(topic=topic)
            if _within(row, as_of)
        ]
        party_ids = sorted(
            {
                str(party)
                for row in conflicts
                for party in (row.get("party_object_ids") or [])
            }
        )
        conflict_payload = []
        all_drivers: set[str] = set()
        for row in conflicts:
            party_drivers = sorted(
                {
                    key
                    for party in (row.get("party_object_ids") or [])
                    for key in find_driver_keys(
                        self.memory.get_cmb(str(party)) or {}
                    )
                }
            )
            all_drivers.update(party_drivers)
            conflict_payload.append(
                {
                    "object_id": row.get("object_id"),
                    "topic": row.get("topic"),
                    "dimension": row.get("dimension"),
                    "materiality": row.get("materiality"),
                    "status": row.get("status"),
                    "scenario_mapping": row.get("scenario_mapping") or {},
                    "party_object_ids": row.get("party_object_ids") or [],
                    "drivers": party_drivers,
                }
            )
        payload = {
            "count": len(conflicts),
            "counts_by_status": dict(
                sorted(Counter(row.get("status") for row in conflicts).items())
            ),
            "drivers": sorted(all_drivers),
            "conflicts": conflict_payload,
        }
        view = self._row(
            view_type="conflict_index",
            view_key=topic or "all",
            as_of=as_of,
            inputs=inputs or party_ids or [f"topic:{topic or 'all'}"],
            sample_size=len(conflicts),
            low_sample=len(conflicts) == 0,
            uncertainty={"method": "explicit_conflict_registry"},
            payload=payload,
            method_version=method_version,
        )
        return self._persist(view)

    def coverage(
        self,
        *,
        as_of: str | None = None,
        inputs: list[str] | None = None,
        method_version: str = "1",
    ) -> dict[str, Any]:
        as_of = as_of or utc_now()[:10]
        cmbs = [
            row
            for row in self.memory.effective_cmbs()
            if row.get("status") in {"shared", "approved"} and _within(row, as_of)
        ]
        by_driver: dict[str, int] = defaultdict(int)
        for row in cmbs:
            keys = find_driver_keys(row)
            if not keys:
                by_driver["unmapped"] += 1
            for key in keys:
                by_driver[key] += 1
        payload = {
            "total": len(cmbs),
            "by_driver": dict(sorted(by_driver.items())),
            "by_status": dict(
                sorted(Counter(row.get("status") for row in cmbs).items())
            ),
            "by_role": dict(
                sorted(
                    Counter(row.get("producer_role_id") for row in cmbs).items()
                )
            ),
            "cmb_ids": [row.get("object_id") for row in cmbs],
        }
        view = self._row(
            view_type="coverage",
            view_key="all",
            as_of=as_of,
            inputs=inputs or [row["object_id"] for row in cmbs] or [
                f"company:{self.memory.company}"
            ],
            sample_size=len(cmbs),
            low_sample=len(cmbs) < self.min_sample,
            uncertainty={"method": "count_of_shared_approved_cmbs"},
            payload=payload,
            method_version=method_version,
        )
        return self._persist(view)


_DRIVER_METRIC_FIELDS = {
    "driver_auto_gross_margin": ("auto_gross_margin", "gross_margin"),
    "driver_capex_pct_revenue": ("capex_to_revenue",),
}


def _metric_fields(driver: str) -> tuple[str, ...]:
    return _DRIVER_METRIC_FIELDS.get(
        driver, (driver.removeprefix("driver_"),)
    )


def historical_driver_observations(
    code: str = "002594",
    *,
    driver: str = "driver_auto_gross_margin",
    response_driver: str | None = None,
    response_metric: str | None = None,
) -> list[dict[str, Any]]:
    """Build annual observations from the deterministic historical metrics.

    By default the response is the *same* driver in the next fiscal year, so a
    ``driver_conditional`` view can be consumed by ``AssumptionDeriver`` as a
    condition on that driver.  Pass ``response_driver`` (for example
    ``driver_capex_pct_revenue``) to build a cross-driver view whose response
    values belong to another registered driver; the view payload records that
    driver so ``AssumptionDeriver`` can reject a mismatched consumption.  A raw
    ``response_metric`` column can be supplied instead when no driver mapping
    exists, in which case the view is descriptive only.

    Only FY2022..FY2025 are available, so a next-year response yields at most
    three observations.  The resulting view is deliberately flagged low-sample.
    """
    from finval.analysis.historical import metrics_table
    from finval.normalize.dataset import load_dataset

    table = metrics_table(load_dataset(code))
    rows = [
        row
        for row in table.to_dict(orient="records")
        if str(row.get("period", "")).startswith("FY")
    ]
    rows.sort(key=lambda row: str(row.get("period")))
    value_fields = _metric_fields(driver)
    response_fields = (
        (response_metric,)
        if response_metric
        else _metric_fields(response_driver or driver)
    )
    observations = []
    for index, row in enumerate(rows[:-1]):
        value = next(
            (row.get(field) for field in value_fields if row.get(field) is not None),
            None,
        )
        response = next(
            (
                rows[index + 1].get(field)
                for field in response_fields
                if rows[index + 1].get(field) is not None
            ),
            None,
        )
        if value is None or response is None:
            continue
        observations.append(
            {
                "period": row.get("period"),
                "value": float(value) * 100.0,
                "response": float(response) * 100.0,
                "source_id": f"metric:historical:{driver}:{row.get('period')}",
            }
        )
    return observations
