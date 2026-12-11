"""Map the existing BYD analysis outputs into ontology records.

The migration is intentionally export-first: it produces generic object/link
records plus typed projections that can be loaded into PostgreSQL later.  No
database driver is required, and every record keeps its source pointer.
"""
from __future__ import annotations

import hashlib
import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pandas as pd
import yaml

from finval.analysis.valuation import build_valuation
from finval.analysis.valuation_history import build_valuation_history
from finval.filings.catalog import load_catalog
from finval.ontology.ids import (
    assumption_id,
    company_id,
    event_id,
    fact_id,
    filing_id,
    metric_id,
    scenario_id,
    security_id,
    segment_id,
    slug,
    valuation_id,
)
from finval.ontology.models import LINK_ENDPOINTS, LINK_TYPES, OBJECT_TYPES
from finval.ontology.registry import MetricRegistry, load_metric_registry
from finval.paths import CONFIG_DIR, DATA_DIR, ROOT, extracted_dir

COMPANY_CODE = "002594"
COMPANY_NAME = "BYD"
COMPANY_ID = company_id(COMPANY_NAME)
SECURITY_A = security_id("002594.SZ")
SECURITY_H = security_id("01211.HK")
SEGMENT_AUTO = segment_id(COMPANY_NAME, "auto")
SEGMENT_ELECTRONICS = segment_id(COMPANY_NAME, "electronics")

CURRENT_PERIOD = "9M_2026"
SCENARIO_NAMES = ("base", "bear", "bull")
SCENARIO_LABELS = {"base": "基准", "bear": "悲观", "bull": "乐观"}
DRIVER_REGISTRY_PATH = CONFIG_DIR / "ontology" / "scenario_driver_registry.yaml"
EVENT_TYPE_MAP = {
    "财报": "earnings",
    "指引": "guidance",
    "政策": "policy",
    "利率": "rate",
    "公告": "corporate",
}
DIRECTION_MAP = {
    "正向": "positive",
    "负向": "negative",
    "中性": "neutral",
    "融资/中性": "neutral",
    "机械/中性": "neutral",
    "n/a": "unknown",
}
DOC_TYPE_MAP = {
    "annual": "annual",
    "h1": "semi_annual",
    "q1": "q1",
    "q3": "q3",
    "monthly_sales": "monthly",
    "announcement": "announcement",
}

# Metrics that are observable at the market date; financial metrics become
# known only when the corresponding filing is announced.
MARKET_METRIC_KEYS = {
    "price_a",
    "price_h_cny",
    "shares_total",
    "shares_a",
    "shares_h",
    "market_cap_a",
    "market_cap_h",
    "market_cap_blended",
    "ah_premium",
}

# Metric -> metric dependencies at the same as-of date.  Links are emitted only
# when both endpoints exist, which keeps the graph referentially sound.
DERIVED_LINKS: dict[str, tuple[str, ...]] = {
    "market_cap_a": ("price_a", "shares_total"),
    "market_cap_h": ("price_h_cny", "shares_total"),
    "market_cap_blended": ("price_a", "shares_a", "price_h_cny", "shares_h"),
    "eps_ttm": ("net_profit_parent_ttm", "shares_total"),
    "bvps": ("parent_equity", "shares_total"),
    "pe_ttm_a": ("market_cap_a", "net_profit_parent_ttm"),
    "pb_a": ("market_cap_a", "parent_equity"),
    "pe_ttm_h": ("market_cap_h", "net_profit_parent_ttm"),
    "pb_h": ("market_cap_h", "parent_equity"),
    "implied_roe_a": ("pb_a",),
    "implied_roe_h": ("pb_h",),
    "ah_premium": ("price_a", "price_h_cny"),
    "event_price_1d": ("price_a",),
    "event_price_5d": ("price_a",),
    "event_price_20d": ("price_a",),
    "event_pe_jump_1d": ("pe_ttm_a",),
    "event_pe_jump_5d": ("pe_ttm_a",),
    "event_pe_jump_20d": ("pe_ttm_a",),
    "event_pb_jump_1d": ("pb_a",),
    "event_mc_change_yi": ("market_cap_a",),
    "event_mc_change_5d_yi": ("market_cap_a",),
    "event_mc_change_20d_yi": ("market_cap_a",),
    "event_price_effect_yi": ("market_cap_a",),
    "event_share_effect_yi": ("event_mc_change_yi", "event_price_effect_yi"),
    "event_fundamental_effect_yi": ("market_cap_a", "net_profit_parent_ttm"),
    "event_rerating_effect_yi": ("event_mc_change_yi", "event_fundamental_effect_yi"),
}

EVENT_METRIC_KEYS = (
    "event_price_1d",
    "event_price_5d",
    "event_price_20d",
    "event_pe_jump_1d",
    "event_pe_jump_5d",
    "event_pe_jump_20d",
    "event_pb_jump_1d",
    "event_mc_change_yi",
    "event_mc_change_5d_yi",
    "event_mc_change_20d_yi",
    "event_price_effect_yi",
    "event_share_effect_yi",
    "event_fundamental_effect_yi",
    "event_rerating_effect_yi",
)

# Event-window metrics become known only at the end of their window, not on
# the reaction date.  The dates come from the price series and are carried in
# the event row by ``valuation_history``.
WINDOW_5D_EVENT_METRICS = frozenset(
    {"event_price_5d", "event_pe_jump_5d", "event_mc_change_5d_yi"}
)
WINDOW_20D_EVENT_METRICS = frozenset(
    {"event_price_20d", "event_pe_jump_20d", "event_mc_change_20d_yi"}
)

@dataclass
class MigrationBundle:
    company_code: str
    generated_at: str
    metric_registry_version: int = 1
    driver_registry_version: int = 1
    objects: list[dict[str, Any]] = field(default_factory=list)
    links: list[dict[str, Any]] = field(default_factory=list)
    metric_definitions: list[dict[str, Any]] = field(default_factory=list)
    typed: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    parity: dict[str, Any] = field(default_factory=dict)
    counts: dict[str, Any] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    try:
        result = pd.isna(value)
    except (TypeError, ValueError):
        return False
    return bool(result) if isinstance(result, (bool, np.bool_)) else False


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return pd.Timestamp(value).date().isoformat()
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        value = float(value)
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, float) and math.isnan(value):
        return None
    if value is pd.NaT:
        return None
    return value


def _date_str(value: Any) -> str | None:
    if _is_missing(value):
        return None
    return pd.Timestamp(value).date().isoformat()


def _timestamp(value: str | None) -> str:
    if value is None:
        return _now()
    return f"{value}T00:00:00Z"


def _period_end(period: str | None) -> str | None:
    if not period:
        return None
    text = str(period).strip()
    if len(text) == 7 and text[4] == "-":
        year, month = int(text[:4]), int(text[5:])
        last = pd.Timestamp(year=year, month=month, day=1) + pd.offsets.MonthEnd(0)
        return last.date().isoformat()
    if len(text) == 7 and text.startswith("FY") and text[2:6].isdigit() and text[6] == "E":
        return f"{text[2:6]}-12-31"
    if "_" not in text:
        return None
    kind, year_text = text.split("_", 1)
    if kind not in {"FY", "H1", "9M", "Q1"}:
        return None
    year = int(year_text.rstrip("E"))
    month_day = {"FY": (12, 31), "H1": (6, 30), "9M": (9, 30), "Q1": (3, 31)}[kind]
    return date(year, *month_day).isoformat()


def _period_start(period: str | None) -> str | None:
    if not period:
        return None
    text = str(period).strip()
    if len(text) == 7 and text[4] == "-":
        return f"{text}-01"
    if len(text) == 7 and text.startswith("FY") and text[2:6].isdigit() and text[6] == "E":
        return f"{text[2:6]}-01-01"
    if "_" not in text:
        return None
    kind, year_text = text.split("_", 1)
    if kind not in {"FY", "H1", "9M", "Q1"}:
        return None
    return f"{int(year_text.rstrip('E'))}-01-01"


def _text(value: Any) -> str:
    if _is_missing(value):
        return ""
    return str(value).strip()


def _relative(path_value: Any) -> str | None:
    if _is_missing(path_value):
        return None
    path = Path(str(path_value))
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _object(
    object_id: str,
    object_type: str,
    display_name: str,
    properties: dict[str, Any],
    *,
    valid_from: str | None,
    known_at: str,
    recorded_at: str,
    version: int = 1,
    supersedes_version: int | None = None,
    change_reason: str | None = None,
) -> dict[str, Any]:
    if object_type not in OBJECT_TYPES:
        raise ValueError(f"unknown object type {object_type}")
    return {
        "object_id": object_id,
        "object_type": object_type,
        "version": version,
        "display_name": display_name,
        "properties": _jsonable(properties),
        "valid_from": valid_from,
        "valid_to": None,
        "known_at": known_at,
        "recorded_at": recorded_at,
        "recorded_by": "system:migration",
        "supersedes_version": supersedes_version,
        "change_reason": change_reason,
        "created_at": recorded_at,
        "created_by": "system:migration",
    }


def _link(
    from_object_id: str,
    link_type: str,
    to_object_id: str,
    *,
    known_at: str,
    valid_from: str | None = None,
    properties: dict[str, Any] | None = None,
    source_id: str | None = None,
    confidence: float | None = None,
    recorded_at: str | None = None,
) -> dict[str, Any]:
    if link_type not in LINK_TYPES:
        raise ValueError(f"unknown link type {link_type}")
    return {
        "from_object_id": from_object_id,
        "link_type": link_type,
        "to_object_id": to_object_id,
        "properties": _jsonable(properties or {}),
        "source_id": source_id,
        "confidence": confidence,
        "valid_from": valid_from,
        "valid_to": None,
        "known_at": known_at,
        "recorded_at": recorded_at or _now(),
        "recorded_by": "system:migration",
        "version": 1,
    }


