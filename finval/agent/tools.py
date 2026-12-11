"""Agent-facing read/run tool gateway.

The functions here are thin, side-effect-free wrappers over the deterministic
analysis engine and the exported ontology bundle.  Some functions return
pandas objects for Python callers; :func:`call_tool` and the CLI apply
:func:`finval.serialization.to_jsonable`, so an agent (Claude Code, an MCP
wrapper, or a custom orchestrator) always receives strict JSON-compatible
values without scraping CLI tables.

Usage::

    python -m finval.agent.tools list
    python -m finval.agent.tools call summary
    python -m finval.agent.tools call rollforward \
        --args '{"scenario_id": "scenario:base:v1",
                 "overrides": [{"metric": "volume_growth",
                                 "period": "FY2027E", "value": -1}]}'

Write actions are intentionally **not** exposed here in Phase 0.  Agents
propose assumptions and humans approve them through ``ontology-action``.
"""
from __future__ import annotations

import argparse
import inspect
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from finval.agent.overrides import load_driver_registry, resolve_overrides
from finval.ontology.api import OntologyStore
from finval.paths import DATA_DIR
from finval.serialization import to_jsonable


def _store(code: str) -> OntologyStore:
    return OntologyStore.from_dir(DATA_DIR / "ontology" / code)


def _checks(code: str) -> dict[str, Any] | None:
    path = DATA_DIR / "ontology" / code / "pglite_check.json"
    if not path.exists():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {
        "passed": raw.get("passed"),
        "checks": len(raw.get("checks", [])),
        "known_gaps": raw.get("known_gaps", []),
    }


def summary(code: str = "002594") -> dict[str, Any]:
    """Object/link/fact/event/assumption counts and PGlite status."""
    store = _store(code)
    return {
        "company": code,
        "objects": len(store.objects),
        "links": len(store.links),
        "objects_by_type": dict(
            sorted(Counter(row["object_type"] for row in store.objects).items())
        ),
        "links_by_type": dict(
            sorted(Counter(row["link_type"] for row in store.links).items())
        ),
        "facts": len(store.typed["fact"]),
        "filings": len(store.typed["filing"]),
        "events": len(store.typed["event"]),
        "assumptions": len(store.typed["assumption"]),
        "scenarios": len(store.typed["scenario"]),
        "valuations": len(store.typed["valuation"]),
        "actions": len(store.action_log),
        "pglite": _checks(code),
    }


def list_drivers() -> list[dict[str, Any]]:
    """Return the 28 registered scenario drivers and their units."""
    return list(load_driver_registry().values())


def list_scenarios(code: str = "002594", include_drivers: bool = False) -> list[dict[str, Any]]:
    """List scenario versions, optionally with their full driver block."""
    rows = []
    for row in _store(code).typed["scenario"]:
        item = {
            key: row.get(key)
            for key in (
                "object_id",
                "name",
                "scenario_version",
                "status",
                "as_of",
                "owner",
                "currency",
                "supersedes_id",
                "approved_by",
                "approved_at",
            )
        }
        if include_drivers:
            item["drivers"] = row.get("drivers")
        rows.append(item)
    return rows


def get_assumptions(
    code: str = "002594",
    scenario_id: str | None = None,
    period: str | None = None,
    metric_key: str | None = None,
) -> list[dict[str, Any]]:
    """Filter the materialized Assumption objects."""
    rows = []
    for row in _store(code).typed["assumption"]:
        if scenario_id and row["scenario_id"] != scenario_id:
            continue
        if period and row["period"] != period:
            continue
        if metric_key and row["metric_key"] != metric_key:
            continue
        rows.append(
            {
                "object_id": row["object_id"],
                "scenario_id": row["scenario_id"],
                "metric_key": row["metric_key"],
                "period": row["period"],
                "value": row["value"],
                "unit": row["unit"],
                "method": row["method"],
                "confidence": row["confidence"],
                "owner": row["owner"],
                "supersedes_id": row["supersedes_id"],
            }
        )
    rows.sort(key=lambda row: (row["scenario_id"], row["period"], row["metric_key"]))
    return rows


