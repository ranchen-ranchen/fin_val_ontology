"""Assumption-compiler workflow: propose -> validate -> evaluate -> apply.

This is the human-in-the-loop boundary for Phase 1:

- ``propose`` calls an explicitly enabled LLM and writes a proposal file;
- ``validate`` runs schema, driver/unit/range and PDF citation checks;
- ``evaluate`` compares proposals with the current scenario baseline;
- ``apply`` writes audited ``UpdateAssumption`` actions, but only after an
  explicit ``--approve`` (human review).  It never publishes automatically.

Usage::

    python -m finval.agent.assumptions propose --company 002594 \
        --filing h1_2026 --pages 10-30 --out proposals.json \
        --allow-data-egress
    python -m finval.agent.assumptions validate --company 002594 \
        --file proposals.json
    python -m finval.agent.assumptions evaluate --company 002594 \
        --file proposals.json --scenario scenario:base:v1
    python -m finval.agent.assumptions apply --company 002594 \
        --file proposals.json --scenario scenario:base:v1 \
        --actor analyst:you --approve
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from finval.filings.catalog import load_catalog
from finval.llm.citations import CitationVerifier
from finval.llm.proposal import config_from_env, propose_assumptions
from finval.llm.validation import (
    load_proposal_file,
    validate_proposals,
    write_proposal_file,
)
from finval.paths import DATA_DIR, OUTPUT_DIR
from finval.serialization import to_jsonable


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")


def _batch_id(proposal_ids: list[str]) -> str:
    seed = "|".join(sorted(proposal_ids)) or _now()
    return "batch:" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]


def _print_json(payload: Any) -> None:
    print(
        json.dumps(
            to_jsonable(payload),
            ensure_ascii=False,
            indent=2,
            default=str,
            allow_nan=False,
        )
    )


def _write_json(path: str | Path, payload: Any) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(
        json.dumps(
            to_jsonable(payload),
            ensure_ascii=False,
            indent=2,
            default=str,
            allow_nan=False,
        )
        + "\n",
        encoding="utf-8",
    )


def _parse_pages(spec: str | None, page_count: int) -> list[int]:
    if not spec:
        return list(range(1, page_count + 1))
    pages: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start, end = part.split("-", 1)
            pages.update(range(int(start), int(end) + 1))
        else:
            pages.add(int(part))
    return sorted(page for page in pages if 1 <= page <= page_count)


def _filing_text(
    code: str,
    filing_id: str,
    *,
    pages: str | None = None,
    max_chars: int = 20000,
) -> dict[str, Any]:
    catalog = load_catalog(code)
    filing = (catalog.get("filings") or {}).get(filing_id)
    if filing is None:
        raise KeyError(f"unknown filing {filing_id!r}; see data/catalog/{code}_filings.json")
    import pymupdf

    with pymupdf.open(str(filing["path"])) as doc:
        page_count = doc.page_count
        selected = _parse_pages(pages, page_count)
        chunks = []
        for page in selected:
            chunks.append(f"[page {page}]\n{doc[page - 1].get_text('text')}")
            if sum(len(chunk) for chunk in chunks) >= max_chars:
                break
    text = "\n\n".join(chunks)
    if not text.strip():
        raise ValueError(
            f"no text extracted from {filing_id} pages {pages!r}; "
            "check --pages against the PDF page count"
        )
    truncated = len(text) > max_chars
    return {
        "text": text[:max_chars],
        "page_count": page_count,
        "selected_pages": selected[: len(chunks)],
        "truncated": truncated,
        "filing": filing,
    }


def cmd_propose(args: argparse.Namespace) -> int:
    code = str(args.company).zfill(6)
    extracted = _filing_text(
        code, args.filing, pages=args.pages, max_chars=args.max_chars
    )
    filing = extracted["filing"]

    from finval.model.forecast import load_scenario

    scenario_config = load_scenario(args.scenario)
    cfg = config_from_env()
    if args.model:
        cfg.model = args.model
    if args.temperature is not None:
        cfg.temperature = args.temperature
    if args.max_tokens is not None:
        cfg.max_tokens = args.max_tokens

    print(
        f"sending {len(extracted['text']):,} chars from {args.filing} "
        f"to {cfg.base_url} ({cfg.model})",
        file=sys.stderr,
    )
    proposals = propose_assumptions(
        company=code,
        period=filing["period"],
        extracted_text=extracted["text"],
        filing_id=args.filing,
        scenario_config=scenario_config,
        config=cfg,
        allow_data_egress=args.allow_data_egress,
        max_chars=args.max_chars,
    )
    out = (
        Path(args.out)
        if args.out
        else OUTPUT_DIR / code / "proposals" / f"{_run_id()}.json"
    )
    metadata = {
        "company": code,
        "scenario": args.scenario,
        "filing_id": args.filing,
        "filing_period": filing["period"],
        "model": cfg.model,
        "base_url": cfg.base_url,
        "generated_at": _now(),
        "source": "finval.agent.assumptions propose",
        "max_chars": args.max_chars,
        "truncated": extracted["truncated"],
        "pages": args.pages,
    }
    write_proposal_file(out, proposals, metadata=metadata)
    _print_json(
        {
            "out": str(out),
            "proposal_count": len(proposals),
            "filing_id": args.filing,
            "filing_period": filing["period"],
            "model": cfg.model,
            "truncated": extracted["truncated"],
        }
    )
    return 0


def _validate_file(args: argparse.Namespace) -> tuple[dict[str, Any], dict[str, Any]]:
    proposals, metadata = load_proposal_file(args.file)
    company = str(args.company or metadata.get("company") or "002594").zfill(6)
    verifier = None if args.skip_citations else CitationVerifier(company)
    report = validate_proposals(
        proposals,
        company=company,
        verify_citations=not args.skip_citations,
        verifier=verifier,
    )
    report["file"] = str(args.file)
    report["metadata"] = metadata
    return report, metadata


def cmd_validate(args: argparse.Namespace) -> int:
    report, _ = _validate_file(args)
    if args.out:
        _write_json(args.out, report)
    _print_json(report)
    return 0 if report["summary"]["rejected"] == 0 else 1


def cmd_evaluate(args: argparse.Namespace) -> int:
    report, _ = _validate_file(args)
    from finval.ontology.api import OntologyStore

    store = OntologyStore.from_dir(DATA_DIR / "ontology" / report["company"])
    scenario_rows = [
        row
        for row in store.typed["assumption"]
        if row["scenario_id"] == args.scenario
    ]
    baseline = {
        (row["metric_key"], row["period"]): row["value"] for row in scenario_rows
    }
    enriched: list[dict[str, Any]] = []
    deltas: list[float] = []
    for proposal in report["valid"]:
        base = baseline.get((proposal["metric_key"], proposal["period"]))
        delta = None if base is None else round(float(proposal["value"]) - float(base), 6)
        if delta is not None:
            deltas.append(abs(delta))
        enriched.append(
            {
                **proposal,
                "baseline_value": base,
                "delta": delta,
                "changed": base is None or abs(float(proposal["value"]) - float(base)) > 1e-9,
            }
        )
    summary = dict(report["summary"])
    summary.update(
        {
            "baseline_scenario": args.scenario,
            "baseline_assumptions": len(baseline),
            "changed": sum(1 for row in enriched if row["changed"]),
            "unchanged": sum(1 for row in enriched if not row["changed"]),
            "mean_abs_delta": (sum(deltas) / len(deltas)) if deltas else None,
        }
    )
    payload = {
        "company": report["company"],
        "file": report["file"],
        "metadata": report["metadata"],
        "summary": summary,
        "proposals": enriched,
        "rejected": report["rejected"],
    }
    if args.out:
        _write_json(args.out, payload)
    _print_json(payload)
    return 0 if report["summary"]["rejected"] == 0 else 1


def _latest_scenario(service: Any, name: str = "base") -> str:
    rows = [row for row in service.store.typed["scenario"] if row["name"] == name]
    if not rows:
        raise KeyError(f"no scenario named {name!r}")
    return max(
        rows,
        key=lambda row: (int(row.get("scenario_version") or 1), row["object_id"]),
    )["object_id"]


def cmd_apply(args: argparse.Namespace) -> int:
    if not args.dry_run and not args.approve:
        _print_json(
            {
                "error": "human approval required",
                "hint": "Review the validation report, then rerun with --approve.",
            }
        )
        return 2
    if not args.actor:
        raise ValueError("--actor is required")

    report, metadata = _validate_file(args)
    if report["summary"]["rejected"] and not args.allow_partial:
        _print_json(report)
        print(
            "refusing to apply: rejected proposals present; "
            "use --allow-partial only after reviewing them",
            file=sys.stderr,
        )
        return 1
    if not report["valid"]:
        _print_json({"applied": [], "summary": report["summary"]})
        return 1

    changes = [
        {
            "metric_key": proposal["metric_key"],
            "period": proposal["period"],
            "value": proposal["value"],
            "proposal_id": proposal["proposal_id"],
            "citations": proposal["citations"],
            "rationale": proposal["rationale"],
            "falsifier": proposal["falsifier"],
        }
        for proposal in report["valid"]
    ]
    batch_id = args.batch_id or _batch_id(
        [proposal["proposal_id"] for proposal in report["valid"]]
    )
    agent = {
        "agent_id": args.agent_id or "finval-assumptions",
        "model": metadata.get("model"),
        "prompt_version": metadata.get("prompt_version") or "phase1",
        "source_file": str(args.file),
        "generated_at": metadata.get("generated_at"),
    }
    agent = {key: value for key, value in agent.items() if value is not None}

    from finval.ontology.actions import ActionService

    company = report["company"] or str(args.company or "002594").zfill(6)
    service = ActionService.for_company(company, out_dir=args.out_actions)
    if any(
        action.get("action_type") == "UpdateAssumptions"
        and (action.get("input") or {}).get("batch_id") == batch_id
        for action in service.action_log
    ):
        raise ValueError(
            f"batch {batch_id} has already been applied; "
            "pass a new --batch-id to override"
        )
    scenario_id = args.scenario or _latest_scenario(service)
    scenario = service.store.scenario_by_id.get(scenario_id)
    if scenario is None:
        raise KeyError(f"unknown scenario: {scenario_id}")
    if scenario.get("status") == "superseded":
        raise ValueError(
            f"scenario {scenario_id} is superseded; apply to the latest version"
        )
    drivers = scenario.get("drivers") or {}
    for proposal in report["valid"]:
        if proposal["period"] == "Q4_2026":
            section = drivers.get("q4_2026") or {}
        else:
            section = (drivers.get("years") or {}).get(
                proposal["period"][2:-1]
            ) or {}
        if proposal["driver"] not in section:
            raise ValueError(
                f"driver {proposal['driver']!r} is not present in {scenario_id} "
                f"{proposal['period']}; choose a compatible scenario"
            )
    if args.dry_run:
        _print_json(
            {
                "dry_run": True,
                "scenario_id": scenario_id,
                "batch_id": batch_id,
                "agent": agent,
                "would_apply": [
                    {
                        "proposal_id": row["proposal_id"],
                        "metric_key": row["metric_key"],
                        "period": row["period"],
                        "value": row["value"],
                        "unit": row["unit"],
                    }
                    for row in report["valid"]
                ],
                "summary": report["summary"],
            }
        )
        return 0

    result = service.update_assumptions_batch(
        scenario_id,
        changes,
        actor=args.actor,
        role=args.role,
        reason=(
            f"batch {batch_id}: apply {len(changes)} assumption proposals "
            f"from {args.file}"
        ),
        batch_id=batch_id,
        agent=agent,
    )
    current = result["new_scenario_id"]
    applied = [
        {
            "proposal_id": proposal["proposal_id"],
            "metric_key": proposal["metric_key"],
            "period": proposal["period"],
            "value": proposal["value"],
            "unit": proposal["unit"],
            "new_scenario_id": current,
            "batch_id": result["batch_id"],
            "impact": result["impact"],
        }
        for proposal in report["valid"]
    ]

    approval = None
    publication = None
    if args.approve_scenario or args.publish:
        if not args.approver:
            raise ValueError("--approver is required with --approve-scenario/--publish")
        approval = service.approve_scenario(
            current,
            actor=args.approver,
            role="approver",
            reason="approve scenario after reviewing assumption proposals",
            batch_id=batch_id,
            agent=agent,
        )
        if args.publish:
            publication = service.publish_scenario_valuation(
                current,
                actor=args.approver,
                role="approver",
                reason="publish valuation after approved assumption proposals",
                batch_id=batch_id,
                agent=agent,
            )

    _print_json(
        {
            "applied": applied,
            "summary": report["summary"],
            "batch_id": result["batch_id"],
            "change_count": result["change_count"],
            "assumption_count": result["assumption_count"],
            "final_scenario_id": current,
            "approval": approval,
            "publication": publication,
        }
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="finval-assumptions",
        description="Human-in-the-loop assumption compiler workflow.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    propose = sub.add_parser("propose", help="call the LLM and write proposals")
    propose.add_argument("--company", default="002594")
    propose.add_argument("--filing", required=True, help="filing doc_id, e.g. h1_2026")
    propose.add_argument("--pages", default=None, help="e.g. 10-30 or 10,12,14")
    propose.add_argument("--max-chars", type=int, default=20000)
    propose.add_argument("--scenario", default="base", choices=["base", "bear", "bull"])
    propose.add_argument("--out", default=None)
    propose.add_argument("--model", default=None)
    propose.add_argument("--temperature", type=float, default=None)
    propose.add_argument("--max-tokens", type=int, default=None)
    propose.add_argument(
        "--allow-data-egress",
        action="store_true",
        help="required to send public filing text to the external model",
    )
    propose.set_defaults(func=cmd_propose)

    validate = sub.add_parser("validate", help="schema, range and citation checks")
    validate.add_argument("--company", default=None)
    validate.add_argument("--file", required=True)
    validate.add_argument("--out", default=None)
    validate.add_argument("--skip-citations", action="store_true")
    validate.set_defaults(func=cmd_validate)

    evaluate = sub.add_parser("evaluate", help="compare proposals with a scenario baseline")
    evaluate.add_argument("--company", default=None)
    evaluate.add_argument("--file", required=True)
    evaluate.add_argument("--scenario", default="scenario:base:v1")
    evaluate.add_argument("--out", default=None)
    evaluate.add_argument("--skip-citations", action="store_true")
    evaluate.set_defaults(func=cmd_evaluate)

    apply = sub.add_parser("apply", help="apply approved proposals as audited actions")
    apply.add_argument("--company", default=None)
    apply.add_argument("--file", required=True)
    apply.add_argument("--scenario", default=None)
    apply.add_argument("--actor", required=True)
    apply.add_argument("--role", default="analyst", choices=["analyst", "approver"])
    apply.add_argument("--approve", action="store_true", help="confirm human review")
    apply.add_argument("--dry-run", action="store_true")
    apply.add_argument("--allow-partial", action="store_true")
    apply.add_argument("--skip-citations", action="store_true")
    apply.add_argument("--out-actions", default=None)
    apply.add_argument("--batch-id", default=None)
    apply.add_argument("--agent-id", default="finval-assumptions")
    apply.add_argument("--approve-scenario", action="store_true")
    apply.add_argument("--publish", action="store_true")
    apply.add_argument("--approver", default=None)
    apply.set_defaults(func=cmd_apply)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:  # noqa: BLE001 - agent CLI returns JSON errors
        print(
            json.dumps(
                {"error": f"{type(exc).__name__}: {exc}"},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