def _metric_definition_rows(registry: MetricRegistry) -> list[dict[str, Any]]:
    rows = []
    for key in registry.keys():
        metric = registry.require(key)
        rows.append(
            {
                "metric_key": key,
                "definition_version": 1,
                "label": metric.label,
                "unit": metric.unit,
                "grain": metric.grain,
                "assertion_type": metric.assertion_type,
                "formula": metric.formula,
                "depends_on_metrics": list(metric.depends_on_metrics),
                "inputs": list(metric.inputs),
                "source": metric.source,
                "description": metric.description,
                "status": "draft",
                "effective_from": "2026-12-01",
            }
        )
    return rows


def _metric_record(
    registry: MetricRegistry,
    key: str,
    as_of: str,
    value: Any,
    *,
    period: str | None,
    known_at: str,
    generated_at: str,
    source: str,
    inputs: dict[str, Any] | None = None,
    scope: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    if _is_missing(value):
        return None
    definition = registry.require(key)
    numeric = float(value)
    obj_id = metric_id(key, as_of, scope=scope)
    properties = {
        "metric_key": key,
        "value": numeric,
        "unit": definition.unit,
        "as_of": as_of,
        "period": period,
        "scope": scope,
        "assertion_type": definition.assertion_type,
        "formula": definition.formula,
        "inputs": _jsonable(inputs or {}),
        "source": source,
    }
    obj = _object(
        obj_id,
        "Metric",
        f"{definition.label} @ {as_of}",
        properties,
        valid_from=as_of,
        known_at=known_at,
        recorded_at=generated_at,
    )
    row = {
        "object_id": obj_id,
        "version": 1,
        "metric_key": key,
        "definition_version": 1,
        "as_of": as_of,
        "period": period,
        "scope": scope,
        "value": numeric,
        "unit": definition.unit,
        "assertion_type": definition.assertion_type,
        "inputs": _jsonable(inputs or {}),
        "formula_hash": hashlib.sha256(definition.formula.encode("utf-8")).hexdigest()[:16],
        "computed_at": generated_at,
        "supersedes_id": None,
    }
    return obj, row


def _build_company(catalog: dict[str, Any], generated_at: str) -> tuple[dict[str, Any], dict[str, Any]]:
    legal_name = _text(catalog.get("company_name")) or "比亚迪股份有限公司"
    known_at = _text(catalog.get("updated_at")) or generated_at
    properties = {
        "code": COMPANY_CODE,
        "short_name": "比亚迪",
        "legal_name": legal_name,
        "industry": "新能源汽车、动力电池、手机部件及组装",
        "reporting_currency": "CNY",
        "fiscal_year_end": "12-31",
        "status": "active",
        "source": "data/catalog/002594_filings.json",
    }
    obj = _object(
        COMPANY_ID,
        "Company",
        legal_name,
        properties,
        valid_from=None,
        known_at=known_at,
        recorded_at=generated_at,
    )
    row = {
        "object_id": COMPANY_ID,
        "version": 1,
        "legal_name": legal_name,
        "industry": properties["industry"],
        "reporting_currency": "CNY",
        "fiscal_year_end": "12-31",
        "status": "active",
    }
    return obj, row


def _build_securities(
    valuation: dict[str, Any], current_as_of: str, generated_at: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    quote = valuation["quote"]
    shares = valuation["shares"]
    a_known = _text(quote.get("as_of_a")) or _timestamp(current_as_of)
    h_known = _text(quote.get("as_of_h")) or _timestamp(current_as_of)
    rows = []
    objects = []
    for object_id, ticker, exchange, currency, share_class, known, price_key, share_key in (
        (SECURITY_A, "002594", "SZSE", "CNY", "A", a_known, "a_price_cny", "a"),
        (SECURITY_H, "01211", "HKEX", "HKD", "H", h_known, "h_price_hkd", "h"),
    ):
        properties = {
            "ticker": ticker,
            "exchange": exchange,
            "currency": currency,
            "share_class": share_class,
            "shares_outstanding": float(shares[share_key]),
            "price": float(quote[price_key]),
            "price_as_of": known,
            "source": "data/market/002594_quote.json",
        }
        obj = _object(
            object_id,
            "Security",
            f"{ticker}.{exchange}",
            properties,
            valid_from=current_as_of,
            known_at=known,
            recorded_at=generated_at,
        )
        row = {
            "object_id": object_id,
            "version": 1,
            "company_id": COMPANY_ID,
            "ticker": ticker,
            "exchange": exchange,
            "currency": currency,
            "share_class": share_class,
            "listed_date": None,
            "status": "active",
        }
        objects.append(obj)
        rows.append(row)
    return objects, rows


def _build_segments(company_config: dict[str, Any], generated_at: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    segments = company_config.get("segments") or {}
    definitions = (
        (SEGMENT_AUTO, "auto", "汽车、汽车相关产品及其他产品"),
        (SEGMENT_ELECTRONICS, "electronics", "手机部件、组装及其他产品"),
    )
    objects = []
    rows = []
    for object_id, key, default_name in definitions:
        name = _text(segments.get(key)) or default_name
        properties = {
            "company_id": COMPANY_ID,
            "segment_key": key,
            "name": name,
            "source": "config/companies/002594.yaml",
        }
        obj = _object(
            object_id,
            "Segment",
            name,
            properties,
            valid_from=None,
            known_at=generated_at,
            recorded_at=generated_at,
        )
        row = {
            "object_id": object_id,
            "version": 1,
            "company_id": COMPANY_ID,
            "segment_key": key,
            "name": name,
            "segment_type": "reportable",
        }
        objects.append(obj)
        rows.append(row)
    return objects, rows


def _build_filings(
    catalog: dict[str, Any], generated_at: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, Any]]]:
    objects = []
    rows = []
    by_url: dict[str, dict[str, Any]] = {}
    for doc_id, item in sorted(catalog["filings"].items()):
        doc_type = DOC_TYPE_MAP.get(_text(item.get("type")))
        if doc_type is None:
            raise ValueError(f"unknown filing type for {doc_id}: {item.get('type')}")
        period = _text(item.get("period"))
        period_end = _date_str(item.get("period_end")) or _period_end(period)
        period_start = _date_str(item.get("period_start")) or _period_start(period)
        announce = _date_str(item.get("announce_date"))
        if announce is None:
            raise ValueError(f"filing {doc_id} has no announce_date")
        obj_id = filing_id(doc_id)
        properties = {
            "doc_id": doc_id,
            "doc_type": doc_type,
            "type_raw": item.get("type"),
            "period": period,
            "period_start": period_start,
            "period_end": period_end,
            "announce_date": announce,
            "bytes": item.get("bytes"),
            "pages": item.get("pages"),
            "notes": item.get("notes"),
            "file_path": _relative(item.get("path")),
            "source": "data/catalog/002594_filings.json",
        }
        obj = _object(
            obj_id,
            "Filing",
            _text(item.get("title")) or doc_id,
            properties,
            valid_from=period_end,
            known_at=_timestamp(announce),
            recorded_at=generated_at,
        )
        row = {
            "object_id": obj_id,
            "version": 1,
            "company_id": COMPANY_ID,
            "doc_id": doc_id,
            "doc_type": doc_type,
            "period": period,
            "announce_date": announce,
            "title": _text(item.get("title")) or doc_id,
            "source_url": _text(item.get("url")) or None,
            "sha256": _text(item.get("sha256")) or None,
            "file_path": _relative(item.get("path")),
            "unit": _text(item.get("unit")) or None,
            "page_count": None,
            "supersedes_id": None,
        }
        objects.append(obj)
        rows.append(row)
        url = _text(item.get("url"))
        if url:
            by_url[url] = {"object_id": obj_id, "row": row}
    return objects, rows, by_url


def _build_facts(
    facts: pd.DataFrame,
    filing_ids: set[str],
    generated_at: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    objects = []
    rows = []
    for record in facts.to_dict(orient="records"):
        doc_id = _text(record.get("doc_id"))
        source_filing = filing_id(doc_id)
        if source_filing not in filing_ids:
            raise ValueError(f"fact references unknown filing {doc_id}")
        statement = _text(record.get("statement"))
        account_key = _text(record.get("account_key"))
        period = _text(record.get("fact_period"))
        column_role = _text(record.get("column_role")) or "current"
        if not statement or not account_key or not period:
            raise ValueError(f"incomplete fact row: {record}")
        unit = _text(record.get("unit_original"))
        if unit == "千元":
            multiplier = 1.0
        elif unit == "元":
            multiplier = 0.001
        else:
            raise ValueError(f"unsupported fact unit {unit!r} in {doc_id}")
        value = float(record["value"])
        announce = _date_str(record.get("announce_date"))
        pdf_page = int(record["pdf_page"])
        label_raw = _text(record.get("label_raw"))
        label_norm = _text(record.get("label_norm"))
        obj_id = fact_id(source_filing, statement, account_key, period, column_role)
        properties = {
            "report_period": _text(record.get("report_period")),
            "label_raw": label_raw,
            "label_norm": label_norm,
            "note_ref": record.get("note_ref"),
            "value_original": record.get("value_original"),
            "value_kyuan": record.get("value_kyuan"),
            "pdf_sha256": _text(record.get("pdf_sha256")),
            "source_url": _text(record.get("source_url")),
            "announce_date": announce,
            "bbox_y": record.get("bbox_y"),
            "row_text": record.get("row_text"),
            "unit_original": unit,
        }
        obj = _object(
            obj_id,
            "Fact",
            f"{label_norm or label_raw} · {period}",
            properties,
            valid_from=_period_end(period),
            known_at=_timestamp(announce),
            recorded_at=generated_at,
        )
        row = {
            "object_id": obj_id,
            "version": 1,
            "filing_id": source_filing,
            "statement": statement,
            "account_key": account_key,
            "account_label": label_norm or label_raw,
            "period": period,
            "column_role": column_role,
            "value": value,
            "unit": unit,
            "unit_multiplier": multiplier,
            "source_page": pdf_page,
            "source_label": label_raw,
            "assertion_type": "observed",
            "supersedes_id": None,
            "properties": {
                "value_original": record.get("value_original"),
                "value_kyuan": record.get("value_kyuan"),
                "report_period": _text(record.get("report_period")),
                "note_ref": _jsonable(record.get("note_ref")),
                "row_text": _text(record.get("row_text")),
                "pdf_sha256": _text(record.get("pdf_sha256")),
                "source_url": _text(record.get("source_url")),
                "announce_date": announce,
                "bbox_y": record.get("bbox_y"),
            },
        }
        objects.append(obj)
        rows.append(row)
    return objects, rows


def _financial_known_at(as_of: str, period: str | None, period_announce: dict[str, str]) -> str:
    if period:
        announce = period_announce.get(period)
        if announce and announce > as_of:
            return _timestamp(announce)
    return _timestamp(as_of)


def _build_semi_metric_values(
    semi: pd.DataFrame,
    registry: MetricRegistry,
    current_as_of: str,
    period_announce: dict[str, str],
    generated_at: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    objects: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    historical = semi[semi["date"].astype(str) != current_as_of].copy()
    for record in historical.to_dict(orient="records"):
        as_of = _date_str(record.get("date"))
        period = _text(record.get("period"))
        if as_of is None or not period:
            continue
        known_fin = _financial_known_at(as_of, period, period_announce)
        market_known = _timestamp(as_of)
        values = {
            "price_a": (record.get("price"), market_known, {}),
            "market_cap_a": (record.get("market_cap_yi"), market_known, {}),
            "shares_total": (float(record.get("shares")) / 1e8, market_known, {}),
            "net_profit_parent_ttm": (record.get("ttm_np_yi"), known_fin, {}),
            "revenue_ttm": (record.get("ttm_revenue_yi"), known_fin, {}),
            "parent_equity": (record.get("parent_equity_yi"), known_fin, {}),
            "eps_ttm": (record.get("eps"), known_fin, {}),
            "bvps": (record.get("bvps"), known_fin, {}),
            "pe_ttm_a": (record.get("pe"), known_fin, {}),
            "pb_a": (record.get("pb"), known_fin, {}),
            "implied_roe_a": (
                (float(record.get("pb")) * 0.07 + 0.03) * 100.0
                if record.get("pb") is not None
                else None,
                known_fin,
                {"coe": 0.10, "g": 0.03},
            ),
        }
        for key, (value, known_at, inputs) in values.items():
            built = _metric_record(
                registry,
                key,
                as_of,
                value,
                period=period,
                known_at=known_at,
                generated_at=generated_at,
                source="valuation_history_semi.csv",
                inputs={
                    "period": period,
                    "price_adj": record.get("price_adj"),
                    "source_row_date": as_of,
                    **inputs,
                },
            )
            if built is None:
                continue
            obj, row = built
            objects.append(obj)
            rows.append(row)
    return objects, rows


def _build_current_metric_values(
    valuation: dict[str, Any],
    registry: MetricRegistry,
    current_as_of: str,
    period_announce: dict[str, str],
    generated_at: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    quote = valuation["quote"]
    prices = valuation["prices"]
    shares = valuation["shares"]
    ttm = valuation["ttm"]
    multiples = valuation["multiples"]
    implied = valuation["implied"]
    a = multiples.iloc[0]
    h = multiples.iloc[1]
    blended = multiples.iloc[2]
    values: dict[str, tuple[Any, dict[str, Any]]] = {
        "price_a": (prices["a"], {"price_adj": prices["a"]}),
        "price_h_cny": (prices["h_cny"], {"h_price_hkd": prices["h_hkd"], "fx": quote.get("hkd_cny")}),
        "shares_total": (shares["total"] / 1e8, {}),
        "shares_a": (shares["a"] / 1e8, {}),
        "shares_h": (shares["h"] / 1e8, {}),
        "market_cap_a": (a["市值（亿元）"], {}),
        "market_cap_h": (h["市值（亿元）"], {}),
        "market_cap_blended": (blended["市值（亿元）"], {}),
        "pe_ttm_a": (a["P/E TTM"], {"pe_fy2027e": a["P/E FY2027E"]}),
        "pb_a": (a["P/B（2026Q3）"], {}),
        "pe_ttm_h": (h["P/E TTM"], {"pe_fy2027e": h["P/E FY2027E"]}),
        "pb_h": (h["P/B（2026Q3）"], {}),
        "implied_roe_a": (
            implied.iloc[0]["隐含ROE（COE 10%, g 3%）"] * 100.0,
            {"coe": 0.10, "g": 0.03},
        ),
        "implied_roe_h": (
            implied.iloc[1]["隐含ROE（COE 10%, g 3%）"] * 100.0,
            {"coe": 0.10, "g": 0.03},
        ),
        "ah_premium": (prices["premium"] * 100.0, {}),
        "net_profit_parent_ttm": (ttm["net_profit_parent"] / 1e8, {}),
        "revenue_ttm": (ttm["revenue"] / 1e8, {}),
        "parent_equity": (ttm["parent_equity"] / 1e8, {}),
        "eps_ttm": (ttm["eps"], {}),
        "bvps": (ttm["bvps"], {}),
    }
    objects = []
    rows = []
    for key, (value, inputs) in values.items():
        known_at = (
            _timestamp(current_as_of)
            if key in MARKET_METRIC_KEYS
            else _financial_known_at(current_as_of, CURRENT_PERIOD, period_announce)
        )
        built = _metric_record(
            registry,
            key,
            current_as_of,
            value,
            period=CURRENT_PERIOD,
            known_at=known_at,
            generated_at=generated_at,
            source="valuation_multiples.csv + 002594_quote.json",
            inputs=inputs,
        )
        if built is None:
            continue
        obj, row = built
        objects.append(obj)
        rows.append(row)
    return objects, rows


def _build_events_and_metrics(
    events: pd.DataFrame,
    catalog: dict[str, Any],
    filing_by_url: dict[str, dict[str, Any]],
    registry: MetricRegistry,
    generated_at: str,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, dict[str, str]],
]:
    event_objects: list[dict[str, Any]] = []
    event_rows: list[dict[str, Any]] = []
    metric_objects: list[dict[str, Any]] = []
    metric_rows: list[dict[str, Any]] = []
    metric_ids_by_event: dict[str, dict[str, str]] = {}
    for record in events.to_dict(orient="records"):
        event_date = _date_str(record.get("date"))
        reaction_date = _date_str(record.get("event_day"))
        if event_date is None:
            raise ValueError(f"event without date: {record}")
        type_raw = _text(record.get("type"))
        event_type = EVENT_TYPE_MAP.get(type_raw)
        if event_type is None:
            raise ValueError(f"unknown event type {type_raw!r}")
        title = _text(record.get("title"))
        obj_id = event_id(event_date, event_type, title)
        source_url = _text(record.get("source"))
        source_filing = filing_by_url.get(source_url, {}).get("object_id")
        properties = {
            "type_raw": type_raw,
            "timing": _text(record.get("timing")),
            "guidance": bool(record.get("guidance")),
            "mechanical": bool(record.get("mechanical")),
            "capital_raise": bool(record.get("capital_raise")),
            "period": _text(record.get("period")) or None,
            "ttm_pre_kyuan": record.get("ttm_pre_kyuan"),
            "ttm_post_kyuan": record.get("ttm_post_kyuan"),
            "mc_pre_yi": record.get("mc_pre_yi"),
            "mc_post_yi": record.get("mc_post_yi"),
            "pe_pre": record.get("pe_pre"),
            "pe_post": record.get("pe_post"),
            "price_5d": record.get("price_5d"),
            "price_20d": record.get("price_20d"),
            "window_5d_end": record.get("window_5d_end"),
            "window_20d_end": record.get("window_20d_end"),
            "days_after": record.get("days_after"),
            "truncated_5d": bool(record.get("truncated_5d")),
            "truncated_20d": bool(record.get("truncated_20d")),
            "low_yi": record.get("low_yi"),
            "high_yi": record.get("high_yi"),
            "mid_yi": record.get("mid_yi"),
            "expected_direction": _text(record.get("expected_direction")) or None,
            "description": _text(record.get("description")),
            "source": source_url,
        }
        obj = _object(
            obj_id,
            "Event",
            title,
            properties,
            valid_from=event_date,
            known_at=_timestamp(event_date),
            recorded_at=generated_at,
        )
        row = {
            "object_id": obj_id,
            "version": 1,
            "company_id": COMPANY_ID,
            "event_key": slug(title),
            "event_type": event_type,
            "announce_date": event_date,
            "effective_date": event_date,
            "market_reaction_date": reaction_date,
            "title": title,
            "source_url": source_url or None,
            "source_filing_id": source_filing,
            "status": "confirmed",
            "mechanical": bool(record.get("mechanical")),
            "direction": DIRECTION_MAP.get(_text(record.get("direction")), "unknown"),
            "summary": _text(record.get("description")) or None,
            "properties": _jsonable(
                {
                    "timing": _text(record.get("timing")),
                    "guidance": bool(record.get("guidance")),
                    "capital_raise": bool(record.get("capital_raise")),
                    "period": _text(record.get("period")) or None,
                    "low_yi": record.get("low_yi"),
                    "high_yi": record.get("high_yi"),
                    "mid_yi": record.get("mid_yi"),
                    "window_5d_end": record.get("window_5d_end"),
                    "window_20d_end": record.get("window_20d_end"),
                    "days_after": record.get("days_after"),
                    "truncated_5d": bool(record.get("truncated_5d")),
                    "truncated_20d": bool(record.get("truncated_20d")),
                }
            ),
        }
        event_objects.append(obj)
        event_rows.append(row)

        metric_ids: dict[str, str] = {}
        base_values = {
            "price_a": (record.get("price_post"), {"price_pre": record.get("price_pre"), "price_post": record.get("price_post")}),
            "shares_total": (
                None if _is_missing(record.get("shares_post")) else float(record["shares_post"]) / 1e8,
                {"shares_pre": record.get("shares_pre"), "shares_post": record.get("shares_post")},
            ),
            "market_cap_a": (record.get("mc_post_yi"), {"mc_pre_yi": record.get("mc_pre_yi"), "mc_post_yi": record.get("mc_post_yi")}),
            "pe_ttm_a": (record.get("pe_post"), {"pe_pre": record.get("pe_pre"), "pe_post": record.get("pe_post")}),
            "pb_a": (record.get("pb_post"), {"pb_pre": record.get("pb_pre"), "pb_post": record.get("pb_post")}),
            "net_profit_parent_ttm": (
                None if _is_missing(record.get("ttm_post_kyuan")) else float(record["ttm_post_kyuan"]) / 1e5,
                {"ttm_pre_kyuan": record.get("ttm_pre_kyuan"), "ttm_post_kyuan": record.get("ttm_post_kyuan")},
            ),
        }
        event_values = {
            "event_price_1d": (record.get("price_1d") * 100.0 if not _is_missing(record.get("price_1d")) else None, {}),
            "event_price_5d": (record.get("price_5d") * 100.0 if not _is_missing(record.get("price_5d")) else None, {}),
            "event_price_20d": (record.get("price_20d") * 100.0 if not _is_missing(record.get("price_20d")) else None, {}),
            "event_pe_jump_1d": (record.get("pe_jump_1d") * 100.0 if not _is_missing(record.get("pe_jump_1d")) else None, {}),
            "event_pe_jump_5d": (record.get("pe_jump_5d") * 100.0 if not _is_missing(record.get("pe_jump_5d")) else None, {}),
            "event_pe_jump_20d": (record.get("pe_jump_20d") * 100.0 if not _is_missing(record.get("pe_jump_20d")) else None, {}),
            "event_pb_jump_1d": (record.get("pb_jump_1d") * 100.0 if not _is_missing(record.get("pb_jump_1d")) else None, {}),
            "event_mc_change_yi": (record.get("mc_change_yi"), {}),
            "event_mc_change_5d_yi": (record.get("mc_change_5d_yi"), {}),
            "event_mc_change_20d_yi": (record.get("mc_change_20d_yi"), {}),
            "event_price_effect_yi": (record.get("price_effect_yi"), {}),
            "event_share_effect_yi": (record.get("share_effect_yi"), {}),
            "event_fundamental_effect_yi": (record.get("fundamental_effect_yi"), {"np_revision": record.get("np_revision")}),
            "event_rerating_effect_yi": (record.get("rerating_effect_yi"), {"pe_jump_1d": record.get("pe_jump_1d")}),
        }
        event_period = _text(record.get("period")) or None
        event_scope = f"event:{slug(title)}"
        reaction_known = _timestamp(reaction_date or event_date)
        known_by_key = {key: reaction_known for key in {**base_values, **event_values}}
        if not _is_missing(record.get("window_5d_end")):
            for key in WINDOW_5D_EVENT_METRICS:
                known_by_key[key] = _timestamp(_text(record.get("window_5d_end")))
        if not _is_missing(record.get("window_20d_end")):
            for key in WINDOW_20D_EVENT_METRICS:
                known_by_key[key] = _timestamp(_text(record.get("window_20d_end")))
        window_quality = {
            **{
                key: {
                    "window": "5d",
                    "window_end": record.get("window_5d_end"),
                    "truncated": bool(record.get("truncated_5d")),
                    "days_after": record.get("days_after"),
                }
                for key in WINDOW_5D_EVENT_METRICS
            },
            **{
                key: {
                    "window": "20d",
                    "window_end": record.get("window_20d_end"),
                    "truncated": bool(record.get("truncated_20d")),
                    "days_after": record.get("days_after"),
                }
                for key in WINDOW_20D_EVENT_METRICS
            },
        }
        for key, (value, inputs) in {**base_values, **event_values}.items():
            built = _metric_record(
                registry,
                key,
                event_date,
                value,
                period=event_period,
                known_at=known_by_key.get(key, reaction_known),
                generated_at=generated_at,
                source="valuation_history_events.csv",
                inputs={**inputs, **window_quality.get(key, {}), "event_id": obj_id},
                scope=event_scope,
            )
            if built is None:
                continue
            metric_obj, metric_row = built
            metric_objects.append(metric_obj)
            metric_rows.append(metric_row)
            metric_ids[key] = metric_row["object_id"]
        metric_ids_by_event[obj_id] = metric_ids
    return event_objects, event_rows, metric_objects, metric_rows, metric_ids_by_event


def _build_scenarios_and_valuations(
    valuation: dict[str, Any],
    current_as_of: str,
    generated_at: str,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
]:
    scenario_configs = {}
    for name in SCENARIO_NAMES:
        path = CONFIG_DIR / "scenarios" / f"{name}.yaml"
        scenario_configs[name] = yaml.safe_load(path.read_text(encoding="utf-8"))
    scenarios_df = valuation["scenarios"]
    expected = valuation["expected_returns"]
    multiples = valuation["multiples"]
    implied = valuation["implied"]
    quote = valuation["quote"]
    shares = float(valuation["shares"]["total"])
    price = float(quote["a_price_cny"])
    market_cap = float(multiples.iloc[0]["市值（亿元）"])
    pb = float(multiples.iloc[0]["P/B（2026Q3）"])
    implied_roe = float(implied.iloc[0]["隐含ROE（COE 10%, g 3%）"])
    expected_row = expected[
        (expected["口径"] == "A股（全部按A价）")
        & (expected["退出P/E（2030E）"] == "15x")
    ].iloc[0]

    scenario_objects: list[dict[str, Any]] = []
    scenario_rows: list[dict[str, Any]] = []
    valuation_objects: list[dict[str, Any]] = []
    valuation_rows: list[dict[str, Any]] = []
    for name in SCENARIO_NAMES:
        label = SCENARIO_LABELS[name]
        config = scenario_configs[name]
        sub = scenarios_df[scenarios_df["情景"] == label].set_index("期间")
        if "FY2027E" not in sub.index or "FY2030E" not in sub.index:
            raise ValueError(f"scenario {name} lacks FY2027E/FY2030E rows")
        eps_2027 = float(sub.loc["FY2027E", "EPS（元）"])
        np_2027 = float(sub.loc["FY2027E", "归母净利（亿元）"])
        eps_2030 = float(sub.loc["FY2030E", "EPS（元）"])
        np_2030 = float(sub.loc["FY2030E", "归母净利（亿元）"])
        scenario_obj_id = scenario_id(name, 1)
        scenario_properties = {
            "company_id": COMPANY_ID,
            "name": name,
            "label": label,
            "source": f"config/scenarios/{name}.yaml",
            "driver_count": len(config.get("q4_2026") or {}) + sum(
                len(v) for v in (config.get("years") or {}).values()
            ),
        }
        scenario_obj = _object(
            scenario_obj_id,
            "Scenario",
            f"{label}情景 ({name})",
            scenario_properties,
            valid_from=current_as_of,
            known_at=generated_at,
            recorded_at=generated_at,
        )
        scenario_row = {
            "object_id": scenario_obj_id,
            "version": 1,
            "company_id": COMPANY_ID,
            "name": name,
            "scenario_version": 1,
            "status": "approved",
            "as_of": current_as_of,
            "owner": "valuation",
            "currency": "CNY",
            "drivers": _jsonable(config),
            "approved_by": "system:migration",
            "approved_at": generated_at,
            "supersedes_id": None,
        }
        scenario_objects.append(scenario_obj)
        scenario_rows.append(scenario_row)

        valuation_obj_id = valuation_id(SECURITY_A, scenario_obj_id, current_as_of)
        valuation_properties = {
            "security_id": SECURITY_A,
            "scenario_id": scenario_obj_id,
            "as_of": current_as_of,
            "price": price,
            "market_cap_yi": market_cap,
            "pe_fy2027e": price / eps_2027,
            "pb": pb,
            "implied_roe": implied_roe,
            "expected_return": float(expected_row["价格年化回报"]),
            "status": "draft",
        }
        valuation_obj = _object(
            valuation_obj_id,
            "Valuation",
            f"{label}情景估值 @ {current_as_of}",
            valuation_properties,
            valid_from=current_as_of,
            known_at=generated_at,
            recorded_at=generated_at,
        )
        valuation_row = {
            "object_id": valuation_obj_id,
            "version": 1,
            "security_id": SECURITY_A,
            "scenario_id": scenario_obj_id,
            "as_of": current_as_of,
            "price": price,
            "shares": shares,
            "market_cap": market_cap,
            "pe": price / eps_2027,
            "pb": pb,
            "implied_roe": implied_roe,
            "expected_return": float(expected_row["价格年化回报"]),
            "status": "draft",
            "published_at": None,
            "inputs": _jsonable(
                {
                    "scenario_label": label,
                    "pe_basis": "FY2027E",
                    "market_cap_basis": "A股价格口径",
                    "periods": {
                        "FY2027E": {"net_profit_parent_yi": np_2027, "eps": eps_2027},
                        "FY2030E": {"net_profit_parent_yi": np_2030, "eps": eps_2030},
                    },
                    "exit_pe": 15,
                    "target_price_2030e": float(expected_row["2030E目标价"]),
                    "expected_return_price": float(expected_row["价格年化回报"]),
                    "expected_return_total": float(expected_row["含股息年化回报"]),
                    "implied_roe_assumptions": {"coe": 0.10, "g": 0.03},
                    "units": {
                        "price": "元/股",
                        "market_cap": "亿元",
                        "implied_roe": "decimal",
                        "expected_return": "decimal",
                    },
                    "source": "valuation_scenarios.csv + valuation_expected_returns.csv",
                }
            ),
            "supersedes_id": None,
        }
        valuation_objects.append(valuation_obj)
        valuation_rows.append(valuation_row)
    return scenario_objects, scenario_rows, valuation_objects, valuation_rows


SCENARIO_METRIC_PERIODS = ("FY2027E", "FY2030E")


def _build_scenario_metric_values(
    scenario_rows: list[dict[str, Any]],
    scenarios_df: pd.DataFrame,
    registry: MetricRegistry,
    current_as_of: str,
    generated_at: str,
    *,
    known_metric_ids: set[str] | None = None,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[tuple[str, str, str], str],
]:
    """Materialize scenario outputs as scoped metrics.

    IDs include the scenario object ID as scope, e.g.
    ``metric:scenario_eps:2030-12-31:scenario:base:v1:v1``, so base/bear/bull
    cannot collide even on the same as-of date.
    """
    objects: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    metric_ids: dict[tuple[str, str, str], str] = {}
    shares_metric_id = metric_id("shares_total", current_as_of)
    for scenario in scenario_rows:
        label = SCENARIO_LABELS.get(scenario["name"], scenario["name"])
        sub = scenarios_df[scenarios_df["情景"] == label].set_index("期间")
        scope = scenario["object_id"]
        known_at = _text(scenario.get("approved_at")) or generated_at
        for period in SCENARIO_METRIC_PERIODS:
            if period not in sub.index:
                continue
            record = sub.loc[period]
            as_of = _period_end(period) or period
            values = {
                "scenario_revenue": record.get("营业收入（亿元）"),
                "scenario_net_profit_parent": record.get("归母净利（亿元）"),
                "scenario_eps": record.get("EPS（元）"),
                "scenario_value": record.get("15x"),
            }
            inputs = {
                "scenario_id": scope,
                "scenario_name": scenario["name"],
                "period": period,
                "exit_pe": 15.0 if "scenario_value" in values else None,
            }
            for key, value in values.items():
                built = _metric_record(
                    registry,
                    key,
                    as_of,
                    value,
                    period=period,
                    known_at=known_at,
                    generated_at=generated_at,
                    source="valuation_scenarios.csv",
                    inputs=inputs,
                    scope=scope,
                )
                if built is None:
                    continue
                obj, row = built
                objects.append(obj)
                rows.append(row)
                metric_ids[(scope, key, period)] = row["object_id"]
            dependency_pairs = (
                ("scenario_net_profit_parent", "scenario_revenue"),
                ("scenario_eps", "scenario_net_profit_parent"),
                ("scenario_value", "scenario_eps"),
            )
            for dependent, dependency in dependency_pairs:
                source_id = metric_ids.get((scope, dependent, period))
                target_id = metric_ids.get((scope, dependency, period))
                if source_id and target_id:
                    links.append(
                        _link(
                            source_id,
                            "DERIVED_FROM",
                            target_id,
                            known_at=known_at,
                            valid_from=as_of,
                            properties={"dependency": dependency},
                            source_id=source_id,
                            recorded_at=generated_at,
                        )
                    )
            eps_id = metric_ids.get((scope, "scenario_eps", period))
            if eps_id and (
                known_metric_ids is None or shares_metric_id in known_metric_ids
            ):
                links.append(
                    _link(
                        eps_id,
                        "DERIVED_FROM",
                        shares_metric_id,
                        known_at=known_at,
                        valid_from=as_of,
                        properties={"dependency": "shares_total"},
                        source_id=eps_id,
                        recorded_at=generated_at,
                    )
                )
    return objects, rows, links, metric_ids


def build_assumptions_for_scenario(
    scenario: dict[str, Any],
    driver_registry: MetricRegistry,
    generated_at: str,
    *,
    target_objects: dict[tuple[str, str], dict[str, Any]] | None = None,
    supersedes: dict[tuple[str, str], str] | None = None,
    create_targets: bool = True,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[tuple[str, str], dict[str, Any]],
]:
    objects: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    targets = target_objects if target_objects is not None else {}
    supersedes = supersedes or {}
    scenario_id = scenario["object_id"]
    config = scenario.get("drivers") or {}
    sections = [("q4_2026", "Q4_2026", "2026-12-31")]
    for year in sorted((config.get("years") or {}).keys()):
        sections.append((f"years.{year}", f"FY{year}E", f"{year}-12-31"))
    created_at = generated_at
    for section_key, period, as_of in sections:
        if section_key == "q4_2026":
            section = config.get("q4_2026") or {}
        else:
            year = section_key.split(".")[-1]
            section = (config.get("years") or {}).get(year) or {}
        for driver_key in sorted(section):
            metric_key = f"driver_{driver_key}"
            definition = driver_registry.require(metric_key)
            raw_value = section[driver_key]
            if _is_missing(raw_value):
                continue
            value = float(raw_value)
            if definition.unit == "%":
                value *= 100.0
            target_id = metric_id(metric_key, as_of)
            if (metric_key, as_of) not in targets and create_targets:
                target_obj = _object(
                    target_id,
                    "Metric",
                    f"{definition.label} driver @ {period}",
                    {
                        "metric_key": metric_key,
                        "label": definition.label,
                        "unit": definition.unit,
                        "as_of": as_of,
                        "period": period,
                        "assertion_type": "estimated",
                        "formula": definition.formula,
                        "scenario_driver": True,
                        "source": "scenario_driver_registry.yaml",
                    },
                    valid_from=as_of,
                    known_at=created_at,
                    recorded_at=created_at,
                )
                targets[(metric_key, as_of)] = target_obj
                objects.append(target_obj)
            assumption_obj_id = assumption_id(scenario_id, "driver", metric_key, period)
            assumption_obj = _object(
                assumption_obj_id,
                "Assumption",
                f"{definition.label} · {period}",
                {
                    "scenario_id": scenario_id,
                    "metric_key": metric_key,
                    "period": period,
                    "value": value,
                    "unit": definition.unit,
                    "method": "model",
                    "confidence": 1.0,
                    "owner": "valuation",
                    "source": f"config/scenarios/{scenario['name']}.yaml",
                    "driver_key": driver_key,
                },
                valid_from=as_of,
                known_at=created_at,
                recorded_at=created_at,
            )
            objects.append(assumption_obj)
            rows.append(
                {
                    "object_id": assumption_obj_id,
                    "version": 1,
                    "scenario_id": scenario_id,
                    "target_object_id": target_id,
                    "metric_key": metric_key,
                    "metric_definition_version": 1,
                    "period": period,
                    "value": value,
                    "unit": definition.unit,
                    "method": "model",
                    "confidence": 1.0,
                    "owner": "valuation",
                    "rationale": f"migrated from config/scenarios/{scenario['name']}.yaml:{section_key}.{driver_key}",
                    "supersedes_id": supersedes.get((metric_key, period)),
                }
            )
            links.append(
                _link(
                    scenario_id,
                    "ASSUMES",
                    assumption_obj_id,
                    known_at=created_at,
                    valid_from=as_of,
                    recorded_at=created_at,
                    properties={"metric_key": metric_key, "period": period},
                )
            )
            links.append(
                _link(
                    assumption_obj_id,
                    "TARGETS",
                    target_id,
                    known_at=created_at,
                    valid_from=as_of,
                    recorded_at=created_at,
                    properties={"metric_key": metric_key},
                )
            )
    return objects, rows, links, targets


def _build_assumptions(
    scenario_rows: list[dict[str, Any]],
    driver_registry: MetricRegistry,
    generated_at: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    objects: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    target_objects: dict[tuple[str, str], dict[str, Any]] = {}
    for scenario in scenario_rows:
        scenario_objects, scenario_rows_, scenario_links, target_objects = (
            build_assumptions_for_scenario(
                scenario,
                driver_registry,
                generated_at,
                target_objects=target_objects,
            )
        )
        objects.extend(scenario_objects)
        rows.extend(scenario_rows_)
        links.extend(scenario_links)
    return objects, rows, links


def _link_metric_dependencies(
    metric_rows: list[dict[str, Any]],
    generated_at: str,
) -> list[dict[str, Any]]:
    index = {
        (row["metric_key"], row["as_of"], row.get("scope") or ""): row["object_id"]
        for row in metric_rows
    }
    links = []
    for row in metric_rows:
        scope = row.get("scope") or ""
        for dependency in DERIVED_LINKS.get(row["metric_key"], ()):
            target = index.get((dependency, row["as_of"], scope))
            if target is None:
                continue
            links.append(
                _link(
                    row["object_id"],
                    "DERIVED_FROM",
                    target,
                    known_at=row["computed_at"],
                    valid_from=row["as_of"],
                    properties={"dependency": dependency},
                    source_id=row["object_id"],
                    recorded_at=generated_at,
                )
            )
    return links


def _ttm_periods(period: str) -> list[str]:
    if period.startswith("FY") and period[2:].isdigit():
        return [period]
    if "_" not in period:
        return []
    kind, year_text = period.rsplit("_", 1)
    if not year_text.isdigit():
        return []
    year = int(year_text)
    return [f"FY{year - 1}", f"{kind}_{year - 1}", period]


FACT_LINEAGE_METRICS: dict[str, tuple[str, str]] = {
    "revenue_ttm": ("is", "revenue"),
    "net_profit_parent_ttm": ("is", "net_profit_parent"),
    "parent_equity": ("bs", "parent_equity_total"),
}


def _build_fact_lineage_links(
    metric_rows: list[dict[str, Any]],
    metric_objects: list[dict[str, Any]],
    facts: pd.DataFrame,
    generated_at: str,
) -> list[dict[str, Any]]:
    """Link TTM/equity metrics to the exact facts they consume.

    The fact index mirrors ``OntologyStore.ttm``: use current-column facts and
    pick the latest announcement available at the metric's known_at.
    """
    fact_by_key: dict[tuple[str, str, str], list[tuple[str, str]]] = {}
    for record in facts.to_dict(orient="records"):
        statement = _text(record.get("statement"))
        account_key = _text(record.get("account_key"))
        period = _text(record.get("fact_period"))
        column_role = _text(record.get("column_role")) or "current"
        if column_role != "current" or not statement or not account_key or not period:
            continue
        announce = _date_str(record.get("announce_date"))
        if announce is None:
            continue
        fid = fact_id(
            filing_id(_text(record.get("doc_id"))),
            statement,
            account_key,
            period,
            column_role,
        )
        fact_by_key.setdefault((statement, account_key, period), []).append(
            (announce, fid)
        )
    for candidates in fact_by_key.values():
        candidates.sort(key=lambda item: item[0])

    known_by_metric = {
        obj["object_id"]: obj["known_at"] for obj in metric_objects
    }
    links: list[dict[str, Any]] = []
    for row in metric_rows:
        target = FACT_LINEAGE_METRICS.get(row["metric_key"])
        period = row.get("period")
        if target is None or not period:
            continue
        statement, account_key = target
        metric_id_value = row["object_id"]
        known_at = known_by_metric.get(metric_id_value)
        if known_at is None:
            continue
        periods = (
            _ttm_periods(period)
            if row["metric_key"].endswith("_ttm")
            else [period]
        )
        for fact_period in periods:
            candidates = fact_by_key.get((statement, account_key, fact_period), [])
            available = [
                (announce, fid)
                for announce, fid in candidates
                if announce <= known_at[:10]
            ]
            if not available:
                continue
            _, fact_object_id = max(available, key=lambda item: item[0])
            links.append(
                _link(
                    metric_id_value,
                    "DERIVED_FROM",
                    fact_object_id,
                    known_at=known_at,
                    valid_from=row["as_of"],
                    properties={
                        "dependency": "fact",
                        "statement": statement,
                        "account_key": account_key,
                        "period": fact_period,
                    },
                    source_id=metric_id_value,
                    recorded_at=generated_at,
                )
            )
    return links


def _build_sources() -> dict[str, str]:
    candidates = [
        ROOT / "config" / "companies" / "002594.yaml",
        ROOT / "config" / "chart_of_accounts.yaml",
        ROOT / "config" / "events" / "002594_events.yaml",
        ROOT / "config" / "scenarios" / "base.yaml",
        ROOT / "config" / "scenarios" / "bear.yaml",
        ROOT / "config" / "scenarios" / "bull.yaml",
        ROOT / "config" / "ontology" / "metric_registry.yaml",
        ROOT / "config" / "ontology" / "scenario_driver_registry.yaml",
        ROOT / "docs" / "ontology" / "schema.sql",
        DATA_DIR / "catalog" / "002594_filings.json",
        DATA_DIR / "extracted" / "002594" / "facts.csv",
        DATA_DIR / "extracted" / "002594" / "statements_wide.json",
        DATA_DIR / "extracted" / "002594" / "notes.json",
        DATA_DIR / "extracted" / "002594" / "monthly_sales.csv",
        DATA_DIR / "market" / "002594_quote.json",
        DATA_DIR / "market" / "002594_prices_unadjusted.csv",
        DATA_DIR / "market" / "1211_hk_prices_unadjusted.csv",
        DATA_DIR / "market" / "HKDCNY_frankfurter.csv",
    ]
    sources = {}
    for path in candidates:
        if path.exists():
            sources[str(path.relative_to(ROOT))] = _hash_file(path)
    return sources


def _check(
    name: str,
    passed: bool,
    *,
    expected: Any = None,
    actual: Any = None,
    detail: Any = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "passed": bool(passed),
        "expected": _jsonable(expected),
        "actual": _jsonable(actual),
        "detail": _jsonable(detail),
    }


def _max_diff(pairs: Iterable[tuple[float, float]]) -> float:
    return max((abs(float(a) - float(b)) for a, b in pairs), default=0.0)


def _build_parity(
    *,
    facts: pd.DataFrame,
    semi: pd.DataFrame,
    events: pd.DataFrame,
    valuation: dict[str, Any],
    catalog: dict[str, Any],
    typed: dict[str, list[dict[str, Any]]],
    objects: list[dict[str, Any]],
    links: list[dict[str, Any]],
    metric_rows: list[dict[str, Any]],
    metric_keys: set[str],
) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    object_ids = [obj["object_id"] for obj in objects]
    object_types = {obj["object_id"]: obj["object_type"] for obj in objects}
    object_id_set = set(object_ids)
    link_keys = [
        (l["from_object_id"], l["link_type"], l["to_object_id"], l["version"])
        for l in links
    ]
    checks.append(_check("object_ids_unique", len(object_ids) == len(object_id_set), expected=len(object_ids), actual=len(object_id_set)))
    checks.append(_check("link_keys_unique", len(link_keys) == len(set(link_keys)), expected=len(link_keys), actual=len(set(link_keys))))
    typed_object_rows = [
        row
        for table, rows in typed.items()
        if table != "metric_definition"
        for row in rows
    ]
    checks.append(
        _check(
            "typed_rows_are_backed_by_objects",
            all(row["object_id"] in object_id_set for row in typed_object_rows),
        )
    )
    expected_typed_types = {
        "company": "Company",
        "security": "Security",
        "segment": "Segment",
        "filing": "Filing",
        "fact": "Fact",
        "metric_value": "Metric",
        "event": "Event",
        "scenario": "Scenario",
        "valuation": "Valuation",
        "assumption": "Assumption",
    }
    bad_typed_types = [
        {"table": table, "object_id": row["object_id"], "actual": object_types.get(row["object_id"])}
        for table, rows in typed.items()
        if table in expected_typed_types
        for row in rows
        if object_types.get(row["object_id"]) != expected_typed_types[table]
    ]
    checks.append(
        _check(
            "typed_table_object_types_match",
            not bad_typed_types,
            actual=len(bad_typed_types),
        )
    )

    bad_endpoints = [
        l for l in links if l["from_object_id"] not in object_id_set or l["to_object_id"] not in object_id_set
    ]
    checks.append(_check("link_endpoints_exist", not bad_endpoints, actual=len(bad_endpoints)))

    bad_link_types = [l for l in links if l["link_type"] not in LINK_ENDPOINTS]
    checks.append(_check("link_types_known", not bad_link_types, actual=len(bad_link_types)))
    bad_endpoint_types = []
    for l in links:
        if l["link_type"] not in LINK_ENDPOINTS:
            continue
        allowed_from, allowed_to = LINK_ENDPOINTS[l["link_type"]]
        if not object_types.get(l["from_object_id"]) in allowed_from:
            bad_endpoint_types.append({**l, "bad_end": "from"})
        elif not object_types.get(l["to_object_id"]) in allowed_to:
            bad_endpoint_types.append({**l, "bad_end": "to"})
    checks.append(_check("link_endpoint_types_match", not bad_endpoint_types, actual=len(bad_endpoint_types)))
    checks.append(
        _check(
            "link_no_self_loops",
            all(l["from_object_id"] != l["to_object_id"] for l in links),
            actual=sum(1 for l in links if l["from_object_id"] == l["to_object_id"]),
        )
    )

    fact_rows = typed.get("fact", [])
    fact_by_object = {row["object_id"]: row for row in fact_rows}
    pairs = []
    for source in facts.to_dict(orient="records"):
        obj_id = fact_id(
            filing_id(_text(source.get("doc_id"))),
            _text(source.get("statement")),
            _text(source.get("account_key")),
            _text(source.get("fact_period")),
            _text(source.get("column_role")) or "current",
        )
        migrated = fact_by_object.get(obj_id)
        if migrated is None:
            continue
        pairs.append(
            (
                float(migrated["value"]) * float(migrated["unit_multiplier"]),
                float(source["value_kyuan"]),
            )
        )
    fact_diff = _max_diff(pairs)
    checks.append(
        _check(
            "fact_count",
            len(fact_rows) == len(facts) == len(pairs),
            expected=len(facts),
            actual=len(fact_rows),
            detail={"matched": len(pairs)},
        )
    )
    checks.append(
        _check(
            "fact_value_parity_kyuan",
            fact_diff <= 1e-6,
            expected=0.0,
            actual=fact_diff,
        )
    )

    fact_business_keys = [
        (
            row["filing_id"],
            row["statement"],
            row["account_key"],
            row["period"],
            row["column_role"],
        )
        for row in fact_rows
    ]
    checks.append(
        _check(
            "fact_business_keys_unique",
            len(fact_business_keys) == len(set(fact_business_keys)),
            expected=len(fact_business_keys),
            actual=len(set(fact_business_keys)),
        )
    )

    filing_rows = typed.get("filing", [])
    checks.append(
        _check(
            "filing_count",
            len(filing_rows) == len(catalog["filings"]),
            expected=len(catalog["filings"]),
            actual=len(filing_rows),
        )
    )

    event_rows = typed.get("event", [])
    checks.append(
        _check(
            "event_count",
            len(event_rows) == len(events),
            expected=len(events),
            actual=len(event_rows),
        )
    )
    checks.append(
        _check(
            "events_have_source",
            all(row.get("source_url") or row.get("source_filing_id") for row in event_rows),
            actual=sum(1 for row in event_rows if not (row.get("source_url") or row.get("source_filing_id"))),
        )
    )
    event_business_keys = [
        (row["company_id"], row["event_type"], row["announce_date"], row["event_key"])
        for row in event_rows
    ]
    checks.append(
        _check(
            "event_business_keys_unique",
            len(event_business_keys) == len(set(event_business_keys)),
            expected=len(event_business_keys),
            actual=len(set(event_business_keys)),
        )
    )

    bad_metric_keys = [row for row in metric_rows if row["metric_key"] not in metric_keys]
    checks.append(
        _check(
            "metric_values_have_definitions",
            not bad_metric_keys,
            actual=len(bad_metric_keys),
        )
    )
    metric_business_keys = [
        (row["metric_key"], row["as_of"], row.get("scope") or "") for row in metric_rows
    ]
    checks.append(
        _check(
            "metric_business_keys_unique",
            len(metric_business_keys) == len(set(metric_business_keys)),
            expected=len(metric_business_keys),
            actual=len(set(metric_business_keys)),
        )
    )
    metric_index = {
        (row["metric_key"], row["as_of"], row.get("scope") or ""): row["value"]
        for row in metric_rows
    }
    current_as_of = _date_str(valuation["quote"].get("as_of_a")) or "2026-12-01"

    semi_pairs = []
    historical = semi[semi["date"].astype(str) != current_as_of]
    for record in historical.to_dict(orient="records"):
        as_of = _date_str(record.get("date"))
        if as_of is None:
            continue
        expected_values = {
            "price_a": record.get("price"),
            "market_cap_a": record.get("market_cap_yi"),
            "shares_total": float(record["shares"]) / 1e8,
            "net_profit_parent_ttm": record.get("ttm_np_yi"),
            "revenue_ttm": record.get("ttm_revenue_yi"),
            "parent_equity": record.get("parent_equity_yi"),
            "eps_ttm": record.get("eps"),
            "bvps": record.get("bvps"),
            "pe_ttm_a": record.get("pe"),
            "pb_a": record.get("pb"),
            "implied_roe_a": (float(record["pb"]) * 0.07 + 0.03) * 100.0,
        }
        for key, expected in expected_values.items():
            actual = metric_index.get((key, as_of, ""))
            if actual is not None and expected is not None:
                semi_pairs.append((actual, expected))
    semi_diff = _max_diff(semi_pairs)
    checks.append(
        _check(
            "semi_metric_parity",
            semi_diff <= 1e-6,
            expected=0.0,
            actual=semi_diff,
            detail={"points": len(historical)},
        )
    )

    multiples = valuation["multiples"]
    implied = valuation["implied"]
    prices = valuation["prices"]
    ttm = valuation["ttm"]
    shares = valuation["shares"]
    a = multiples.iloc[0]
    h = multiples.iloc[1]
    blended = multiples.iloc[2]
    current_expected = {
        "price_a": prices["a"],
        "price_h_cny": prices["h_cny"],
        "shares_total": shares["total"] / 1e8,
        "shares_a": shares["a"] / 1e8,
        "shares_h": shares["h"] / 1e8,
        "market_cap_a": a["市值（亿元）"],
        "market_cap_h": h["市值（亿元）"],
        "market_cap_blended": blended["市值（亿元）"],
        "pe_ttm_a": a["P/E TTM"],
        "pb_a": a["P/B（2026Q3）"],
        "pe_ttm_h": h["P/E TTM"],
        "pb_h": h["P/B（2026Q3）"],
        "implied_roe_a": implied.iloc[0]["隐含ROE（COE 10%, g 3%）"] * 100.0,
        "implied_roe_h": implied.iloc[1]["隐含ROE（COE 10%, g 3%）"] * 100.0,
        "ah_premium": prices["premium"] * 100.0,
        "net_profit_parent_ttm": ttm["net_profit_parent"] / 1e8,
        "revenue_ttm": ttm["revenue"] / 1e8,
        "parent_equity": ttm["parent_equity"] / 1e8,
        "eps_ttm": ttm["eps"],
        "bvps": ttm["bvps"],
    }
    current_pairs = [
        (metric_index[(key, current_as_of, "")], value)
        for key, value in current_expected.items()
        if (key, current_as_of, "") in metric_index
    ]
    current_diff = _max_diff(current_pairs)
    checks.append(
        _check(
            "current_metric_parity",
            len(current_pairs) == len(current_expected) and current_diff <= 1e-6,
            expected=len(current_expected),
            actual=len(current_pairs),
            detail={"max_abs_diff": current_diff},
        )
    )

    event_pairs = []
    for record in events.to_dict(orient="records"):
        as_of = _date_str(record.get("date"))
        if as_of is None:
            continue
        event_scope = f"event:{slug(_text(record.get('title')))}"
        expected_values = {
            "price_a": record.get("price_post"),
            "shares_total": float(record["shares_post"]) / 1e8,
            "market_cap_a": record.get("mc_post_yi"),
            "pe_ttm_a": record.get("pe_post"),
            "pb_a": record.get("pb_post"),
            "net_profit_parent_ttm": None if _is_missing(record.get("ttm_post_kyuan")) else float(record["ttm_post_kyuan"]) / 1e5,
            "event_price_1d": float(record["price_1d"]) * 100.0,
            "event_price_5d": float(record["price_5d"]) * 100.0,
            "event_price_20d": float(record["price_20d"]) * 100.0,
            "event_pe_jump_1d": float(record["pe_jump_1d"]) * 100.0,
            "event_pe_jump_5d": float(record["pe_jump_5d"]) * 100.0,
            "event_pe_jump_20d": float(record["pe_jump_20d"]) * 100.0,
            "event_pb_jump_1d": float(record["pb_jump_1d"]) * 100.0,
            "event_mc_change_yi": record.get("mc_change_yi"),
            "event_mc_change_5d_yi": record.get("mc_change_5d_yi"),
            "event_mc_change_20d_yi": record.get("mc_change_20d_yi"),
            "event_price_effect_yi": record.get("price_effect_yi"),
            "event_share_effect_yi": record.get("share_effect_yi"),
            "event_fundamental_effect_yi": record.get("fundamental_effect_yi"),
            "event_rerating_effect_yi": record.get("rerating_effect_yi"),
        }
        for key, expected in expected_values.items():
            actual = metric_index.get((key, as_of, event_scope))
            if actual is not None and expected is not None and not _is_missing(expected):
                event_pairs.append((actual, expected))
    event_diff = _max_diff(event_pairs)
    checks.append(
        _check(
            "event_metric_parity",
            event_diff <= 1e-6,
            expected=0.0,
            actual=event_diff,
            detail={"points": len(events)},
        )
    )

    valuation_rows = typed.get("valuation", [])
    scenario_rows = typed.get("scenario", [])
    checks.append(
        _check(
            "scenario_count",
            len(scenario_rows) == 3,
            expected=3,
            actual=len(scenario_rows),
        )
    )
    checks.append(
        _check(
            "scenario_drivers_present",
            all(row.get("drivers") for row in scenario_rows),
            actual=sum(1 for row in scenario_rows if not row.get("drivers")),
        )
    )
    checks.append(
        _check(
            "valuation_count",
            len(valuation_rows) == 3,
            expected=3,
            actual=len(valuation_rows),
        )
    )
    scenario_status = {row["object_id"]: row["status"] for row in scenario_rows}
    checks.append(
        _check(
            "valuations_use_approved_scenarios",
            all(scenario_status.get(row["scenario_id"]) == "approved" for row in valuation_rows),
            actual=[
                row["object_id"]
                for row in valuation_rows
                if scenario_status.get(row["scenario_id"]) != "approved"
            ],
        )
    )
    valuation_pairs = []
    scenarios_df = valuation["scenarios"]
    for row in valuation_rows:
        label = row["inputs"]["scenario_label"]
        price = row["price"]
        sub = scenarios_df[scenarios_df["情景"] == label].set_index("期间")
        valuation_pairs.append((row["pe"], price / float(sub.loc["FY2027E", "EPS（元）"])))
        valuation_pairs.append((row["inputs"]["periods"]["FY2027E"]["eps"], float(sub.loc["FY2027E", "EPS（元）"])))
        valuation_pairs.append((row["inputs"]["periods"]["FY2030E"]["eps"], float(sub.loc["FY2030E", "EPS（元）"])))
    valuation_diff = _max_diff(valuation_pairs)
    checks.append(
        _check(
            "valuation_scenario_parity",
            valuation_diff <= 1e-9,
            expected=0.0,
            actual=valuation_diff,
        )
    )

    scenarios_df = valuation["scenarios"]
    scenario_columns = {
        "scenario_revenue": "营业收入（亿元）",
        "scenario_net_profit_parent": "归母净利（亿元）",
        "scenario_eps": "EPS（元）",
        "scenario_value": "15x",
    }
    scenario_pairs = []
    for row in metric_rows:
        scope = row.get("scope") or ""
        if not scope.startswith("scenario:") or row["metric_key"] not in scenario_columns:
            continue
        label = (row.get("inputs") or {}).get("scenario_name")
        label = SCENARIO_LABELS.get(label, label)
        match = scenarios_df[
            (scenarios_df["情景"] == label)
            & (scenarios_df["期间"] == row["period"])
        ]
        if match.empty:
            continue
        expected = float(match.iloc[0][scenario_columns[row["metric_key"]]])
        scenario_pairs.append((row["value"], expected))
    scenario_diff = _max_diff(scenario_pairs)
    expected_scenario_values = len(scenarios_df) * len(scenario_columns)
    checks.append(
        _check(
            "scenario_metric_parity",
            len(scenario_pairs) == expected_scenario_values and scenario_diff <= 1e-9,
            expected=expected_scenario_values,
            actual=len(scenario_pairs),
            detail={"max_abs_diff": scenario_diff},
        )
    )

    expected_metric_count = (
        len(historical) * 11
        + len(current_expected)
        + len(events) * 20
        + expected_scenario_values
    )
    checks.append(
        _check(
            "metric_value_count",
            len(metric_rows) == expected_metric_count,
            expected=expected_metric_count,
            actual=len(metric_rows),
        )
    )

    link_counts = Counter(l["link_type"] for l in links)
    expected_link_counts = {
        "HAS_SECURITY": 2,
        "HAS_SEGMENT": 2,
        "SOURCED_FROM": len(facts),
        "AFFECTS": 2 * len(events),
        "HAS_IMPACT": len(EVENT_METRIC_KEYS) * len(events),
        "ASSUMES": len(typed.get("assumption", [])),
        "TARGETS": len(typed.get("assumption", [])),
        "USES": 15 + len(scenarios_df) * 2,
    }
    checks.append(
        _check(
            "structural_link_counts",
            all(link_counts.get(key, 0) == value for key, value in expected_link_counts.items()),
            expected=expected_link_counts,
            actual={key: link_counts.get(key, 0) for key in expected_link_counts},
        )
    )
    checks.append(
        _check(
            "derived_links_present",
            link_counts.get("DERIVED_FROM", 0) > 0,
            actual=link_counts.get("DERIVED_FROM", 0),
        )
    )

    source_missing = [
        row["object_id"]
        for row in fact_rows
        if row.get("source_page") is None or not row.get("source_label")
    ]
    checks.append(_check("facts_have_citation", not source_missing, actual=len(source_missing)))

    return {
        "passed": all(check["passed"] for check in checks),
        "checks": checks,
    }


def build_bundle(
    code: str = COMPANY_CODE,
    *,
    generated_at: str | None = None,
) -> MigrationBundle:
    generated_at = generated_at or _now()
    registry = load_metric_registry()
    driver_registry = load_metric_registry(DRIVER_REGISTRY_PATH)

    catalog = load_catalog(code)
    facts = pd.read_csv(extracted_dir(code) / "facts.csv")
    history = build_valuation_history(code)
    valuation = build_valuation(code)
    semi = history["semi"]
    events = history["events"]
    company_config = yaml.safe_load(
        (CONFIG_DIR / "companies" / f"{code}.yaml").read_text(encoding="utf-8")
    )
    quote = valuation["quote"]
    current_as_of = _date_str(quote.get("as_of_a")) or "2026-12-01"
    period_announce = {
        _text(item.get("period")): _date_str(item.get("announce_date"))
        for item in catalog["filings"].values()
        if _text(item.get("period")) and _date_str(item.get("announce_date"))
    }

    objects: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    typed: dict[str, list[dict[str, Any]]] = {
        "company": [],
        "security": [],
        "segment": [],
        "filing": [],
        "fact": [],
        "metric_value": [],
        "event": [],
        "scenario": [],
        "valuation": [],
        "assumption": [],
        # Research memory layer.  P1 exposes the projections; P2 populates them
        # from sovereign research stores and governance jobs.
        "document": [],
        "research_role": [],
        "research_session": [],
        "cognitive_block": [],
        "research_view": [],
        "conflict": [],
        "consumption_record": [],
    }

    company_obj, company_row = _build_company(catalog, generated_at)
    objects.append(company_obj)
    typed["company"].append(company_row)

    security_objects, security_rows = _build_securities(valuation, current_as_of, generated_at)
    objects.extend(security_objects)
    typed["security"].extend(security_rows)

    segment_objects, segment_rows = _build_segments(company_config, generated_at)
    objects.extend(segment_objects)
    typed["segment"].extend(segment_rows)

    filing_objects, filing_rows, filing_by_url = _build_filings(catalog, generated_at)
    objects.extend(filing_objects)
    typed["filing"].extend(filing_rows)

    fact_objects, fact_rows = _build_facts(
        facts, {row["object_id"] for row in filing_rows}, generated_at
    )
    objects.extend(fact_objects)
    typed["fact"].extend(fact_rows)

    metric_objects, metric_rows = _build_semi_metric_values(
        semi, registry, current_as_of, period_announce, generated_at
    )
    current_metric_objects, current_metric_rows = _build_current_metric_values(
        valuation, registry, current_as_of, period_announce, generated_at
    )
    event_objects, event_rows, event_metric_objects, event_metric_rows, event_metric_ids = (
        _build_events_and_metrics(
            events, catalog, filing_by_url, registry, generated_at
        )
    )
    objects.extend(event_objects)
    typed["event"].extend(event_rows)
    metric_objects.extend(current_metric_objects)
    metric_rows.extend(current_metric_rows)
    metric_objects.extend(event_metric_objects)
    metric_rows.extend(event_metric_rows)
    objects.extend(metric_objects)
    typed["metric_value"].extend(metric_rows)
    metric_row_by_id = {row["object_id"]: row for row in metric_rows}
    metric_object_by_id = {obj["object_id"]: obj for obj in metric_objects}

    scenario_objects, scenario_rows, valuation_objects, valuation_rows = (
        _build_scenarios_and_valuations(
            valuation, current_as_of, generated_at
        )
    )
    objects.extend(scenario_objects)
    typed["scenario"].extend(scenario_rows)
    objects.extend(valuation_objects)
    typed["valuation"].extend(valuation_rows)

    scenario_metric_objects, scenario_metric_rows, scenario_metric_links, scenario_metric_ids = (
        _build_scenario_metric_values(
            scenario_rows,
            valuation["scenarios"],
            registry,
            current_as_of,
            generated_at,
            known_metric_ids={row["object_id"] for row in metric_rows},
        )
    )
    objects.extend(scenario_metric_objects)
    typed["metric_value"].extend(scenario_metric_rows)
    metric_rows.extend(scenario_metric_rows)
    links.extend(scenario_metric_links)

    assumption_objects, assumption_rows, assumption_links = _build_assumptions(
        scenario_rows, driver_registry, generated_at
    )
    objects.extend(assumption_objects)
    typed["assumption"].extend(assumption_rows)
    links.extend(assumption_links)

    links.extend(
        [
            _link(
                COMPANY_ID,
                "HAS_SECURITY",
                SECURITY_A,
                known_at=generated_at,
                valid_from=current_as_of,
                recorded_at=generated_at,
                properties={"share_class": "A"},
            ),
            _link(
                COMPANY_ID,
                "HAS_SECURITY",
                SECURITY_H,
                known_at=generated_at,
                valid_from=current_as_of,
                recorded_at=generated_at,
                properties={"share_class": "H"},
            ),
            _link(
                COMPANY_ID,
                "HAS_SEGMENT",
                SEGMENT_AUTO,
                known_at=generated_at,
                valid_from=current_as_of,
                recorded_at=generated_at,
            ),
            _link(
                COMPANY_ID,
                "HAS_SEGMENT",
                SEGMENT_ELECTRONICS,
                known_at=generated_at,
                valid_from=current_as_of,
                recorded_at=generated_at,
            ),
        ]
    )

    for fact_obj, fact_row in zip(fact_objects, fact_rows):
        links.append(
            _link(
                fact_obj["object_id"],
                "SOURCED_FROM",
                fact_row["filing_id"],
                known_at=fact_obj["known_at"],
                valid_from=fact_obj["valid_from"],
                recorded_at=generated_at,
                source_id=fact_obj["object_id"],
            )
        )

    for event_obj in event_objects:
        links.append(
            _link(
                event_obj["object_id"],
                "AFFECTS",
                COMPANY_ID,
                known_at=event_obj["known_at"],
                valid_from=event_obj["valid_from"],
                recorded_at=generated_at,
                properties={"role": "issuer"},
            )
        )
        links.append(
            _link(
                event_obj["object_id"],
                "AFFECTS",
                SECURITY_A,
                known_at=event_obj["known_at"],
                valid_from=event_obj["valid_from"],
                recorded_at=generated_at,
                properties={"role": "listed_security", "share_class": "A"},
            )
        )
        ids = event_metric_ids.get(event_obj["object_id"], {})
        for key in EVENT_METRIC_KEYS:
            metric_object_id = ids.get(key)
            if metric_object_id:
                link_properties = {"metric_key": key}
                metric_row = metric_row_by_id.get(metric_object_id)
                if metric_row:
                    metric_inputs = metric_row.get("inputs") or {}
                    for field in ("window", "window_end", "truncated"):
                        if field in metric_inputs:
                            link_properties[field] = metric_inputs[field]
                impact_known_at = metric_object_by_id.get(
                    metric_object_id, event_obj
                )["known_at"]
                links.append(
                    _link(
                        event_obj["object_id"],
                        "HAS_IMPACT",
                        metric_object_id,
                        known_at=impact_known_at,
                        valid_from=event_obj["valid_from"],
                        recorded_at=generated_at,
                        properties=link_properties,
                    )
                )

    links.extend(_link_metric_dependencies(metric_rows, generated_at))
    links.extend(
        _build_fact_lineage_links(metric_rows, metric_objects, facts, generated_at)
    )

    current_metric_ids = {
        row["metric_key"]: row["object_id"]
        for row in current_metric_rows
        if row["as_of"] == current_as_of
    }
    for valuation_row in valuation_rows:
        links.append(
            _link(
                valuation_row["object_id"],
                "USES",
                valuation_row["scenario_id"],
                known_at=generated_at,
                valid_from=current_as_of,
                recorded_at=generated_at,
                properties={"role": "scenario"},
            )
        )
        links.append(
            _link(
                valuation_row["object_id"],
                "USES",
                valuation_row["security_id"],
                known_at=generated_at,
                valid_from=current_as_of,
                recorded_at=generated_at,
                properties={"role": "security"},
            )
        )
        for key in ("pe_ttm_a", "pb_a", "market_cap_a"):
            target = current_metric_ids.get(key)
            if target:
                links.append(
                    _link(
                        valuation_row["object_id"],
                        "USES",
                        target,
                        known_at=generated_at,
                        valid_from=current_as_of,
                        recorded_at=generated_at,
                        properties={"role": "metric", "metric_key": key},
                    )
                )
        for period in SCENARIO_METRIC_PERIODS:
            for key in ("scenario_net_profit_parent", "scenario_eps"):
                target = scenario_metric_ids.get(
                    (valuation_row["scenario_id"], key, period)
                )
                if target:
                    links.append(
                        _link(
                            valuation_row["object_id"],
                            "USES",
                            target,
                            known_at=generated_at,
                            valid_from=current_as_of,
                            recorded_at=generated_at,
                            properties={
                                "role": "scenario_metric",
                                "metric_key": key,
                                "period": period,
                            },
                        )
                    )

    typed["metric_definition"] = _metric_definition_rows(registry) + _metric_definition_rows(driver_registry)
    sources = _build_sources()
    counts = {
        "objects": len(objects),
        "objects_by_type": dict(sorted(Counter(o["object_type"] for o in objects).items())),
        "links": len(links),
        "links_by_type": dict(sorted(Counter(l["link_type"] for l in links).items())),
        "typed": {key: len(value) for key, value in sorted(typed.items())},
        "metric_definitions": len(typed["metric_definition"]),
        "metric_values_by_key": dict(
            sorted(Counter(row["metric_key"] for row in metric_rows).items())
        ),
    }
    parity = _build_parity(
        facts=facts,
        semi=semi,
        events=events,
        valuation=valuation,
        catalog=catalog,
        typed=typed,
        objects=objects,
        links=links,
        metric_rows=metric_rows,
        metric_keys=set(registry.keys()) | set(driver_registry.keys()),
    )
    return MigrationBundle(
        company_code=code,
        generated_at=generated_at,
        metric_registry_version=registry.version,
        driver_registry_version=driver_registry.version,
        objects=objects,
        links=links,
        metric_definitions=typed["metric_definition"],
        typed=typed,
        parity=parity,
        counts=counts,
        sources=sources,
    )
