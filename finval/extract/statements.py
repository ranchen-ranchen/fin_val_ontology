"""Coordinate-aware parser for consolidated balance sheet, income statement
and cash-flow statement pages.

The parser is deliberately conservative: it only returns rows whose label maps
to a known canonical account, keeps the raw label/note/page for audit, and
exposes unmapped rows for inspection.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf

from finval.config import account_index, normalize_label
from finval.extract.pdf_text import (
    Word,
    cluster_right_edges,
    group_rows,
    looks_numeric,
    merge_row_tokens,
    page_words,
    parse_number,
)

SECTION_HEADERS = {
    "流动资产", "非流动资产", "流动负债", "非流动负债", "所有者权益", "股东权益",
    "资产", "负债", "资产总计", "负债合计", "所有者权益合计", "股东权益合计",
    "流动资产合计", "非流动资产合计", "流动负债合计", "非流动负债合计",
}
HEADER_PATTERNS = [
    r"^项目", r"^附注", r"^期末余额$", r"^期初余额$", r"^本期发生额$",
    r"^上期发生额$", r"^本期金额$", r"^上期金额$", r"^本年金额$", r"^上年金额$",
    r"^金额$", r"^单位[:：]", r"^编制单位", r"^法定代表人", r"^主管会计",
    r"^会计机构", r"^\d{4}年", r"^\d{4}\s*年",
    r"^[一二三四五六七八九十]+、", r"^[（(][一二三四五六七八九十]+[)）]",
    r"^后附财务报表附注", r"^\(?未经审计\)?$", r"^\(?经重述\)?$",
]


ACCOUNT_NUMERAL_PREFIXES = (
    "营业总收入", "营业收入", "营业总成本", "营业利润", "利润总额", "净利润",
    "持续经营净利润", "终止经营净利润", "其他综合收益", "综合收益总额",
    "每股收益", "基本每股收益", "稀释每股收益", "汇率变动", "现金及现金等价物",
    "期初现金", "期末现金",
)


def _is_header_label(label: str) -> bool:
    raw = label.strip()
    if not raw:
        return True
    if raw.endswith("：") or raw.endswith(":"):
        return True
    s = raw.rstrip(":：").strip()
    if s in SECTION_HEADERS:
        return True
    # A Chinese-numeral prefix normally marks a section header, but some
    # income-statement / cash-flow accounts also carry one ("四、利润总额",
    # "四、汇率变动...").  Keep those account rows so their often split
    # values can be attached by the pending-label logic.
    m = re.match(r"^[一二三四五六七八九十]+、(.+)$", s)
    if m:
        return not m.group(1).startswith(ACCOUNT_NUMERAL_PREFIXES)
    return any(re.search(p, s) for p in HEADER_PATTERNS)


def _norm_title(text: str) -> str:
    s = re.sub(r"\s+", "", text or "")
    s = re.sub(r"^\d+[、.．]", "", s)
    return s


@dataclass
class ParsedRow:
    account_key: str | None
    label_raw: str
    label_norm: str
    note_ref: str
    values: list[float | None]
    raw_values: list[str]
    page: int
    bbox_y: float
    row_text: str


@dataclass
class ParsedStatement:
    statement: str
    doc_id: str
    period: str
    prior_period: str
    unit: str
    rows: list[ParsedRow] = field(default_factory=list)
    unmapped: list[dict[str, Any]] = field(default_factory=list)
    columns: list[float] = field(default_factory=list)
    pages: list[int] = field(default_factory=list)

    def by_key(self) -> dict[str, ParsedRow]:
        out: dict[str, ParsedRow] = {}
        for row in self.rows:
            if row.account_key and row.account_key not in out:
                out[row.account_key] = row
        return out

    def value(self, key: str, column: int = 0) -> float | None:
        row = self.by_key().get(key)
        if row is None or column >= len(row.values):
            return None
        return row.values[column]


def _collect_value_columns(
    pages: list[pymupdf.Page],
    page_height: float,
    titles: list[str],
) -> tuple[list[float], float]:
    """Find the two right-aligned value columns and the label/value boundary.

    Column positions can change between the main statement and the OCI page or
    between the balance sheet and income statement on the same quarter page.
    We therefore anchor on the page where the statement title appears and only
    look at numeric tokens below that title.  With several candidates we keep
    the two clusters with the most tokens (note-number columns have far fewer).
    """
    edges: list[float] = []
    xs0: list[float] = []
    for page in pages:
        words = [
            w
            for w in page_words(page)
            if w.y1 >= 65 and w.y0 <= page_height - 55
        ]
        title_y = None
        for row in group_rows(words):
            t = _norm_title(row.text)
            if any(t.startswith(title) for title in titles):
                title_y = row.y
                break
        if title_y is None:
            # Page has no title (continuation page); use all content.
            title_y = 60.0
        for word in words:
            if word.y0 <= title_y + 4:
                continue
            if word.x0 < 240:
                continue
            # Ignore page numbers / years: real statement values either carry
            # thousands separators or are long enough to be monetary amounts.
            if looks_numeric(word.text) and ("," in word.text or len(word.text) >= 6):
                edges.append(word.x1)
                xs0.append(word.x0)
        if len(edges) >= 8:
            break
    if not edges:
        return [], 0.0
    clusters = cluster_right_edges(edges, tolerance=9.0, min_count=8)
    if not clusters:
        return [], 0.0
    # Keep right-hand clusters (values, not note numbers) and rank by token
    # count.  The two strongest are the current/prior columns.
    candidates = [c for c in clusters if c >= 360]
    if len(candidates) < 2:
        candidates = clusters
    counts = []
    for c in candidates:
        counts.append(sum(1 for e in edges if abs(e - c) <= 9.0))
    ranked = sorted(zip(candidates, counts), key=lambda t: (-t[1], -t[0]))
    value_cols = sorted(c for c, _ in ranked[:2])
    lefts = [
        x0
        for x0, x1 in zip(xs0, edges)
        if any(abs(x1 - c) <= 20 for c in value_cols)
    ]
    value_left = min(lefts) if lefts else max(0.0, value_cols[0] - 60)
    return value_cols, value_left


def _assign_columns(
    token_columns: dict[float, str], value_cols: list[float], tol: float = 20.0
) -> tuple[list[float | None], list[str]]:
    values: list[float | None] = [None] * len(value_cols)
    raw: list[str] = [""] * len(value_cols)
    for edge, token in sorted(token_columns.items()):
        if not value_cols:
            continue
        idx = min(range(len(value_cols)), key=lambda i: abs(edge - value_cols[i]))
        if abs(edge - value_cols[idx]) > tol:
            continue
        # If a second token lands in the same column, concatenate it (split
        # number) before parsing.
        if raw[idx]:
            raw[idx] += token
        else:
            raw[idx] = token
        values[idx] = parse_number(raw[idx])
    return values, raw


def parse_statement(
    pdf_path: str | Path,
    *,
    doc_id: str,
    statement: str,
    page_range: tuple[int, int],
    unit: str,
    period: str,
    prior_period: str,
    company_cfg: dict[str, Any],
    strict: bool = True,
) -> ParsedStatement:
    """Parse one consolidated statement.

    ``page_range`` is inclusive and 1-based, matching the PDF viewer page
    numbers in the company config.
    """
    titles = [_norm_title(t) for t in company_cfg["statement_titles"][statement]]
    stop_titles = {
        _norm_title(t) for t in company_cfg["statement_titles"].get("stop_titles", [])
    }
    other_statement_titles = {
        st: [_norm_title(t) for t in company_cfg["statement_titles"][st]]
        for st in ("bs", "is", "cf")
        if st != statement
    }
    doc = pymupdf.open(str(pdf_path))
    start, end = page_range
    pages = [doc[i - 1] for i in range(start, end + 1)]
    page_height = pages[0].rect.height if pages else 842.0
    value_cols, value_left = _collect_value_columns(pages, page_height, titles)

    aliases = account_index(statement)
    result = ParsedStatement(
        statement=statement,
        doc_id=doc_id,
        period=period,
        prior_period=prior_period,
        unit=unit,
        columns=value_cols,
        pages=list(range(start, end + 1)),
    )

    started = False
    pending = ""
    seen_keys: set[str] = set()
    for page_no, page in zip(range(start, end + 1), pages):
        rows = group_rows(
            [
                w
                for w in page_words(page)
                if not (w.y1 < 65 or w.y0 > page_height - 55)
            ]
        )
        for row in rows:
            title = _norm_title(row.text)
            if title in titles or any(title.startswith(t) for t in titles):
                started = True
                pending = ""
                continue
            if started and (
                title in stop_titles
                or any(title.startswith(t) for t in stop_titles)
            ):
                doc.close()
                return result
            if started:
                # Do not leak the next statement's rows into this one when
                # two statements share a page (quarterly reports).
                for other, other_titles in other_statement_titles.items():
                    if other == "bs":
                        continue
                    if any(title == t or title.startswith(t) for t in other_titles):
                        doc.close()
                        return result
            if not started:
                continue

            label, note_ref, token_cols = merge_row_tokens(row, value_left)
            label_clean = label.strip()
            values, raw_values = _assign_columns(token_cols, value_cols)
            has_values = any(raw_values)

            if label_clean and not has_values:
                if _is_header_label(label_clean):
                    pending = ""
                else:
                    pending = (pending + label_clean).strip()
                continue
            if has_values and not label_clean and pending:
                label_clean = pending
                pending = ""
            elif label_clean and has_values and pending:
                # Only merge a previous fragment when the current row is a
                # short continuation (e.g. "失" after "…终止确认损"), not when
                # a complete account row follows a section header.
                if len(label_clean) <= 2:
                    label_clean = (pending + label_clean).strip()
                pending = ""
            elif not label_clean and not has_values:
                continue

            norm = normalize_label(label_clean)
            meta = aliases.get(norm)
            if meta is None and norm:
                # Try a slightly more aggressive suffix/prefix cleanup.
                norm2 = norm.replace("其中", "").replace(":", "")
                meta = aliases.get(norm2)
                if meta:
                    norm = norm2
            if meta is None:
                if label_clean:
                    result.unmapped.append(
                        {
                            "label": label_clean,
                            "norm": norm,
                            "page": page_no,
                            "values": raw_values,
                        }
                    )
                continue
            key = meta["key"]
            if key in seen_keys:
                # First occurrence wins; record duplicates for audit.
                result.unmapped.append(
                    {
                        "label": label_clean,
                        "norm": norm,
                        "page": page_no,
                        "values": raw_values,
                        "duplicate_of": key,
                    }
                )
                continue
            seen_keys.add(key)
            result.rows.append(
                ParsedRow(
                    account_key=key,
                    label_raw=label_clean,
                    label_norm=norm,
                    note_ref=note_ref,
                    values=values,
                    raw_values=raw_values,
                    page=page_no,
                    bbox_y=row.y,
                    row_text=row.text,
                )
            )

    doc.close()
    if strict and not result.rows:
        raise RuntimeError(f"no statement rows parsed for {doc_id} {statement}")
    return result


def to_facts(
    parsed: ParsedStatement,
    *,
    pdf_path: str | Path,
    announce_date: str,
    source_url: str,
    pdf_sha256: str,
) -> list[dict[str, Any]]:
    """Convert parsed rows to the long-format fact records."""
    unit_multiplier = 1.0 if parsed.unit == "千元" else 0.001
    facts: list[dict[str, Any]] = []
    for row in parsed.rows:
        for idx, (period, value, raw) in enumerate(
            zip(
                [parsed.period, parsed.prior_period],
                row.values,
                row.raw_values,
            )
        ):
            if raw == "":
                continue
            facts.append(
                {
                    "doc_id": parsed.doc_id,
                    "report_period": parsed.period,
                    "fact_period": period,
                    "column_role": "current" if idx == 0 else "prior",
                    "statement": parsed.statement,
                    "account_key": row.account_key,
                    "label_raw": row.label_raw,
                    "label_norm": row.label_norm,
                    "note_ref": row.note_ref,
                    "value_original": raw,
                    "unit_original": parsed.unit,
                    "value": value,
                    "value_kyuan": None if value is None else value * unit_multiplier,
                    "pdf_page": row.page,
                    "pdf_sha256": pdf_sha256,
                    "source_url": source_url,
                    "announce_date": announce_date,
                    "bbox_y": row.bbox_y,
                    "row_text": row.row_text,
                }
            )
    return facts
