"""Audited actions for the ontology MVP.

The base migration bundle is immutable.  Actions write an append-only ledger
under ``data/ontology/<code>/actions/``:

- action_log.jsonl  : ontology_action_log rows
- objects.jsonl     : new Scenario/Assumption object identities and versions
- links.jsonl       : ASSUMES / TARGETS links for the new scenario version
- scenarios.jsonl   : typed scenario rows
- assumptions.jsonl : typed assumption rows
- status.json       : approved/published status overlay

``UpdateAssumption`` creates a new Scenario version with a complete set of
Assumptions; old assumptions are referenced through ``supersedes_id``.
``ApproveScenario`` and ``PublishValuation`` are audited status transitions.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from finval.ontology.api import OntologyStore
from finval.ontology.ids import (
    assumption_id,
    metric_id,
    scenario_id as make_scenario_id,
    valuation_id as make_valuation_id,
)
from finval.ontology.mapping import (
    DRIVER_REGISTRY_PATH,
    SECURITY_A,
    _jsonable,
    _link,
    _object,
    build_assumptions_for_scenario,
)
from finval.ontology.registry import MetricRegistry, load_metric_registry
from finval.paths import DATA_DIR


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _date(value: str) -> str:
    return value[:10]


@dataclass
class ActionService:
    store: OntologyStore
    out_dir: Path
    driver_registry: MetricRegistry = field(default_factory=lambda: load_metric_registry(DRIVER_REGISTRY_PATH))
    action_log: list[dict[str, Any]] = field(default_factory=list)
    action_objects: list[dict[str, Any]] = field(default_factory=list)
    action_links: list[dict[str, Any]] = field(default_factory=list)
    action_scenarios: list[dict[str, Any]] = field(default_factory=list)
    action_assumptions: list[dict[str, Any]] = field(default_factory=list)
    action_valuations: list[dict[str, Any]] = field(default_factory=list)
    status: dict[str, Any] = field(default_factory=lambda: {"scenarios": {}, "valuations": {}})

    def __post_init__(self) -> None:
        self.out_dir = Path(self.out_dir)
        self._load_existing()

    def _load_existing(self) -> None:
        if not self.out_dir.exists():
            return

        def read(name: str) -> list[dict[str, Any]]:
            file = self.out_dir / name
            if not file.exists():
                return []
            text = file.read_text(encoding="utf-8").strip()
            return [json.loads(line) for line in text.splitlines()] if text else []

        self.action_log = read("action_log.jsonl")
        self.action_objects = read("objects.jsonl")
        self.action_links = read("links.jsonl")
        self.action_scenarios = read("scenarios.jsonl")
        self.action_assumptions = read("assumptions.jsonl")
        self.action_valuations = read("valuations.jsonl")
        status_file = self.out_dir / "status.json"
        if status_file.exists():
            self.status = json.loads(status_file.read_text(encoding="utf-8"))
        self.store.load_actions(self.out_dir)

    @classmethod
    def for_company(cls, code: str = "002594", *, out_dir: str | Path | None = None) -> "ActionService":
        from finval.ontology.mapping import build_bundle

        store = OntologyStore.from_bundle(build_bundle(code))
        destination = Path(out_dir) if out_dir else DATA_DIR / "ontology" / code / "actions"
        return cls(store=store, out_dir=destination)

    def _driver_targets(self) -> dict[tuple[str, str], dict[str, Any]]:
        targets = {}
        for obj in self.store.objects:
            props = obj.get("properties") or {}
            if props.get("scenario_driver") and props.get("metric_key") and props.get("as_of"):
                targets[(props["metric_key"], props["as_of"])] = obj
        return targets

    def _scenario_assumptions(self, scenario_id: str) -> list[dict[str, Any]]:
        return [
            row
            for row in self.store.typed["assumption"]
            if row["scenario_id"] == scenario_id
        ]

    def _scenarios_named(self, name: str) -> list[dict[str, Any]]:
        return [row for row in self.store.typed["scenario"] if row["name"] == name]

    def _mark_valuation_superseded(self, row: dict[str, Any]) -> None:
        if row.get("status") != "superseded":
            row["status"] = "superseded"
            self.status.setdefault("valuations", {})[row["object_id"]] = {
                "status": "superseded"
            }

    def _mark_scenario_superseded(self, scenario: dict[str, Any]) -> None:
        if scenario.get("status") != "superseded":
            scenario["status"] = "superseded"
            self.status.setdefault("scenarios", {})[scenario["object_id"]] = {
                "status": "superseded"
            }
        for valuation_row in self.store.typed["valuation"]:
            if (
                valuation_row["scenario_id"] == scenario["object_id"]
                and valuation_row["status"] == "published"
            ):
                self._mark_valuation_superseded(valuation_row)

    def _valuation_template(self, scenario: dict[str, Any]) -> dict[str, Any]:
        scenario_ids = {
            row["object_id"] for row in self._scenarios_named(scenario["name"])
        }
        candidates = [
            row
            for row in self.store.typed["valuation"]
            if row["scenario_id"] in scenario_ids
        ]
        if not candidates:
            raise ValueError(
                f"no valuation template for scenario {scenario['name']}"
            )
        version = {
            row["object_id"]: int(row.get("scenario_version") or 1)
            for row in self.store.typed["scenario"]
        }
        candidates.sort(
            key=lambda row: (
                version.get(row["scenario_id"], 0),
                row.get("as_of") or "",
                row["object_id"],
            ),
            reverse=True,
        )
        return candidates[0]

    def update_assumption(
        self,
        scenario_id: str,
        metric_key: str,
        period: str,
        new_value: float,
        *,
        actor: str,
        role: str = "analyst",
        reason: str = "",
        demo: bool = False,
        created_at: str | None = None,
        proposal_id: str | None = None,
        citations: list[dict[str, Any]] | None = None,
        agent: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if role not in {"analyst", "approver"}:
            raise PermissionError(f"role {role!r} cannot update assumptions")
        if not actor:
            raise ValueError("actor is required")
        timestamp = created_at or _now()
        scenario = self.store.scenario_by_id.get(scenario_id)
        if scenario is None:
            raise KeyError(f"unknown scenario: {scenario_id}")
        if scenario.get("status") == "superseded":
            raise ValueError(f"scenario {scenario_id} is superseded")
        previous_status = scenario.get("status")
        old_rows = [
            row
            for row in self._scenario_assumptions(scenario_id)
            if row["metric_key"] == metric_key and row["period"] == period
        ]
        if len(old_rows) != 1:
            raise ValueError(
                f"expected one assumption for {scenario_id}/{metric_key}/{period}, got {len(old_rows)}"
            )
        old = old_rows[0]
        old_value = float(old["value"])
        new_value = float(new_value)
        unit = old["unit"]
        if not metric_key.startswith("driver_"):
            raise ValueError(f"unsupported metric key: {metric_key}")
        driver_key = metric_key[len("driver_"):]

        config = copy.deepcopy(scenario.get("drivers") or {})
        if period == "Q4_2026":
            section = config.setdefault("q4_2026", {})
        elif period.startswith("FY") and period.endswith("E"):
            year = period[2:-1]
            section = config.setdefault("years", {}).setdefault(year, {})
        else:
            raise ValueError(f"unsupported assumption period: {period}")
        decimal_value = new_value / 100.0 if unit == "%" else new_value
        if driver_key not in section:
            raise KeyError(f"driver {driver_key} not present in scenario {scenario_id} {period}")
        section[driver_key] = decimal_value

        versions = [
            int(row["scenario_version"])
            for row in self.store.typed["scenario"]
            if row["name"] == scenario["name"]
        ]
        new_version = max(versions, default=0) + 1
        new_scenario_id = make_scenario_id(scenario["name"], new_version)
        label = config.get("label", scenario["name"])
        new_scenario_obj = _object(
            new_scenario_id,
            "Scenario",
            f"{label}情景 v{new_version}",
            {
                "company_id": "company:BYD",
                "name": scenario["name"],
                "label": label,
                "source": "UpdateAssumption",
                "supersedes_id": scenario_id,
            },
            valid_from=_date(timestamp),
            known_at=timestamp,
            recorded_at=timestamp,
        )
        new_scenario_row = {
            "object_id": new_scenario_id,
            "version": 1,
            "company_id": "company:BYD",
            "name": scenario["name"],
            "scenario_version": new_version,
            "status": "draft",
            "as_of": _date(timestamp),
            "owner": "valuation",
            "currency": "CNY",
            "drivers": _jsonable(config),
            "approved_by": None,
            "approved_at": None,
            "supersedes_id": scenario_id,
        }
        supersedes = {
            (row["metric_key"], row["period"]): row["object_id"]
            for row in self._scenario_assumptions(scenario_id)
        }
        (
            assumption_objects,
            assumption_rows,
            assumption_links,
            _,
        ) = build_assumptions_for_scenario(
            new_scenario_row,
            self.driver_registry,
            timestamp,
            target_objects=self._driver_targets(),
            supersedes=supersedes,
            create_targets=False,
        )
        base = self.store.scenario_rollforward(scenario_id)
        changed = self.store.scenario_rollforward_config(
            scenario["name"],
            config,
            scenario_id=new_scenario_id,
            label=label,
        )
        impact = {}
        for period_key in ("FY2027E", "FY2030E"):
            base_period = base["periods"][period_key]
            new_period = changed["periods"][period_key]
            impact[period_key] = {
                "base_net_profit_parent_yi": base_period["net_profit_parent_yi"],
                "new_net_profit_parent_yi": new_period["net_profit_parent_yi"],
                "delta_net_profit_parent_yi": new_period["net_profit_parent_yi"]
                - base_period["net_profit_parent_yi"],
                "base_value_at_exit_pe": base_period["value_at_exit_pe"],
                "new_value_at_exit_pe": new_period["value_at_exit_pe"],
                "delta_value_at_exit_pe": new_period["value_at_exit_pe"]
                - base_period["value_at_exit_pe"],
            }
        action = {
            "action_type": "UpdateAssumption",
            "actor": actor,
            "actor_role": role,
            "input": {
                "scenario_id": scenario_id,
                "new_scenario_id": new_scenario_id,
                "metric_key": metric_key,
                "period": period,
                "old_value": old_value,
                "new_value": new_value,
                "unit": unit,
                "reason": reason,
                "demo": demo,
                "proposal_id": proposal_id,
                "citations": citations or [],
                "agent": _jsonable(agent or {}),
                "previous_scenario_status": previous_status,
                "supersedes_id": old["object_id"],
                "impact": _jsonable(impact),
            },
            "output_object_id": new_scenario_id,
            "status": "succeeded",
            "reason": reason or None,
            "created_at": timestamp,
        }
        self._mark_scenario_superseded(scenario)
        self.action_log.append(action)
        self.action_objects.extend([new_scenario_obj, *assumption_objects])
        self.action_links.extend(assumption_links)
        self.action_scenarios.append(new_scenario_row)
        self.action_assumptions.extend(assumption_rows)
        self.store.objects.extend([new_scenario_obj, *assumption_objects])
        self.store.links.extend(assumption_links)
        self.store.typed["scenario"].append(new_scenario_row)
        self.store.typed["assumption"].extend(assumption_rows)
        self.store.action_log.append(action)
        self.store._reindex()
        self._write()
        return {
            "action": action,
            "new_scenario_id": new_scenario_id,
            "assumption_count": len(assumption_rows),
            "impact": impact,
        }

    def update_assumptions_batch(
        self,
        scenario_id: str,
        changes: list[dict[str, Any]],
        *,
        actor: str,
        role: str = "analyst",
        reason: str = "",
        demo: bool = False,
        created_at: str | None = None,
        batch_id: str | None = None,
        agent: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Apply multiple assumption changes in one new Scenario version.

        Each change is ``{metric_key, period, value, proposal_id?, citations?,
        rationale?, falsifier?}``.  All changes are validated before anything is
        written, so a bad item cannot leave a partially applied batch.
        """
        if role not in {"analyst", "approver"}:
            raise PermissionError(f"role {role!r} cannot update assumptions")
        if not actor:
            raise ValueError("actor is required")
        if not changes:
            raise ValueError("at least one change is required")
        timestamp = created_at or _now()
        scenario = self.store.scenario_by_id.get(scenario_id)
        if scenario is None:
            raise KeyError(f"unknown scenario: {scenario_id}")
        if scenario.get("status") == "superseded":
            raise ValueError(f"scenario {scenario_id} is superseded")
        previous_status = scenario.get("status")

        config = copy.deepcopy(scenario.get("drivers") or {})
        prepared: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for index, change in enumerate(changes):
            if not isinstance(change, dict):
                raise ValueError(f"change[{index}] must be an object")
            metric_key = str(change.get("metric_key") or "")
            period = str(change.get("period") or "")
            if not metric_key.startswith("driver_"):
                raise ValueError(
                    f"change[{index}]: unsupported metric key {metric_key!r}"
                )
            if period != "Q4_2026" and not (
                period.startswith("FY") and period.endswith("E")
            ):
                raise ValueError(
                    f"change[{index}]: unsupported assumption period {period!r}"
                )
            key = (metric_key, period)
            if key in seen:
                raise ValueError(
                    f"change[{index}]: duplicate change for {metric_key} {period}"
                )
            seen.add(key)
            old_rows = [
                row
                for row in self._scenario_assumptions(scenario_id)
                if row["metric_key"] == metric_key and row["period"] == period
            ]
            if len(old_rows) != 1:
                raise ValueError(
                    f"change[{index}]: expected one assumption for "
                    f"{scenario_id}/{metric_key}/{period}, got {len(old_rows)}"
                )
            old = old_rows[0]
            old_value = float(old["value"])
            try:
                new_value = float(change["value"])
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"change[{index}]: value must be numeric"
                ) from exc
            if not math.isfinite(new_value):
                raise ValueError(f"change[{index}]: value must be finite")
            citations = change.get("citations")
            if citations is not None and not isinstance(citations, list):
                raise ValueError(f"change[{index}]: citations must be a list")
            unit = str(old["unit"])
            driver_key = metric_key[len("driver_") :]

            if period == "Q4_2026":
                section = config.setdefault("q4_2026", {})
            elif period.startswith("FY") and period.endswith("E"):
                year = period[2:-1]
                section = config.setdefault("years", {}).setdefault(year, {})
            else:
                raise ValueError(
                    f"change[{index}]: unsupported assumption period {period!r}"
                )
            if driver_key not in section:
                raise KeyError(
                    f"change[{index}]: driver {driver_key!r} not present in "
                    f"{scenario_id} {period}"
                )
            section[driver_key] = new_value / 100.0 if unit == "%" else new_value
            prepared.append(
                {
                    "metric_key": metric_key,
                    "driver": driver_key,
                    "period": period,
                    "old_value": old_value,
                    "new_value": new_value,
                    "unit": unit,
                    "supersedes_id": old["object_id"],
                    "proposal_id": change.get("proposal_id"),
                    "citations": citations or [],
                    "rationale": change.get("rationale"),
                    "falsifier": change.get("falsifier"),
                }
            )

        versions = [
            int(row["scenario_version"])
            for row in self.store.typed["scenario"]
            if row["name"] == scenario["name"]
        ]
        new_version = max(versions, default=0) + 1
        new_scenario_id = make_scenario_id(scenario["name"], new_version)
        label = config.get("label", scenario["name"])
        new_scenario_obj = _object(
            new_scenario_id,
            "Scenario",
            f"{label}情景 v{new_version}",
            {
                "company_id": "company:BYD",
                "name": scenario["name"],
                "label": label,
                "source": "UpdateAssumptions",
                "supersedes_id": scenario_id,
            },
            valid_from=_date(timestamp),
            known_at=timestamp,
            recorded_at=timestamp,
        )
        new_scenario_row = {
            "object_id": new_scenario_id,
            "version": 1,
            "company_id": "company:BYD",
            "name": scenario["name"],
            "scenario_version": new_version,
            "status": "draft",
            "as_of": _date(timestamp),
            "owner": "valuation",
            "currency": "CNY",
            "drivers": _jsonable(config),
            "approved_by": None,
            "approved_at": None,
            "supersedes_id": scenario_id,
        }
        supersedes = {
            (row["metric_key"], row["period"]): row["object_id"]
            for row in self._scenario_assumptions(scenario_id)
        }
        (
            assumption_objects,
            assumption_rows,
            assumption_links,
            _,
        ) = build_assumptions_for_scenario(
            new_scenario_row,
            self.driver_registry,
            timestamp,
            target_objects=self._driver_targets(),
            supersedes=supersedes,
            create_targets=False,
        )
        base = self.store.scenario_rollforward(scenario_id)
        changed = self.store.scenario_rollforward_config(
            scenario["name"],
            config,
            scenario_id=new_scenario_id,
            label=label,
        )
        impact: dict[str, Any] = {}
        for period_key in ("FY2027E", "FY2030E"):
            base_period = base["periods"][period_key]
            new_period = changed["periods"][period_key]
            impact[period_key] = {
                "base_net_profit_parent_yi": base_period["net_profit_parent_yi"],
                "new_net_profit_parent_yi": new_period["net_profit_parent_yi"],
                "delta_net_profit_parent_yi": new_period["net_profit_parent_yi"]
                - base_period["net_profit_parent_yi"],
                "base_value_at_exit_pe": base_period["value_at_exit_pe"],
                "new_value_at_exit_pe": new_period["value_at_exit_pe"],
                "delta_value_at_exit_pe": new_period["value_at_exit_pe"]
                - base_period["value_at_exit_pe"],
            }

        if not batch_id:
            seed = "|".join(
                sorted(str(row.get("proposal_id") or "") for row in prepared)
            )
            if not seed.strip("|"):
                seed = f"{scenario_id}|{timestamp}"
            batch_id = "batch:" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]
        action = {
            "action_type": "UpdateAssumptions",
            "actor": actor,
            "actor_role": role,
            "input": {
                "scenario_id": scenario_id,
                "new_scenario_id": new_scenario_id,
                "batch_id": batch_id,
                "changes": prepared,
                "reason": reason,
                "demo": demo,
                "previous_scenario_status": previous_status,
                "agent": _jsonable(agent or {}),
                "impact": _jsonable(impact),
            },
            "output_object_id": new_scenario_id,
            "status": "succeeded",
            "reason": reason or None,
            "created_at": timestamp,
        }
        self._mark_scenario_superseded(scenario)
        self.action_log.append(action)
        self.action_objects.extend([new_scenario_obj, *assumption_objects])
        self.action_links.extend(assumption_links)
        self.action_scenarios.append(new_scenario_row)
        self.action_assumptions.extend(assumption_rows)
        self.store.objects.extend([new_scenario_obj, *assumption_objects])
        self.store.links.extend(assumption_links)
        self.store.typed["scenario"].append(new_scenario_row)
        self.store.typed["assumption"].extend(assumption_rows)
        self.store.action_log.append(action)
        self.store._reindex()
        self._write()
        return {
            "action": action,
            "new_scenario_id": new_scenario_id,
            "batch_id": batch_id,
            "change_count": len(prepared),
            "assumption_count": len(assumption_rows),
            "impact": impact,
        }

    def approve_scenario(
        self,
        scenario_id: str,
        *,
        actor: str,
        role: str = "approver",
        reason: str = "",
        created_at: str | None = None,
        batch_id: str | None = None,
        agent: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if role != "approver":
            raise PermissionError(f"role {role!r} cannot approve scenarios")
        if not actor:
            raise ValueError("actor is required")
        timestamp = created_at or _now()
        scenario = self.store.scenario_by_id.get(scenario_id)
        if scenario is None:
            raise KeyError(f"unknown scenario: {scenario_id}")
        old_status = scenario["status"]
        if old_status not in {"draft", "submitted"}:
            raise ValueError(
                f"scenario {scenario_id} is {old_status}, only draft/submitted can be approved"
            )
        for other in self._scenarios_named(scenario["name"]):
            if other["object_id"] != scenario_id and other["status"] in {
                "approved",
                "published",
            }:
                self._mark_scenario_superseded(other)
        change = {
            "status": "approved",
            "approved_by": actor,
            "approved_at": timestamp,
        }
        scenario.update(change)
        self.status.setdefault("scenarios", {})[scenario_id] = change
        action = {
            "action_type": "ApproveScenario",
            "actor": actor,
            "actor_role": role,
            "input": {
                "scenario_id": scenario_id,
                "previous_status": old_status,
                "new_status": "approved",
                "reason": reason,
                "batch_id": batch_id,
                "agent": _jsonable(agent or {}),
            },
            "output_object_id": scenario_id,
            "status": "succeeded",
            "reason": reason or None,
            "created_at": timestamp,
        }
        self.action_log.append(action)
        self.store.action_log.append(action)
        self.store._reindex()
        self._write()
        return action

    def publish_valuation(
        self,
        valuation_id: str,
        *,
        actor: str,
        role: str = "approver",
        reason: str = "",
        created_at: str | None = None,
        batch_id: str | None = None,
        agent: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if role != "approver":
            raise PermissionError(f"role {role!r} cannot publish valuations")
        if not actor:
            raise ValueError("actor is required")
        timestamp = created_at or _now()
        row = next(
            (item for item in self.store.valuation_rows if item["object_id"] == valuation_id),
            None,
        )
        if row is None:
            raise KeyError(f"unknown valuation: {valuation_id}")
        old_status = row["status"]
        if old_status != "draft":
            raise ValueError(
                f"valuation {valuation_id} is {old_status}, only draft can be published"
            )
        scenario = self.store.scenario_by_id.get(row["scenario_id"])
        if scenario is None or scenario.get("status") != "approved":
            raise ValueError(
                f"valuation {valuation_id} references a scenario that is not approved"
            )
        for other in self.store.typed["valuation"]:
            if (
                other["object_id"] != valuation_id
                and other["security_id"] == row["security_id"]
                and other["status"] == "published"
                and self.store.scenario_by_id.get(other["scenario_id"], {}).get("name")
                == scenario.get("name")
            ):
                self._mark_valuation_superseded(other)
        change = {"status": "published", "published_at": timestamp}
        row.update(change)
        self.status.setdefault("valuations", {})[valuation_id] = change
        action = {
            "action_type": "PublishValuation",
            "actor": actor,
            "actor_role": role,
            "input": {
                "valuation_id": valuation_id,
                "previous_status": old_status,
                "new_status": "published",
                "reason": reason,
                "batch_id": batch_id,
                "agent": _jsonable(agent or {}),
            },
            "output_object_id": valuation_id,
            "status": "succeeded",
            "reason": reason or None,
            "created_at": timestamp,
        }
        self.action_log.append(action)
        self.store.action_log.append(action)
        self.store._reindex()
        self._write()
        return action

    def publish_scenario_valuation(
        self,
        scenario_id: str,
        *,
        actor: str,
        role: str = "approver",
        reason: str = "",
        created_at: str | None = None,
        exit_pe: float = 15.0,
        batch_id: str | None = None,
        agent: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create and publish an immutable valuation snapshot for a scenario.

        Unlike ``publish_valuation`` (which flips the status of an existing
        draft), this action derives a fresh snapshot from the approved
        scenario's rollforward and writes it to the action ledger.
        """
        if role != "approver":
            raise PermissionError(f"role {role!r} cannot publish valuations")
        if not actor:
            raise ValueError("actor is required")
        timestamp = created_at or _now()
        scenario = self.store.scenario_by_id.get(scenario_id)
        if scenario is None:
            raise KeyError(f"unknown scenario: {scenario_id}")
        if scenario.get("status") != "approved":
            raise ValueError(
                f"scenario {scenario_id} is {scenario.get('status')}, only approved scenarios can be published"
            )
        for other in self._scenarios_named(scenario["name"]):
            if other["object_id"] != scenario_id and other["status"] in {
                "approved",
                "published",
            }:
                self._mark_scenario_superseded(other)

        template = self._valuation_template(scenario)
        as_of = str(template.get("as_of") or _date(timestamp))
        valuation_id = make_valuation_id(SECURITY_A, scenario_id, as_of)
        if any(
            row["object_id"] == valuation_id for row in self.store.valuation_rows
        ):
            raise ValueError(f"valuation already exists: {valuation_id}")

        rollforward = self.store.scenario_rollforward(scenario_id, exit_pe=exit_pe)
        p27 = rollforward["periods"]["FY2027E"]
        p30 = rollforward["periods"]["FY2030E"]
        price = float(template["price"])
        shares = float(template["shares"])
        if not price or not shares:
            raise ValueError("valuation template has no price/shares")
        eps27 = p27.get("eps")
        eps30 = p30.get("eps")
        if eps27 in (None, 0) or eps30 is None:
            raise ValueError("scenario rollforward did not produce EPS")
        pe = price / float(eps27)
        target_price = float(eps30) * exit_pe
        price_return = (
            (target_price / price) ** (1 / 4) - 1 if target_price > 0 and price > 0 else None
        )
        template_inputs = template.get("inputs") or {}
        try:
            dividend_yield = float(template_inputs.get("expected_return_total") or 0) - float(
                template_inputs.get("expected_return_price") or 0
            )
        except (TypeError, ValueError):
            dividend_yield = 0.0
        expected_total = None if price_return is None else price_return + dividend_yield
        config = scenario.get("drivers") or {}
        label = config.get("label") or scenario.get("name") or scenario_id
        inputs = {
            "scenario_label": label,
            "pe_basis": "FY2027E",
            "market_cap_basis": "A股价格口径",
            "periods": {
                "FY2027E": {
                    "net_profit_parent_yi": p27.get("net_profit_parent_yi"),
                    "eps": eps27,
                },
                "FY2030E": {
                    "net_profit_parent_yi": p30.get("net_profit_parent_yi"),
                    "eps": eps30,
                },
            },
            "exit_pe": exit_pe,
            "target_price_2030e": target_price,
            "expected_return_price": price_return,
            "expected_return_total": expected_total,
            "implied_roe_assumptions": {"coe": 0.10, "g": 0.03},
            "units": {
                "price": "元/股",
                "market_cap": "亿元",
                "implied_roe": "decimal",
                "expected_return": "decimal",
            },
            "source": "PublishValuation",
            "supersedes_valuation_id": template["object_id"],
        }
        valuation_obj = _object(
            valuation_id,
            "Valuation",
            f"{label}情景估值 @ {as_of}",
            {
                "security_id": SECURITY_A,
                "scenario_id": scenario_id,
                "as_of": as_of,
                "price": price,
                "market_cap_yi": price * shares / 1e8,
                "pe_fy2027e": pe,
                "pb": template.get("pb"),
                "implied_roe": template.get("implied_roe"),
                "expected_return": price_return,
                "status": "published",
            },
            valid_from=as_of,
            known_at=timestamp,
            recorded_at=timestamp,
        )
        valuation_row = {
            "object_id": valuation_id,
            "version": 1,
            "security_id": SECURITY_A,
            "scenario_id": scenario_id,
            "as_of": as_of,
            "price": price,
            "shares": shares,
            "market_cap": price * shares / 1e8,
            "pe": pe,
            "pb": template.get("pb"),
            "implied_roe": template.get("implied_roe"),
            "expected_return": price_return,
            "status": "published",
            "published_at": timestamp,
            "inputs": _jsonable(inputs),
            "supersedes_id": template["object_id"],
        }
        links = [
            _link(
                valuation_id,
                "USES",
                scenario_id,
                known_at=timestamp,
                valid_from=as_of,
                recorded_at=timestamp,
                properties={"role": "scenario"},
            ),
            _link(
                valuation_id,
                "USES",
                SECURITY_A,
                known_at=timestamp,
                valid_from=as_of,
                recorded_at=timestamp,
                properties={"role": "security"},
            ),
        ]
        for metric_key in ("pe_ttm_a", "pb_a", "market_cap_a"):
            metric_row = self.store.metric_by_key_asof.get((metric_key, as_of))
            if metric_row:
                links.append(
                    _link(
                        valuation_id,
                        "USES",
                        metric_row["object_id"],
                        known_at=timestamp,
                        valid_from=as_of,
                        recorded_at=timestamp,
                        properties={"role": "metric", "metric_key": metric_key},
                    )
                )
        for other in self.store.typed["valuation"]:
            if (
                other["object_id"] != valuation_id
                and other["security_id"] == SECURITY_A
                and other["status"] == "published"
                and self.store.scenario_by_id.get(other["scenario_id"], {}).get("name")
                == scenario.get("name")
            ):
                self._mark_valuation_superseded(other)
        self.status.setdefault("valuations", {})[valuation_id] = {
            "status": "published",
            "published_at": timestamp,
        }
        action = {
            "action_type": "PublishValuation",
            "actor": actor,
            "actor_role": role,
            "input": {
                "scenario_id": scenario_id,
                "valuation_id": valuation_id,
                "as_of": as_of,
                "exit_pe": exit_pe,
                "price": price,
                "shares": shares,
                "reason": reason,
                "batch_id": batch_id,
                "agent": _jsonable(agent or {}),
            },
            "output_object_id": valuation_id,
            "status": "succeeded",
            "reason": reason or None,
            "created_at": timestamp,
        }
        self.action_log.append(action)
        self.action_objects.append(valuation_obj)
        self.action_links.extend(links)
        self.action_valuations.append(valuation_row)
        self.store.objects.append(valuation_obj)
        self.store.links.extend(links)
        self.store.typed["valuation"].append(valuation_row)
        self.store.action_log.append(action)
        self.store._reindex()
        self._write()
        return {
            "action": action,
            "valuation_id": valuation_id,
            "periods": {
                "FY2027E": p27,
                "FY2030E": p30,
            },
        }

    def rollback_last_update(
        self,
        *,
        actor: str,
        role: str = "analyst",
        reason: str = "rollback last assumption update",
        created_at: str | None = None,
    ) -> dict[str, Any]:
        updates = [
            action
            for action in self.action_log
            if action.get("action_type") in {"UpdateAssumption", "UpdateAssumptions"}
        ]
        if not updates:
            raise ValueError("no UpdateAssumption(s) action to roll back")
        last = updates[-1]
        payload = last.get("input") or {}
        if last.get("action_type") == "UpdateAssumptions":
            changes = [
                {
                    "metric_key": change["metric_key"],
                    "period": change["period"],
                    "value": change["old_value"],
                    "citations": change.get("citations") or [],
                    "rationale": "rollback of batch " + str(payload.get("batch_id")),
                    "falsifier": "n/a: rollback",
                }
                for change in reversed(payload.get("changes") or [])
            ]
            return self.update_assumptions_batch(
                payload["new_scenario_id"],
                changes,
                actor=actor,
                role=role,
                reason=reason,
                created_at=created_at,
                agent={"agent_id": "rollback"},
            )
        return self.update_assumption(
            payload["new_scenario_id"],
            payload["metric_key"],
            payload["period"],
            payload["old_value"],
            actor=actor,
            role=role,
            reason=reason,
            created_at=created_at,
        )

    def _write(self) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)

        def write_jsonl(name: str, rows: list[dict[str, Any]], key) -> None:
            with (self.out_dir / name).open("w", encoding="utf-8") as fh:
                for row in sorted(rows, key=key):
                    fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

        write_jsonl("action_log.jsonl", self.action_log, lambda row: row["created_at"])
        write_jsonl("objects.jsonl", self.action_objects, lambda row: row["object_id"])
        write_jsonl(
            "links.jsonl",
            self.action_links,
            lambda row: (row["from_object_id"], row["link_type"], row["to_object_id"]),
        )
        write_jsonl("scenarios.jsonl", self.action_scenarios, lambda row: row["object_id"])
        write_jsonl("assumptions.jsonl", self.action_assumptions, lambda row: row["object_id"])
        write_jsonl("valuations.jsonl", self.action_valuations, lambda row: row["object_id"])
        (self.out_dir / "status.json").write_text(
            json.dumps(self.status, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        manifest = {
            "actions": len(self.action_log),
            "action_types": sorted({row["action_type"] for row in self.action_log}),
            "objects": len(self.action_objects),
            "links": len(self.action_links),
            "scenarios": len(self.action_scenarios),
            "assumptions": len(self.action_assumptions),
            "valuations": len(self.action_valuations),
            "status": self.status,
        }
        (self.out_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
