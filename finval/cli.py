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
