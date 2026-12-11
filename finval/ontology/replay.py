"""Archive MVP replay artifacts as a replay ontology extension.

Four object types are added to the ontology vocabulary:

- ``FrameworkSnapshot`` — the point-in-time framework used by the event;
- ``ConsensusSnapshot`` — the market-implied expectation surface at the event;
- ``EventAssessment`` — the event, impact, reaction and decision;
- ``TradeRecord`` — the paper-trade outcome (known only at exit).

The archive keeps the same ``as_of`` / ``known_at`` discipline as the main
ontology: an assessment is known on the event day, while a trade outcome is
known only on the exit day.  Reasoning records are stored alongside the
objects and referenced by ID.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from finval.ontology import ids as ontology_ids
from finval.ontology.models import LINK_ENDPOINTS, LINK_TYPES, OBJECT_TYPES
from finval.paths import DATA_DIR
from finval.replay.lineage import (
    event_filing_id,
    filing_sha256,
    framework_lineage,
    lineage_complete,
)

COMPANY_ID = "company:BYD"
SECURITY_ID = "security:002594.SZ"
REPLAY_SCHEMA_VERSION = "0.2.0"
CORE_SCHEMA_VERSION = "0.5.0"
_VERSIONED_ID = re.compile(r"^(?P<base>.+):v(?P<version>\d+)$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ts(value: str | None) -> datetime:
    if not value:
        return datetime.min
    text = str(value).replace("Z", "")
    try:
        return datetime.fromisoformat(text).replace(tzinfo=None)
    except ValueError:
        return datetime.fromisoformat(text + "T00:00:00")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8").strip()
    return [json.loads(line) for line in text.splitlines()] if text else []


def _write_jsonl(path: Path, rows: Iterable[dict[str, Any]], key) -> int:
    materialized = sorted(rows, key=key)
    with path.open("w", encoding="utf-8") as handle:
        for row in materialized:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    return len(materialized)


def _object(
    object_id: str,
    object_type: str,
    display_name: str,
    properties: dict[str, Any],
    *,
    valid_from: str | None,
    known_at: str | None,
    version: int = 1,
    supersedes_version: int | None = None,
    supersedes_id: str | None = None,
) -> dict[str, Any]:
    now = _now()
    return {
        "object_id": object_id,
        "object_type": object_type,
        "display_name": display_name,
        "properties": properties,
        "valid_from": valid_from,
        "valid_to": None,
        "known_at": known_at,
        "version": version,
        "supersedes_version": supersedes_version,
        "supersedes_id": supersedes_id,
        "change_reason": "replay archive",
        "created_at": now,
        "created_by": "system:replay-archive",
        "recorded_at": now,
        "recorded_by": "system:replay-archive",
    }


def _link(
    from_object_id: str,
    link_type: str,
    to_object_id: str,
    *,
    valid_from: str | None,
    known_at: str | None,
    properties: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now = _now()
    return {
        "from_object_id": from_object_id,
        "link_type": link_type,
        "to_object_id": to_object_id,
        "properties": properties or {},
        "source_id": None,
        "confidence": None,
        "valid_from": valid_from,
        "valid_to": None,
        "known_at": known_at,
        "recorded_at": now,
        "recorded_by": "system:replay-archive",
        "version": 1,
    }


def _event_type(record: dict[str, Any], summary: dict[str, Any]) -> str:
    if record.get("event_type"):
        return str(record["event_type"])
    if summary.get("event_type"):
        return str(summary["event_type"])
    event = record.get("event", {})
    if "actual_sales" in event:
        return "monthly"
    if str(event.get("source", "")).endswith(".pdf"):
        return "guidance"
    return "earnings"


def _event_numbers(record: dict[str, Any], event_type: str) -> dict[str, Any]:
    event = record.get("event", {})
    if event_type == "monthly":
        return {
            "actual": event.get("actual_sales"),
            "expected": event.get("expected_sales"),
            "expected_low": event.get("expected_low"),
            "expected_high": event.get("expected_high"),
            "unit": "vehicles",
            "source": event.get("title", ""),
        }
    return {
        "actual": event.get("actual_np_yi"),
        "expected": event.get("expected_np_yi"),
        "expected_low": event.get("expected_low_yi"),
        "expected_high": event.get("expected_high_yi"),
        "unit": "亿元",
        "source": event.get("source", event.get("title", "")),
    }


def _existing_versions(root: Path) -> dict[str, int]:
    """Highest archived version per versioned ID prefix."""
    versions: dict[str, int] = {}
    if not root.exists():
        return versions
    for path in root.glob("*/objects.jsonl"):
        for row in _read_jsonl(path):
            match = _VERSIONED_ID.match(str(row.get("object_id", "")))
            if not match:
                continue
            base = match.group("base")
            version = int(match.group("version"))
            if version > versions.get(base, 0):
                versions[base] = version
    return versions


def archive_replay(
    run_dir: str | Path,
    *,
    code: str = "002594",
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Write one replay run into the ontology replay extension."""
    source = Path(run_dir)
    summary_path = source / "summary.json"
    reasoning_path = source / "reasoning.jsonl"
    if not summary_path.exists() or not reasoning_path.exists():
        raise FileNotFoundError(
            f"replay run missing summary.json or reasoning.jsonl: {source}"
        )
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    reasoning = _read_jsonl(reasoning_path)
    narratives = _read_jsonl(source / "narratives.jsonl")
    approved_narratives = {
        row["reasoning_id"]: row
        for row in narratives
        if row.get("status") == "approved" and row.get("reasoning_id")
    }
    draft_narratives = sum(
        1 for row in narratives if row.get("status") != "approved"
    )
    run_id = str(summary.get("run_id") or source.name)
    destination_root = (
        Path(out_dir) if out_dir else DATA_DIR / "ontology" / code / "replay"
    )
    existing_versions = _existing_versions(destination_root)

    objects: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    enriched_reasoning: list[dict[str, Any]] = []
    action_rows: list[dict[str, Any]] = []
    typed: dict[str, list[dict[str, Any]]] = defaultdict(list)

    # Company, security, filings and facts stay in the core bundle; the replay
    # archive references them instead of copying stubs.
    external_types: dict[str, str] = {
        COMPANY_ID: "Company",
        SECURITY_ID: "Security",
    }
    external_objects: dict[str, dict[str, Any]] = {
        object_id: {"object_id": object_id, "object_type": object_type, "source": "core"}
        for object_id, object_type in external_types.items()
    }

    def register_external(object_id: str | None, object_type: str) -> None:
        if object_id and object_id not in external_types:
            external_types[object_id] = object_type
            external_objects[object_id] = {
                "object_id": object_id,
                "object_type": object_type,
                "source": "core",
            }

    for record in reasoning:
        as_of = str(record.get("as_of"))
        event_type = _event_type(record, summary)
        event = record.get("event", {})
        period = str(event.get("period", ""))
        numbers = _event_numbers(record, event_type)
        event_obj_id = ontology_ids.event_id(as_of, event_type, period)
        version_bases = [
            f"framework:{code}:{as_of}:{ontology_ids.slug(event_type)}",
            f"consensus:{code}:{as_of}:{ontology_ids.slug(event_type)}",
            f"assessment:{code}:{as_of}:{ontology_ids.slug(event_type)}:"
            f"{ontology_ids.slug(period)}",
            f"trade:{code}:{as_of}:{ontology_ids.slug(event_type)}:"
            f"{ontology_ids.slug(period)}",
        ]
        version = max(
            (existing_versions.get(base, 0) for base in version_bases),
            default=0,
        ) + 1
        # The object ID embeds the version (metric/scenario convention), so the
        # version chain points at the previous object ID.  ``supersedes_version``
        # stays null because it has an FK to (object_id, version) of the same ID.
        previous_ids = (
            {
                "event": event_obj_id,
                "framework": f"{version_bases[0]}:v{version - 1}",
                "consensus": f"{version_bases[1]}:v{version - 1}",
                "assessment": f"{version_bases[2]}:v{version - 1}",
                "trade": f"{version_bases[3]}:v{version - 1}",
            }
            if version > 1
            else {}
        )
        framework_id = ontology_ids.framework_id(
            code, as_of, event_type, version=version
        )
        consensus_id = ontology_ids.consensus_id(
            code, as_of, event_type, version=version
        )
        assessment_id = ontology_ids.assessment_id(
            code, as_of, event_type, period, version=version
        )
        reasoning_id = (
            f"reasoning:{run_id}:{as_of}:{event_type}:"
            f"{ontology_ids.slug(period)}"
        )
        lineage = framework_lineage(code, record.get("framework") or {})
        event_filing = event_filing_id(code, event_type, period)
        register_external(lineage.get("source_filing_id"), "Filing")
        register_external(event_filing, "Filing")
        register_external(lineage.get("parent_equity_fact_id"), "Fact")
        for fact_id in (
            lineage.get("ttm_np_components", [])
            + lineage.get("ttm_revenue_components", [])
        ):
            register_external(fact_id, "Fact")

        event_object = _object(
            event_obj_id,
            "Event",
            f"{event_type} {period} 事件",
            {
                "event_type": event_type,
                "period": period,
                "title": event.get("title", ""),
                "announce_date": event.get("announce_date"),
                "actual": numbers["actual"],
                "expected": numbers["expected"],
                "expected_low": numbers["expected_low"],
                "expected_high": numbers["expected_high"],
                "unit": numbers["unit"],
                "confidence": event.get("confidence", "normal"),
                "confidence_reason": event.get("confidence_reason", ""),
                "surprise": event.get("surprise"),
                "source": numbers["source"],
                "source_url": f"replay://{run_id}/{event_type}/{period}",
                "company_id": COMPANY_ID,
                "pdf_page": event.get("pdf_page"),
                "filing_id": event_filing,
                "filing_sha256": (
                    filing_sha256(code, period) if event_filing else None
                ),
                "run_id": run_id,
            },
            valid_from=as_of,
            known_at=as_of,
            version=version,
            supersedes_id=previous_ids.get("event"),
        )
        framework_properties = {
            **dict(record.get("framework") or {}),
            **lineage,
            "company_id": COMPANY_ID,
            "event_type": event_type,
            "as_of": as_of,
            "run_id": run_id,
        }
        framework_object = _object(
            framework_id,
            "FrameworkSnapshot",
            f"{code} framework {as_of} {event_type}",
            framework_properties,
            valid_from=as_of,
            known_at=as_of,
            version=version,
            supersedes_id=previous_ids.get("framework"),
        )
        consensus_properties = {
            **dict(record.get("consensus") or {}),
            "framework_id": framework_id,
            "event_type": event_type,
            "as_of": as_of,
            "run_id": run_id,
        }
        consensus_object = _object(
            consensus_id,
            "ConsensusSnapshot",
            f"{code} consensus {as_of} {event_type}",
            consensus_properties,
            valid_from=as_of,
            known_at=as_of,
            version=version,
            supersedes_id=previous_ids.get("consensus"),
        )
        narrative = approved_narratives.get(reasoning_id)
        assessment_properties = {
            "event_type": event_type,
            "period": period,
            "as_of": as_of,
            "event_id": event_obj_id,
            "framework_id": framework_id,
            "consensus_id": consensus_id,
            "impact": record.get("impact"),
            "reaction": record.get("reaction"),
            "assessment": record.get("assessment"),
            "decision": record.get("decision"),
            "confidence": event.get("confidence", "normal"),
            "reasoning_id": reasoning_id,
            "narrative_id": narrative["narrative_id"] if narrative else None,
            "narrative_status": narrative["status"] if narrative else None,
            "run_id": run_id,
        }
        assessment_object = _object(
            assessment_id,
            "EventAssessment",
            f"{code} assessment {as_of} {event_type} {period}",
            assessment_properties,
            valid_from=as_of,
            known_at=as_of,
            version=version,
            supersedes_id=previous_ids.get("assessment"),
        )
        objects.extend(
            [event_object, framework_object, consensus_object, assessment_object]
        )
        typed["event"].append(event_object)
        typed["framework"].append(framework_object)
        typed["consensus"].append(consensus_object)
        typed["assessment"].append(assessment_object)

        links.extend(
            [
                _link(
                    framework_id,
                    "FRAMEWORK_OF",
                    COMPANY_ID,
                    valid_from=as_of,
                    known_at=as_of,
                ),
                _link(
                    consensus_id,
                    "CONSENSUS_OF",
                    framework_id,
                    valid_from=as_of,
                    known_at=as_of,
                ),
                _link(
                    assessment_id,
                    "ASSESSES",
                    event_obj_id,
                    valid_from=as_of,
                    known_at=as_of,
                ),
                _link(
                    assessment_id,
                    "USES_CONSENSUS",
                    consensus_id,
                    valid_from=as_of,
                    known_at=as_of,
                ),
                _link(
                    event_obj_id,
                    "AFFECTS",
                    COMPANY_ID,
                    valid_from=as_of,
                    known_at=as_of,
                ),
                _link(
                    consensus_id,
                    "CONSENSUS_FOR",
                    SECURITY_ID,
                    valid_from=as_of,
                    known_at=as_of,
                ),
            ]
        )
        for fact_id in (
            lineage.get("ttm_np_components", [])
            + lineage.get("ttm_revenue_components", [])
        ):
            links.append(
                _link(
                    framework_id,
                    "DERIVED_FROM",
                    fact_id,
                    valid_from=as_of,
                    known_at=as_of,
                )
            )
        if lineage.get("parent_equity_fact_id"):
            links.append(
                _link(
                    framework_id,
                    "DERIVED_FROM",
                    lineage["parent_equity_fact_id"],
                    valid_from=as_of,
                    known_at=as_of,
                )
            )
        for fact_id in lineage.get("ttm_np_components", []):
            links.append(
                _link(
                    consensus_id,
                    "DERIVED_FROM",
                    fact_id,
                    valid_from=as_of,
                    known_at=as_of,
                )
            )
        if lineage.get("parent_equity_fact_id"):
            links.append(
                _link(
                    consensus_id,
                    "DERIVED_FROM",
                    lineage["parent_equity_fact_id"],
                    valid_from=as_of,
                    known_at=as_of,
                )
            )
        if event_filing:
            links.append(
                _link(
                    event_obj_id,
                    "EVIDENCED_BY",
                    event_filing,
                    valid_from=as_of,
                    known_at=as_of,
                )
            )
        action_rows.append(
            {
                "action_type": "RecordAssessment",
                "actor": "system:replay-archive",
                "actor_role": "system",
                "input": {
                    "event_id": event_obj_id,
                    "framework_id": framework_id,
                    "consensus_id": consensus_id,
                    "reasoning_id": reasoning_id,
                },
                "output_object_id": assessment_id,
                "status": "recorded",
                "reason": "event assessment archived",
                "run_id": run_id,
                "created_at": _now(),
            }
        )
        if approved_narratives.get(reasoning_id):
            narrative = approved_narratives[reasoning_id]
            action_rows.append(
                {
                    "action_type": "ApproveNarrative",
                    "actor": narrative.get("reviewed_by") or "human:reviewer",
                    "actor_role": "approver",
                    "input": {
                        "narrative_id": narrative.get("narrative_id"),
                        "reasoning_id": reasoning_id,
                    },
                    "output_object_id": assessment_id,
                    "status": "recorded",
                    "reason": narrative.get("review_reason", ""),
                    "run_id": run_id,
                    "created_at": narrative.get("reviewed_at") or _now(),
                }
            )

        trade = record.get("trade")
        enriched = {
            **record,
            "reasoning_id": reasoning_id,
            "event_type": event_type,
            "event": {
                **event,
                "filing_id": event_filing,
                "filing_sha256": (
                    filing_sha256(code, period) if event_filing else None
                ),
            },
            "framework": {**dict(record.get("framework") or {}), **lineage},
            "lineage": {
                **lineage,
                "complete": lineage_complete(lineage),
            },
            "decision_known_at": as_of,
            "outcome_known_at": (
                trade.get("exit_day") if trade and trade.get("executed") else None
            ),
        }
        enriched_reasoning.append(enriched)
        if trade and trade.get("executed"):
            trade_id = ontology_ids.trade_id(
                code, as_of, event_type, period, version=version
            )
            entry_day = str(trade.get("entry_day"))
            exit_day = str(trade.get("exit_day"))
            trade_properties = {
                "event_type": event_type,
                "period": period,
                "as_of": as_of,
                "assessment_id": assessment_id,
                "event_id": event_obj_id,
                "security_id": SECURITY_ID,
                "direction": trade.get("direction", "long"),
                "entry_day": entry_day,
                "entry_price": trade.get("entry_price"),
                "exit_day": exit_day,
                "exit_price": trade.get("exit_price"),
                "exit_reason": trade.get("exit_reason"),
                "holding_days": trade.get("holding_days"),
                "position_value": trade.get("position_value"),
                "trade_return": trade.get("trade_return"),
                "pnl": trade.get("pnl"),
                "equity_before": trade.get("equity_before"),
                "equity_after": trade.get("equity_after"),
                "cost": trade.get("cost"),
                "price_basis": "adjusted",
                "postmortem": record.get("postmortem"),
                "reasoning_id": reasoning_id,
                "run_id": run_id,
            }
            trade_object = _object(
                trade_id,
                "TradeRecord",
                f"{code} trade {as_of} {event_type} {period}",
                trade_properties,
                valid_from=entry_day,
                known_at=exit_day,
                version=version,
                supersedes_id=previous_ids.get("trade"),
            )
            objects.append(trade_object)
            typed["trade"].append(trade_object)
            links.extend(
                [
                    _link(
                        trade_id,
                        "EXECUTES",
                        assessment_id,
                        valid_from=entry_day,
                        known_at=exit_day,
                    ),
                    _link(
                        trade_id,
                        "TRADES_SECURITY",
                        SECURITY_ID,
                        valid_from=entry_day,
                        known_at=exit_day,
                    ),
                ]
            )
            action_rows.append(
                {
                    "action_type": "ExecuteTrade",
                    "actor": "system:replay-archive",
                    "actor_role": "system",
                    "input": {
                        "assessment_id": assessment_id,
                        "entry_day": entry_day,
                        "exit_day": exit_day,
                    },
                    "output_object_id": trade_id,
                    "status": "recorded",
                    "reason": trade.get("exit_reason", ""),
                    "run_id": run_id,
                    "created_at": _now(),
                }
            )

    parity = validate_replay_archive(
        objects, links, external_types=external_types
    )
    destination = destination_root / run_id
    if destination.exists():
        suffix = 2
        while (destination_root / f"{run_id}_r{suffix}").exists():
            suffix += 1
        destination = destination_root / f"{run_id}_r{suffix}"
    destination.mkdir(parents=True, exist_ok=True)

    entries = [
        ("objects.jsonl", objects, lambda row: row["object_id"]),
        ("links.jsonl", links, lambda row: (
            row["from_object_id"], row["link_type"], row["to_object_id"]
        )),
        ("events.jsonl", typed["event"], lambda row: row["object_id"]),
        ("frameworks.jsonl", typed["framework"], lambda row: row["object_id"]),
        ("consensuses.jsonl", typed["consensus"], lambda row: row["object_id"]),
        ("assessments.jsonl", typed["assessment"], lambda row: row["object_id"]),
        ("trades.jsonl", typed["trade"], lambda row: row["object_id"]),
        (
            "narratives.jsonl",
            list(approved_narratives.values()),
            lambda row: row.get("narrative_id", ""),
        ),
        (
            "external_objects.jsonl",
            list(external_objects.values()),
            lambda row: row["object_id"],
        ),
        (
            "action_log.jsonl",
            action_rows,
            lambda row: (
                row.get("created_at", ""),
                row.get("action_type", ""),
                row.get("output_object_id", ""),
            ),
        ),
    ]
    files: dict[str, int] = {}
    for name, rows, key in entries:
        files[name] = _write_jsonl(destination / name, rows, key)
    files["reasoning.jsonl"] = _write_jsonl(
        destination / "reasoning.jsonl",
        enriched_reasoning,
        lambda row: (
            row.get("as_of", ""),
            row.get("event_type", ""),
            row.get("event", {}).get("period", ""),
        ),
    )
    as_of_values = sorted(
        {
            str(record.get("as_of"))
            for record in reasoning
            if record.get("as_of")
        }
    )
    counts_by_type: dict[str, int] = defaultdict(int)
    counts_by_link: dict[str, int] = defaultdict(int)
    for row in objects:
        counts_by_type[row["object_type"]] += 1
    for row in links:
        counts_by_link[row["link_type"]] += 1
    versions = [int(row.get("version") or 1) for row in objects]
    lineage_stats = {
        "frameworks_with_source_filing": sum(
            1
            for row in typed["framework"]
            if row["properties"].get("source_filing_id")
        ),
        "frameworks_complete": sum(
            1
            for row in typed["framework"]
            if lineage_complete(row["properties"])
        ),
        "events_with_filing": sum(
            1 for row in typed["event"] if row["properties"].get("filing_id")
        ),
        "derived_fact_links": counts_by_link.get("DERIVED_FROM", 0),
        "evidenced_by_links": counts_by_link.get("EVIDENCED_BY", 0),
        "external_objects": len(external_objects),
    }
    manifest = {
        "company": code,
        "run_id": run_id,
        "archive_dir": str(destination),
        "event_type": summary.get("event_type"),
        "source_run": str(source),
        "generated_at": _now(),
        "replay_schema_version": REPLAY_SCHEMA_VERSION,
        "core_schema_version": CORE_SCHEMA_VERSION,
        "as_of_min": as_of_values[0] if as_of_values else None,
        "as_of_max": as_of_values[-1] if as_of_values else None,
        "versions": {
            "min": min(versions) if versions else None,
            "max": max(versions) if versions else None,
            "superseded_objects": sum(
                1 for row in objects if row.get("supersedes_id")
            ),
        },
        "counts": {
            "objects": len(objects),
            "links": len(links),
            "reasoning": len(enriched_reasoning),
            "narratives": len(approved_narratives),
            "narratives_skipped_draft": draft_narratives,
            "actions": len(action_rows),
            "objects_by_type": dict(sorted(counts_by_type.items())),
            "links_by_type": dict(sorted(counts_by_link.items())),
        },
        "lineage": lineage_stats,
        "files": files,
        "parity": parity,
        "notes": [
            "Replay extension; the core ontology schema seeds the four replay types.",
            "Company, security, filing and fact objects stay in the core bundle; the archive references them and records them in external_objects.jsonl.",
            "Framework/consensus snapshots derive from exact core fact IDs; events point at their evidence filing.",
            "Assessment known_at is the event day; TradeRecord known_at is the exit day.",
            "Reasoning records are stored as a separate JSONL and referenced by reasoning_id.",
            "Only human-approved narratives are archived; draft narratives stay in the replay run directory.",
            "Re-archiving the same event produces a new version with supersedes_version and a unique archive directory.",
        ],
    }
    (destination / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return {
        "run_dir": str(destination),
        "manifest": str(destination / "manifest.json"),
        "counts": manifest["counts"],
        "parity": parity,
    }


def validate_replay_archive(
    objects: Iterable[dict[str, Any]],
    links: Iterable[dict[str, Any]],
    *,
    external_types: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Validate object types, IDs, link types and endpoints.

    ``external_types`` lists core-bundle objects (company, security, filing,
    fact) that the archive references but deliberately does not copy.
    """
    checks: list[dict[str, Any]] = []
    objects = list(objects)
    links = list(links)
    external_types = external_types or {}

    unknown_types = sorted(
        {row["object_type"] for row in objects if row["object_type"] not in OBJECT_TYPES}
    )
    checks.append(
        {
            "name": "object_types_known",
            "passed": not unknown_types,
            "actual": unknown_types,
        }
    )
    bad_prefixes = []
    for row in objects:
        prefix = OBJECT_TYPES.get(row["object_type"], {}).get("id_prefix")
        if prefix and not row["object_id"].startswith(prefix + ":"):
            bad_prefixes.append(row["object_id"])
    checks.append(
        {
            "name": "object_id_prefixes",
            "passed": not bad_prefixes,
            "actual": bad_prefixes[:10],
        }
    )
    unknown_links = sorted(
        {row["link_type"] for row in links if row["link_type"] not in LINK_TYPES}
    )
    checks.append(
        {
            "name": "link_types_known",
            "passed": not unknown_links,
            "actual": unknown_links,
        }
    )
    by_id = {row["object_id"]: row for row in objects}
    bad_endpoints = []
    for row in links:
        allowed = LINK_ENDPOINTS.get(row["link_type"])
        if not allowed:
            continue
        from_types, to_types = allowed
        source = by_id.get(row["from_object_id"])
        target = by_id.get(row["to_object_id"])
        source_type = (
            source["object_type"]
            if source is not None
            else external_types.get(row["from_object_id"])
        )
        target_type = (
            target["object_type"]
            if target is not None
            else external_types.get(row["to_object_id"])
        )
        missing = [
            object_id
            for object_id, object_type in (
                (row["from_object_id"], source_type),
                (row["to_object_id"], target_type),
            )
            if object_type is None
        ]
        if missing:
            bad_endpoints.append({"link": row["link_type"], "missing": missing})
            continue
        if source_type not in from_types:
            bad_endpoints.append(
                {"link": row["link_type"], "from_type": source_type}
            )
        if to_types and target_type not in to_types:
            bad_endpoints.append(
                {"link": row["link_type"], "to_type": target_type}
            )
    checks.append(
        {
            "name": "link_endpoints",
            "passed": not bad_endpoints,
            "actual": bad_endpoints[:10],
        }
    )
    unknown_external_types = sorted(
        {value for value in external_types.values() if value not in OBJECT_TYPES}
    )
    checks.append(
        {
            "name": "external_object_types_known",
            "passed": not unknown_external_types,
            "actual": unknown_external_types,
        }
    )
    overlap = sorted(set(by_id) & set(external_types))
    checks.append(
        {
            "name": "external_objects_not_duplicated",
            "passed": not overlap,
            "actual": overlap[:10],
        }
    )
    return {
        "passed": all(check["passed"] for check in checks),
        "checks": checks,
    }


class ReplayStore:
    """Read-only store over one or more archived replay runs."""

    def __init__(
        self,
        objects: list[dict[str, Any]],
        links: list[dict[str, Any]],
        reasoning: dict[str, dict[str, Any]],
        narratives: dict[str, dict[str, Any]] | None = None,
        external: dict[str, dict[str, Any]] | None = None,
        actions: list[dict[str, Any]] | None = None,
    ) -> None:
        self.objects = objects
        self.links = links
        self.reasoning = reasoning
        self.narratives = narratives or {}
        self.external = external or {}
        self.actions = actions or []
        self._reindex()

    @staticmethod
    def _logical_id(object_id: str) -> str:
        match = _VERSIONED_ID.match(object_id)
        return match.group("base") if match else object_id

    def _reindex(self) -> None:
        self.object_versions: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in self.objects:
            self.object_versions[row["object_id"]].append(row)
        self.object_by_id = {
            object_id: max(rows, key=lambda row: row["version"])
            for object_id, rows in self.object_versions.items()
        }
        # Version chains share a logical key; current views use the highest
        # version so a re-archive does not duplicate timeline rows.
        self.latest_by_logical: dict[str, dict[str, Any]] = {}
        for row in self.objects:
            key = self._logical_id(row["object_id"])
            existing = self.latest_by_logical.get(key)
            if existing is None or row["version"] > existing["version"]:
                self.latest_by_logical[key] = row
        self.typed: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in self.latest_by_logical.values():
            self.typed[row["object_type"]].append(row)
        self.links_by_from: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.links_unique: dict[tuple[str, str, str], dict[str, Any]] = {}
        for row in self.links:
            self.links_by_from[row["from_object_id"]].append(row)
            key = (
                row["from_object_id"],
                row["link_type"],
                row["to_object_id"],
            )
            self.links_unique[key] = row

    @classmethod
    def from_dir(cls, path: str | Path | None = None) -> "ReplayStore":
        root = Path(path) if path else DATA_DIR / "ontology" / "002594" / "replay"
        if (root / "objects.jsonl").exists():
            run_dirs = [root]
        else:
            run_dirs = sorted(
                file.parent for file in root.glob("*/objects.jsonl")
            )
        objects: list[dict[str, Any]] = []
        links: list[dict[str, Any]] = []
        reasoning: dict[str, dict[str, Any]] = {}
        reasoning_logical: dict[tuple[str, str, str], str] = {}
        narratives: dict[str, dict[str, Any]] = {}
        external: dict[str, dict[str, Any]] = {}
        actions: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        for run_dir in run_dirs:
            objects.extend(_read_jsonl(run_dir / "objects.jsonl"))
            links.extend(_read_jsonl(run_dir / "links.jsonl"))
            for record in _read_jsonl(run_dir / "external_objects.jsonl"):
                object_id = record.get("object_id")
                if object_id:
                    external[object_id] = record
            for record in _read_jsonl(run_dir / "action_log.jsonl"):
                key = (
                    str(record.get("action_type")),
                    str(record.get("output_object_id")),
                    str(record.get("created_at")),
                    str(record.get("run_id")),
                )
                actions[key] = record
            for record in _read_jsonl(run_dir / "reasoning.jsonl"):
                reasoning_id = record.get("reasoning_id")
                if not reasoning_id:
                    continue
                logical_key = (
                    str(record.get("as_of")),
                    str(record.get("event_type")),
                    str(record.get("event", {}).get("period")),
                )
                previous_id = reasoning_logical.get(logical_key)
                if previous_id and previous_id != reasoning_id:
                    reasoning.pop(previous_id, None)
                reasoning[reasoning_id] = record
                reasoning_logical[logical_key] = reasoning_id
            for record in _read_jsonl(run_dir / "narratives.jsonl"):
                reasoning_id = record.get("reasoning_id")
                if reasoning_id:
                    narratives[reasoning_id] = record
        # Company/Security stubs from older archives yield to the core
        # references recorded in external_objects.jsonl.
        objects = [
            row
            for row in objects
            if not (
                row.get("object_type") in ("Company", "Security")
                and row.get("object_id") in external
            )
        ]
        return cls(
            objects,
            links,
            reasoning,
            narratives,
            external=external,
            actions=list(actions.values()),
        )

    def as_of(self, known_at: str | None = None) -> dict[str, dict[str, Any]]:
        if known_at is None:
            return dict(self.latest_by_logical)
        cutoff = _ts(known_at)
        current: dict[str, dict[str, Any]] = {}
        for row in self.objects:
            if _ts(row.get("known_at")) > cutoff:
                continue
            key = self._logical_id(row["object_id"])
            existing = current.get(key)
            if existing is None or row["version"] > existing["version"]:
                current[key] = row
        return current

    def get(self, object_id: str) -> dict[str, Any] | None:
        return self.object_by_id.get(object_id) or self.external.get(object_id)

    def _link_target(self, object_id: str, link_type: str) -> dict[str, Any] | None:
        for link in self.links_by_from.get(object_id, []):
            if link["link_type"] == link_type:
                return self.object_by_id.get(link["to_object_id"])
        return None

    def timeline(
        self,
        *,
        as_of: str | None = None,
        event_type: str | None = None,
    ) -> list[dict[str, Any]]:
        current = self.as_of(as_of) if as_of else self.latest_by_logical
        rows: list[dict[str, Any]] = []
        for row in current.values():
            if row["object_type"] != "EventAssessment":
                continue
            object_id = row["object_id"]
            properties = row["properties"]
            if event_type and properties.get("event_type") != event_type:
                continue
            event = current.get(properties.get("event_id"))
            trade = None
            # Find the trade that executes this assessment and is known by as_of.
            for candidate in current.values():
                if candidate["object_type"] != "TradeRecord":
                    continue
                if candidate["properties"].get("assessment_id") != object_id:
                    continue
                trade = candidate
                break
            reasoning = self.reasoning.get(properties.get("reasoning_id"))
            rows.append(
                {
                    "as_of": properties.get("as_of"),
                    "event_type": properties.get("event_type"),
                    "period": properties.get("period"),
                    "event": event["properties"] if event else None,
                    "assessment": properties.get("assessment"),
                    "decision": properties.get("decision"),
                    "trade": trade["properties"] if trade else None,
                    "reasoning_id": properties.get("reasoning_id"),
                    "reasoning": reasoning,
                    "narrative": self.narratives.get(properties.get("reasoning_id")),
                    "object_ids": {
                        "assessment": object_id,
                        "event": properties.get("event_id"),
                        "framework": properties.get("framework_id"),
                        "consensus": properties.get("consensus_id"),
                        "trade": trade["object_id"] if trade else None,
                    },
                }
            )
        return sorted(rows, key=lambda row: (row["as_of"], row["event_type"], row["period"]))

    def summary(self) -> dict[str, Any]:
        counts: dict[str, int] = defaultdict(int)
        for row in self.latest_by_logical.values():
            counts[row["object_type"]] += 1
        event_types: dict[str, int] = defaultdict(int)
        for row in self.typed.get("Event", []):
            event_types[row["properties"].get("event_type", "")] += 1
        dates = sorted(
            {
                row["properties"].get("as_of")
                for row in self.typed.get("EventAssessment", [])
                if row["properties"].get("as_of")
            }
        )
        action_types: dict[str, int] = defaultdict(int)
        for record in self.actions:
            action_types[str(record.get("action_type"))] += 1
        return {
            "objects": len(self.latest_by_logical),
            "object_versions": len(self.objects),
            "links": len(self.links_unique),
            "external_objects": len(self.external),
            "objects_by_type": dict(sorted(counts.items())),
            "events_by_type": dict(sorted(event_types.items())),
            "as_of_min": dates[0] if dates else None,
            "as_of_max": dates[-1] if dates else None,
            "reasoning_records": len(self.reasoning),
            "narrative_records": len(self.narratives),
            "action_records": len(self.actions),
            "actions_by_type": dict(sorted(action_types.items())),
        }


def format_timeline(rows: list[dict[str, Any]], summary: dict[str, Any]) -> str:
    lines = [
        "# Replay Ontology Timeline",
        "",
        f"- Objects: {summary['objects']}"
        f"（versions {summary.get('object_versions')}，"
        f"external {summary.get('external_objects')}）；"
        f"links: {summary['links']}；reasoning: {summary['reasoning_records']}",
        f"- Actions: {summary.get('action_records', 0)} "
        f"{summary.get('actions_by_type', {})}",
        f"- Objects by type: {summary['objects_by_type']}",
        f"- Events by type: {summary['events_by_type']}",
        f"- as_of range: {summary['as_of_min']} .. {summary['as_of_max']}",
        "",
        "| as_of | event type | period | surprise | assessment | trade | return |",
        "|---|---|---|---:|---|---|---:|",
    ]
    for row in rows:
        event = row.get("event") or {}
        surprise = event.get("surprise")
        surprise_text = "n/a" if surprise is None else f"{surprise:+.1%}"
        trade = row.get("trade")
        trade_text = "yes" if trade else "no"
        return_text = (
            f"{trade['trade_return']:+.1%}"
            if trade and trade.get("trade_return") is not None
            else "n/a"
        )
        assessment = row.get("assessment") or {}
        lines.append(
            f"| {row['as_of']} | {row['event_type']} | {row['period']} | "
            f"{surprise_text} | {assessment.get('label', 'n/a')} | "
            f"{trade_text} | {return_text} |"
        )
    return "\n".join(lines)