def rollforward(
    code: str = "002594",
    scenario_id: str = "scenario:base:v1",
    overrides: Any = None,
    exit_pe: float = 15.0,
) -> dict[str, Any]:
    """Run a scenario's three-statement rollforward with optional overrides."""
    return _store(code).scenario_rollforward(
        scenario_id, overrides, exit_pe=exit_pe
    )


def forecast(
    code: str = "002594",
    scenario: str = "base",
    overrides: Any = None,
) -> dict[str, Any]:
    """Run a named scenario YAML directly and return all four tables."""
    from finval.model.forecast import forecast_scenario, forecast_tables, load_scenario
    from finval.normalize.dataset import load_dataset

    config, applied = resolve_overrides(load_scenario(scenario), overrides)
    ds = load_dataset(code)
    result = forecast_scenario(ds, scenario, config=config)
    tables = forecast_tables(result, ds)
    return {
        "company": code,
        "scenario": result["scenario"],
        "label": result["label"],
        "overrides_applied": applied,
        "tables": tables,
    }


def list_events(code: str = "002594", event_type: str | None = None) -> list[dict[str, Any]]:
    """List events with 1-day price/P/E/market-cap reaction."""
    store = _store(code)
    rows = []
    for event in store.typed["event"]:
        if event_type and event["event_type"] != event_type:
            continue
        metrics = store.event_impact(event["object_id"])["metrics"]
        rows.append(
            {
                "event_id": event["object_id"],
                "date": event["announce_date"],
                "reaction_date": event["market_reaction_date"],
                "type": event["event_type"],
                "title": event["title"],
                "mechanical": event["mechanical"],
                "direction": event["direction"],
                "price_1d": (metrics.get("event_price_1d") or {}).get("value"),
                "pe_jump_1d": (metrics.get("event_pe_jump_1d") or {}).get("value"),
                "mc_change_yi": (metrics.get("event_mc_change_yi") or {}).get("value"),
            }
        )
    rows.sort(key=lambda row: (row["date"], row["event_id"]), reverse=True)
    return rows


def event_impact(code: str = "002594", event_id: str = "") -> dict[str, Any]:
    """Return all metrics attached to one event, including truncation flags."""
    return _store(code).event_impact(event_id)


def ttm(
    code: str = "002594",
    period: str = "",
    account_key: str = "",
    statement: str = "is",
    known_at: str | None = None,
) -> dict[str, Any]:
    """Compute TTM from Facts, respecting ``known_at`` if provided."""
    return {
        "period": period,
        "account_key": account_key,
        "statement": statement,
        "known_at": known_at,
        "value_kyuan": _store(code).ttm(period, account_key, statement, known_at),
    }


def lineage(code: str = "002594", metric_id: str = "", max_depth: int = 10) -> dict[str, Any]:
    """Return the Metric -> Fact/Metric dependency graph for one metric."""
    return {
        "metric_id": metric_id,
        "lineage": _store(code).lineage(metric_id, max_depth=max_depth),
    }


def search_objects(code: str = "002594", q: str = "", limit: int = 20) -> list[dict[str, Any]]:
    """Search object IDs, display names and types."""
    store = _store(code)
    text = (q or "").strip().lower()
    limit = max(1, min(int(limit), 100))
    rows = []
    for obj in store.objects:
        haystack = (
            f"{obj['object_id']} {obj.get('display_name', '')} "
            f"{obj.get('object_type', '')}"
        ).lower()
        if text and text not in haystack:
            continue
        rows.append(
            {
                "object_id": obj["object_id"],
                "object_type": obj["object_type"],
                "display_name": obj.get("display_name"),
            }
        )
        if len(rows) >= limit:
            break
    return rows


def get_object(code: str = "002594", object_id: str = "") -> dict[str, Any]:
    """Return one object with its incoming and outgoing links."""
    store = _store(code)
    obj = store.object_by_id.get(object_id)
    if obj is None:
        raise KeyError(f"object not found: {object_id}")
    outgoing = store.links_by_from.get(object_id, [])
    incoming = [link for link in store.links if link["to_object_id"] == object_id]
    return {"object": obj, "outgoing": outgoing, "incoming": incoming}


