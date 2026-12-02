"""Parse BYD monthly production/sales bulletins (产销快报)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from finval.extract.pdf_text import parse_number

LABELS = [
    "新能源汽车",
    "-乘用车",
    "-纯电动",
    "-插电式混合动力",
    "-商用车",
    "-客车",
    "-其他",
    "合计",
]


@dataclass
class MonthlySales:
    period: str
    title: str
    label: str
    production_month: float | None
    production_prior_year_month: float | None
    production_ytd: float | None
    production_prior_year_ytd: float | None
    production_ytd_yoy: float | None
    sales_month: float | None
    sales_prior_year_month: float | None
    sales_ytd: float | None
    sales_prior_year_ytd: float | None
    sales_ytd_yoy: float | None
    export_units: float | None
    pdf_page: int = 1


def _label_key(label: str) -> str:
    return label.lstrip("-").strip()


def parse_monthly_pdf(path: str | Path, period: str | None = None) -> list[MonthlySales]:
    doc = pymupdf.open(str(path))
    text = doc[0].get_text("text")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    title = next((line for line in lines if "产销快报" in line), "")
    if period is None:
        m = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月", title)
        if not m:
            raise ValueError(f"cannot determine month from {title!r} in {path}")
        period = f"{int(m.group(1))}-{int(m.group(2)):02d}"
    export = None
    for line in lines:
        m = re.search(r"出口新能源汽车合计\s*([\d,]+)\s*辆", line)
        if m:
            export = parse_number(m.group(1))
            break

    label_positions = [(i, line) for i, line in enumerate(lines) if line in LABELS]
    out: list[MonthlySales] = []
    for idx, (pos, label) in enumerate(label_positions):
        end = label_positions[idx + 1][0] if idx + 1 < len(label_positions) else len(lines)
        nums = []
        for line in lines[pos + 1 : end]:
            if line in LABELS:
                continue
            for token in line.split():
                if re.fullmatch(r"\(?-?[\d,]+(?:\.\d+)?\)?%?", token):
                    nums.append(parse_number(token))
        if len(nums) < 10:
            continue
        p = nums[:5]
        s = nums[5:10]
        out.append(
            MonthlySales(
                period=period,
                title=title,
                label=_label_key(label),
                production_month=p[0],
                production_prior_year_month=p[1],
                production_ytd=p[2],
                production_prior_year_ytd=p[3],
                production_ytd_yoy=p[4],
                sales_month=s[0],
                sales_prior_year_month=s[1],
                sales_ytd=s[2],
                sales_prior_year_ytd=s[3],
                sales_ytd_yoy=s[4],
                export_units=export,
                pdf_page=1,
            )
        )
    doc.close()
    return out


def monthly_table(paths: list[tuple[str, Path]]) -> list[dict]:
    """Build a flat table from ``(period, path)`` pairs."""
    rows: list[dict] = []
    for period, path in paths:
        for rec in parse_monthly_pdf(path, period=period):
            rows.append(
                {
                    "period": rec.period,
                    "title": rec.title,
                    "label": rec.label,
                    "production_month": rec.production_month,
                    "production_prior_year_month": rec.production_prior_year_month,
                    "production_ytd": rec.production_ytd,
                    "production_prior_year_ytd": rec.production_prior_year_ytd,
                    "production_ytd_yoy": rec.production_ytd_yoy,
                    "sales_month": rec.sales_month,
                    "sales_prior_year_month": rec.sales_prior_year_month,
                    "sales_ytd": rec.sales_ytd,
                    "sales_prior_year_ytd": rec.sales_prior_year_ytd,
                    "sales_ytd_yoy": rec.sales_ytd_yoy,
                    "export_units": rec.export_units,
                    "pdf_page": rec.pdf_page,
                    "path": str(path),
                }
            )
    return rows
