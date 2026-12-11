"""Command-line entry point."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from finval import __version__


def _company(args: argparse.Namespace) -> str:
    return str(args.company).zfill(6)


def _print_json(payload) -> None:
    import json

    from finval.serialization import to_jsonable

    print(
        json.dumps(
            to_jsonable(payload),
            ensure_ascii=False,
            indent=2,
            default=str,
            allow_nan=False,
        )
    )


def cmd_fetch(args: argparse.Namespace) -> int:
    from finval.filings.catalog import fetch_company

    code = _company(args)
    catalog = fetch_company(code, offline=args.offline, force=args.force)
    rows = sorted(catalog["filings"].values(), key=lambda r: r["doc_id"])
    print(f"{code}: {len(rows)} filings cataloged")
    for row in rows:
        print(
            f"  {row['doc_id']:<22} {row['type']:<14} {row['period']:<10} "
            f"{row['bytes']:>10,} B  {Path(row['path']).name}"
        )
    return 0


def cmd_extract(args: argparse.Namespace) -> int:
    from finval.extract.run import extract_company

    code = _company(args)
    audit = extract_company(code)
    print(f"{code}: extracted {audit['fact_count']} facts, {audit['monthly_rows']} monthly rows")
    for filing in audit["filings"]:
        max_delta = max(
            abs(v["delta"]) for v in filing["identities"].values()
        )
        print(
            f"  {filing['doc_id']:<16} {filing['period']:<10} "
            f"identities max|delta|={max_delta:,.0f}  rows={filing['row_counts']}"
        )
    return 0


def cmd_catalog(args: argparse.Namespace) -> int:
    import json

    from finval.filings.catalog import load_catalog

    code = _company(args)
    catalog = load_catalog(code)
    print(json.dumps(catalog, ensure_ascii=False, indent=2))
    return 0



def cmd_validate(args: argparse.Namespace) -> int:
    import json

    from finval.paths import extracted_dir

    code = _company(args)
    path = extracted_dir(code) / "extract_audit.json"
    if not path.exists():
        raise FileNotFoundError(f"run extract first: {path}")
    audit = json.loads(path.read_text(encoding="utf-8"))
    max_delta = 0.0
    for filing in audit.get("filings", []):
        for check in filing.get("identities", {}).values():
            max_delta = max(max_delta, abs(check.get("delta", 0.0)))
    print(f"{code}: {audit.get('fact_count', 0)} facts; max identity |delta| = {max_delta:,.2f} 千元")
    if max_delta > 1.0:
        print("validation failed: identity delta above 1 千元")
        return 1
    print("validation ok")
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    from finval.analysis.diagnostics import build_diagnostics
    from finval.analysis.historical import metrics_table
    from finval.normalize.dataset import load_dataset

    code = _company(args)
    ds = load_dataset(code)
    m = metrics_table(ds)
    diagnostics = build_diagnostics(ds)
    if args.json:
        _print_json({"company": code, "metrics": m, "diagnostics": diagnostics})
        return 0
    cols = ["period", "revenue", "revenue_growth", "gross_margin", "operating_margin", "net_margin", "roic_ex_cash", "dio", "ccc", "ocf", "capex", "net_debt"]
    print(m[cols].to_string(index=False))
    print()
    for item in diagnostics:
        print(f"[{item['severity']}] {item['title']}")
    return 0


def cmd_forecast(args: argparse.Namespace) -> int:
    from finval.agent.overrides import load_override_file, resolve_overrides
    from finval.model.forecast import forecast_scenario, forecast_tables, load_scenario
    from finval.normalize.dataset import load_dataset

    code = _company(args)
    ds = load_dataset(code)
    overrides = load_override_file(args.overrides) if args.overrides else None
    config, applied = resolve_overrides(load_scenario(args.scenario), overrides)
    result = forecast_scenario(ds, args.scenario, config=config)
    tables = forecast_tables(result, ds)
    if args.json:
        _print_json(
            {
                "company": code,
                "scenario": result["scenario"],
                "label": result["label"],
                "overrides_applied": applied,
                "tables": tables,
            }
        )
        return 0
    print(f"scenario: {result['scenario']} ({result['label']})")
    cols = ["period", "revenue", "gross_margin", "operating_margin", "net_profit_parent", "free_cash_flow"]
    df = tables["is"][["period", "revenue", "gross_margin", "operating_margin", "net_profit_parent"]].copy()
    df["free_cash_flow"] = tables["cf"]["free_cash_flow"]
    print(df[cols].to_string(index=False))
    print()
    print("checks:")
    print(tables["checks"][["period", "balance_delta", "cash_flow_delta", "net_debt", "roic_ex_cash"]].to_string(index=False))
    return 0


def cmd_lagged(args: argparse.Namespace) -> int:
    from finval.report.build import build_lagged_report

    code = _company(args)
    out = build_lagged_report(code)
    print(f"run_id: {out['run_id']}")
    print(f"markdown: {out['markdown']}")
    print(f"html:     {out['html']}")
    return 0


def cmd_fetch_prices(args: argparse.Namespace) -> int:
    from finval.market.prices import fetch_prices

    code = _company(args)
    out = fetch_prices(code, start=args.start, end=args.end)
    print(f"{code}: {out['rows']} daily rows, {out['start']}..{out['end']}")
    print(f"  unadjusted: {out['unadjusted']}")
    print(f"  adjusted:   {out['adjusted']}")
    return 0


def cmd_fetch_index(args: argparse.Namespace) -> int:
    from finval.market.prices import fetch_index_prices

    out = fetch_index_prices(
        args.name, args.secid, start=args.start, end=args.end
    )
    print(f"{args.name}: {out['rows']} rows, {out['start']}..{out['end']}")
    print(f"  {out['path']}")
    return 0


def cmd_valuation(args: argparse.Namespace) -> int:
    code = _company(args)
    if args.json:
        from finval.analysis.valuation import build_valuation

        _print_json({"company": code, "valuation": build_valuation(code)})
        return 0
    from finval.report.build import build_valuation_report

    out = build_valuation_report(code)
    print(f"run_id: {out['run_id']}")
    print(f"markdown: {out['markdown']}")
    print(f"html:     {out['html']}")
    return 0


def cmd_valuation_history(args: argparse.Namespace) -> int:
    code = _company(args)
    if args.json:
        from finval.analysis.valuation_history import build_valuation_history

        _print_json(
            {"company": code, "valuation_history": build_valuation_history(code)}
        )
        return 0
    from finval.report.build import build_valuation_history_report

    out = build_valuation_history_report(code)
    print(f"run_id: {out['run_id']}")
    print(f"markdown: {out['markdown']}")
    print(f"html:     {out['html']}")
    return 0


def cmd_dashboard(args: argparse.Namespace) -> int:
    from finval.report.dashboard import build_dashboard

    code = _company(args)
    out = build_dashboard(code)
    print(f"run_id: {out['run_id']}")
    print(f"dashboard: {out['html']}")
    print(f"events: {out['events']}, semi-annual points: {out['semi']}")
    return 0


def cmd_implied_expectations(args: argparse.Namespace) -> int:
    from finval.analysis.implied_expectations import (
        build_implied_expectations,
        format_implied_expectations,
    )

    code = _company(args)
    result = build_implied_expectations(code)
    if args.json:
        _print_json(result)
    else:
        print(format_implied_expectations(result))
    return 0


def cmd_mvp_replay(args: argparse.Namespace) -> int:
    from finval.replay import run_mvp_replay

    code = _company(args)
    result = run_mvp_replay(
        code,
        start=args.start,
        end=args.end,
        out=args.out,
        persistence_months=args.persistence_months,
        exit_pe=args.exit_pe,
        min_surprise=args.min_surprise,
        max_ratio=args.max_ratio,
        position_pct=args.position_pct,
        beta_window=args.beta_window,
    )
    summary = result["summary"]["metrics"]
    print(f"run_dir: {result['run_dir']}")
    print(
        f"events: {summary['events']}  signals: {summary['signals']}  "
        f"trades: {summary['trades']}  hit_rate: {summary['hit_rate']}"
    )
    print(
        f"total_return: {summary['total_return']:.2%}  "
        f"benchmark: {summary['benchmark_return']:.2%}  "
        f"excess: {summary['excess_return']:.2%}"
    )
    return 0


def cmd_mvp_fundamental(args: argparse.Namespace) -> int:
    from finval.replay.fundamental_runner import run_fundamental_replay

    code = _company(args)
    result = run_fundamental_replay(
        code,
        args.type,
        start=args.start,
        end=args.end,
        out=args.out,
        exit_pe=args.exit_pe,
        min_surprise=args.min_surprise,
        max_ratio=args.max_ratio,
        position_pct=args.position_pct,
        beta_window=args.beta_window,
    )
    summary = result["summary"]["metrics"]
    print(f"run_dir: {result['run_dir']}")
    print(
        f"type: {args.type}  events: {summary['events']}  "
        f"signals: {summary['signals']}  trades: {summary['trades']}  "
        f"hit_rate: {summary['hit_rate']}"
    )
    print(
        f"total_return: {summary['total_return']:.2%}  "
        f"benchmark: {summary['benchmark_return']:.2%}  "
        f"excess: {summary['excess_return']:.2%}"
    )
    return 0


def cmd_mvp_archive(args: argparse.Namespace) -> int:
    from finval.ontology.replay import archive_replay

    result = archive_replay(args.run_dir, out_dir=args.out)
    counts = result["counts"]
    print(f"archive: {result['run_dir']}")
    print(
        f"objects: {counts['objects']}  links: {counts['links']}  "
        f"reasoning: {counts['reasoning']}  "
        f"parity: {'PASS' if result['parity']['passed'] else 'FAIL'}"
    )
    return 0 if result["parity"]["passed"] else 1


def cmd_mvp_timeline(args: argparse.Namespace) -> int:
    from finval.ontology.replay import ReplayStore, format_timeline
    from finval.paths import DATA_DIR

    code = _company(args)
    store = (
        ReplayStore.from_dir(args.store)
        if args.store
        else ReplayStore.from_dir(DATA_DIR / "ontology" / code / "replay")
    )
    rows = store.timeline(as_of=args.as_of, event_type=args.event_type)
    summary = store.summary()
    if args.json:
        _print_json({"summary": summary, "timeline": rows})
    else:
        print(format_timeline(rows, summary))
    return 0


def cmd_mvp_narrate(args: argparse.Namespace) -> int:
    from finval.replay.narrative import narrate_replay

    result = narrate_replay(
        args.run_dir,
        out=args.out,
        use_llm=args.llm,
        allow_data_egress=args.allow_data_egress,
    )
    if args.json:
        _print_json(result)
    else:
        print(f"narratives: {result['path']}")
        print(f"markdown:   {result['markdown']}")
        print(
            f"records: {result['records']}  drafted: {result['drafted']}  "
            f"approved retained: {result['skipped_approved']}  model: {result['model']}"
        )
    return 0


def cmd_mvp_narrative_review(args: argparse.Namespace) -> int:
    from finval.replay.narrative import review_narratives

    result = review_narratives(
        args.path,
        approve=args.approve,
        reviewer=args.reviewer,
        reason=args.reason,
    )
    if args.json:
        _print_json(result)
    else:
        print(
            f"narratives: {result['path']}  records: {result['records']}  "
            f"approved now: {result['approved']}  already approved: {result['already_approved']}"
        )
    return 0


def cmd_mvp_visualize(args: argparse.Namespace) -> int:
    from finval.replay.visualize import build_replay_visual

    result = build_replay_visual(args.run_dir, out=args.out)
    if args.json:
        _print_json(result)
    else:
        print(f"visual: {result['path']}")
        print(
            f"events: {result['events']}  trades: {result['trades']}  "
            f"bytes: {result['bytes']:,}"
        )
    return 0


def cmd_mvp_compare(args: argparse.Namespace) -> int:
    from finval.replay.compare import run_mvp_comparison

    code = _company(args)
    result = run_mvp_comparison(
        code,
        monthly_start=args.monthly_start,
        monthly_end=args.monthly_end,
        fundamental_start=args.fundamental_start,
        fundamental_end=args.fundamental_end,
        out=args.out,
        beta_window=args.beta_window,
    )
    print(f"run_dir: {result['run_dir']}")
    for row in result["rows"]:
        metrics = row["summary"]["metrics"]
        print(
            f"  {row['event_type']:<14} events={metrics['events']:>2}  "
            f"signals={metrics['signals']:>2}  trades={metrics['trades']:>2}  "
            f"total={metrics['total_return']:>7.2%}  "
            f"benchmark={metrics['benchmark_return']:>7.2%}"
        )
    return 0


def cmd_ontology_migrate(args: argparse.Namespace) -> int:
    from finval.ontology.migrate import migrate

    code = _company(args)
    out = migrate(code, out_dir=args.out)
    counts = out["counts"]
    print(f"run_dir: {out['run_dir']}")
    print(
        f"objects: {counts['objects']:,}  links: {counts['links']:,}  "
        f"metric definitions: {counts['metric_definitions']}"
    )
    print(f"parity: {'PASS' if out['parity_passed'] else 'FAIL'}")
    print(f"manifest: {out['manifest']}")
    return 0 if out["parity_passed"] else 1


def cmd_ontology_query(args: argparse.Namespace) -> int:
    import json

    from finval.ontology.api import OntologyStore
    from finval.paths import DATA_DIR

    code = _company(args)
    store = OntologyStore.from_dir(DATA_DIR / "ontology" / code)
    result = store.acceptance(args.question)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_ontology_serve(args: argparse.Namespace) -> int:
    from finval.ontology.serve import serve

    code = _company(args)
    serve(code, port=args.port, dashboard=args.dashboard)
    return 0


def cmd_ontology_dashboard(args: argparse.Namespace) -> int:
    from finval.ontology.dashboard import build_dashboard

    code = _company(args)
    out = build_dashboard(code, out=args.out)
    print(f"dashboard: {out['html']}")
    print(
        f"objects: {out['counts']['objects']:,}  links: {out['counts']['links']:,}  "
        f"assumptions: {out['counts']['assumptions']:,}  actions: {out['counts']['actions']}"
    )
    return 0


def cmd_ontology_action(args: argparse.Namespace) -> int:
    import json

    from finval.ontology.actions import ActionService

    code = _company(args)
    service = ActionService.for_company(code, out_dir=args.out)
    if args.demo:
        base_versions = [
            row for row in service.store.typed["scenario"] if row["name"] == "base"
        ]
        base_id = max(
            base_versions,
            key=lambda row: (int(row["scenario_version"]), row["object_id"]),
        )["object_id"]
        old = next(
            (
                row
                for row in service.store.typed["assumption"]
                if row["scenario_id"] == base_id
                and row["metric_key"] == "driver_auto_gross_margin"
                and row["period"] == "FY2027E"
            ),
            None,
        )
        target_margin = 22.5
        if old is not None and abs(float(old["value"]) - target_margin) < 1e-9:
            target_margin = 23.5
        old_text = f"{float(old['value']):.1f}%" if old is not None else "n/a"
        update = service.update_assumption(
            base_id,
            "driver_auto_gross_margin",
            "FY2027E",
            target_margin,
            actor="analyst:demo",
            reason=f"demo: 基准 FY2027 汽车毛利率 {old_text} → {target_margin:.1f}%",
            demo=True,
        )
        approval = service.approve_scenario(
            update["new_scenario_id"],
            actor="approver:demo",
            reason="demo: approve the updated draft scenario",
        )
        publication = service.publish_scenario_valuation(
            update["new_scenario_id"],
            actor="approver:demo",
            reason="demo: publish a valuation snapshot for the approved scenario",
        )
        result = {
            "update": {
                "new_scenario_id": update["new_scenario_id"],
                "assumption_count": update["assumption_count"],
                "impact": update["impact"],
            },
            "approval": approval,
            "publication": publication,
            "q5": service.store.acceptance("q5"),
        }
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 0
    if not all([args.scenario, args.metric, args.period, args.new_value, args.actor]):
        raise SystemExit(
            "either use --demo or provide --scenario --metric --period --new-value --actor"
        )
    result = service.update_assumption(
        args.scenario,
        args.metric,
        args.period,
        args.new_value,
        actor=args.actor,
        reason=args.reason or "",
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_research_status(args: argparse.Namespace) -> int:
    from finval.research.memory import SovereignMemory

    memory = SovereignMemory(_company(args), root=args.root)
    _print_json(memory.status())
    return 0


def cmd_research_record(args: argparse.Namespace) -> int:
    import json

    from finval.research.memory import SovereignMemory

    payload_text = (
        Path(args.file).read_text(encoding="utf-8")
        if args.file
        else args.payload
    )
    data = json.loads(payload_text)
    rows = data if isinstance(data, list) else [data]
    if args.role:
        for row in rows:
            if isinstance(row, dict):
                row.setdefault(
                    "producer_role",
                    {
                        "role_id": args.role,
                        "role_version": 1,
                        "perspective": args.perspective,
                    },
                )
    memory = SovereignMemory(_company(args), root=args.root)
    recorded = [
        memory.record_cmb(row, actor=args.actor or "cli:researcher")
        for row in rows
    ]
    _print_json({"recorded": len(recorded), "cmbs": recorded})
    return 0


def cmd_research_query(args: argparse.Namespace) -> int:
    from finval.research.memory import SovereignMemory

    memory = SovereignMemory(_company(args), root=args.root)
    statuses = tuple(args.status) if args.status else ("shared", "approved")
    rows = memory.federated_query(
        requester_role=args.requester_role,
        target_roles=args.target_role,
        statuses=statuses,
        topic=args.topic,
        driver=args.driver,
        as_of=args.as_of,
        max_results=args.max_results,
        purpose=args.purpose,
    )
    _print_json({"count": len(rows), "cmbs": rows})
    return 0


def cmd_research_promote(args: argparse.Namespace) -> int:
    from finval.research.memory import SovereignMemory
    from finval.research.promotion import PromotionGate

    memory = SovereignMemory(_company(args), root=args.root)
    gate = PromotionGate(memory, require_verification=args.require_verification)
    decision = gate.evaluate(
        args.cmb_id,
        target_tier=args.tier,
        actor=args.actor or "approver:cli",
        reason=args.reason or "",
        human_approval=args.approve,
    )
    _print_json(decision)
    return 0 if decision.get("decision") == "promoted" else 1


def cmd_research_conflict(args: argparse.Namespace) -> int:
    import json

    from finval.research.conflicts import ConflictRegistrar
    from finval.research.memory import SovereignMemory

    memory = SovereignMemory(_company(args), root=args.root)
    registrar = ConflictRegistrar(memory)
    if args.detect:
        _print_json({"candidates": registrar.detect(topic=args.topic)})
        return 0
    if not args.topic or not args.party or len(args.party) < 2:
        raise SystemExit("provide --topic and at least two --party, or use --detect")
    scenario_mapping = json.loads(args.scenario_map) if args.scenario_map else {}
    row = registrar.register(
        topic=args.topic,
        party_object_ids=args.party,
        actor=args.actor or "curator:cli",
        dimension=args.dimension,
        materiality=args.materiality,
        status=args.status,
        scenario_mapping=scenario_mapping,
        rationale=args.rationale or "",
        reviewer=args.reviewer or args.actor or "curator:cli",
    )
    _print_json(row)
    return 0


def cmd_research_run(args: argparse.Namespace) -> int:
    from finval.research.runtime import ResearchRuntime, load_brief

    brief = load_brief(args.brief)
    runtime = ResearchRuntime(
        _company(args),
        root=args.root,
        require_verification=args.require_verification,
    )
    result = runtime.run(
        brief,
        run_id=args.run_id,
        use_langgraph=not args.no_langgraph,
    )
    state = result["state"]
    _print_json(
        {
            "run_id": result["run_id"],
            "status": result["status"],
            "engine": result["engine"],
            "next": result["next"],
            "checkpoint": result["checkpoint"],
            "cmbs": len(state.get("cmb_ids") or []),
            "conflicts": len(state.get("conflict_ids") or []),
            "candidate_conflicts": len(state.get("candidate_conflicts") or []),
            "errors": state.get("errors") or [],
        }
    )
    return 0


def cmd_research_resume(args: argparse.Namespace) -> int:
    import json

    from finval.research.runtime import ResearchRuntime

    decisions = None
    if args.decision_file:
        decisions = json.loads(Path(args.decision_file).read_text(encoding="utf-8"))
        if not isinstance(decisions, dict):
            raise ValueError("decision file must be a JSON object keyed by CMB id")
    runtime = ResearchRuntime(
        _company(args),
        root=args.root,
        require_verification=args.require_verification,
    )
    result = runtime.resume(
        args.run_id,
        decisions=decisions,
        approve_all=args.approve_all,
        reject_all=args.reject_all,
        tier=args.tier,
        actor=args.actor or "human:reviewer",
        reason=args.reason or "",
        use_langgraph=not args.no_langgraph,
    )
    state = result.get("state") or {}
    promotions = state.get("promotions") or []
    _print_json(
        {
            "run_id": result["run_id"],
            "status": result.get("status"),
            "engine": result.get("engine"),
            "already_completed": result.get("already_completed", False),
            "next": result.get("next"),
            "promoted": sum(
                1 for row in promotions if row.get("decision") == "promoted"
            ),
            "rejected": sum(
                1 for row in promotions if row.get("decision") == "rejected"
            ),
            "errors": state.get("errors") or [],
            "checkpoint": result.get("checkpoint"),
        }
    )
    return 0


def cmd_research_run_status(args: argparse.Namespace) -> int:
    from finval.research.runtime import ResearchRuntime

    runtime = ResearchRuntime(_company(args), root=args.root)
    _print_json(runtime.status(args.run_id))
    return 0


def cmd_research_runs(args: argparse.Namespace) -> int:
    from finval.research.runtime import ResearchRuntime

    runtime = ResearchRuntime(_company(args), root=args.root)
    _print_json({"runs": runtime.list_runs()})
    return 0


def cmd_research_views(args: argparse.Namespace) -> int:
    import json

    from finval.research.memory import SovereignMemory
    from finval.research.views import (
        GovernanceViewBuilder,
        historical_driver_observations,
    )

    memory = SovereignMemory(_company(args), root=args.root)
    builder = GovernanceViewBuilder(memory)
    views = [
        builder.conflict_index(as_of=args.as_of),
        builder.coverage(as_of=args.as_of),
    ]
    observations = None
    if args.observations:
        observations = json.loads(Path(args.observations).read_text(encoding="utf-8"))
    elif args.from_history:
        observations = historical_driver_observations(
            _company(args),
            driver=args.driver,
            response_driver=args.response_driver,
            response_metric=args.response_metric,
        )
    if observations is not None:
        views.append(
            builder.driver_conditional(
                driver=args.driver,
                observations=observations,
                condition={"op": args.op, "threshold": args.threshold},
                horizon=args.horizon,
                as_of=args.as_of,
                response_driver=args.response_driver,
            )
        )
    _print_json(
        {
            "views": [
                {
                    "object_id": row["object_id"],
                    "view_type": row["view_type"],
                    "view_key": row["view_key"],
                    "as_of": row["as_of"],
                    "sample_size": row["sample_size"],
                    "low_sample": row["low_sample"],
                }
                for row in views
            ]
        }
    )
    return 0


def cmd_research_archive(args: argparse.Namespace) -> int:
    from finval.research.archive import archive_research

    result = archive_research(
        _company(args),
        root=args.root,
        out_dir=args.out,
    )
    _print_json(result)
    return 0


def cmd_research_consumptions(args: argparse.Namespace) -> int:
    from finval.research.memory import SovereignMemory

    memory = SovereignMemory(_company(args), root=args.root)
    rows = memory.consumptions()
    if args.status:
        rows = [row for row in rows if row.get("status") == args.status]
    _print_json({"count": len(rows), "consumptions": rows})
    return 0


def cmd_research_source_add(args: argparse.Namespace) -> int:
    from finval.research.documents import DocumentStore

    store = DocumentStore(_company(args), root=args.root)
    row = store.add_path(
        args.file,
        doc_id=args.doc_id,
        source_type=args.source_type,
        publisher=args.publisher,
        published_at=args.published_at,
        url=args.url,
        canonical_url=args.canonical_url,
        independence_class=args.independence_class,
        quality_tier=args.quality_tier,
        license_flag=args.license_flag,
        author=args.author,
        parent_doc_id=args.parent_doc_id,
        root_source_id=args.root_source_id,
    )
    _print_json(row)
    return 0


def cmd_research_source_fetch(args: argparse.Namespace) -> int:
    from finval.research.documents import DocumentStore

    store = DocumentStore(_company(args), root=args.root)
    row = store.add_url(
        args.url,
        filename=args.filename,
        doc_id=args.doc_id,
        source_type=args.source_type,
        publisher=args.publisher,
        published_at=args.published_at,
        independence_class=args.independence_class,
        quality_tier=args.quality_tier,
        license_flag=args.license_flag,
        author=args.author,
    )
    _print_json(row)
    return 0


def cmd_research_source_list(args: argparse.Namespace) -> int:
    from finval.research.documents import DocumentStore

    store = DocumentStore(_company(args), root=args.root)
    rows = store.list()
    if args.source_type:
        rows = [row for row in rows if row.get("source_type") == args.source_type]
    if args.status:
        rows = [row for row in rows if row.get("status") == args.status]
    _print_json({"count": len(rows), "documents": rows})
    return 0


def cmd_research_promote_all(args: argparse.Namespace) -> int:
    from finval.research.memory import SovereignMemory
    from finval.research.promotion import PromotionGate

    memory = SovereignMemory(_company(args), root=args.root)
    gate = PromotionGate(memory, require_verification=args.require_verification)
    results = []
    for cmb in memory.current_cmbs():
        decision = gate.evaluate(
            cmb["object_id"],
            target_tier=args.tier,
            actor=args.actor or "approver:cli",
            reason=args.reason or "",
            human_approval=args.approve,
        )
        results.append(
            {
                "object_id": cmb["object_id"],
                "decision": decision.get("decision"),
                "status": decision.get("status"),
                "errors": decision.get("errors") or [],
            }
        )
    _print_json(
        {
            "count": len(results),
            "promoted": sum(1 for row in results if row["decision"] == "promoted"),
            "rejected": sum(1 for row in results if row["decision"] == "rejected"),
            "results": results,
        }
    )
    return 0


def cmd_research_seed(args: argparse.Namespace) -> int:
    from finval.research.memory import SovereignMemory
    from finval.research.seed import load_seed, seed_cmbs

    code = _company(args)
    memory = SovereignMemory(code, root=args.root)
    data = load_seed(args.file, company=code)
    results = seed_cmbs(memory, data, actor=args.actor or "curator:seed")
    _print_json(
        {
            "count": len(results),
            "recorded": sum(1 for row in results if row["status"] == "recorded"),
            "errors": sum(1 for row in results if row["status"] == "error"),
            "results": results,
        }
    )
    return 0


def cmd_research_source_plan(args: argparse.Namespace) -> int:
    from finval.research.source_plan import load_source_plan

    plan = load_source_plan(args.file, company=_company(args))
    _print_json(plan)
    return 0


def cmd_research_source_ingest(args: argparse.Namespace) -> int:
    from finval.research.documents import DocumentStore
    from finval.research.source_plan import load_source_plan

    plan = load_source_plan(args.file, company=_company(args))
    store = DocumentStore(_company(args), root=args.root)
    results = store.ingest_plan(plan, fetch=args.fetch)
    _print_json(
        {
            "plan": plan.get("path"),
            "count": len(results),
            "ingested": sum(1 for row in results if row["status"] == "ingested"),
            "pending": sum(
                1 for row in results if row["status"] not in {"ingested", "filing_catalog", "error"}
            ),
            "results": results,
        }
    )
    return 0


def cmd_research_backfill(args: argparse.Namespace) -> int:
    from finval.research.backfill import backfill, write_report
    from finval.research.documents import DocumentStore
    from finval.research.memory import SovereignMemory

    code = _company(args)
    memory = SovereignMemory(code, root=args.root)
    documents = DocumentStore(code, root=args.documents_root or args.root)
    payload = backfill(memory, documents=documents, actor=args.actor or "auditor:backfill")
    if args.out:
        payload["report_paths"] = write_report(payload, args.out)
    _print_json(payload)
    return 0


def cmd_research_verify(args: argparse.Namespace) -> int:
    from finval.research.documents import DocumentStore
    from finval.research.memory import SovereignMemory
    from finval.research.verification import verify_all, verify_cmb

    code = _company(args)
    memory = SovereignMemory(code, root=args.root)
    documents = DocumentStore(code, root=args.documents_root or args.root)
    if args.cmb_id:
        cmb = memory.get_cmb(args.cmb_id)
        if cmb is None:
            raise KeyError(f"unknown CMB: {args.cmb_id}")
        result = verify_cmb(
            memory,
            cmb,
            documents=documents,
            actor=args.actor or "auditor:cli",
        )
        _print_json(result)
        return 0
    results = verify_all(
        memory,
        documents=documents,
        actor=args.actor or "auditor:cli",
    )
    _print_json({"count": len(results), "results": results})
    return 0


def cmd_research_evaluate(args: argparse.Namespace) -> int:
    from finval.research.evaluation import evaluate_memory, write_report
    from finval.research.memory import SovereignMemory

    memory = SovereignMemory(_company(args), root=args.root)
    metrics = evaluate_memory(memory)
    if args.out:
        metrics["report_paths"] = write_report(metrics, args.out)
    _print_json(metrics)
    return 0


def cmd_review_run(args: argparse.Namespace) -> int:
    from finval.review.dashboard import build_review_dashboard
    from finval.review.engine import run_review

    result = run_review(
        _company(args),
        events_path=args.events,
        research_root=args.root,
        out_dir=args.out,
    )
    dashboard = build_review_dashboard(
        result["out_dir"],
        out=args.dashboard_out,
    )
    _print_json({**result, "dashboard": dashboard})
    return 0


def cmd_review_promote(args: argparse.Namespace) -> int:
    from pathlib import Path

    from finval.review.promotion import promote_card

    if args.review_dir:
        review_dir = Path(args.review_dir)
    elif args.root:
        candidate = Path(args.root) / "review"
        review_dir = candidate if candidate.exists() else Path(args.root)
    else:
        review_dir = Path("data") / "research" / _company(args) / "review"
    result = promote_card(
        review_dir,
        args.card_id,
        actor=args.actor or "human:reviewer",
        reason=args.reason or "",
        human_approval=bool(args.approve),
    )
    _print_json(result)
    return 0 if result.get("decision") == "approved" else 1


def cmd_research_dashboard(args: argparse.Namespace) -> int:
    from finval.research.dashboard import build_dashboard

    result = build_dashboard(
        _company(args),
        root=args.root,
        bundle_dir=args.bundle,
        out=args.out,
        pglite_path=args.pglite,
        valuation_dashboard=args.valuation_dashboard,
        ontology_dashboard=args.ontology_dashboard,
        replay_visual=args.replay,
        agent_trace=args.agent_trace,
        review_dashboard=args.review_dashboard,
    )
    _print_json(result)
    return 0


def cmd_research_invalidate_source(args: argparse.Namespace) -> int:
    from finval.research.lifecycle import invalidate_source
    from finval.research.memory import SovereignMemory

    memory = SovereignMemory(_company(args), root=args.root)
    result = invalidate_source(
        memory,
        args.source_id,
        actor=args.actor or "auditor:cli",
        reason=args.reason or "",
        target_status=args.target_status,
    )
    _print_json(result)
    return 0


def cmd_research_consume(args: argparse.Namespace) -> int:
    from finval.ontology.actions import ActionService
    from finval.ontology.api import OntologyStore
    from finval.paths import DATA_DIR
    from finval.research.consumption import AssumptionDeriver, latest_scenario_ids
    from finval.research.memory import SovereignMemory

    code = _company(args)
    memory = SovereignMemory(code, root=args.root)
    deriver = AssumptionDeriver(memory, as_of=args.as_of)
    scenarios = (
        ("bear", "base", "bull") if args.scenario == "all" else (args.scenario,)
    )
    derivation = deriver.derive(
        args.driver,
        condition_driver=args.condition_driver,
        period=args.period,
        scenarios=scenarios,
    )
    apply = args.apply or args.approve or args.publish
    if not apply:
        _print_json(derivation)
        return 0 if derivation.get("status") == "proposed" else 1
    bundle = Path(args.bundle) if args.bundle else DATA_DIR / "ontology" / code
    actions_out = (
        Path(args.actions_out) if args.actions_out else bundle / "actions"
    )
    store = OntologyStore.from_dir(bundle)
    service = ActionService(store=store, out_dir=actions_out)
    result = deriver.apply(
        derivation,
        service,
        scenario_ids=latest_scenario_ids(store),
        actor=args.actor or "analyst:research",
        reason=args.reason or "",
        approve=args.approve,
        publish=args.publish,
    )
    _print_json(
        {
            "driver": result["driver"],
            "condition_driver": result.get("condition_driver"),
            "period": result["period"],
            "applied": [
                {
                    "scenario": row["scenario"],
                    "previous_scenario_id": row["previous_scenario_id"],
                    "new_scenario_id": row["new_scenario_id"],
                    "assumption_id": row["assumption_id"],
                    "consumption_id": row["consumption_id"],
                    "approved": bool(row["approval"]),
                    "published": bool(row["publication"]),
                }
                for row in result["applied"]
            ],
        }
    )
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    from finval.report.build import build_report

    code = _company(args)
    out = build_report(code)
    print(f"run_id: {out['run_id']}")
    print(f"markdown: {out['markdown']}")
    print(f"html:     {out['html']}")
    print(f"excel:    {out['excel']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="finval",
        description="Auditable fundamentals analysis from official filings",
    )
    p.add_argument("--version", action="version", version=f"finval {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    fetch = sub.add_parser("fetch", help="download/catalog official filings")
    fetch.add_argument("--company", default="002594")
    fetch.add_argument("--offline", action="store_true", help="do not use network")
    fetch.add_argument("--force", action="store_true", help="re-download PDFs")
    fetch.set_defaults(func=cmd_fetch)

    catalog = sub.add_parser("catalog", help="print the local filing catalog")
    catalog.add_argument("--company", default="002594")
    catalog.set_defaults(func=cmd_catalog)

    prices = sub.add_parser("fetch-prices", help="download daily A-share price history")
    prices.add_argument("--company", default="002594")
    prices.add_argument("--start", default="2021-12-01")
    prices.add_argument("--end", default=None)
    prices.set_defaults(func=cmd_fetch_prices)

    index = sub.add_parser("fetch-index", help="download a benchmark index daily history")
    index.add_argument("--name", default="000300", help="output file stem, e.g. 000300")
    index.add_argument("--secid", default="1.000300", help="Eastmoney secid")
    index.add_argument("--start", default="2021-12-01")
    index.add_argument("--end", default=None)
    index.set_defaults(func=cmd_fetch_index)

    extract = sub.add_parser("extract", help="parse statements and monthly sales")
    extract.add_argument("--company", default="002594")
    extract.set_defaults(func=cmd_extract)

    validate = sub.add_parser("validate", help="check accounting identities")
    validate.add_argument("--company", default="002594")
    validate.set_defaults(func=cmd_validate)

    analyze = sub.add_parser("analyze", help="historical metrics and diagnostics")
    analyze.add_argument("--company", default="002594")
    analyze.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    analyze.set_defaults(func=cmd_analyze)

    forecast = sub.add_parser("forecast", help="run a three-statement scenario")
    forecast.add_argument("--company", default="002594")
    forecast.add_argument("--scenario", default="base", choices=["base", "bear", "bull"])
    forecast.add_argument(
        "--overrides",
        default=None,
        help="JSON/YAML file with nested scenario config or a flat driver list",
    )
    forecast.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    forecast.set_defaults(func=cmd_forecast)

    lagged = sub.add_parser("lagged", help="build the physical/contractual lag report")
    lagged.add_argument("--company", default="002594")
    lagged.set_defaults(func=cmd_lagged)

    valuation = sub.add_parser("valuation", help="build the multiples valuation report")
    valuation.add_argument("--company", default="002594")
    valuation.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    valuation.set_defaults(func=cmd_valuation)

    valuation_history = sub.add_parser(
        "valuation-history", help="build the semi-annual valuation / event study report"
    )
    valuation_history.add_argument("--company", default="002594")
    valuation_history.add_argument(
        "--json", action="store_true", help="emit machine-readable JSON"
    )
    valuation_history.set_defaults(func=cmd_valuation_history)

    implied = sub.add_parser(
        "implied-expectations",
        help="reverse-engineer conditional market-implied expectations",
    )
    implied.add_argument("--company", default="002594")
    implied.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    implied.set_defaults(func=cmd_implied_expectations)

    replay = sub.add_parser(
        "mvp-replay",
        help="replay monthly sales events with consensus checks and paper trades",
    )
    replay.add_argument("--company", default="002594")
    replay.add_argument("--start", default="2025-02", help="first event period (YYYY-MM)")
    replay.add_argument("--end", default="2026-10", help="last event period (YYYY-MM)")
    replay.add_argument("--out", default=None, help="output root (default: output/<code>/mvp)")
    replay.add_argument("--persistence-months", type=int, default=3)
    replay.add_argument("--exit-pe", type=float, default=12.0)
    replay.add_argument("--min-surprise", type=float, default=0.01)
    replay.add_argument("--max-ratio", type=float, default=0.70)
    replay.add_argument("--position-pct", type=float, default=0.10)
    replay.add_argument("--beta-window", type=int, default=120)
    replay.set_defaults(func=cmd_mvp_replay)

    fundamental = sub.add_parser(
        "mvp-fundamental",
        help="replay earnings or guidance events with paper trades",
    )
    fundamental.add_argument("--company", default="002594")
    fundamental.add_argument("--type", choices=["earnings", "guidance"], default="earnings")
    fundamental.add_argument("--start", default="2022-01")
    fundamental.add_argument("--end", default="2026-10")
    fundamental.add_argument("--out", default=None)
    fundamental.add_argument("--exit-pe", type=float, default=12.0)
    fundamental.add_argument("--min-surprise", type=float, default=0.01)
    fundamental.add_argument("--max-ratio", type=float, default=0.70)
    fundamental.add_argument("--position-pct", type=float, default=0.10)
    fundamental.add_argument("--beta-window", type=int, default=120)
    fundamental.set_defaults(func=cmd_mvp_fundamental)

    compare = sub.add_parser(
        "mvp-compare",
        help="compare monthly-sales, earnings and guidance event replays",
    )
    compare.add_argument("--company", default="002594")
    compare.add_argument("--monthly-start", default="2025-02")
    compare.add_argument("--monthly-end", default="2026-10")
    compare.add_argument("--fundamental-start", default="2022-01")
    compare.add_argument("--fundamental-end", default="2026-10")
    compare.add_argument("--out", default=None)
    compare.add_argument("--beta-window", type=int, default=120)
    compare.set_defaults(func=cmd_mvp_compare)

    visualize = sub.add_parser(
        "mvp-visualize",
        help="build a self-contained HTML view of one replay decision chain",
    )
    visualize.add_argument("--run-dir", required=True)
    visualize.add_argument(
        "--out",
        default=None,
        help="output HTML path (default: <run_dir>/replay_chain.html)",
    )
    visualize.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    visualize.set_defaults(func=cmd_mvp_visualize)

    archive = sub.add_parser(
        "mvp-archive",
        help="archive one replay run into the replay ontology extension",
    )
    archive.add_argument("--run-dir", required=True)
    archive.add_argument("--out", default=None, help="output root (default: data/ontology/<code>/replay)")
    archive.set_defaults(func=cmd_mvp_archive)

    timeline = sub.add_parser(
        "mvp-timeline",
        help="query archived replay snapshots at an as-of date",
    )
    timeline.add_argument("--company", default="002594")
    timeline.add_argument("--store", default=None, help="archive root (default: data/ontology/<code>/replay)")
    timeline.add_argument("--as-of", default=None, help="YYYY-MM-DD; omit for all known objects")
    timeline.add_argument("--event-type", default=None, choices=["monthly", "earnings", "guidance"])
    timeline.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    timeline.set_defaults(func=cmd_mvp_timeline)

    narrate = sub.add_parser(
        "mvp-narrate",
        help="generate draft narratives for a replay run (template by default)",
    )
    narrate.add_argument("--run-dir", required=True)
    narrate.add_argument("--out", default=None, help="narratives JSONL path")
    narrate.add_argument("--llm", action="store_true", help="use the gated LLM narrative path")
    narrate.add_argument(
        "--allow-data-egress",
        action="store_true",
        help="explicitly allow sending the reasoning record to the LLM",
    )
    narrate.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    narrate.set_defaults(func=cmd_mvp_narrate)

    review = sub.add_parser(
        "mvp-narrative-review",
        help="approve draft narratives after human review",
    )
    review.add_argument("--path", required=True, help="narratives.jsonl path")
    review.add_argument("--approve", action="store_true")
    review.add_argument("--reviewer", default="human:reviewer")
    review.add_argument("--reason", default="")
    review.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    review.set_defaults(func=cmd_mvp_narrative_review)

    dashboard = sub.add_parser(
        "dashboard", help="build the offline interactive valuation dashboard"
    )
    dashboard.add_argument("--company", default="002594")
    dashboard.set_defaults(func=cmd_dashboard)

    ontology = sub.add_parser(
        "ontology-migrate", help="export BYD objects/links/metrics for the ontology schema"
    )
    ontology.add_argument("--company", default="002594")
    ontology.add_argument("--out", default=None, help="output directory (default: data/ontology/<company>)")
    ontology.set_defaults(func=cmd_ontology_migrate)

    query = sub.add_parser(
        "ontology-query", help="answer the five acceptance questions from the ontology bundle"
    )
    query.add_argument("--company", default="002594")
    query.add_argument(
        "--question",
        default="all",
        choices=["all", "q1", "q2", "q3", "q4", "q5"],
    )
    query.set_defaults(func=cmd_ontology_query)

    dashboard = sub.add_parser(
        "ontology-dashboard", help="build a self-contained read-only ontology explorer"
    )
    dashboard.add_argument("--company", default="002594")
    dashboard.add_argument("--out", default=None, help="output HTML path")
    dashboard.set_defaults(func=cmd_ontology_dashboard)

    server = sub.add_parser(
        "ontology-serve", help="serve the read-only ontology JSON API on 127.0.0.1"
    )
    server.add_argument("--company", default="002594")
    server.add_argument("--port", type=int, default=8001)
    server.add_argument("--dashboard", default=None, help="optional dashboard HTML path")
    server.set_defaults(func=cmd_ontology_serve)

    action = sub.add_parser(
        "ontology-action", help="run an audited assumption/scenario/valuation action"
    )
    action.add_argument("--company", default="002594")
    action.add_argument("--out", default=None, help="action ledger directory")
    action.add_argument("--demo", action="store_true", help="run the documented demo action set")
    action.add_argument("--scenario", default=None)
    action.add_argument("--metric", default=None)
    action.add_argument("--period", default=None)
    action.add_argument("--new-value", type=float, default=None)
    action.add_argument("--actor", default=None)
    action.add_argument("--reason", default="")
    action.set_defaults(func=cmd_ontology_action)

    research_status = sub.add_parser(
        "research-status", help="show sovereign research memory counts"
    )
    research_status.add_argument("--company", default="002594")
    research_status.add_argument("--root", default=None)
    research_status.set_defaults(func=cmd_research_status)

    research_record = sub.add_parser(
        "research-record", help="record a CMB into a role-owned sovereign store"
    )
    research_record.add_argument("--company", default="002594")
    research_record.add_argument("--root", default=None)
    source_group = research_record.add_mutually_exclusive_group(required=True)
    source_group.add_argument("--file", default=None, help="JSON file with one CMB or an array")
    source_group.add_argument("--payload", default=None, help="inline JSON CMB or array")
    research_record.add_argument("--role", default=None, help="override producer role for convenience")
    research_record.add_argument("--perspective", default=None)
    research_record.add_argument("--actor", default=None)
    research_record.set_defaults(func=cmd_research_record)

    research_query = sub.add_parser(
        "research-query", help="read-only federated CMB query"
    )
    research_query.add_argument("--company", default="002594")
    research_query.add_argument("--root", default=None)
    research_query.add_argument("--requester-role", required=True)
    research_query.add_argument("--target-role", action="append", default=None)
    research_query.add_argument("--status", action="append", default=None)
    research_query.add_argument("--topic", default=None)
    research_query.add_argument("--driver", default=None)
    research_query.add_argument("--as-of", default=None)
    research_query.add_argument("--max-results", type=int, default=50)
    research_query.add_argument("--purpose", default="")
    research_query.set_defaults(func=cmd_research_query)

    research_promote = sub.add_parser(
        "research-promote", help="evaluate the promotion gate for one CMB"
    )
    research_promote.add_argument("--company", default="002594")
    research_promote.add_argument("--root", default=None)
    research_promote.add_argument("--cmb-id", required=True)
    research_promote.add_argument(
        "--tier", default="shared", choices=["shared", "approved"]
    )
    research_promote.add_argument("--actor", default=None)
    research_promote.add_argument("--reason", default="")
    research_promote.add_argument(
        "--approve", action="store_true", help="human approval override"
    )
    research_promote.add_argument(
        "--require-verification",
        action="store_true",
        help="require L1/L2/L3 verification before promotion",
    )
    research_promote.set_defaults(func=cmd_research_promote)

    research_promote_all = sub.add_parser(
        "research-promote-all", help="evaluate promotion for every current CMB"
    )
    research_promote_all.add_argument("--company", default="002594")
    research_promote_all.add_argument("--root", default=None)
    research_promote_all.add_argument(
        "--tier", default="shared", choices=["shared", "approved"]
    )
    research_promote_all.add_argument("--actor", default=None)
    research_promote_all.add_argument("--reason", default="")
    research_promote_all.add_argument("--approve", action="store_true")
    research_promote_all.add_argument(
        "--require-verification", action="store_true"
    )
    research_promote_all.set_defaults(func=cmd_research_promote_all)

    research_conflict = sub.add_parser(
        "research-conflict", help="register or detect explicit research conflicts"
    )
    research_conflict.add_argument("--company", default="002594")
    research_conflict.add_argument("--root", default=None)
    research_conflict.add_argument("--detect", action="store_true")
    research_conflict.add_argument("--topic", default=None)
    research_conflict.add_argument("--party", action="append", default=None)
    research_conflict.add_argument("--dimension", default="causal")
    research_conflict.add_argument("--materiality", default="medium")
    research_conflict.add_argument("--status", default="open")
    research_conflict.add_argument(
        "--scenario-map", default=None, help="JSON object for scenario-split mapping"
    )
    research_conflict.add_argument("--rationale", default="")
    research_conflict.add_argument("--reviewer", default=None)
    research_conflict.add_argument("--actor", default=None)
    research_conflict.set_defaults(func=cmd_research_conflict)

    research_run = sub.add_parser(
        "research-run", help="run independent persona research and pause before promotion"
    )
    research_run.add_argument("--company", default="002594")
    research_run.add_argument("--root", default=None)
    research_run.add_argument("--brief", required=True, help="JSON research brief")
    research_run.add_argument("--run-id", default=None)
    research_run.add_argument(
        "--no-langgraph",
        action="store_true",
        help="use the deterministic fallback engine",
    )
    research_run.add_argument(
        "--require-verification",
        action="store_true",
        help="require L1/L2/L3 verification before promotion",
    )
    research_run.set_defaults(func=cmd_research_run)

    research_resume = sub.add_parser(
        "research-resume", help="resume a paused research run with promotion decisions"
    )
    research_resume.add_argument("--company", default="002594")
    research_resume.add_argument("--root", default=None)
    research_resume.add_argument("--run-id", required=True)
    decision_group = research_resume.add_mutually_exclusive_group()
    decision_group.add_argument("--decision-file", default=None)
    decision_group.add_argument("--approve-all", action="store_true")
    decision_group.add_argument("--reject-all", action="store_true")
    research_resume.add_argument(
        "--tier", default="shared", choices=["shared", "approved"]
    )
    research_resume.add_argument("--actor", default=None)
    research_resume.add_argument("--reason", default="")
    research_resume.add_argument("--no-langgraph", action="store_true")
    research_resume.add_argument(
        "--require-verification",
        action="store_true",
        help="require L1/L2/L3 verification before promotion",
    )
    research_resume.set_defaults(func=cmd_research_resume)

    research_run_status = sub.add_parser(
        "research-run-status", help="show a research run state snapshot"
    )
    research_run_status.add_argument("--company", default="002594")
    research_run_status.add_argument("--root", default=None)
    research_run_status.add_argument("--run-id", required=True)
    research_run_status.set_defaults(func=cmd_research_run_status)

    research_runs = sub.add_parser(
        "research-runs", help="list research runs under the runtime root"
    )
    research_runs.add_argument("--company", default="002594")
    research_runs.add_argument("--root", default=None)
    research_runs.set_defaults(func=cmd_research_runs)

    research_views = sub.add_parser(
        "research-views", help="build governance views from shared/approved CMBs"
    )
    research_views.add_argument("--company", default="002594")
    research_views.add_argument("--root", default=None)
    research_views.add_argument("--as-of", default=None)
    research_views.add_argument(
        "--observations", default=None, help="JSON list of driver observations"
    )
    research_views.add_argument(
        "--from-history",
        action="store_true",
        help="build driver observations from the historical metrics table",
    )
    research_views.add_argument("--driver", default="driver_auto_gross_margin")
    research_views.add_argument(
        "--response-driver",
        default=None,
        help="registered driver represented by the response values",
    )
    research_views.add_argument(
        "--response-metric",
        default=None,
        help="optional cross-driver response column for --from-history",
    )
    research_views.add_argument("--op", default=">=", choices=[">=", ">", "<=", "<", "=="])
    research_views.add_argument("--threshold", type=float, default=15.0)
    research_views.add_argument("--horizon", default="1Y")
    research_views.set_defaults(func=cmd_research_views)

    research_archive = sub.add_parser(
        "research-archive", help="archive shared/approved research into the ontology bundle"
    )
    research_archive.add_argument("--company", default="002594")
    research_archive.add_argument("--root", default=None)
    research_archive.add_argument("--out", default=None)
    research_archive.set_defaults(func=cmd_research_archive)

    research_consume = sub.add_parser(
        "research-consume",
        help="derive conditional scenario assumptions from governance views",
    )
    research_consume.add_argument("--company", default="002594")
    research_consume.add_argument("--root", default=None)
    research_consume.add_argument("--bundle", default=None)
    research_consume.add_argument("--actions-out", default=None)
    research_consume.add_argument("--driver", default="driver_auto_gross_margin")
    research_consume.add_argument(
        "--condition-driver",
        default=None,
        help="driver used to select the driver_conditional view; defaults to --driver",
    )
    research_consume.add_argument(
        "--period", default="FY2027E", choices=["Q4_2026", "FY2027E", "FY2028E", "FY2029E", "FY2030E"]
    )
    research_consume.add_argument(
        "--scenario", default="all", choices=["all", "bear", "base", "bull"]
    )
    research_consume.add_argument("--as-of", default=None)
    research_consume.add_argument("--apply", action="store_true")
    research_consume.add_argument("--approve", action="store_true")
    research_consume.add_argument("--publish", action="store_true")
    research_consume.add_argument("--actor", default=None)
    research_consume.add_argument("--reason", default="")
    research_consume.set_defaults(func=cmd_research_consume)

    research_consumptions = sub.add_parser(
        "research-consumptions", help="list field-level research consumption records"
    )
    research_consumptions.add_argument("--company", default="002594")
    research_consumptions.add_argument("--root", default=None)
    research_consumptions.add_argument(
        "--status", default=None, choices=["draft", "accepted", "overridden", "rejected"]
    )
    research_consumptions.set_defaults(func=cmd_research_consumptions)

    source_add = sub.add_parser(
        "research-source-add", help="register a local document snapshot"
    )
    source_add.add_argument("--company", default="002594")
    source_add.add_argument("--root", default=None)
    source_add.add_argument("--file", required=True)
    source_add.add_argument("--doc-id", default=None)
    source_add.add_argument("--source-type", default="media")
    source_add.add_argument("--publisher", default=None)
    source_add.add_argument("--published-at", default=None)
    source_add.add_argument("--url", default=None)
    source_add.add_argument("--canonical-url", default=None)
    source_add.add_argument("--independence-class", default="derivative")
    source_add.add_argument("--quality-tier", default="B")
    source_add.add_argument("--license-flag", default="local_only")
    source_add.add_argument("--author", default=None)
    source_add.add_argument("--parent-doc-id", default=None)
    source_add.add_argument("--root-source-id", default=None)
    source_add.set_defaults(func=cmd_research_source_add)

    source_fetch = sub.add_parser(
        "research-source-fetch", help="download and register a document URL"
    )
    source_fetch.add_argument("--company", default="002594")
    source_fetch.add_argument("--root", default=None)
    source_fetch.add_argument("--url", required=True)
    source_fetch.add_argument("--filename", default=None)
    source_fetch.add_argument("--doc-id", default=None)
    source_fetch.add_argument("--source-type", default="media")
    source_fetch.add_argument("--publisher", default=None)
    source_fetch.add_argument("--published-at", default=None)
    source_fetch.add_argument("--independence-class", default="derivative")
    source_fetch.add_argument("--quality-tier", default="B")
    source_fetch.add_argument("--license-flag", default="local_only")
    source_fetch.add_argument("--author", default=None)
    source_fetch.set_defaults(func=cmd_research_source_fetch)

    source_list = sub.add_parser(
        "research-source-list", help="list registered document sources"
    )
    source_list.add_argument("--company", default="002594")
    source_list.add_argument("--root", default=None)
    source_list.add_argument("--source-type", default=None)
    source_list.add_argument(
        "--status", default=None, choices=["active", "retracted"]
    )
    source_list.set_defaults(func=cmd_research_source_list)

    seed = sub.add_parser(
        "research-seed", help="record curated real-quote CMB seeds"
    )
    seed.add_argument("--company", default="002594")
    seed.add_argument("--root", default=None)
    seed.add_argument("--file", default=None)
    seed.add_argument("--actor", default=None)
    seed.set_defaults(func=cmd_research_seed)

    source_plan = sub.add_parser(
        "research-source-plan", help="load and print a curated source plan"
    )
    source_plan.add_argument("--company", default="002594")
    source_plan.add_argument("--file", default=None)
    source_plan.set_defaults(func=cmd_research_source_plan)

    source_ingest = sub.add_parser(
        "research-source-ingest", help="ingest available entries from a source plan"
    )
    source_ingest.add_argument("--company", default="002594")
    source_ingest.add_argument("--root", default=None)
    source_ingest.add_argument("--file", default=None)
    source_ingest.add_argument(
        "--fetch", action="store_true", help="download entries that only have a URL"
    )
    source_ingest.set_defaults(func=cmd_research_source_ingest)

    verify = sub.add_parser(
        "research-verify", help="run L1/L2/L3 verification for one CMB or all"
    )
    verify.add_argument("--company", default="002594")
    verify.add_argument("--root", default=None)
    verify.add_argument("--documents-root", default=None)
    verify.add_argument("--cmb-id", default=None)
    verify.add_argument("--all", action="store_true")
    verify.add_argument("--actor", default=None)
    verify.set_defaults(func=cmd_research_verify)

    backfill = sub.add_parser(
        "research-backfill", help="run L1/L2/L3 verification for all current CMBs"
    )
    backfill.add_argument("--company", default="002594")
    backfill.add_argument("--root", default=None)
    backfill.add_argument("--documents-root", default=None)
    backfill.add_argument("--out", default=None)
    backfill.add_argument("--actor", default=None)
    backfill.set_defaults(func=cmd_research_backfill)

    research_evaluate = sub.add_parser(
        "research-evaluate", help="evaluate research memory metrics and write a report"
    )
    research_evaluate.add_argument("--company", default="002594")
    research_evaluate.add_argument("--root", default=None)
    research_evaluate.add_argument("--out", default=None, help="report output directory")
    research_evaluate.set_defaults(func=cmd_research_evaluate)

    research_dashboard = sub.add_parser(
        "research-dashboard",
        help="build the unified research / agent / valuation cockpit",
    )
    research_dashboard.add_argument("--company", default="002594")
    research_dashboard.add_argument("--root", default=None)
    research_dashboard.add_argument("--bundle", default=None)
    research_dashboard.add_argument("--out", default=None)
    research_dashboard.add_argument("--pglite", default=None)
    research_dashboard.add_argument("--valuation-dashboard", default=None)
    research_dashboard.add_argument("--ontology-dashboard", default=None)
    research_dashboard.add_argument("--replay", default=None)
    research_dashboard.add_argument("--agent-trace", default=None)
    research_dashboard.add_argument("--review-dashboard", default=None)
    research_dashboard.set_defaults(func=cmd_research_dashboard)

    review_run = sub.add_parser(
        "review-run",
        help="build conditional event-reaction distributions and logic-chain knowledge cards",
    )
    review_run.add_argument("--company", default="002594")
    review_run.add_argument("--events", default=None)
    review_run.add_argument("--root", default=None)
    review_run.add_argument("--out", default=None)
    review_run.add_argument("--dashboard-out", default=None)
    review_run.set_defaults(func=cmd_review_run)

    review_promote = sub.add_parser(
        "review-promote",
        help="approve a documented review knowledge card after human review",
    )
    review_promote.add_argument("--company", default="002594")
    review_promote.add_argument("--root", default=None)
    review_promote.add_argument("--review-dir", default=None)
    review_promote.add_argument("--card-id", required=True)
    review_promote.add_argument("--approve", action="store_true")
    review_promote.add_argument("--actor", default=None)
    review_promote.add_argument("--reason", default="")
    review_promote.set_defaults(func=cmd_review_promote)

    research_invalidate = sub.add_parser(
        "research-invalidate-source",
        help="propagate a source retraction to CMBs, views and consumption records",
    )
    research_invalidate.add_argument("--company", default="002594")
    research_invalidate.add_argument("--root", default=None)
    research_invalidate.add_argument("--source-id", required=True)
    research_invalidate.add_argument("--actor", default=None)
    research_invalidate.add_argument("--reason", default="")
    research_invalidate.add_argument(
        "--target-status",
        default="retracted",
        choices=["retracted", "superseded", "private", "disputed"],
    )
    research_invalidate.set_defaults(func=cmd_research_invalidate_source)

    report = sub.add_parser("report", help="build the Chinese report and exports")
    report.add_argument("--company", default="002594")
    report.set_defaults(func=cmd_report)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # noqa: BLE001 - CLI should show a clean error
        print(f"error: {exc}", file=sys.stderr)
        if getattr(args, "debug", False):
            raise
        return 1
