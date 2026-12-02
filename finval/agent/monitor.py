"""Read-only assumption monitor.

Compares the latest official data with the current scenario assumptions and
flags thresholds.  Triggered driver checks produce *candidate* proposals in
the Phase 1 proposal schema; they are mechanical starting points, not
recommendations, and still need human review and the normal validate/apply
pipeline.

Usage::

    python -m finval.agent.monitor check --company 002594 \
        --scenario scenario:base:v1 \
        --out output/002594/monitor.json \
        --proposals-out output/002594/monitor_proposals.json
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from finval.analysis.historical import metrics_table
from finval.config import load_company
from finval.filings.catalog import load_catalog
from finval.llm.citations import CitationVerifier
from finval.llm.validation import validate_proposals, write_proposal_file
from finval.normalize.dataset import CompanyData, load_dataset
from finval.ontology.api import OntologyStore
from finval.paths import DATA_DIR
from finval.serialization import to_jsonable


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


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


def _num(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _period_days(period: str) -> int:
    if period.startswith("FY"):
        return 365
    if period.startswith("H1_"):
        return 181
    if period.startswith("9M_"):
        return 273
    if period.startswith("Q1_"):
        return 91
    if period.startswith("Q3_"):
        return 91
    return 365


def _assumption(store: OntologyStore, scenario_id: str, metric_key: str, period: str) -> dict[str, Any] | None:
    for row in store.typed["assumption"]:
        if (
            row["scenario_id"] == scenario_id
            and row["metric_key"] == metric_key
            and row["period"] == period
        ):
            return row
    return None


def _fact_citation(ds: CompanyData, account_key: str, period: str) -> dict[str, Any] | None:
    rows = ds.facts[
        (ds.facts["fact_period"] == period)
        & (ds.facts["account_key"] == account_key)
        & (ds.facts["column_role"] == "current")
    ]
    if rows.empty:
        return None
    row = rows.iloc[0]
    page = _num(row.get("pdf_page"))
    quote = str(row.get("row_text") or "")
    if page is None or not quote:
        return None
    return {"filing_id": str(row["doc_id"]), "page": int(page), "quote": quote}


def _monthly_citation(code: str, month: str, needle: float) -> dict[str, Any] | None:
    try:
        year, month_number = month.split("-")
    except ValueError:
        return None
    filing_id = f"monthly_{year}_{month_number}"
    filing = (load_catalog(code).get("filings") or {}).get(filing_id)
    if not filing:
        return None
    import pymupdf

    with pymupdf.open(str(filing["path"])) as doc:
        text = doc[0].get_text("text")
    formatted = f"{needle:,.0f}"
    index = text.find(formatted)
    if index < 0:
        quote = str(filing.get("title") or "产销快报")
    else:
        quote = text[max(0, index - 120) : index + 120].strip()
    return {"filing_id": filing_id, "page": 1, "quote": quote}


def _page_quote(code: str, filing_id: str, page: int, needle: str) -> dict[str, Any] | None:
    filing = (load_catalog(code).get("filings") or {}).get(filing_id)
    if not filing:
        return None
    import pymupdf

    with pymupdf.open(str(filing["path"])) as doc:
        text = doc[page - 1].get_text("text")
    index = text.find(needle)
    if index < 0:
        return None
    return {
        "filing_id": filing_id,
        "page": page,
        "quote": text[max(0, index - 100) : index + 120].strip(),
    }


def _period_note_page(code: str, period: str, note_key: str) -> tuple[str, int] | None:
    cfg = load_company(code)
    for filing in cfg.get("filings", []):
        if filing.get("period") != period:
            continue
        pages = (filing.get("notes") or {}).get(note_key)
        if pages:
            return filing["doc_id"], int(pages[0])
    return None


def _check(
    *,
    key: str,
    label: str,
    actual: float | None,
    unit: str,
    delta_unit: str,
    assumption: dict[str, Any] | None,
    delta: float | None,
    threshold: float | None,
    triggered: bool,
    severity: str,
    sources: list[dict[str, Any]],
    notes: str,
    suggested_change: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "actual": actual,
        "unit": unit,
        "assumption": None if assumption is None else _num(assumption.get("value")),
        "assumption_metric_key": None if assumption is None else assumption.get("metric_key"),
        "assumption_period": None if assumption is None else assumption.get("period"),
        "assumption_unit": None if assumption is None else assumption.get("unit"),
        "delta": delta,
        "delta_unit": delta_unit,
        "threshold": threshold,
        "triggered": triggered,
        "severity": severity,
        "sources": [source for source in sources if source],
        "notes": notes,
        "suggested_change": suggested_change,
    }


def build_monitor_report(
    code: str = "002594",
    scenario_id: str = "scenario:base:v1",
) -> dict[str, Any]:
    code = str(code).zfill(6)
    store = OntologyStore.from_dir(DATA_DIR / "ontology" / code)
    if scenario_id not in store.scenario_by_id:
        raise KeyError(f"unknown scenario: {scenario_id}")
    ds = load_dataset(code)
    metrics = metrics_table(ds)
    if metrics.empty:
        raise ValueError("no historical metrics available")
    latest = metrics.iloc[-1]
    latest_period = str(latest["period"])
    monthly = ds.monthly
    latest_month = str(monthly["period"].max()) if not monthly.empty else None

    checks: list[dict[str, Any]] = []

    # 1. Cumulative monthly sales growth vs FY2027E volume assumption.
    if latest_month:
        year, month_number = latest_month.split("-")
        prior_month = f"{int(year) - 1}-{month_number}"
        ytd_now = ds.ytd_sales(latest_month)
        ytd_prior = ds.ytd_sales(prior_month)
        if ytd_now and ytd_prior:
            actual_pp = (ytd_now / ytd_prior - 1.0) * 100.0
            assumption = _assumption(
                store, scenario_id, "driver_volume_growth", "FY2027E"
            )
            assumption_value = _num(assumption.get("value")) if assumption else None
            delta = None if assumption_value is None else actual_pp - assumption_value
            triggered = delta is not None and delta <= -5.0
            severity = "critical" if delta is not None and delta <= -10.0 else "warning"
            suggested = None
            if triggered and assumption_value is not None:
                suggested_value = round(assumption_value + 0.5 * delta, 2)
                suggested = {
                    "metric_key": "driver_volume_growth",
                    "period": "FY2027E",
                    "value": suggested_value,
                    "unit": "%",
                    "rationale": (
                        f"监控：{latest_month} 累计销量同比 {actual_pp:.2f}%，"
                        f"低于 FY2027E 假设 {assumption_value:.2f}%（{delta:+.2f}pp）；"
                        f"按 50% 偏差回写建议值 {suggested_value:.2f}%。"
                    ),
                    "falsifier": "若后续累计销量同比回升至 0% 以上，则该下调假设证伪。",
                }
            checks.append(
                _check(
                    key="monthly_sales_ytd",
                    label="累计销量同比",
                    actual=round(actual_pp, 2),
                    unit="%",
                    delta_unit="pp",
                    assumption=assumption,
                    delta=None if delta is None else round(delta, 2),
                    threshold=-5.0,
                    triggered=triggered,
                    severity=severity,
                    sources=[_monthly_citation(code, latest_month, ytd_now)],
                    notes=(
                        f"{latest_month} 累计销量 {ytd_now:,.0f} 辆 vs "
                        f"{prior_month} 累计 {ytd_prior:,.0f} 辆；"
                        "对比 FY2027E 销量增速假设。"
                    ),
                    suggested_change=suggested,
                )
            )

    # 2. Inventory days vs Q4 2026 assumption.
    dio = _num(latest.get("dio"))
    dio_assumption = _assumption(store, scenario_id, "driver_dio", "Q4_2026")
    dio_assumed = _num(dio_assumption.get("value")) if dio_assumption else None
    dio_delta = None if dio is None or dio_assumed is None else dio - dio_assumed
    dio_triggered = dio_delta is not None and dio_delta >= 10.0
    dio_suggested = None
    if dio_triggered and dio is not None:
        dio_suggested = {
            "metric_key": "driver_dio",
            "period": "Q4_2026",
            "value": round(dio, 1),
            "unit": "天",
            "rationale": (
                f"监控：{latest_period} 存货天数 {dio:.1f} 天，高于 Q4_2026 "
                f"假设 {dio_assumed:.1f} 天（{dio_delta:+.1f} 天）；建议按实际值回写。"
            ),
            "falsifier": "若 Q4 存货天数回落至 120 天以下，则该上调假设证伪。",
        }
    checks.append(
        _check(
            key="inventory_days",
            label="存货周转天数",
            actual=None if dio is None else round(dio, 2),
            unit="天",
            delta_unit="天",
            assumption=dio_assumption,
            delta=None if dio_delta is None else round(dio_delta, 2),
            threshold=10.0,
            triggered=dio_triggered,
            severity="warning",
            sources=[_fact_citation(ds, "inventory", latest_period)],
            notes=f"{latest_period} 存货天数 vs Q4_2026 假设。",
            suggested_change=dio_suggested,
        )
    )

    # 3. Receivable days vs Q4 2026 assumption.
    dso = _num(latest.get("dso"))
    dso_assumption = _assumption(store, scenario_id, "driver_dso", "Q4_2026")
    dso_assumed = _num(dso_assumption.get("value")) if dso_assumption else None
    dso_delta = None if dso is None or dso_assumed is None else dso - dso_assumed
    dso_triggered = dso_delta is not None and dso_delta >= 5.0
    dso_suggested = None
    if dso_triggered and dso is not None:
        dso_suggested = {
            "metric_key": "driver_dso",
            "period": "Q4_2026",
            "value": round(dso, 1),
            "unit": "天",
            "rationale": (
                f"监控：{latest_period} 应收账款天数 {dso:.1f} 天，高于 Q4_2026 "
                f"假设 {dso_assumed:.1f} 天（{dso_delta:+.1f} 天）；建议按实际值回写。"
            ),
            "falsifier": "若 Q4 应收账款天数回落至 30 天以下，则该上调假设证伪。",
        }
    checks.append(
        _check(
            key="receivable_days",
            label="应收账款周转天数",
            actual=None if dso is None else round(dso, 2),
            unit="天",
            delta_unit="天",
            assumption=dso_assumption,
            delta=None if dso_delta is None else round(dso_delta, 2),
            threshold=5.0,
            triggered=dso_triggered,
            severity="warning",
            sources=[_fact_citation(ds, "accounts_receivable", latest_period)],
            notes=f"{latest_period} 应收账款天数 vs Q4_2026 假设。",
            suggested_change=dso_suggested,
        )
    )

    # 4. Capex intensity vs FY2027E assumption.
    capex_intensity = _num(latest.get("capex_to_revenue"))
    capex_pp = None if capex_intensity is None else capex_intensity * 100.0
    capex_assumption = _assumption(
        store, scenario_id, "driver_capex_pct_revenue", "FY2027E"
    )
    capex_assumed = _num(capex_assumption.get("value")) if capex_assumption else None
    capex_delta = None if capex_pp is None or capex_assumed is None else capex_pp - capex_assumed
    capex_triggered = capex_delta is not None and capex_delta >= 2.0
    capex_suggested = None
    if capex_triggered and capex_pp is not None:
        capex_suggested = {
            "metric_key": "driver_capex_pct_revenue",
            "period": "FY2027E",
            "value": round(capex_pp, 1),
            "unit": "%",
            "rationale": (
                f"监控：{latest_period} 资本开支/收入 {capex_pp:.2f}%，高于 "
                f"FY2027E 假设 {capex_assumed:.2f}%（{capex_delta:+.2f}pp）；"
                "建议按实际值回写。"
            ),
            "falsifier": "若全年资本开支/收入回落至 13% 以下，则该上调假设证伪。",
        }
    checks.append(
        _check(
            key="capex_intensity",
            label="资本开支/收入",
            actual=None if capex_pp is None else round(capex_pp, 2),
            unit="%",
            delta_unit="pp",
            assumption=capex_assumption,
            delta=None if capex_delta is None else round(capex_delta, 2),
            threshold=2.0,
            triggered=capex_triggered,
            severity="warning",
            sources=[_fact_citation(ds, "capex_cash", latest_period)],
            notes=f"{latest_period} 资本开支/收入 vs FY2027E 假设。",
            suggested_change=capex_suggested,
        )
    )

    # 5. R&D intensity vs FY2027E assumption.
    rnd_ratio = _num(latest.get("rnd_ratio"))
    rnd_pp = None if rnd_ratio is None else rnd_ratio * 100.0
    rnd_assumption = _assumption(store, scenario_id, "driver_rnd_pct", "FY2027E")
    rnd_assumed = _num(rnd_assumption.get("value")) if rnd_assumption else None
    rnd_delta = None if rnd_pp is None or rnd_assumed is None else rnd_pp - rnd_assumed
    rnd_triggered = rnd_delta is not None and abs(rnd_delta) >= 1.0
    rnd_suggested = None
    if rnd_triggered and rnd_pp is not None:
        rnd_suggested = {
            "metric_key": "driver_rnd_pct",
            "period": "FY2027E",
            "value": round(rnd_pp, 2),
            "unit": "%",
            "rationale": (
                f"监控：{latest_period} 研发费用率 {rnd_pp:.2f}%，与 FY2027E "
                f"假设 {rnd_assumed:.2f}% 相差 {rnd_delta:+.2f}pp；建议按实际值回写。"
            ),
            "falsifier": "若后续研发费用率回到 6.3% 附近，则该调整证伪。",
        }
    checks.append(
        _check(
            key="rnd_intensity",
            label="研发费用率",
            actual=None if rnd_pp is None else round(rnd_pp, 2),
            unit="%",
            delta_unit="pp",
            assumption=rnd_assumption,
            delta=None if rnd_delta is None else round(rnd_delta, 2),
            threshold=1.0,
            triggered=rnd_triggered,
            severity="info",
            sources=[_fact_citation(ds, "rnd_expenses", latest_period)],
            notes=f"{latest_period} 研发费用率 vs FY2027E 假设。",
            suggested_change=rnd_suggested,
        )
    )

    # 6. Auto gross margin vs FY2027E assumption (latest disclosed half-year).
    auto_rows = metrics[metrics["auto_gross_margin"].notna()]
    auto_row = auto_rows.iloc[-1] if not auto_rows.empty else None
    auto_gm = _num(auto_row.get("auto_gross_margin")) if auto_row is not None else None
    auto_pp = None if auto_gm is None else auto_gm * 100.0
    auto_period = str(auto_row["period"]) if auto_row is not None else None
    auto_assumption = _assumption(
        store, scenario_id, "driver_auto_gross_margin", "FY2027E"
    )
    auto_assumed = _num(auto_assumption.get("value")) if auto_assumption else None
    auto_delta = None if auto_pp is None or auto_assumed is None else auto_pp - auto_assumed
    auto_triggered = auto_delta is not None and abs(auto_delta) >= 1.0
    auto_sources = []
    if auto_period:
        note_page = _period_note_page(code, auto_period, "revenue_composition")
        if note_page and auto_pp is not None:
            citation = _page_quote(
                code, note_page[0], note_page[1], f"{auto_pp:.2f}%"
            )
            if citation:
                auto_sources.append(citation)
    auto_suggested = None
    if auto_triggered and auto_pp is not None:
        auto_suggested = {
            "metric_key": "driver_auto_gross_margin",
            "period": "FY2027E",
            "value": round(auto_pp, 2),
            "unit": "%",
            "rationale": (
                f"监控：{auto_period} 汽车分部毛利率 {auto_pp:.2f}%，与 FY2027E "
                f"假设 {auto_assumed:.2f}% 相差 {auto_delta:+.2f}pp；建议按实际值回写。"
            ),
            "falsifier": "若后续汽车分部毛利率回到 21.5% 附近，则该调整证伪。",
        }
    checks.append(
        _check(
            key="auto_gross_margin",
            label="汽车分部毛利率",
            actual=None if auto_pp is None else round(auto_pp, 2),
            unit="%",
            delta_unit="pp",
            assumption=auto_assumption,
            delta=None if auto_delta is None else round(auto_delta, 2),
            threshold=1.0,
            triggered=auto_triggered,
            severity="info",
            sources=auto_sources,
            notes=f"{auto_period} 汽车分部毛利率 vs FY2027E 假设。",
            suggested_change=auto_suggested,
        )
    )

    # 7. Contract liability days vs Q4 2026 assumption.
    contract_liability = _num(
        ds.value(latest_period, "bs", "contract_liabilities")
    )
    revenue = _num(ds.value(latest_period, "is", "revenue"))
    contract_days = (
        None
        if contract_liability is None or not revenue
        else contract_liability / revenue * _period_days(latest_period)
    )
    contract_assumption = _assumption(
        store, scenario_id, "driver_contract_liability_days", "Q4_2026"
    )
    contract_assumed = (
        _num(contract_assumption.get("value")) if contract_assumption else None
    )
    contract_delta = (
        None
        if contract_days is None or contract_assumed is None
        else contract_days - contract_assumed
    )
    contract_triggered = contract_delta is not None and abs(contract_delta) >= 5.0
    contract_suggested = None
    if contract_triggered and contract_days is not None:
        contract_suggested = {
            "metric_key": "driver_contract_liability_days",
            "period": "Q4_2026",
            "value": round(contract_days, 1),
            "unit": "天",
            "rationale": (
                f"监控：{latest_period} 合同负债天数 {contract_days:.1f} 天，与 "
                f"Q4_2026 假设 {contract_assumed:.1f} 天相差 {contract_delta:+.1f} 天；"
                "建议按实际值回写。"
            ),
            "falsifier": "若合同负债天数回到 45 天附近，则该调整证伪。",
        }
    checks.append(
        _check(
            key="contract_liability_days",
            label="合同负债天数",
            actual=None if contract_days is None else round(contract_days, 2),
            unit="天",
            delta_unit="天",
            assumption=contract_assumption,
            delta=None if contract_delta is None else round(contract_delta, 2),
            threshold=5.0,
            triggered=contract_triggered,
            severity="info",
            sources=[_fact_citation(ds, "contract_liabilities", latest_period)],
            notes=f"{latest_period} 合同负债天数 vs Q4_2026 假设。",
            suggested_change=contract_suggested,
        )
    )

    # 8. Free cash flow: risk check, no assumption.
    fcf = _num(latest.get("fcf"))
    fcf_yi = None if fcf is None else fcf / 1e5
    fcf_triggered = fcf_yi is not None and fcf_yi < 0
    fcf_sources = [
        _fact_citation(ds, "operating_cash_flow", latest_period),
        _fact_citation(ds, "capex_cash", latest_period),
    ]
    checks.append(
        _check(
            key="free_cash_flow",
            label="自由现金流",
            actual=None if fcf_yi is None else round(fcf_yi, 2),
            unit="亿元",
            delta_unit="亿元",
            assumption=None,
            delta=None,
            threshold=0.0,
            triggered=fcf_triggered,
            severity="critical" if fcf_triggered else "info",
            sources=fcf_sources,
            notes=f"{latest_period} FCF = OCF - 资本开支；为负时提示投资强度风险。",
            suggested_change=None,
        )
    )

    triggered = [check for check in checks if check["triggered"]]
    candidates = []
    for check in triggered:
        change = check.get("suggested_change")
        if not change:
            continue
        citations = [source for source in check["sources"] if source]
        if not citations:
            continue
        candidates.append(
            {
                "driver": change["metric_key"],
                "period": change["period"],
                "value": change["value"],
                "unit": change["unit"],
                "rationale": change["rationale"],
                "citations": citations,
                "falsifier": change["falsifier"],
                "confidence": "low",
                "source_check": check["key"],
            }
        )
    validation = validate_proposals(
        candidates,
        company=code,
        verify_citations=True,
        verifier=CitationVerifier(code),
    )
    return {
        "company": code,
        "scenario_id": scenario_id,
        "generated_at": _now(),
        "as_of": {
            "monthly_sales": latest_month,
            "financial_period": latest_period,
        },
        "checks": checks,
        "summary": {
            "total": len(checks),
            "triggered": len(triggered),
            "critical": sum(1 for row in triggered if row["severity"] == "critical"),
            "warning": sum(1 for row in triggered if row["severity"] == "warning"),
            "triggered_keys": [row["key"] for row in triggered],
        },
        "candidate_proposals": validation["valid"],
        "candidate_rejections": validation["rejected"],
        "candidate_validation": validation["summary"],
        "notes": (
            "候选提案是监控规则的机械起点，不是投资建议；必须经过 "
            "validate/evaluate 和人工 --approve 才能写回。"
        ),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="finval-monitor",
        description="Compare latest official data with scenario assumptions.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="run monitoring checks and candidate proposals")
    check.add_argument("--company", default="002594")
    check.add_argument("--scenario", default="scenario:base:v1")
    check.add_argument("--out", default=None)
    check.add_argument("--proposals-out", default=None)
    check.set_defaults(func=cmd_check)
    return parser


def cmd_check(args: argparse.Namespace) -> int:
    report = build_monitor_report(args.company, args.scenario)
    if args.out:
        _write_json(args.out, report)
    if args.proposals_out:
        metadata = {
            "company": report["company"],
            "scenario": report["scenario_id"],
            "source": "finval.agent.monitor",
            "generated_at": report["generated_at"],
            "as_of": report["as_of"],
            "monitor_summary": report["summary"],
        }
        write_proposal_file(
            args.proposals_out,
            report["candidate_proposals"],
            metadata=metadata,
        )
    _print_json(report)
    return 0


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
