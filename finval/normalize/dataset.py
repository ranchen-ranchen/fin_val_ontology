"""Unified, citation-aware dataset for analysis and forecasting."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import pandas as pd

from finval.extract.run import load_facts, load_monthly, load_wide
from finval.extract.notes import load_notes
from finval.paths import extracted_dir


PERIOD_TO_DOC = {
    "FY2022": ("fy2023_annual", "prior"),
    "FY2023": ("fy2023_annual", "current"),
    "FY2024": ("fy2024_annual", "current"),
    "FY2025": ("fy2025_annual", "current"),
    "H1_2025": ("h1_2026", "prior"),
    "H1_2026": ("h1_2026", "current"),
    "9M_2025": ("q3_2026", "prior"),
    "9M_2026": ("q3_2026", "current"),
}

ANNUAL_PERIODS = ["FY2022", "FY2023", "FY2024", "FY2025"]
INTERIM_PERIODS = ["H1_2025", "H1_2026", "9M_2025", "9M_2026"]


@dataclass
class CompanyData:
    code: str
    wide: dict[str, Any]
    notes: dict[str, Any]
    monthly: pd.DataFrame
    facts: pd.DataFrame

    # ---------- statements ----------
    def value(self, period: str, statement: str, key: str) -> float | None:
        return self.wide["statements"].get(statement, {}).get(period, {}).get(key)

    def value_or_zero(self, period: str, statement: str, key: str) -> float:
        return self.value(period, statement, key) or 0.0

    def source(self, period: str, statement: str, key: str) -> str | None:
        return self.wide.get("sources", {}).get(statement, {}).get(period, {}).get(key)

    def period_keys(self, statement: str = "is") -> list[str]:
        out = set()
        for period, values in self.wide["statements"].get(statement, {}).items():
            if values:
                out.add(period)
        return sorted(out, key=period_sort_key)

    # ---------- notes ----------
    def note_entry(self, period: str) -> tuple[dict[str, Any], str]:
        doc_id, side = PERIOD_TO_DOC.get(period, (None, "current"))
        if doc_id is None:
            return {}, side
        entry = self.notes.get("filings", {}).get(doc_id, {})
        return entry.get("notes", {}), side

    def note(self, period: str, name: str) -> Any:
        notes, side = self.note_entry(period)
        value = notes.get(name)
        if isinstance(value, dict) and "current" in value:
            return value.get(side) or value.get("current")
        return value

    def segment(self, period: str) -> dict[str, Any]:
        seg = self.note(period, "segment") or {}
        if not seg:
            return {}
        return {
            "electronics": {
                "revenue": _nth(seg.get("对外交易收入"), 0),
                "pbt": _nth(seg.get("利润总额"), 0),
                "tax": _nth(seg.get("所得税费用"), 0),
                "da": _nth(seg.get("折旧及摊销"), 0),
                "capex": _nth(seg.get("资本性支出（注）"), 0),
                "assets": _nth(seg.get("资产总额"), 0),
                "liabilities": _nth(seg.get("负债总额"), 0),
            },
            "auto": {
                "revenue": _nth(seg.get("对外交易收入"), 1),
                "pbt": _nth(seg.get("利润总额"), 1),
                "tax": _nth(seg.get("所得税费用"), 1),
                "da": _nth(seg.get("折旧及摊销"), 1),
                "capex": _nth(seg.get("资本性支出（注）"), 1),
                "assets": _nth(seg.get("资产总额"), 1),
                "liabilities": _nth(seg.get("负债总额"), 1),
            },
            "unallocated": {
                "revenue": _nth(seg.get("对外交易收入"), 2),
                "pbt": _nth(seg.get("利润总额"), 2),
                "tax": _nth(seg.get("所得税费用"), 2),
                "da": _nth(seg.get("折旧及摊销"), 2),
                "capex": _nth(seg.get("资本性支出（注）"), 2),
                "assets": _nth(seg.get("资产总额"), 2),
                "liabilities": _nth(seg.get("负债总额"), 2),
            },
            "total": {
                "revenue": _nth(seg.get("对外交易收入"), 3),
                "pbt": _nth(seg.get("利润总额"), 3),
                "tax": _nth(seg.get("所得税费用"), 3),
                "da": _nth(seg.get("折旧及摊销"), 3),
                "capex": _nth(seg.get("资本性支出（注）"), 3),
                "assets": _nth(seg.get("资产总额"), 3),
                "liabilities": _nth(seg.get("负债总额"), 3),
            },
        }

    def volume(self, period: str) -> dict[str, Any]:
        vol = self.note(period, "volume") or {}
        if not vol:
            return {}
        # The annual table stores current and prior in one record.
        out: dict[str, Any] = {}
        for label in ("乘用车", "商用车", "合计"):
            if label not in vol:
                continue
            row = vol[label]
            side = PERIOD_TO_DOC.get(period, (None, "current"))[1]
            if side == "current":
                out[label] = {
                    "production": row.get("production"),
                    "sales": row.get("sales"),
                }
            else:
                out[label] = {
                    "production": row.get("production_prior"),
                    "sales": row.get("sales_prior"),
                }
        return out

    def vehicle_revenue(self, period: str) -> dict[str, Any]:
        """Actual annual vehicle revenue (元 -> 千元)."""
        vr = self.note(period, "vehicle_revenue") or {}
        side = PERIOD_TO_DOC.get(period, (None, "current"))[1]
        if side != "current" or not vr:
            return {}
        out = {}
        for label, row in vr.items():
            rev = row.get("revenue_yuan")
            out[label] = {
                "revenue": None if rev is None else rev / 1000.0,
                "sales": row.get("sales"),
            }
        return out

    def revenue_composition(self, period: str) -> dict[str, Any]:
        notes, side = self.note_entry(period)
        comp = notes.get("revenue_composition") or {}
        rows = comp.get("rows", {}) if isinstance(comp, dict) else {}
        if side == "current":
            return rows
        out: dict[str, Any] = {}
        for label, row in rows.items():
            if not isinstance(row, dict):
                continue
            out[label] = {
                "current": row.get("prior"),
                "current_share": row.get("prior_share"),
                "prior": row.get("current"),
                "prior_share": row.get("current_share"),
                "yoy": None,
            }
        return out

    def segment_margins(self, period: str) -> dict[str, Any]:
        notes, side = self.note_entry(period)
        raw = notes.get("segment_margins") or {}
        rows = raw.get("rows", {}) if isinstance(raw, dict) else {}
        if side == "current":
            return {k: v for k, v in rows.items() if isinstance(v, dict)}
        # The MD&A table gives current revenue/cost and YoY changes; derive the
        # prior-year absolute values when the requested period is the prior one.
        out: dict[str, Any] = {}
        for label, row in rows.items():
            if not isinstance(row, dict):
                continue
            rev, cost = row.get("revenue"), row.get("cost")
            ry, cy = row.get("revenue_yoy"), row.get("cost_yoy")
            if rev is None or cost is None:
                continue
            prior_rev = rev / (1 + ry) if ry is not None and ry != -1 else None
            prior_cost = cost / (1 + cy) if cy is not None and cy != -1 else None
            out[label] = {
                "revenue": prior_rev,
                "cost": prior_cost,
                "gross_margin": (
                    1 - prior_cost / prior_rev
                    if prior_rev and prior_cost is not None
                    else None
                ),
                "revenue_yoy": None,
                "cost_yoy": None,
                "gm_change": None,
            }
        return out

    def da(self, period: str) -> dict[str, Any]:
        notes, side = self.note_entry(period)
        return _select_side(notes.get("da") or {}, side)

    def warranty(self, period: str) -> dict[str, Any]:
        notes, side = self.note_entry(period)
        return _select_side(notes.get("warranty") or {}, side)

    def inventory(self, period: str) -> dict[str, Any]:
        notes, side = self.note_entry(period)
        raw = notes.get("inventory") or {}
        out: dict[str, Any] = {}
        for label, row in raw.items():
            if not isinstance(row, dict):
                continue
            out[label] = {
                "gross": row.get("gross") if side == "current" else row.get("gross_prior"),
                "provision": row.get("provision") if side == "current" else row.get("provision_prior"),
                "net": row.get("net") if side == "current" else row.get("net_prior"),
            }
        return out

    def debt_maturity(self, period: str) -> dict[str, Any]:
        notes, side = self.note_entry(period)
        raw = notes.get("debt_maturity") or {}
        idx = 0 if side == "current" else 1
        out: dict[str, Any] = {}
        for section, buckets in raw.items():
            out[section] = {
                label: (vals[idx] if isinstance(vals, list) and len(vals) > idx else None)
                for label, vals in buckets.items()
            }
        return out

    def scp(self, period: str) -> float:
        note = self.note(period, "scp")
        if isinstance(note, (int, float)):
            return float(note)
        if isinstance(note, dict):
            side = PERIOD_TO_DOC.get(period, (None, "current"))[1]
            value = note.get(side, note.get("current"))
            return float(value or 0.0)
        return 0.0

    def cash_reconciliation(self, period: str) -> dict[str, Any]:
        return self.note(period, "cash_reconciliation") or {}

    # ---------- monthly / volumes ----------
    def monthly_row(self, month: str, label: str = "新能源汽车") -> dict[str, Any]:
        rows = self.monthly[
            (self.monthly["period"] == month) & (self.monthly["label"] == label)
        ]
        if rows.empty:
            return {}
        return rows.iloc[0].to_dict()

    def ytd_sales(self, month: str, label: str = "新能源汽车") -> float | None:
        row = self.monthly_row(month, label)
        value = row.get("sales_ytd")
        return None if value is None or pd.isna(value) else float(value)

    def sales_month(self, month: str, label: str = "新能源汽车") -> float | None:
        row = self.monthly_row(month, label)
        value = row.get("sales_month")
        return None if value is None or pd.isna(value) else float(value)

    def volume_for_period(self, period: str) -> float | None:
        if period in ANNUAL_PERIODS:
            vol = self.volume(period)
            return (vol.get("合计") or {}).get("sales")
        if period == "H1_2026":
            return self.ytd_sales("2026-06")
        if period == "H1_2025":
            return self.ytd_sales("2025-06")
        if period == "9M_2026":
            return self.ytd_sales("2026-09")
        if period == "9M_2025":
            return self.ytd_sales("2025-09")
        return None

    def export_units_for_period(self, period: str) -> float | None:
        if period == "H1_2026":
            return self.monthly_row("2026-06").get("export_units")
        if period == "H1_2025":
            return self.monthly_row("2025-06").get("export_units")
        if period == "9M_2026":
            return self.monthly_row("2026-09").get("export_units")
        if period == "9M_2025":
            return self.monthly_row("2025-09").get("export_units")
        return None

    def volume_quarter(self, period: str) -> float | None:
        if period == "Q3_2026":
            a, b = self.ytd_sales("2026-09"), self.ytd_sales("2026-06")
            return None if a is None or b is None else a - b
        if period == "Q3_2025":
            a, b = self.ytd_sales("2025-09"), self.ytd_sales("2025-06")
            return None if a is None or b is None else a - b
        return None

    def source_manifest(self) -> dict[str, Any]:
        out = {}
        for period in sorted(self.wide["statements"].get("is", {})):
            out[period] = {
                st: self.wide.get("sources", {}).get(st, {}).get(period, {})
                for st in ("bs", "is", "cf")
            }
        return out


def _select_side(obj: Any, side: str) -> Any:
    if isinstance(obj, dict):
        if "current" in obj and "prior" in obj:
            return obj.get(side)
        return {k: _select_side(v, side) for k, v in obj.items()}
    return obj


def _nth(values: Any, idx: int) -> float | None:
    if not isinstance(values, list) or idx >= len(values):
        return None
    return values[idx]


def period_sort_key(period: str) -> tuple[int, int]:
    year = int(period[-4:]) if period[-4:].isdigit() else 0
    if period.startswith("Q1_"):
        return (year, 1)
    if period.startswith("H1_"):
        return (year, 2)
    if period.startswith("9M_") or period.startswith("Q3_"):
        return (year, 3)
    if period.startswith("FY"):
        return (year, 4)
    return (9, 0)


def load_dataset(code: str) -> CompanyData:
    return CompanyData(
        code=code,
        wide=load_wide(code),
        notes=load_notes(code),
        monthly=load_monthly(code),
        facts=load_facts(code),
    )
