"""Filing catalog: configured periodic reports plus monthly sales bulletins."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from finval.config import load_company
from finval.filings import cninfo
from finval.paths import ROOT, catalog_path, raw_dir


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _portable_path(path: Path) -> str:
    """Store paths relative to the project root so the catalog survives moves."""
    resolved = path.resolve()
    try:
        return str(resolved.relative_to(ROOT))
    except ValueError:
        return str(resolved)


def _resolve_catalog_path(code: str, value: str | None) -> str | None:
    """Resolve catalog paths, rebasing old absolute paths onto the current root.

    Catalogs written before the project directory moved contain absolute PDF
    paths.  Prefer an existing path, then rebase the ``data/raw/<code>/`` suffix,
    then fall back to matching the filename under the current raw directory.
    """
    if not value:
        return value
    raw = Path(str(value))
    candidates = [raw]
    if raw.is_absolute():
        text = str(raw).replace("\\", "/")
        marker = f"data/raw/{code}/"
        if marker in text:
            candidates.append(raw_dir(code) / text.split(marker, 1)[1])
        candidates.append(raw_dir(code) / raw.name)
    else:
        candidates.append(ROOT / raw)
        candidates.append(raw_dir(code) / raw)
        candidates.append(raw_dir(code) / raw.name)
    for candidate in candidates:
        if candidate.exists():
            return str(candidate.resolve())
    return str(raw)


def _month_end(year: int, month: int) -> str:
    if month == 12:
        return f"{year}-12-31"
    from calendar import monthrange

    return f"{year}-{month:02d}-{monthrange(year, month)[1]:02d}"


def load_catalog(code: str) -> dict[str, Any]:
    path = catalog_path(code)
    if path.exists():
        with path.open("r", encoding="utf-8") as fh:
            catalog = json.load(fh)
        for item in catalog.get("filings", {}).values():
            if item.get("path"):
                item["path"] = _resolve_catalog_path(code, item["path"])
        return catalog
    return {"company": code, "updated_at": None, "filings": {}}


def save_catalog(code: str, catalog: dict[str, Any]) -> Path:
    path = catalog_path(code)
    path.parent.mkdir(parents=True, exist_ok=True)
    catalog["updated_at"] = _now()
    for item in catalog.get("filings", {}).values():
        if item.get("path"):
            item["path"] = _portable_path(Path(str(item["path"])))
    with path.open("w", encoding="utf-8") as fh:
        json.dump(catalog, fh, ensure_ascii=False, indent=2)
    return path


def _record(
    *,
    doc_id: str,
    typ: str,
    period: str,
    title: str,
    announce_date: str,
    url: str,
    path: Path,
    unit: str,
    pages: dict | None = None,
    notes: dict | None = None,
    period_start: str | None = None,
    period_end: str | None = None,
) -> dict[str, Any]:
    return {
        "doc_id": doc_id,
        "type": typ,
        "period": period,
        "period_start": period_start,
        "period_end": period_end,
        "title": title,
        "announce_date": announce_date,
        "url": url,
        "path": _portable_path(path),
        "sha256": cninfo.sha256_file(path),
        "bytes": path.stat().st_size,
        "unit": unit,
        "pages": pages or {},
        "notes": notes or {},
        "downloaded_at": _now(),
    }


def fetch_company(code: str, offline: bool = False, force: bool = False) -> dict[str, Any]:
    cfg = load_company(code)
    catalog = load_catalog(code)
    filings: dict[str, Any] = catalog.setdefault("filings", {})
    base = raw_dir(code)
    session = None if offline else __import__("requests").Session()

    for item in cfg.get("filings", []):
        doc_id = item["doc_id"]
        path = base / item["filename"]
        if force and path.exists():
            path.unlink()
        if not path.exists():
            if offline:
                raise FileNotFoundError(f"missing PDF and --offline set: {path}")
            cninfo.download_pdf(item["url"], path, session=session)
        filings[doc_id] = _record(
            doc_id=doc_id,
            typ=item["type"],
            period=item["period"],
            title=item["title"],
            announce_date=item["announce_date"],
            url=item["url"],
            path=path,
            unit=item["unit"],
            pages=item.get("pages"),
            notes=item.get("notes"),
            period_start=item.get("period_start"),
            period_end=item.get("period_end"),
        )

    if not offline:
        org = cfg["org_id"]
        monthly_cfg = cfg.get("monthly", {})
        rows = cninfo.find_monthly_sales(
            code,
            org,
            monthly_cfg.get("start", "2024-12-01"),
            monthly_cfg.get("end", date.today().isoformat()),
            searchkey=monthly_cfg.get("searchkey", "产销快报"),
            session=session,
        )
        for row in rows:
            parsed = cninfo.monthly_period(row["title"])
            if not parsed:
                continue
            period, year, month = parsed
            doc_id = f"monthly_{year}_{month:02d}"
            filename = f"monthly/{code}_{year}_{month:02d}_sales.pdf"
            path = base / filename
            if force and path.exists():
                path.unlink()
            if not path.exists():
                cninfo.download_pdf(row["url"], path, session=session, min_bytes=10_000)
            filings[doc_id] = _record(
                doc_id=doc_id,
                typ="monthly_sales",
                period=period,
                title=row["title"],
                announce_date=row["announce_date"],
                url=row["url"],
                path=path,
                unit="辆",
                period_start=f"{year}-{month:02d}-01",
                period_end=_month_end(year, month),
            )

    catalog["company"] = code
    catalog["company_name"] = cfg.get("full_name", cfg.get("name", code))
    save_catalog(code, catalog)
    return catalog


def periodic_filings(code: str) -> list[dict[str, Any]]:
    catalog = load_catalog(code)
    order = {"annual": 0, "h1": 1, "q3": 2, "q1": 3}
    rows = [
        f
        for f in catalog.get("filings", {}).values()
        if f["type"] in {"annual", "h1", "q3", "q1"}
    ]
    rows.sort(key=lambda f: (order.get(f["type"], 9), f.get("period_end") or ""))
    return rows
