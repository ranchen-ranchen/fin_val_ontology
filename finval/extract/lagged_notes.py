"""Targeted extraction for "already started, not yet arrived" items.

These notes are not part of the core three-statement parser; they capture the
physical and contractual lags that sit between cash, production, revenue and
future obligations.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from finval.extract.notes import _compact, _rows, numeric_words
from finval.filings.catalog import load_catalog
from finval.paths import extracted_dir

PAGE_MAP: dict[str, dict[str, list[int]]] = {
    "fy2025_annual": {
        "cip": [186, 187],
        "commitments": [248, 248],
        "contract_liabilities": [198, 198],
        "contract_assets": [175, 175],
        "receivables_financing": [169, 169],
        "prepayments": [173, 173],
        "development_costs": [224, 224],
        "long_term_prepaid": [193, 193],
        "deferred_income": [204, 204],
        "liquidity_maturity": [233, 233],
        "lease_liability": [203, 203],
        "title_certificates": [186, 186],
        "ar_aging": [166, 166],
    },
    "h1_2026": {
        "cip": [126, 127],
        "commitments": [191, 191],
        "contract_liabilities": [137, 137],
        "contract_assets": [117, 117],
        "receivables_financing": [110, 110],
        "prepayments": [115, 115],
        "development_costs": [167, 167],
        "long_term_prepaid": [132, 132],
        "deferred_income": [143, 143],
        "liquidity_maturity": [174, 174],
        "lease_liability": [143, 143],
        "title_certificates": [126, 126],
        "ar_aging": [108, 108],
    },
}

CIP_PROJECTS = ["华东工业园", "华南工业园", "华中工业园", "西北工业园", "西南工业园", "其他工业园"]


def _vals(row) -> list[float | None]:
    return numeric_words(row)


def parse_cip(path: str | Path, pages: list[int]) -> dict[str, Any]:
    projects: dict[str, dict[str, Any]] = {}
    totals: dict[str, Any] = {}
    for row in _rows(path, pages):
        text = _compact(row.text)
        vals = _vals(row)
        if text.startswith("合计") and len(vals) >= 6:
            totals = {
                "budget": vals[0],
                "beginning": vals[1],
                "additions": vals[2],
                "transfers": vals[3],
                "other": vals[4],
                "ending": vals[5],
            }
            continue
        for name in CIP_PROJECTS:
            if text.startswith(name) and len(vals) >= 6:
                projects[name] = {
                    "budget": vals[0],
                    "beginning": vals[1],
                    "additions": vals[2],
                    "transfers": vals[3],
                    "other": vals[4],
                    "ending": vals[5],
                    "progress": (vals[6] / 100.0) if len(vals) >= 7 and vals[6] is not None else None,
                }
                break
    remaining = sum(
        (p["budget"] or 0) * (1 - (p["progress"] or 0))
        for p in projects.values()
        if p.get("budget") is not None
    )
    additions = totals.get("additions") or 0
    transfers = abs(totals.get("transfers") or 0)
    return {
        "projects": projects,
        "totals": totals,
        "remaining_budget": remaining,
        "conversion_ratio": transfers / additions if additions else None,
    }


def parse_commitments(path: str | Path, pages: list[int]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for row in _rows(path, pages):
        text = _compact(row.text)
        vals = _vals(row)
        for label, key in (("资本承诺", "capital"), ("投资承诺", "investment"), ("合计", "total")):
            if text.startswith(label) and len(vals) >= 2:
                out[key] = {"current": vals[0], "prior": vals[1]}
                if key == "total":
                    return out
                break
    return out


def parse_contract_liabilities(path: str | Path, pages: list[int]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for row in _rows(path, pages):
        text = _compact(row.text)
        vals = _vals(row)
        if text.startswith("预收购房款") and len(vals) >= 2:
            out["housing"] = {"current": vals[0], "prior": vals[1]}
        elif text.startswith("预收货款") and len(vals) >= 2:
            out["goods"] = {"current": vals[0], "prior": vals[1]}
        elif text.startswith("合计") and len(vals) >= 2:
            out["total"] = {"current": vals[0], "prior": vals[1]}
            break
    return out


def parse_contract_assets(path: str | Path, pages: list[int]) -> dict[str, Any]:
    for row in _rows(path, pages):
        text = _compact(row.text)
        if text.startswith("合同资产") and len(_vals(row)) >= 6:
            v = _vals(row)
            return {
                "current": {"gross": v[0], "provision": v[1], "net": v[2]},
                "prior": {"gross": v[3], "provision": v[4], "net": v[5]},
            }
    return {}


def parse_receivables_financing(path: str | Path, pages: list[int]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    endorsed_section = False
    for row in _rows(path, pages):
        text = _compact(row.text)
        vals = _vals(row)
        if "已背书或贴现" in text:
            endorsed_section = True
            continue
        if text.startswith("银行承兑汇票") and len(vals) >= 2:
            if endorsed_section and len(vals) >= 4:
                out["endorsed"] = {"current": vals[0], "prior": vals[2]}
            else:
                out["bank_acceptance"] = {"current": vals[0], "prior": vals[1]}
        elif text.startswith("应收账款") and len(vals) >= 2:
            out["accounts_receivable"] = {"current": vals[0], "prior": vals[1]}
        elif text.startswith("期/年末账面原值") and len(vals) >= 2:
            out["gross"] = {"current": vals[0], "prior": vals[1]}
        elif text.startswith("期/年末公允价值") and len(vals) >= 2:
            out["fair_value"] = {"current": vals[0], "prior": vals[1]}
    return out

def parse_prepayments(path: str | Path, pages: list[int]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    in_section = False
    for row in _rows(path, pages):
        text = _compact(row.text)
        if "预付款项" in text and ("按账龄" in text or text.startswith("6、")):
            in_section = True
            continue
        if not in_section:
            continue
        vals = [v for v in _vals(row) if v is not None and abs(v) >= 1000]
        if text.startswith("1年以内") and len(vals) >= 2:
            out["within_1y"] = {"current": vals[0], "prior": vals[1]}
        elif text.startswith("合计") and len(vals) >= 2:
            out["total"] = {"current": vals[0], "prior": vals[1]}
            break
    return out

def parse_development_costs(path: str | Path, pages: list[int]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for row in _rows(path, pages):
        text = _compact(row.text)
        vals = _vals(row)
        if text.startswith("合计") and len(vals) >= 2 and "研发" not in out:
            out["rnd_total"] = {"current": vals[0], "prior": vals[1]}
        elif text.startswith("其中：费用化研发支出") and len(vals) >= 2:
            out["rnd_expensed"] = {"current": vals[0], "prior": vals[1]}
        elif text.startswith("资本化研发支出") and len(vals) >= 2:
            out["rnd_capitalized"] = {"current": vals[0], "prior": vals[1]}
        elif text.startswith("汽车项目") and vals:
            out["development_cost_ending"] = vals[-1]
            if len(vals) >= 2:
                out["development_cost_additions"] = vals[1]
    return out


def parse_long_term_prepaid(path: str | Path, pages: list[int]) -> dict[str, Any]:
    for row in _rows(path, pages):
        text = _compact(row.text)
        vals = _vals(row)
        if text.startswith("使用权资产的改良支出") and len(vals) >= 5:
            return {
                "beginning": vals[0],
                "additions": vals[1],
                "amortization": abs(vals[2] or 0),
                "other": vals[3],
                "ending": vals[4],
            }
    return {}


def parse_deferred_income(path: str | Path, pages: list[int]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for row in _rows(path, pages):
        text = _compact(row.text)
        vals = _vals(row)
        if text.startswith("递延收益") and len(vals) >= 2 and "total" not in out:
            out["total"] = {"current": vals[0], "prior": vals[1]}
        elif text.startswith("汽车及汽车相关") and len(vals) >= 4:
            out["auto"] = {
                "beginning": vals[0],
                "additions": vals[1],
                "amortization": abs(vals[2] or 0),
                "ending": vals[3],
            }
        elif text.startswith("电子相关") and len(vals) >= 4:
            out["electronics"] = {
                "beginning": vals[0],
                "additions": vals[1],
                "amortization": abs(vals[2] or 0),
                "ending": vals[3],
            }
        elif text.startswith("合计") and len(vals) >= 4 and "rollforward" not in out:
            out["rollforward"] = {
                "beginning": vals[0],
                "additions": vals[1],
                "amortization": abs(vals[2] or 0),
                "ending": vals[3],
            }
    return out

def parse_liquidity_maturity(path: str | Path, pages: list[int]) -> dict[str, Any]:
    rows: dict[str, dict[str, float | None]] = {}
    started = False
    for row in _rows(path, pages):
        text = _compact(row.text)
        if ("年12月31日" in text or "年6月30日" in text) and len(text) < 30:
            if started:
                break
            started = True
            continue
        vals = _vals(row)
        labels = [
            "银行借款及其他抵押借款",
            "应付账款",
            "应付票据",
            "租赁负债",
            "其他应付款",
            "应付债券",
            "其他流动负债",
            "其他非流动负债",
        ]
        for label in labels:
            if not text.startswith(label):
                continue
            if len(vals) == 4:
                one, one_five, over_five, total = vals
            elif len(vals) == 3:
                one, one_five, over_five, total = vals[0], 0.0, 0.0, vals[2]
            elif len(vals) == 2:
                one, one_five, over_five, total = vals[0], 0.0, 0.0, vals[1]
            else:
                continue
            rows[label] = {
                "within_1y": one,
                "1_5y": one_five,
                "over_5y": over_five,
                "total": total,
            }
            break
        if text.startswith("合计") and len(vals) >= 4:
            rows["合计"] = {
                "within_1y": vals[0],
                "1_5y": vals[1],
                "over_5y": vals[2],
                "total": vals[3],
            }
            break
    return rows


def parse_lease_liability(path: str | Path, pages: list[int]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for row in _rows(path, pages):
        text = _compact(row.text)
        vals = _vals(row)
        if (text.startswith("期/年末余额") or text.startswith("年末余额")) and len(vals) >= 2:
            out["total"] = {"current": vals[0], "prior": vals[1]}
        elif ("减：一年内到期的租赁负债" in text or "减：一年以内到期的租赁负债" in text) and len(vals) >= 2:
            out["current_portion"] = {"current": vals[0], "prior": vals[1]}
    if "total" in out and "current_portion" in out:
        out["noncurrent"] = {
            "current": out["total"]["current"] - out["current_portion"]["current"],
            "prior": out["total"]["prior"] - out["current_portion"]["prior"],
        }
    return out


def parse_title_certificates(path: str | Path, pages: list[int]) -> dict[str, Any]:
    in_section = False
    for row in _rows(path, pages):
        text = _compact(row.text)
        if "未办妥产权证书" in text:
            in_section = True
            continue
        if in_section and text.startswith("房屋及建筑物"):
            vals = _vals(row)
            if vals:
                return {"amount": vals[0]}
    return {}

def parse_ar_aging(path: str | Path, pages: list[int]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    in_section = False
    saw_provision = False
    for row in _rows(path, pages):
        text = _compact(row.text)
        if text.startswith("3、应收账款") or "应收账款账龄按收入确认" in text:
            in_section = True
            continue
        if not in_section:
            continue
        vals = [v for v in _vals(row) if v is not None and abs(v) >= 1000]
        for label, key in (
            ("1年以内", "within_1y"),
            ("1年至2年", "1_2y"),
            ("2年至3年", "2_3y"),
            ("3年以上", "over_3y"),
        ):
            if text.startswith(label) and len(vals) >= 2:
                out[key] = {"current": vals[0], "prior": vals[1]}
                break
        if text.startswith("减：应收账款坏账准备") and len(vals) >= 2:
            out["provision"] = {"current": vals[0], "prior": vals[1]}
            saw_provision = True
        elif text.startswith("合计") and len(vals) >= 2:
            if saw_provision:
                out["net"] = {"current": vals[0], "prior": vals[1]}
                break
            out["gross"] = {"current": vals[0], "prior": vals[1]}
    return out


PARSERS = {
    "cip": parse_cip,
    "commitments": parse_commitments,
    "contract_liabilities": parse_contract_liabilities,
    "contract_assets": parse_contract_assets,
    "receivables_financing": parse_receivables_financing,
    "prepayments": parse_prepayments,
    "development_costs": parse_development_costs,
    "long_term_prepaid": parse_long_term_prepaid,
    "deferred_income": parse_deferred_income,
    "liquidity_maturity": parse_liquidity_maturity,
    "lease_liability": parse_lease_liability,
    "title_certificates": parse_title_certificates,
    "ar_aging": parse_ar_aging,
}


def extract_lagged_notes(code: str) -> dict[str, Any]:
    catalog = load_catalog(code)
    out: dict[str, Any] = {"company": code, "filings": {}}
    for doc_id, page_map in PAGE_MAP.items():
        filing = catalog["filings"].get(doc_id)
        if not filing:
            continue
        entry: dict[str, Any] = {"period": filing["period"], "doc_id": doc_id, "notes": {}}
        for name, parser in PARSERS.items():
            pages = page_map.get(name)
            if not pages:
                continue
            try:
                entry["notes"][name] = parser(filing["path"], pages)
            except Exception as exc:  # noqa: BLE001 - audit below
                entry["notes"][name] = {"error": str(exc)}
        out["filings"][doc_id] = entry
    path = extracted_dir(code) / "lagged_notes.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    return out


def load_lagged_notes(code: str) -> dict[str, Any]:
    path = extracted_dir(code) / "lagged_notes.json"
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)
