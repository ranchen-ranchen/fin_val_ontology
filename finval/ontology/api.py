"""In-process query API over the exported ontology bundle.

The SQL layer lives in ``docs/ontology/schema.sql`` and is exercised by the
PGlite harness.  This module provides the same narrow function set for Python
callers, plus the scenario rollforward that still uses the existing forecast
engine rather than reimplementing a three-statement model in SQL.
"""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from finval.ontology.mapping import MigrationBundle, build_bundle
from finval.paths import DATA_DIR


def _ts(value: str | None) -> datetime:
    if value is None:
        return datetime(9999, 12, 31, tzinfo=timezone.utc)
    text = str(value)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _periods_for_ttm(period: str) -> list[str] | None:
    if period.startswith("FY") and period[2:].isdigit():
        return [period]
    if "_" not in period:
        return None
    kind, year_text = period.rsplit("_", 1)
    if not year_text.isdigit():
        return None
    year = int(year_text)
    return [f"FY{year - 1}", f"{kind}_{year - 1}", period]


@lru_cache(maxsize=1)
def _dataset():
    from finval.normalize.dataset import load_dataset

    return load_dataset("002594")


@dataclass
class OntologyStore:
    objects: list[dict[str, Any]]
    object_versions: dict[str, list[dict[str, Any]]]
    links: list[dict[str, Any]]
    typed: dict[str, list[dict[str, Any]]]
    metric_definitions: list[dict[str, Any]]

    def __post_init__(self) -> None:
        if not hasattr(self, "action_log"):
            self.action_log = []
        self._reindex()

    def _reindex(self) -> None:
        self.object_by_id = {row["object_id"]: row for row in self.objects}
        self.metric_by_id = {row["object_id"]: row for row in self.typed["metric_value"]}
        self.metric_by_key_asof = {
            (row["metric_key"], row["as_of"]): row for row in self.typed["metric_value"]
        }
        self.event_by_id = {row["object_id"]: row for row in self.typed["event"]}
        self.scenario_by_id = {row["object_id"]: row for row in self.typed["scenario"]}
        self.valuation_rows = self.typed["valuation"]
        self.fact_by_id = {row["object_id"]: row for row in self.typed["fact"]}
        self.cmb_by_id = {
            row["object_id"]: row for row in self.typed.get("cognitive_block", [])
        }
        self.conflict_by_id = {
            row["object_id"]: row for row in self.typed.get("conflict", [])
        }
        self.view_by_id = {
            row["object_id"]: row for row in self.typed.get("research_view", [])
        }
        self.consumption_by_id = {
            row["object_id"]: row for row in self.typed.get("consumption_record", [])
        }
        self.role_by_id = {
            row["object_id"]: row for row in self.typed.get("research_role", [])
        }
        self.document_by_id = {
            row["object_id"]: row for row in self.typed.get("document", [])
        }
        self.session_by_id = {
            row["object_id"]: row for row in self.typed.get("research_session", [])
        }
        self.links_by_from = defaultdict(list)
        for link in self.links:
            self.links_by_from[link["from_object_id"]].append(link)

    @classmethod
    def from_bundle(cls, bundle: MigrationBundle) -> "OntologyStore":
        versions: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for obj in bundle.objects:
            versions[obj["object_id"]].append(obj)
        return cls(
            objects=list(bundle.objects),
            object_versions=dict(versions),
            links=list(bundle.links),
            typed={key: list(value) for key, value in bundle.typed.items()},
            metric_definitions=list(bundle.metric_definitions),
        )

    @classmethod
    def from_dir(cls, path: str | Path | None = None) -> "OntologyStore":
        root = Path(path) if path else DATA_DIR / "ontology" / "002594"

        def read(name: str, *, required: bool = True) -> list[dict[str, Any]]:
            file = root / name
            if not file.exists():
                if not required:
                    return []
                raise FileNotFoundError(f"run `python -m finval ontology-migrate` first: {file}")
            text = file.read_text(encoding="utf-8").strip()
            return [json.loads(line) for line in text.splitlines()] if text else []

        typed = {
            "company": read("companies.jsonl"),
            "security": read("securities.jsonl"),
            "segment": read("segments.jsonl"),
            "filing": read("filings.jsonl"),
            "fact": read("facts.jsonl"),
            "metric_value": read("metric_values.jsonl"),
            "event": read("events.jsonl"),
            "scenario": read("scenarios.jsonl"),
            "valuation": read("valuations.jsonl"),
            "assumption": read("assumptions.jsonl"),
            # Research-layer files may be absent in bundles generated before
            # schema 0.4.0; treat them as empty rather than failing.
            "document": read("documents.jsonl", required=False),
            "research_role": read("research_roles.jsonl", required=False),
            "research_session": read("research_sessions.jsonl", required=False),
            "cognitive_block": read("cognitive_blocks.jsonl", required=False),
            "research_view": read("research_views.jsonl", required=False),
            "conflict": read("conflicts.jsonl", required=False),
            "consumption_record": read("consumption_records.jsonl", required=False),
        }
        store = cls(
            objects=read("objects.jsonl"),
            object_versions=defaultdict(list),
            links=read("links.jsonl"),
            typed=typed,
            metric_definitions=read("metric_definitions.jsonl"),
        )
        store.load_actions(root / "actions")
        return store

    def load_actions(self, path: str | Path | None) -> None:
        if path is None:
            return
        root = Path(path)
        if not root.exists():
            return

        def read(name: str) -> list[dict[str, Any]]:
            file = root / name
            if not file.exists():
                return []
            text = file.read_text(encoding="utf-8").strip()
            return [json.loads(line) for line in text.splitlines()] if text else []

        action_objects = read("objects.jsonl")
        action_links = read("links.jsonl")
        action_scenarios = read("scenarios.jsonl")
        action_assumptions = read("assumptions.jsonl")
        action_valuations = read("valuations.jsonl")
        known_actions = {
            (
                row.get("action_type"),
                row.get("actor"),
                row.get("created_at"),
                row.get("output_object_id"),
            )
            for row in self.action_log
        }
        for row in read("action_log.jsonl"):
            key = (
                row.get("action_type"),
                row.get("actor"),
                row.get("created_at"),
                row.get("output_object_id"),
            )
            if key not in known_actions:
                self.action_log.append(row)
                known_actions.add(key)
        known_objects = {row["object_id"] for row in self.objects}
        self.objects.extend(
            row for row in action_objects if row["object_id"] not in known_objects
        )
        known_links = {
            (row["from_object_id"], row["link_type"], row["to_object_id"], row["version"])
            for row in self.links
        }
        self.links.extend(
            row
            for row in action_links
            if (row["from_object_id"], row["link_type"], row["to_object_id"], row["version"])
            not in known_links
        )
        known_scenarios = {row["object_id"] for row in self.typed["scenario"]}
        self.typed["scenario"].extend(
            row for row in action_scenarios if row["object_id"] not in known_scenarios
        )
        known_assumptions = {row["object_id"] for row in self.typed["assumption"]}
        self.typed["assumption"].extend(
            row for row in action_assumptions if row["object_id"] not in known_assumptions
        )
        known_valuations = {row["object_id"] for row in self.typed["valuation"]}
        self.typed["valuation"].extend(
            row for row in action_valuations if row["object_id"] not in known_valuations
        )
        status_file = root / "status.json"
        if status_file.exists():
            status = json.loads(status_file.read_text(encoding="utf-8"))
            for row in self.typed["scenario"]:
                change = (status.get("scenarios") or {}).get(row["object_id"])
                if change:
                    row.update(change)
            for row in self.typed["valuation"]:
                change = (status.get("valuations") or {}).get(row["object_id"])
                if change:
                    row.update(change)
        self._reindex()

    def as_of(self, known_at: str) -> dict[str, dict[str, Any]]:
        cutoff = _ts(known_at)
        current: dict[str, dict[str, Any]] = {}
        for obj in self.objects:
            if _ts(obj["known_at"]) > cutoff:
                continue
            existing = current.get(obj["object_id"])
            if existing is None or obj["version"] > existing["version"]:
                current[obj["object_id"]] = obj
        return current

    def ttm(
        self,
        period: str,
        account_key: str,
        statement: str = "is",
        known_at: str | None = None,
    ) -> float | None:
        wanted = _periods_for_ttm(period)
        if not wanted:
            return None
        cutoff = _ts(known_at)
        chosen: dict[str, tuple[datetime, dict[str, Any]]] = {}
        for fact in self.typed["fact"]:
            if (
                fact["account_key"] != account_key
                or fact["statement"] != statement
                or fact["column_role"] != "current"
                or fact["period"] not in wanted
            ):
                continue
            obj = self.object_by_id.get(fact["object_id"])
            known = _ts(obj["known_at"]) if obj else cutoff
            if known > cutoff:
                continue
            current = chosen.get(fact["period"])
            if current is None or known > current[0]:
                chosen[fact["period"]] = (known, fact)
        if set(chosen) != set(wanted):
            return None
        total = 0.0
        for index, key in enumerate(wanted):
            value = float(chosen[key][1]["value"]) * float(chosen[key][1]["unit_multiplier"])
            total += value if index != 1 or period.startswith("FY") else -value
        return total

    def lineage(self, metric_id: str, max_depth: int = 10) -> list[dict[str, Any]]:
        adjacency: dict[str, list[str]] = defaultdict(list)
        for link in self.links:
            if link["link_type"] == "DERIVED_FROM":
                adjacency[link["from_object_id"]].append(link["to_object_id"])
        out: list[dict[str, Any]] = []
        seen = {metric_id}
        queue = [(metric_id, 0)]
        while queue:
            node, depth = queue.pop(0)
            if depth >= max_depth:
                continue
            for dependency in adjacency.get(node, []):
                if dependency in seen:
                    continue
                seen.add(dependency)
                out.append({"dependency_id": dependency, "depth": depth + 1})
                queue.append((dependency, depth + 1))
        return out

    def event_impact(self, event_id: str) -> dict[str, Any]:
        event = self.event_by_id.get(event_id)
        if event is None:
            raise KeyError(f"unknown event: {event_id}")
        metrics = {}
        for link in self.links_by_from.get(event_id, []):
            if link["link_type"] != "HAS_IMPACT":
                continue
            metric = self.metric_by_id.get(link["to_object_id"])
            if metric:
                metric_inputs = metric.get("inputs") or {}
                metrics[metric["metric_key"]] = {
                    "value": metric["value"],
                    "unit": metric["unit"],
                    "as_of": metric["as_of"],
                    "truncated": bool(metric_inputs.get("truncated")),
                    "window_end": metric_inputs.get("window_end"),
                }
        return {
            "event_id": event_id,
            "event_type": event["event_type"],
            "announce_date": event["announce_date"],
            "mechanical": event["mechanical"],
            "direction": event["direction"],
            "metrics": metrics,
        }

    def event_by_date(self, date: str, event_type: str | None = None) -> dict[str, Any]:
        candidates = [
            event
            for event in self.typed["event"]
            if event["announce_date"] == date
            and (event_type is None or event["event_type"] == event_type)
        ]
        if not candidates:
            raise KeyError(f"no event on {date} / {event_type}")
        return candidates[0]

    def valuation(self, security_id: str, scenario_id: str, as_of: str) -> dict[str, Any] | None:
        for row in self.valuation_rows:
            if (
                row["security_id"] == security_id
                and row["scenario_id"] == scenario_id
                and row["as_of"] == as_of
            ):
                return row
        return None

    # ------------------------------------------------------------------
    # Research memory queries (read-only)
    # ------------------------------------------------------------------

    def cmb(self, cmb_id: str) -> dict[str, Any] | None:
        return self.cmb_by_id.get(cmb_id)

    def cmbs(
        self,
        *,
        status: str | None = None,
        role: str | None = None,
        topic: str | None = None,
        as_of: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        cutoff = _ts(as_of) if as_of else None
        rows = []
        for row in self.typed.get("cognitive_block", []):
            if status and row.get("status") != status:
                continue
            if role and row.get("producer_role_id") != role:
                continue
            if topic and row.get("topic") != topic:
                continue
            if cutoff is not None and _ts(row.get("known_at")) > cutoff:
                continue
            rows.append(row)
        rows.sort(
            key=lambda row: (row.get("known_at") or "", row.get("object_id") or ""),
            reverse=True,
        )
        return rows[: max(1, min(int(limit), 500))]

    def conflict(self, conflict_id: str) -> dict[str, Any] | None:
        return self.conflict_by_id.get(conflict_id)

    def conflicts(
        self,
        *,
        status: str | None = None,
        topic: str | None = None,
        as_of: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        cutoff = _ts(as_of) if as_of else None
        rows = []
        for row in self.typed.get("conflict", []):
            if status and row.get("status") != status:
                continue
            if topic and row.get("topic") != topic:
                continue
            if cutoff is not None and _ts(row.get("known_at")) > cutoff:
                continue
            rows.append(row)
        rows.sort(
            key=lambda row: (row.get("known_at") or "", row.get("object_id") or ""),
            reverse=True,
        )
        return rows[: max(1, min(int(limit), 500))]

    def research_views(
        self,
        *,
        view_type: str | None = None,
        view_key: str | None = None,
        as_of: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Latest view per (view_type, view_key) at or before ``as_of``."""
        cutoff = _ts(as_of) if as_of else None
        candidates = []
        for row in self.typed.get("research_view", []):
            if view_type and row.get("view_type") != view_type:
                continue
            if view_key and row.get("view_key") != view_key:
                continue
            if cutoff is not None and _ts(row.get("known_at")) > cutoff:
                continue
            candidates.append(row)
        candidates.sort(
            key=lambda row: (row.get("as_of") or "", row.get("version") or 0),
            reverse=True,
        )
        seen: set[tuple[str | None, str | None]] = set()
        latest = []
        for row in candidates:
            key = (row.get("view_type"), row.get("view_key"))
            if key in seen:
                continue
            seen.add(key)
            latest.append(row)
        return latest[: max(1, min(int(limit), 500))]

    def consumptions(
        self,
        *,
        cmb_id: str | None = None,
        assumption_id: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        rows = []
        for row in self.typed.get("consumption_record", []):
            if cmb_id and row.get("cmb_id") != cmb_id:
                continue
            if assumption_id and row.get("resulting_assumption_id") != assumption_id:
                continue
            if status and row.get("status") != status:
                continue
            rows.append(row)
        rows.sort(key=lambda row: row.get("known_at") or "", reverse=True)
        return rows[: max(1, min(int(limit), 500))]

    def cmb_lineage(self, cmb_id: str, max_depth: int = 10) -> list[dict[str, Any]]:
        """Traverse CITES and DERIVED_FROM edges from a cognitive block."""
        adjacency: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for link in self.links:
            if link["link_type"] in ("CITES", "DERIVED_FROM"):
                adjacency[link["from_object_id"]].append(
                    (link["link_type"], link["to_object_id"])
                )
        out: list[dict[str, Any]] = []
        seen = {cmb_id}
        queue = [(cmb_id, 0)]
        while queue:
            node, depth = queue.pop(0)
            if depth >= max_depth:
                continue
            for link_type, dependency in adjacency.get(node, []):
                if dependency in seen:
                    continue
                seen.add(dependency)
                out.append(
                    {
                        "dependency_id": dependency,
                        "link_type": link_type,
                        "depth": depth + 1,
                        "object_type": self.object_by_id.get(dependency, {}).get(
                            "object_type"
                        ),
                    }
                )
                queue.append((dependency, depth + 1))
        return out

    def federated_cmbs(
        self,
        *,
        requester_role: str,
        target_roles: list[str] | None = None,
        statuses: tuple[str, ...] = ("shared", "approved"),
        topic: str | None = None,
        driver: str | None = None,
        as_of: str | None = None,
        max_results: int = 50,
    ) -> list[dict[str, Any]]:
        """Read-only federation over sovereign CMB stores.

        The in-memory store mirrors the eventual federated API: the caller
        sees producer role, trust tier and evidence depth, and cannot mutate
        the returned rows.  Access is recorded in ``self.access_log``.
        """
        if not hasattr(self, "access_log"):
            self.access_log = []
        cutoff = _ts(as_of) if as_of else None
        targets = set(target_roles) if target_roles else None
        driver_cmbs: set[str] | None = None
        if driver:
            driver_cmbs = {
                link["from_object_id"]
                for link in self.links
                if link["link_type"] == "ABOUT"
                and (link.get("properties") or {}).get("driver_key") == driver
            }
        rows = []
        for row in self.typed.get("cognitive_block", []):
            if row.get("status") not in statuses:
                continue
            if targets is not None and row.get("producer_role_id") not in targets:
                continue
            if topic and row.get("topic") != topic:
                continue
            if driver_cmbs is not None and row.get("object_id") not in driver_cmbs:
                continue
            if cutoff is not None and _ts(row.get("known_at")) > cutoff:
                continue
            role = self.role_by_id.get(row.get("producer_role_id"), {})
            enriched = dict(row)
            enriched["producer_role"] = row.get("producer_role_id")
            enriched["perspective"] = role.get("perspective")
            enriched["trust_tier"] = row.get("promotion_tier")
            enriched["evidence_depth"] = (row.get("lineage") or {}).get(
                "evidence_depth"
            )
            rows.append(enriched)
        rows.sort(
            key=lambda row: (row.get("known_at") or "", row.get("object_id") or ""),
            reverse=True,
        )
        rows = rows[: max(1, min(int(max_results), 200))]
        for row in rows:
            self.access_log.append(
                {
                    "requester_role": requester_role,
                    "target_cmb_id": row["object_id"],
                    "as_of": as_of,
                }
            )
        return rows

    def research_as_of(self, known_at: str) -> list[dict[str, Any]]:
        """Latest CMB version per object known at or before ``known_at``."""
        cutoff = _ts(known_at)
        current: dict[str, dict[str, Any]] = {}
        for row in self.typed.get("cognitive_block", []):
            if _ts(row.get("known_at")) > cutoff:
                continue
            existing = current.get(row["object_id"])
            if existing is None or row["version"] > existing["version"]:
                current[row["object_id"]] = row
        return sorted(current.values(), key=lambda row: row["object_id"])

    def scenario_rollforward(
        self,
        scenario_id: str,
        overrides: Any = None,
        *,
        exit_pe: float = 15.0,
    ) -> dict[str, Any]:
        """Roll a scenario forward with optional nested or flat overrides.

        Flat overrides use percentage points for ``%`` drivers; see
        :func:`finval.agent.overrides.resolve_overrides`.
        """
        from finval.agent.overrides import resolve_overrides

        scenario = self.scenario_by_id.get(scenario_id)
        if scenario is None:
            raise KeyError(f"unknown scenario: {scenario_id}")
        base = scenario.get("drivers") or {}
        config, applied = resolve_overrides(base, overrides)
        return self.scenario_rollforward_config(
            scenario["name"],
            config,
            scenario_id=scenario_id,
            label=config.get("label", scenario["name"]),
            overrides=applied,
            exit_pe=exit_pe,
        )

    def scenario_rollforward_config(
        self,
        name: str,
        config: dict[str, Any],
        *,
        scenario_id: str | None = None,
        label: str | None = None,
        overrides: dict[str, Any] | None = None,
        exit_pe: float = 15.0,
    ) -> dict[str, Any]:
        from finval.model.forecast import forecast_scenario, forecast_tables

        ds = _dataset()
        result = forecast_scenario(ds, name, config=config)
        tables = forecast_tables(result, ds)
        income = tables["is"].set_index("period")
        cash = tables["cf"].set_index("period")
        shares = float(self.valuation_rows[0]["shares"]) if self.valuation_rows else 0.0
        periods = {}
        for period in ("FY2027E", "FY2030E"):
            np_kyuan = float(income.loc[period, "net_profit_parent"])
            eps = np_kyuan * 1000.0 / shares if shares else None
            periods[period] = {
                "revenue_yi": float(income.loc[period, "revenue"]) / 1e5,
                "net_profit_parent_yi": np_kyuan / 1e5,
                "eps": eps,
                "gross_margin": float(income.loc[period, "gross_margin"]),
                "free_cash_flow_yi": float(cash.loc[period, "free_cash_flow"]) / 1e5,
                "value_at_exit_pe": eps * exit_pe if eps is not None else None,
            }
        checks = tables["checks"]
        return {
            "scenario_id": scenario_id,
            "name": name,
            "label": label or config.get("label", name),
            "overrides": overrides or {},
            "exit_pe": exit_pe,
            "periods": periods,
            "checks": {
                "max_balance_delta": float(checks["balance_delta"].abs().max()),
                "max_cash_flow_delta": float(checks["cash_flow_delta"].abs().max()),
            },
        }

    def acceptance(self, question: str = "all") -> dict[str, Any]:
        if question == "q1":
            return self._acceptance_q1()
        if question == "q2":
            return self._acceptance_q2()
        if question == "q3":
            return self._acceptance_q3()
        if question == "q4":
            return self._acceptance_q4()
        if question == "q5":
            return self._acceptance_q5()
        if question == "all":
            return {
                "q1": self._acceptance_q1(),
                "q2": self._acceptance_q2(),
                "q3": self._acceptance_q3(),
                "q4": self._acceptance_q4(),
                "q5": self._acceptance_q5(),
            }
        raise ValueError(f"unknown question: {question}")

    def _acceptance_q1(self) -> dict[str, Any]:
        event = self.event_by_date("2026-08-29", "earnings")
        impact = self.event_impact(event["object_id"])
        keys = (
            "event_price_1d",
            "event_price_5d",
            "event_price_20d",
            "event_pe_jump_1d",
            "event_pe_jump_5d",
            "event_pe_jump_20d",
        )
        return {
            "question": "2026-08-29 H1 2026 财报事件的 1/5/20 日价格与 P/E 变化",
            "event_id": event["object_id"],
            "metrics": {key: impact["metrics"].get(key) for key in keys},
        }

    def _acceptance_q2(self) -> dict[str, Any]:
        event = self.event_by_date("2026-08-29", "earnings")
        impact = self.event_impact(event["object_id"])
        keys = (
            "event_mc_change_yi",
            "event_mc_change_5d_yi",
            "event_mc_change_20d_yi",
            "event_price_effect_yi",
            "event_share_effect_yi",
            "event_fundamental_effect_yi",
            "event_rerating_effect_yi",
        )
        return {
            "question": "2026-08-29 H1 2026 财报事件的市值桥",
            "event_id": event["object_id"],
            "metrics": {key: impact["metrics"].get(key) for key in keys},
        }

    def _acceptance_q3(self) -> dict[str, Any]:
        base_id = "scenario:base:v1"
        base = self.scenario_rollforward(base_id, {})
        base_growth = float(
            self.scenario_by_id[base_id]["drivers"]["years"]["2027"]["volume_growth"]
        )
        shock = self.scenario_rollforward(
            base_id, {"years": {"2027": {"volume_growth": base_growth - 0.05}}}
        )
        periods = {}
        for period in ("FY2027E", "FY2030E"):
            base_period = base["periods"][period]
            shock_period = shock["periods"][period]
            periods[period] = {
                "base_net_profit_parent_yi": base_period["net_profit_parent_yi"],
                "shock_net_profit_parent_yi": shock_period["net_profit_parent_yi"],
                "delta_net_profit_parent_yi": shock_period["net_profit_parent_yi"]
                - base_period["net_profit_parent_yi"],
                "base_value_at_exit_pe": base_period["value_at_exit_pe"],
                "shock_value_at_exit_pe": shock_period["value_at_exit_pe"],
                "delta_value_at_exit_pe": shock_period["value_at_exit_pe"]
                - base_period["value_at_exit_pe"],
            }
        return {
            "question": "2027 销量增速下调 5pp，对基准情景 FY2027E/FY2030E 利润和 15x 退出价值的影响",
            "scenario_id": base_id,
            "exit_pe": base["exit_pe"],
            "periods": periods,
            "base_checks": base["checks"],
            "shock_checks": shock["checks"],
        }

    def _acceptance_q4(self) -> dict[str, Any]:
        event = self.event_by_date("2025-07-29")
        impact = self.event_impact(event["object_id"])
        keys = (
            "event_price_1d",
            "event_price_effect_yi",
            "event_share_effect_yi",
            "event_pe_jump_1d",
        )
        return {
            "question": "2025-07-29 三倍拆股为何价格大跌、市值仅小幅变化",
            "event_id": event["object_id"],
            "mechanical": event["mechanical"],
            "metrics": {key: impact["metrics"].get(key) for key in keys},
        }

    def _acceptance_q5(self) -> dict[str, Any]:
        changes = []
        for action in self.action_log:
            action_type = action.get("action_type")
            payload = action.get("input") or {}
            if action_type == "UpdateAssumption":
                items: list[dict[str, Any]] = [payload]
            elif action_type == "UpdateAssumptions":
                raw = payload.get("changes")
                items = raw if isinstance(raw, list) else []
            else:
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                changes.append(
                    {
                        "action_type": action_type,
                        "batch_id": payload.get("batch_id"),
                        "agent": payload.get("agent") or {},
                        "actor": action.get("actor"),
                        "actor_role": action.get("actor_role"),
                        "created_at": action.get("created_at"),
                        "scenario_id": payload.get("scenario_id"),
                        "new_scenario_id": payload.get("new_scenario_id"),
                        "metric_key": item.get("metric_key"),
                        "period": item.get("period"),
                        "old_value": item.get("old_value"),
                        "new_value": item.get("new_value"),
                        "unit": item.get("unit"),
                        "proposal_id": item.get("proposal_id"),
                        "citations": item.get("citations") or [],
                        "falsifier": item.get("falsifier"),
                        "reason": action.get("reason") or payload.get("reason"),
                        "impact": payload.get("impact"),
                        "demo": bool(payload.get("demo")),
                    }
                )
        changes.sort(key=lambda row: row.get("created_at") or "")
        if not changes:
            return {
                "question": "谁在何时把 2027 毛利率假设从 A 改成 B，影响多少",
                "available": False,
                "reason": "当前 bundle 没有 UpdateAssumption(s) 动作日志；运行 `python -m finval ontology-action --demo` 生成示例审计记录。",
            }
        return {
            "question": "谁在何时把 2027 毛利率假设从 A 改成 B，影响多少",
            "available": True,
            "changes": changes,
            "note": "demo=true 的记录是工作流演示，不是真实分析师操作。",
        }