def get_valuation(
    code: str = "002594",
    security_id: str = "",
    scenario_id: str = "",
    as_of: str = "",
) -> dict[str, Any]:
    """Return a valuation snapshot, or an explicit not-found payload."""
    row = _store(code).valuation(security_id, scenario_id, as_of)
    return {"found": row is not None, "valuation": row}


# ---------------------------------------------------------------------------
# Research memory tools (read-only)
# ---------------------------------------------------------------------------


def list_cmbs(
    code: str = "002594",
    status: str | None = None,
    role: str | None = None,
    topic: str | None = None,
    as_of: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List cognitive memory blocks with optional status/role/topic filters."""
    return _store(code).cmbs(
        status=status, role=role, topic=topic, as_of=as_of, limit=limit
    )


def get_cmb(code: str = "002594", cmb_id: str = "") -> dict[str, Any]:
    """Return one cognitive memory block, or an explicit not-found payload."""
    row = _store(code).cmb(cmb_id)
    return {"found": row is not None, "cmb": row}


def list_conflicts(
    code: str = "002594",
    status: str | None = None,
    topic: str | None = None,
    as_of: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List explicit research conflicts."""
    return _store(code).conflicts(
        status=status, topic=topic, as_of=as_of, limit=limit
    )


def get_conflict(code: str = "002594", conflict_id: str = "") -> dict[str, Any]:
    row = _store(code).conflict(conflict_id)
    return {"found": row is not None, "conflict": row}


def research_views(
    code: str = "002594",
    view_type: str | None = None,
    view_key: str | None = None,
    as_of: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Latest governance view per (view_type, view_key) at or before as_of."""
    return _store(code).research_views(
        view_type=view_type, view_key=view_key, as_of=as_of, limit=limit
    )


def research_lineage(
    code: str = "002594",
    cmb_id: str = "",
    max_depth: int = 10,
) -> dict[str, Any]:
    """CMB -> evidence/document/upstream CMB dependency graph."""
    return {
        "cmb_id": cmb_id,
        "lineage": _store(code).cmb_lineage(cmb_id, max_depth=max_depth),
    }


def federated_query(
    code: str = "002594",
    requester_role: str = "",
    target_roles: Any = None,
    statuses: Any = None,
    topic: str | None = None,
    driver: str | None = None,
    as_of: str | None = None,
    max_results: int = 20,
) -> list[dict[str, Any]]:
    """Read-only federated CMB query with producer/trust metadata."""
    roles = target_roles if isinstance(target_roles, list) else None
    status_tuple = (
        tuple(statuses)
        if isinstance(statuses, list) and statuses
        else ("shared", "approved")
    )
    return _store(code).federated_cmbs(
        requester_role=requester_role,
        target_roles=roles,
        statuses=status_tuple,
        topic=topic,
        driver=driver,
        as_of=as_of,
        max_results=max_results,
    )


def get_checks(code: str = "002594") -> dict[str, Any] | None:
    """Return the PGlite check summary, if present."""
    return _checks(code)


def acceptance(code: str = "002594", question: str = "all") -> dict[str, Any]:
    """Answer the five documented acceptance questions (q1..q5/all)."""
    return _store(code).acceptance(question)


def analyze(code: str = "002594") -> dict[str, Any]:
    """Historical metrics table plus rule-based diagnostics."""
    from finval.analysis.diagnostics import build_diagnostics
    from finval.analysis.historical import metrics_table
    from finval.normalize.dataset import load_dataset

    ds = load_dataset(code)
    return {
        "company": code,
        "metrics": metrics_table(ds),
        "diagnostics": build_diagnostics(ds),
    }


def valuation(code: str = "002594") -> dict[str, Any]:
    """Multiples, implied expectations and expected returns."""
    from finval.analysis.valuation import build_valuation

    return {"company": code, "valuation": build_valuation(code)}


def valuation_history(code: str = "002594") -> dict[str, Any]:
    """Semi-annual/quarterly valuation series and event study tables."""
    from finval.analysis.valuation_history import build_valuation_history

    return {"company": code, "valuation_history": build_valuation_history(code)}


TOOLS: dict[str, dict[str, Any]] = {
    "summary": {
        "func": summary,
        "description": "Company object/link/fact/event counts and PGlite status.",
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string", "description": "stock code"}},
        },
    },
    "list_drivers": {
        "func": list_drivers,
        "description": "The 28 registered scenario drivers, units and descriptions.",
        "parameters": {"type": "object", "properties": {}},
    },
    "list_scenarios": {
        "func": list_scenarios,
        "description": "Scenario versions and status; optionally include drivers.",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "include_drivers": {"type": "boolean"},
            },
        },
    },
    "get_assumptions": {
        "func": get_assumptions,
        "description": "Filtered Assumption objects by scenario/period/metric.",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "scenario_id": {"type": "string"},
                "period": {"type": "string"},
                "metric_key": {"type": "string"},
            },
        },
    },
    "rollforward": {
        "func": rollforward,
        "description": "Three-statement rollforward with nested or flat overrides.",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "scenario_id": {"type": "string"},
                "overrides": {
                    "description": "Nested fragment, flat driver list, or {'overrides': [...]}",
                },
                "exit_pe": {"type": "number", "default": 15.0},
            },
        },
    },
    "forecast": {
        "func": forecast,
        "description": "Run a scenario YAML directly and return is/bs/cf/checks tables.",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "scenario": {"type": "string", "enum": ["base", "bear", "bull"]},
                "overrides": {
                    "description": "Nested fragment, flat driver list, or {'overrides': [...]}",
                },
            },
        },
    },
    "list_events": {
        "func": list_events,
        "description": "Events with 1-day price/P/E/market-cap reaction.",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "event_type": {
                    "type": "string",
                    "enum": ["earnings", "guidance", "policy", "rate", "corporate"],
                },
            },
        },
    },
    "event_impact": {
        "func": event_impact,
        "description": "All metrics for one event, with truncation/window flags.",
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string"}, "event_id": {"type": "string"}},
            "required": ["event_id"],
        },
    },
    "ttm": {
        "func": ttm,
        "description": "TTM from Facts, optionally as known at a date.",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "period": {"type": "string"},
                "account_key": {"type": "string"},
                "statement": {"type": "string", "default": "is"},
                "known_at": {"type": "string"},
            },
            "required": ["period", "account_key"],
        },
    },
    "lineage": {
        "func": lineage,
        "description": "Metric -> Fact/Metric dependency graph.",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "metric_id": {"type": "string"},
                "max_depth": {"type": "integer", "default": 10},
            },
            "required": ["metric_id"],
        },
    },
    "search_objects": {
        "func": search_objects,
        "description": "Search ontology objects by ID, display name or type.",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "q": {"type": "string"},
                "limit": {"type": "integer", "default": 20},
            },
        },
    },
    "get_object": {
        "func": get_object,
        "description": "One object plus incoming/outgoing links.",
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string"}, "object_id": {"type": "string"}},
            "required": ["object_id"],
        },
    },
    "get_valuation": {
        "func": get_valuation,
        "description": "Valuation snapshot for security/scenario/as-of.",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "security_id": {"type": "string"},
                "scenario_id": {"type": "string"},
                "as_of": {"type": "string"},
            },
            "required": ["security_id", "scenario_id", "as_of"],
        },
    },
    "get_checks": {
        "func": get_checks,
        "description": "PGlite check summary.",
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string"}},
        },
    },
    "list_cmbs": {
        "func": list_cmbs,
        "description": "List cognitive memory blocks by status/role/topic/as-of.",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "status": {"type": "string"},
                "role": {"type": "string"},
                "topic": {"type": "string"},
                "as_of": {"type": "string"},
                "limit": {"type": "integer", "default": 50},
            },
        },
    },
    "get_cmb": {
        "func": get_cmb,
        "description": "One cognitive memory block, or found=false.",
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string"}, "cmb_id": {"type": "string"}},
            "required": ["cmb_id"],
        },
    },
    "list_conflicts": {
        "func": list_conflicts,
        "description": "List explicit research conflicts by status/topic/as-of.",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "status": {"type": "string"},
                "topic": {"type": "string"},
                "as_of": {"type": "string"},
                "limit": {"type": "integer", "default": 50},
            },
        },
    },
    "get_conflict": {
        "func": get_conflict,
        "description": "One conflict node, or found=false.",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "conflict_id": {"type": "string"},
            },
            "required": ["conflict_id"],
        },
    },
    "research_views": {
        "func": research_views,
        "description": "Latest governance views (driver_conditional/event_response/conflict_index/coverage/assumption_prior).",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "view_type": {"type": "string"},
                "view_key": {"type": "string"},
                "as_of": {"type": "string"},
                "limit": {"type": "integer", "default": 20},
            },
        },
    },
    "research_lineage": {
        "func": research_lineage,
        "description": "CMB -> evidence/document/upstream CMB lineage.",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "cmb_id": {"type": "string"},
                "max_depth": {"type": "integer", "default": 10},
            },
            "required": ["cmb_id"],
        },
    },
    "federated_query": {
        "func": federated_query,
        "description": "Read-only federated CMB query with producer role, trust tier and evidence depth. Defaults to shared/approved.",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "requester_role": {"type": "string"},
                "target_roles": {"type": "array", "items": {"type": "string"}},
                "statuses": {"type": "array", "items": {"type": "string"}},
                "topic": {"type": "string"},
                "driver": {"type": "string"},
                "as_of": {"type": "string"},
                "max_results": {"type": "integer", "default": 20},
            },
            "required": ["requester_role"],
        },
    },
    "acceptance": {
        "func": acceptance,
        "description": "The five documented acceptance questions.",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "question": {"type": "string", "enum": ["all", "q1", "q2", "q3", "q4", "q5"]},
            },
        },
    },
    "analyze": {
        "func": analyze,
        "description": "Historical metrics and rule-based diagnostics.",
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string"}},
        },
    },
    "valuation": {
        "func": valuation,
        "description": "Multiples, implied expectations, expected returns.",
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string"}},
        },
    },
    "valuation_history": {
        "func": valuation_history,
        "description": "Semi-annual/quarterly valuation series and event study.",
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string"}},
        },
    },
}


def call_tool(name: str, arguments: dict[str, Any] | None = None, *, code: str = "002594") -> Any:
    """Dispatch one tool by name, injecting ``code`` when supported."""
    if name not in TOOLS:
        raise KeyError(f"unknown tool {name!r}; available: {sorted(TOOLS)}")
    spec = TOOLS[name]
    kwargs = dict(arguments or {})
    if "code" in inspect.signature(spec["func"]).parameters:
        kwargs.setdefault("code", code)
    return to_jsonable(spec["func"](**kwargs))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="finval-agent-tools",
        description="JSON tool gateway for AI agents over the finval analysis engine.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    listing = sub.add_parser("list", help="list available tools and their JSON schemas")
    listing.set_defaults(command="list")

    call = sub.add_parser("call", help="call one tool and print JSON")
    call.add_argument("tool", help="tool name (see `list`)")
    call.add_argument("--args", default="{}", help="JSON object of tool arguments")
    call.add_argument("--args-file", default=None, help="read arguments from a JSON file")
    call.add_argument("--company", default="002594", help="default stock code")
    call.set_defaults(command="call")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            payload = {
                name: {
                    "description": spec["description"],
                    "parameters": spec["parameters"],
                }
                for name, spec in TOOLS.items()
            }
        else:
            raw = (
                Path(args.args_file).read_text(encoding="utf-8")
                if args.args_file
                else args.args
            )
            arguments = json.loads(raw or "{}")
            if not isinstance(arguments, dict):
                raise ValueError("tool arguments must be a JSON object")
            payload = call_tool(args.tool, arguments, code=args.company)
    except Exception as exc:  # noqa: BLE001 - agent gateway should return JSON errors
        print(
            json.dumps(
                {"error": f"{type(exc).__name__}: {exc}"},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1
    print(
        json.dumps(
            to_jsonable(payload),
            ensure_ascii=False,
            indent=2,
            default=str,
            allow_nan=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
