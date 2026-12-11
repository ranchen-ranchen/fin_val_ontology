"""Point-in-time lineage from replay snapshots back to core facts and filings.

The replay runner uses report values (TTM revenue/NP, parent equity); the core
ontology keeps the underlying facts with PDF page and hash.  This module
rebuilds the deterministic IDs of those facts from the filing catalog so every
framework/consensus snapshot can point at the exact cells it was computed from.

IDs follow the core ontology conventions:

- ``filing:{doc_id}``
- ``fact:{doc_id}:{statement}:{account}:{fact_period}:{column_role}``

TTM = prior FY (annual report, current column) + current YTD (current report,
current column) - prior YTD (current report, prior column).  The prior YTD
figure lives in the current report, not in the prior-year filing.  The column
role is the last segment of the fact ID, so consumers must subtract facts whose
role is ``prior`` (see the PGlite cross-layer check).
"""
from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from finval.paths import DATA_DIR

REPORT_TYPES = {"annual", "h1", "q1", "q3"}


@lru_cache(maxsize=8)
def _catalog(code: str) -> dict[str, Any]:
    path = DATA_DIR / "catalog" / f"{code}_filings.json"
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=8)
def _period_index(code: str) -> dict[str, dict[str, Any]]:
    """period -> filing catalog row (first filing wins)."""
    index: dict[str, dict[str, Any]] = {}
    for row in _catalog(code)["filings"].values():
        period = row.get("period")
        if period and period not in index:
            index[period] = row
    return index


@lru_cache(maxsize=8)
def core_fact_ids(code: str) -> frozenset[str] | None:
    """Fact object IDs present in the migrated core bundle, if available."""
    path = DATA_DIR / "ontology" / code / "facts.jsonl"
    if not path.exists():
        return None
    ids = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line:
            ids.add(json.loads(line)["object_id"])
    return frozenset(ids)


def filing_object_id(code: str, period: str) -> str | None:
    row = _period_index(code).get(period)
    return f"filing:{row['doc_id']}" if row else None


def periodic_filing_id(code: str, period: str) -> str | None:
    row = _period_index(code).get(period)
    if not row or row.get("type") not in REPORT_TYPES:
        return None
    return f"filing:{row['doc_id']}"


def filing_sha256(code: str, period: str) -> str | None:
    row = _period_index(code).get(period)
    if not row:
        return None
    return row.get("sha256")


def event_filing_id(code: str, event_type: str, period: str) -> str | None:
    """Filing that evidences an event.

    Monthly bulletins and periodic reports map directly.  Guidance PDFs are
    not part of the filing catalog in this project, so no core filing is
    fabricated for them.
    """
    if event_type in ("monthly", "earnings"):
        return filing_object_id(code, period)
    return None


def _fact_id(doc_id: str, statement: str, account: str, period: str, role: str) -> str:
    return f"fact:{doc_id}:{statement}:{account}:{period}:{role}"


def _filter_existing(code: str, fact_ids: list[str]) -> list[str]:
    known = core_fact_ids(code)
    if known is None:
        return fact_ids
    return [fact_id for fact_id in fact_ids if fact_id in known]


def ttm_fact_components(code: str, period: str, account: str) -> list[str]:
    """Fact IDs underlying a TTM value for ``account`` at ``period``."""
    index = _period_index(code)
    current = index.get(period)
    if current is None:
        return []
    if period.startswith("FY"):
        fact_ids = [
            _fact_id(current["doc_id"], "is", account, period, "current")
        ]
        return _filter_existing(code, fact_ids)
    prefix = period.split("_", 1)[0]
    year_text = period.rsplit("_", 1)[-1]
    if not year_text.isdigit():
        return []
    year = int(year_text)
    prior_fy = f"FY{year - 1}"
    prior_ytd = f"{prefix}_{year - 1}"
    annual = index.get(prior_fy)
    if annual is None:
        return []
    fact_ids = [
        _fact_id(annual["doc_id"], "is", account, prior_fy, "current"),
        _fact_id(current["doc_id"], "is", account, period, "current"),
        _fact_id(current["doc_id"], "is", account, prior_ytd, "prior"),
    ]
    return _filter_existing(code, fact_ids)


def equity_fact_id(code: str, period: str) -> str | None:
    row = _period_index(code).get(period)
    if row is None:
        return None
    fact_id = _fact_id(
        row["doc_id"], "bs", "parent_equity_total", period, "current"
    )
    known = core_fact_ids(code)
    if known is not None and fact_id not in known:
        return None
    return fact_id


def framework_lineage(
    code: str, framework: dict[str, Any]
) -> dict[str, Any]:
    """Lineage properties derived from a reasoning ``framework`` block."""
    latest_report = framework.get("latest_report")
    lineage: dict[str, Any] = {
        "source_filing_id": None,
        "source_filing_sha256": None,
        "ttm_np_components": [],
        "ttm_revenue_components": [],
        "parent_equity_fact_id": None,
    }
    if not latest_report:
        return lineage
    lineage["source_filing_id"] = periodic_filing_id(code, str(latest_report))
    lineage["source_filing_sha256"] = filing_sha256(code, str(latest_report))
    if framework.get("ttm_np_yi") is not None:
        lineage["ttm_np_components"] = ttm_fact_components(
            code, str(latest_report), "net_profit_parent"
        )
    if framework.get("ttm_revenue_yi") is not None:
        lineage["ttm_revenue_components"] = ttm_fact_components(
            code, str(latest_report), "revenue"
        )
    if framework.get("parent_equity_yi") is not None:
        lineage["parent_equity_fact_id"] = equity_fact_id(
            code, str(latest_report)
        )
    return lineage


def lineage_complete(lineage: dict[str, Any]) -> bool:
    return bool(
        lineage.get("source_filing_id")
        and lineage.get("ttm_np_components")
        and lineage.get("ttm_revenue_components")
        and lineage.get("parent_equity_fact_id")
    )
