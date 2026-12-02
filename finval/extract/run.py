"""Run statement extraction for one company and persist facts/wide tables."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import pandas as pd

from finval.config import load_company
from finval.extract.monthly import monthly_table
from finval.extract.statements import ParsedStatement, parse_statement, to_facts
from finval.filings.catalog import load_catalog
from finval.paths import extracted_dir


PRIOR_PERIOD = {
    "FY2023": "FY2022",
    "FY2024": "FY2023",
    "FY2025": "FY2024",
    "H1_2026": "H1_2025",
    "9M_2026": "9M_2025",
}


def prior_period(period: str) -> str:
    if period in PRIOR_PERIOD:
        return PRIOR_PERIOD[period]
    if period.startswith("FY"):
        return f"FY{int(period[2:]) - 1}"
    if period.startswith("H1_"):
        return f"H1_{int(period[3:]) - 1}"
    if period.startswith("9M_"):
        return f"9M_{int(period[3:]) - 1}"
    if period.startswith("Q1_"):
        return f"Q1_{int(period[3:]) - 1}"
    return f"{period}_prior"


def statement_prior_period(filing: dict[str, Any], statement: str) -> str:
    """Comparative column label for one statement.

    Interim balance sheets compare to the prior *fiscal year-end*, while the
    income statement and cash-flow statement compare to the prior-year interim
    period.  Using one label for all three would mis-date the BS comparative
    and create false cross-report ties.
    """
    if statement == "bs" and filing.get("type") in {"h1", "q1", "q3"}:
        year = int(str(filing["period"])[-4:])
        return f"FY{year - 1}"
    return prior_period(filing["period"])


def parse_filing(filing: dict[str, Any], cfg: dict[str, Any]) -> dict[str, ParsedStatement]:
    path = Path(filing["path"])
    out: dict[str, ParsedStatement] = {}
    for statement in ("bs", "is", "cf"):
        out[statement] = parse_statement(
            path,
            doc_id=filing["doc_id"],
            statement=statement,
            page_range=tuple(filing["pages"][statement]),
            unit=filing["unit"],
            period=filing["period"],
            prior_period=statement_prior_period(filing, statement),
            company_cfg=cfg,
        )
    return out


def _identity_checks(parsed: dict[str, ParsedStatement]) -> dict[str, Any]:
    checks: dict[str, Any] = {}

    def v(statement: str, key: str) -> float:
        return parsed[statement].value(key) or 0.0

    bs = parsed["bs"]
    checks["bs_assets_vs_liabilities_equity"] = {
        "expected": v("bs", "total_assets"),
        "actual": v("bs", "total_liabilities") + v("bs", "total_equity"),
        "delta": v("bs", "total_assets") - v("bs", "total_liabilities") - v("bs", "total_equity"),
    }
    checks["bs_equity_split"] = {
        "expected": v("bs", "total_equity"),
        "actual": v("bs", "parent_equity_total") + v("bs", "minority_interests"),
        "delta": v("bs", "total_equity") - v("bs", "parent_equity_total") - v("bs", "minority_interests"),
    }
    checks["is_pbt"] = {
        "expected": v("is", "profit_before_tax"),
        "actual": v("is", "operating_profit") + v("is", "non_operating_income") - v("is", "non_operating_expense"),
        "delta": v("is", "profit_before_tax")
        - v("is", "operating_profit")
        - v("is", "non_operating_income")
        + v("is", "non_operating_expense"),
    }
    checks["is_net_profit"] = {
        "expected": v("is", "net_profit"),
        "actual": v("is", "profit_before_tax") - v("is", "income_tax_expense"),
        "delta": v("is", "net_profit") - v("is", "profit_before_tax") + v("is", "income_tax_expense"),
    }
    checks["is_net_profit_split"] = {
        "expected": v("is", "net_profit"),
        "actual": v("is", "net_profit_parent") + v("is", "minority_interest_income"),
        "delta": v("is", "net_profit") - v("is", "net_profit_parent") - v("is", "minority_interest_income"),
    }
    checks["cf_sum"] = {
        "expected": v("cf", "net_increase_in_cash"),
        "actual": v("cf", "operating_cash_flow")
        + v("cf", "investing_cash_flow")
        + v("cf", "financing_cash_flow")
        + v("cf", "fx_effect_on_cash"),
        "delta": v("cf", "net_increase_in_cash")
        - v("cf", "operating_cash_flow")
        - v("cf", "investing_cash_flow")
        - v("cf", "financing_cash_flow")
        - v("cf", "fx_effect_on_cash"),
    }
    checks["cf_cash_roll"] = {
        "expected": v("cf", "cash_ending"),
        "actual": v("cf", "cash_beginning") + v("cf", "net_increase_in_cash"),
        "delta": v("cf", "cash_ending") - v("cf", "cash_beginning") - v("cf", "net_increase_in_cash"),
    }
    return checks


def extract_company(code: str) -> dict[str, Any]:
    cfg = load_company(code)
    catalog = load_catalog(code)
    filings = [
        f
        for f in catalog["filings"].values()
        if f["type"] in {"annual", "h1", "q3", "q1"}
    ]
    order = {"annual": 0, "h1": 1, "q3": 2, "q1": 3}
    filings.sort(key=lambda f: (f.get("period_end") or "", order.get(f["type"], 9)))

    all_facts: list[dict[str, Any]] = []
    audits: list[dict[str, Any]] = []
    wide: dict[str, dict[str, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    sources: dict[str, dict[str, dict[str, str]]] = defaultdict(lambda: defaultdict(dict))

    for filing in filings:
        parsed = parse_filing(filing, cfg)
        checks = _identity_checks(parsed)
        audits.append(
            {
                "doc_id": filing["doc_id"],
                "period": filing["period"],
                "unit": filing["unit"],
                "identities": checks,
                "unmapped": {
                    st: p.unmapped for st, p in parsed.items()
                },
                "row_counts": {st: len(p.rows) for st, p in parsed.items()},
                "columns": {st: p.columns for st, p in parsed.items()},
            }
        )
        for st, p in parsed.items():
            all_facts.extend(
                to_facts(
                    p,
                    pdf_path=filing["path"],
                    announce_date=filing["announce_date"],
                    source_url=filing["url"],
                    pdf_sha256=filing["sha256"],
                )
            )
            for row in p.rows:
                for idx, value in enumerate(row.values):
                    if value is None:
                        continue
                    fact_period = p.period if idx == 0 else p.prior_period
                    if (
                        row.account_key not in wide[st][fact_period]
                        or idx == 0
                    ):
                        wide[st][fact_period][row.account_key] = value * (
                            1.0 if p.unit == "千元" else 0.001
                        )
                        sources[st][fact_period][row.account_key] = filing["doc_id"]

    # Monthly sales bulletins.
    monthly_paths: list[tuple[str, Path]] = []
    for f in catalog["filings"].values():
        if f["type"] == "monthly_sales":
            monthly_paths.append((f["period"], Path(f["path"])))
    monthly_paths.sort()
    monthly_rows = monthly_table(monthly_paths)

    # Volume cross-ties: annual vs December YTD, H1 vs June YTD, 9M vs September YTD.
    volume_checks: list[dict[str, Any]] = []
    by_month: dict[str, dict[str, dict]] = defaultdict(dict)
    for row in monthly_rows:
        by_month[row["period"]][row["label"]] = row
    for f in filings:
        period = f["period"]
        check_month = None
        if period.startswith("FY"):
            check_month = f"{int(period[2:])}-12"
        elif period.startswith("H1_"):
            check_month = f"{int(period[3:])}-06"
        elif period.startswith("9M_"):
            check_month = f"{int(period[3:])}-09"
        if not check_month or check_month not in by_month:
            continue
        monthly_total = by_month[check_month].get("新能源汽车", {}).get("sales_ytd")
        # Annual volume is stored in notes; the cross-tie is filled by notes.py.
        volume_checks.append(
            {
                "period": period,
                "monthly_period": check_month,
                "monthly_ytd_sales": monthly_total,
            }
        )

    out_dir = extracted_dir(code)
    out_dir.mkdir(parents=True, exist_ok=True)
    facts_df = pd.DataFrame(all_facts)
    facts_df.to_csv(out_dir / "facts.csv", index=False)

    wide_json = {
        "unit": "千元",
        "statements": {st: dict(periods) for st, periods in wide.items()},
        "sources": {st: dict(periods) for st, periods in sources.items()},
        "periods": sorted({p for periods in wide.values() for p in periods}),
    }
    with (out_dir / "statements_wide.json").open("w", encoding="utf-8") as fh:
        json.dump(wide_json, fh, ensure_ascii=False, indent=1)

    monthly_df = pd.DataFrame(monthly_rows)
    monthly_df.to_csv(out_dir / "monthly_sales.csv", index=False)

    from finval.extract.notes import extract_notes_company

    notes = extract_notes_company(code)

    # Cross-report statement ties: the same period can appear as current in one
    # report and as a comparative in a later report.
    cross_report_ties: list[dict[str, Any]] = []
    key_accounts = {
        "revenue", "net_profit_parent", "total_assets", "inventory",
        "operating_cash_flow", "capex_cash",
    }
    for (fact_period, account_key), group in facts_df[
        facts_df["account_key"].isin(key_accounts)
        & facts_df["column_role"].isin(["current", "prior"])
    ].groupby(["fact_period", "account_key"]):
        docs = group["doc_id"].unique().tolist()
        if len(docs) < 2:
            continue
        values = group.drop_duplicates(subset=["doc_id", "value_kyuan"])
        if len(values) < 2:
            continue
        delta = float(values["value_kyuan"].max() - values["value_kyuan"].min())
        cross_report_ties.append(
            {
                "fact_period": fact_period,
                "account_key": account_key,
                "doc_ids": docs,
                "max_abs_delta_kyuan": abs(delta),
                "values": {
                    row["doc_id"]: float(row["value_kyuan"])
                    for _, row in values.iterrows()
                },
            }
        )

    # Volume cross-ties against monthly bulletins.
    volume_ties: list[dict[str, Any]] = []
    check_months = {
        "FY2024": "2024-12",
        "FY2025": "2025-12",
        "H1_2026": "2026-06",
        "9M_2026": "2026-09",
        "H1_2025": "2025-06",
    }
    for doc_id, entry in notes.get("filings", {}).items():
        period = entry.get("period")
        month = check_months.get(period)
        if not month:
            continue
        vol = (entry.get("notes", {}).get("volume") or {}).get("合计") or {}
        annual_sales = vol.get("sales")
        monthly_total = by_month.get(month, {}).get("新能源汽车", {}).get("sales_ytd")
        if annual_sales is None or monthly_total is None:
            continue
        volume_ties.append(
            {
                "period": period,
                "monthly_period": month,
                "annual_sales": annual_sales,
                "monthly_ytd_sales": monthly_total,
                "delta": annual_sales - monthly_total,
            }
        )

    audit = {
        "company": code,
        "filings": audits,
        "volume_cross_ties": volume_ties,
        "cross_report_ties": cross_report_ties,
        "fact_count": len(all_facts),
        "monthly_rows": len(monthly_rows),
        "notes_docs": sorted(notes.get("filings", {})),
    }
    with (out_dir / "extract_audit.json").open("w", encoding="utf-8") as fh:
        json.dump(audit, fh, ensure_ascii=False, indent=2)
    return audit


def load_wide(code: str) -> dict[str, Any]:
    path = extracted_dir(code) / "statements_wide.json"
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def load_facts(code: str) -> pd.DataFrame:
    return pd.read_csv(extracted_dir(code) / "facts.csv")


def load_monthly(code: str) -> pd.DataFrame:
    return pd.read_csv(extracted_dir(code) / "monthly_sales.csv")
