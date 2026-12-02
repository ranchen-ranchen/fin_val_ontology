"""Targeted extraction of note/disclosure tables used by the model.

Chinese annual reports are laid out as one logical row per text line, with the
label and its numbers concatenated.  For the handful of notes we need, matching
the label prefix and parsing the remaining numbers is both simpler and more
robust than generic table detection.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

import pymupdf

from finval.config import load_company
from finval.extract.pdf_text import Row, group_rows, looks_numeric, page_words, parse_number
from finval.filings.catalog import load_catalog
from finval.paths import extracted_dir

_NUM = re.compile(r"\(?-?[\d,]+(?:\.\d+)?\)?%?")


def _rows(path: str | Path, pages: Iterable[int]) -> list[Row]:
    pages = list(pages)
    if len(pages) == 2 and pages[1] >= pages[0]:
        pages = list(range(pages[0], pages[1] + 1))
    doc = pymupdf.open(str(path))
    out: list[Row] = []
    for pno in pages:
        page = doc[pno - 1]
        out.extend(
            group_rows(
                [w for w in page_words(page) if w.y1 >= 65 and w.y0 <= page.rect.height - 55]
            )
        )
    doc.close()
    return out


def numbers(text: str) -> list[float | None]:
    return [parse_number(t) for t in _NUM.findall(text)]


def numeric_words(row: Row) -> list[float | None]:
    """Values are separate PDF words; using words avoids concatenating adjacent
    columns such as ``6,697,550204,057``."""
    return [parse_number(w.text) for w in row.words if looks_numeric(w.text)]


def _after_label(row: Row, label: str) -> list[float | None]:
    text = row.text
    idx = text.find(label)
    if idx < 0:
        return []
    return numbers(text[idx + len(label) :])


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def parse_segment(path: str | Path, pages: Iterable[int]) -> dict[str, Any]:
    metrics = [
        "对外交易收入",
        "分部间交易收入",
        "合计",
        "折旧及摊销",
        "利润总额",
        "所得税费用",
        "资本性支出（注）",
        "资本性支出(注)",
        "资产总额",
        "负债总额",
    ]
    found: dict[str, list[list[float | None]]] = defaultdict(list)
    for row in _rows(path, pages):
        text = _compact(row.text)
        for m in metrics:
            if text.startswith(m):
                vals = numeric_words(row)
                if len(vals) >= 4:
                    found[m].append(vals[:4])
                    break
    current = {}
    prior = {}
    for m, occurrences in found.items():
        key = m.replace("(注)", "（注）")
        if occurrences:
            current[key] = occurrences[0]
        if len(occurrences) > 1:
            prior[key] = occurrences[1]
    return {"current": current, "prior": prior}


def parse_revenue_composition(
    path: str | Path, pages: Iterable[int], unit: str = "元"
) -> dict[str, Any]:
    """The MD&A revenue table has a stable order of data rows."""
    data_rows: list[list[float | None]] = []
    for row in _rows(path, pages):
        vals = numeric_words(row)
        # Data rows have exactly 5 number words: current amount, current
        # share, prior amount, prior share, yoy.
        if len(vals) == 5 and any(v is not None and abs(v) > 1000 for v in vals):
            data_rows.append(vals)
    # Keep the first 11 rows (total, 3 industry, 3 product, 2 region, 2 sales
    # mode).  Some reports omit the sales-mode block; the first 9 are enough.
    data_rows = data_rows[:11]
    labels = [
        "total",
        "electronics",
        "auto",
        "other_industry",
        "electronics_product",
        "auto_product",
        "other_product",
        "china",
        "overseas",
        "direct_sales",
        "dealer_sales",
    ]
    out: dict[str, Any] = {}
    scale = 1.0 if unit == "千元" else 0.001
    for label, vals in zip(labels, data_rows):
        out[label] = {
            "current": None if vals[0] is None else vals[0] * scale,
            "prior": None if vals[2] is None else vals[2] * scale,
            "current_share": vals[1],
            "prior_share": vals[3],
            "yoy": vals[4],
        }
    return {"rows": out, "raw_data_row_count": len(data_rows)}


def parse_volume(path: str | Path, pages: Iterable[int]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for row in _rows(path, pages):
        text = _compact(row.text)
        for label in ("乘用车", "商用车", "合计"):
            candidates = [label, "-" + label]
            for cand in candidates:
                if text.startswith(cand):
                    vals = numeric_words(row)
                    if len(vals) >= 6:
                        out[label] = {
                            "production": vals[0],
                            "production_prior": vals[1],
                            "production_yoy": vals[2],
                            "sales": vals[3],
                            "sales_prior": vals[4],
                            "sales_yoy": vals[5],
                        }
                        break
    return out


def parse_vehicle_revenue(path: str | Path, pages: Iterable[int]) -> dict[str, Any]:
    """Parse the '新能源汽车整车及零部件' table (capacity, output, sales, revenue)."""
    rows = _rows(path, pages)
    start = None
    for i, row in enumerate(rows):
        if "新能源汽车整车及零部件" in _compact(row.text):
            start = i
            break
    if start is None:
        return {}
    out: dict[str, Any] = {}
    for row in rows[start:]:
        text = _compact(row.text)
        for label in ("乘用车", "商用车"):
            if text.startswith(label):
                vals = numeric_words(row)
                if len(vals) >= 4:
                    out[label] = {
                        "capacity_or_output": vals[0],
                        "production": vals[1],
                        "sales": vals[2],
                        "revenue_yuan": vals[3],
                    }
                break
        if "合计" in text and out:
            break
    return out


def parse_da(path: str | Path, pages: Iterable[int]) -> dict[str, Any]:
    components = [
        "固定资产折旧",
        "使用权资产折旧",
        "投资性房地产折旧",
        "投资性房地产资产摊销",
        "无形资产摊销",
        "长期待摊费用摊销",
    ]
    out: dict[str, Any] = {}
    for row in _rows(path, pages):
        text = _compact(row.text)
        for label in components:
            if label in text:
                vals = numeric_words(row)
                if len(vals) >= 2:
                    out[label] = {"current": vals[0], "prior": vals[1]}
                break
    cur = sum(v["current"] for v in out.values() if v.get("current") is not None)
    pri = sum(v["prior"] for v in out.values() if v.get("prior") is not None)
    out["total"] = {"current": cur, "prior": pri}
    return out


def parse_debt_maturity(path: str | Path, pages: Iterable[int]) -> dict[str, Any]:
    """Bank-loan / bond maturity buckets from note 34/35."""
    out: dict[str, Any] = {"bank": {}, "bonds": {}}
    section = None
    for row in _rows(path, pages):
        text = _compact(row.text)
        if text.startswith("应付债券"):
            section = "bonds"
            continue
        if "银行借款" in text and "账龄" in text:
            section = "bank"
            continue
        for label in ("一年之内", "第二年内", "一年之内（含一年）"):
            if text.startswith(label) and section:
                vals = numeric_words(row)
                if len(vals) >= 2:
                    out[section][label] = vals[:2]
        for label in ("第三至第五年内，包括首尾两年", "第二至第五年内，包括首尾两年"):
            if text.startswith(label) and section:
                vals = numeric_words(row)
                if len(vals) >= 2:
                    out[section][label] = vals[:2]
    return out


def parse_scp(path: str | Path, pages: Iterable[int]) -> dict[str, Any]:
    """Super-short-term paper inside other current liabilities."""
    for row in _rows(path, pages):
        text = _compact(row.text)
        if text.startswith("超短期融资券"):
            vals = numeric_words(row)
            if len(vals) >= 2:
                return {"current": vals[0], "prior": vals[1]}
    return {}


def parse_inventory(path: str | Path, pages: Iterable[int]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for row in _rows(path, pages):
        text = _compact(row.text)
        if "存货跌价准备" in text and not any(
            text.startswith(k) for k in ("原材料", "在产品", "库存商品", "周转材料", "合计")
        ):
            break
        for label in ("原材料", "在产品", "库存商品", "周转材料", "合计"):
            if text.startswith(label):
                vals = numeric_words(row)
                if len(vals) >= 6:
                    out[label] = {
                        "gross": vals[0],
                        "provision": vals[1],
                        "net": vals[2],
                        "gross_prior": vals[3],
                        "provision_prior": vals[4],
                        "net_prior": vals[5],
                    }
                break
        if text.startswith("合计") and out:
            break
    return out


def parse_warranty(path: str | Path, pages: Iterable[int]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    style = None
    for row in _rows(path, pages):
        text = _compact(row.text)
        if text.startswith("售后服务费"):
            style = "after_sales"
            continue
        if style == "after_sales":
            vals = numeric_words(row)
            if text.startswith("合计") and len(vals) >= 2:
                out["total"] = {"current": vals[0], "prior": vals[1]}
                break
            # FY2023 presents the total on an unlabeled row.
            if not re.search(r"[\u4e00-\u9fff]", text) and len(vals) == 2 and "total" not in out:
                out["total"] = {"current": vals[0], "prior": vals[1]}
                break
            continue
        if text.startswith("产品质量保证"):
            vals = numeric_words(row)
            if len(vals) >= 3:
                out["product_quality"] = {
                    "prior": vals[0],
                    "change": vals[1],
                    "current": vals[2],
                }
        elif text.startswith("合计"):
            vals = numeric_words(row)
            if len(vals) >= 3 and "product_quality" in out:
                out["total"] = {
                    "prior": vals[0],
                    "change": vals[1],
                    "current": vals[2],
                }
        elif text.startswith("其中：流动部分") or text.startswith("流动部分"):
            vals = numeric_words(row)
            if len(vals) >= 3:
                out["current_portion"] = {
                    "prior": vals[0],
                    "change": vals[1],
                    "current": vals[2],
                }
    return out


def parse_dividends(path: str | Path, pages: Iterable[int]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for row in _rows(path, pages):
        text = _compact(row.text)
        if text.startswith("支付普通股现金股利"):
            vals = numeric_words(row)
            if len(vals) >= 2:
                out["cash_dividends_paid"] = {"current": vals[0], "prior": vals[1]}
        elif text.startswith("对其他权益工具持有者的分配"):
            vals = numeric_words(row)
            if len(vals) >= 2:
                out["perpetual_distribution"] = {"current": vals[0], "prior": vals[1]}
        elif text.startswith("年末未分配利润"):
            vals = numeric_words(row)
            if len(vals) >= 2:
                out["retained_earnings_end"] = {"current": vals[0], "prior": vals[1]}
    return out


def parse_cash_reconciliation(path: str | Path, pages: Iterable[int]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for row in _rows(path, pages):
        text = _compact(row.text)
        if text.startswith("保证金、专款专用"):
            vals = numeric_words(row)
            if vals:
                out["restricted_deposits"] = vals[0]
        elif text.startswith("应计利息"):
            vals = numeric_words(row)
            if vals:
                out["accrued_interest"] = vals[0]
        elif text.startswith("合计") and ("restricted_deposits" in out or "accrued_interest" in out):
            vals = numeric_words(row)
            if vals:
                out["total_non_cash"] = vals[0]
                break
    return out


def parse_rnd(path: str | Path, pages: Iterable[int]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for row in _rows(path, pages):
        text = _compact(row.text)
        for label in ("研发投入金额", "研发投入占营业收入比例", "研发人员数量"):
            if text.startswith(label):
                vals = numeric_words(row)
                if vals:
                    out[label] = vals[0]
    return out


def parse_segment_margins(path: str | Path, pages: Iterable[int], unit: str = "元") -> dict[str, Any]:
    """Revenue/cost/gross-margin table in MD&A (industry, product, region)."""
    data_rows: list[list[float | None]] = []
    for row in _rows(path, pages):
        vals = numeric_words(row)
        if len(vals) == 6 and any(v is not None and abs(v) > 1000 for v in vals):
            data_rows.append(vals)
    labels = [
        "electronics",
        "auto",
        "electronics_product",
        "auto_product",
        "china",
        "overseas",
        "direct_sales",
        "dealer_sales",
    ]
    scale = 1.0 if unit == "千元" else 0.001
    out: dict[str, Any] = {}
    for label, vals in zip(labels, data_rows):
        out[label] = {
            "revenue": None if vals[0] is None else vals[0] * scale,
            "cost": None if vals[1] is None else vals[1] * scale,
            "gross_margin": None if vals[2] is None else vals[2] / 100.0,
            "revenue_yoy": None if vals[3] is None else vals[3] / 100.0,
            "cost_yoy": None if vals[4] is None else vals[4] / 100.0,
            "gm_change": None if vals[5] is None else vals[5] / 100.0,
        }
    return {"rows": out, "raw_data_row_count": len(data_rows)}


NOTE_PARSERS = {
    "segment": parse_segment,
    "revenue_composition": parse_revenue_composition,
    "segment_margins": parse_segment_margins,
    "volume": parse_volume,
    "vehicle_revenue": parse_vehicle_revenue,
    "da": parse_da,
    "debt_maturity": parse_debt_maturity,
    "scp": parse_scp,
    "inventory": parse_inventory,
    "warranty": parse_warranty,
    "dividends": parse_dividends,
    "cash_reconciliation": parse_cash_reconciliation,
    "rnd": parse_rnd,
}


def extract_notes_company(code: str) -> dict[str, Any]:
    cfg = load_company(code)
    catalog = load_catalog(code)
    out: dict[str, Any] = {"company": code, "filings": {}}
    for filing in catalog["filings"].values():
        if filing["type"] not in {"annual", "h1", "q3", "q1"}:
            continue
        notes_cfg = filing.get("notes") or {}
        entry: dict[str, Any] = {"period": filing["period"], "doc_id": filing["doc_id"], "notes": {}}
        for name, parser in NOTE_PARSERS.items():
            pages = notes_cfg.get(name)
            if name == "cash_reconciliation":
                pages = notes_cfg.get("da")  # same note block
            if name == "scp":
                pages = notes_cfg.get("warranty") or notes_cfg.get("debt_maturity")
            if name == "vehicle_revenue":
                pages = notes_cfg.get("volume")
            if name == "segment_margins":
                pages = notes_cfg.get("revenue_composition")
            if not pages:
                continue
            try:
                entry["notes"][name] = parser(filing["path"], pages)
            except Exception as exc:  # noqa: BLE001 - notes are best-effort, audit below
                entry["notes"][name] = {"error": str(exc)}
        out["filings"][filing["doc_id"]] = entry
    path = extracted_dir(code) / "notes.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    return out


def load_notes(code: str) -> dict[str, Any]:
    path = extracted_dir(code) / "notes.json"
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)
