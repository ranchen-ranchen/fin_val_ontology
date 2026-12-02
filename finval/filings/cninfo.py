"""Minimal cninfo (巨潮资讯网) client: announcement search and PDF download.

The query endpoint and category codes are the same ones used by the existing
``cninfo_report`` project, but this module adds pagination, HTML-tag cleanup,
post-download PDF validation and SHA-256 hashing.
"""
from __future__ import annotations

import hashlib
import re
import time
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from typing import Iterable

import requests

BASE = "http://www.cninfo.com.cn"
QUERY_URL = f"{BASE}/new/hisAnnouncement/query"
ORG_URL = f"{BASE}/new/information/topSearch/detailOfQuery"
STATIC = "http://static.cninfo.com.cn/"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
    "Referer": "http://www.cninfo.com.cn/",
}

CATEGORIES = {
    "annual": "category_ndbg_szsh",
    "h1": "category_bndbg_szsh",
    "q1": "category_yjdbg_szsh",
    "q3": "category_sjdbg_szsh",
}


def _get_json(resp: requests.Response) -> dict:
    resp.raise_for_status()
    return resp.json()


def org_id(code: str, session: requests.Session | None = None) -> str:
    sess = session or requests.Session()
    resp = sess.post(
        ORG_URL,
        params={"keyWord": code, "maxSecNum": 10, "maxListNum": 10},
        headers=HEADERS,
        timeout=30,
    )
    data = _get_json(resp)
    rows = data.get("keyBoardList") or []
    if not rows:
        raise RuntimeError(f"cninfo orgId not found for {code}")
    return rows[0]["orgId"]


def clean_title(title: str) -> str:
    return re.sub(r"<[^>]+>", "", title or "").strip()


def _announcement_date(ms: int) -> str:
    dt = datetime.fromtimestamp(ms / 1000, tz=timezone(timedelta(hours=8)))
    return dt.date().isoformat()


def list_announcements(
    code: str,
    org: str,
    start: str,
    end: str,
    category: str = "",
    searchkey: str = "",
    page_size: int = 30,
    max_pages: int = 40,
    session: requests.Session | None = None,
) -> list[dict]:
    """Return announcements in the date range, following cninfo pagination.

    ``pageNum`` is 1-based; we stop on an empty page or a short page.  The
    server's ``totalpages`` is unreliable for unfiltered searches.
    """
    sess = session or requests.Session()
    out: list[dict] = []
    seen: set[str] = set()
    for page in range(1, max_pages + 1):
        payload = {
            "pageNum": str(page),
            "pageSize": str(page_size),
            "column": "szse",
            "tabName": "fulltext",
            "plate": "",
            "stock": f"{code},{org}",
            "searchkey": searchkey,
            "secid": "",
            "category": category,
            "trade": "",
            "seDate": f"{start}~{end}",
            "sortName": "",
            "sortType": "",
            "isHLtitle": "true",
        }
        resp = sess.post(QUERY_URL, data=payload, headers=HEADERS, timeout=30)
        data = _get_json(resp)
        rows = data.get("announcements") or []
        if not rows:
            break
        for row in rows:
            url = row.get("adjunctUrl") or ""
            if not url:
                continue
            key = url
            if key in seen:
                continue
            seen.add(key)
            out.append(
                {
                    "title": clean_title(row.get("announcementTitle", "")),
                    "announce_date": _announcement_date(int(row["announcementTime"])),
                    "url": STATIC + url,
                    "category": row.get("announcementCategory", ""),
                    "sec_code": row.get("secCode", code),
                }
            )
        if len(rows) < page_size:
            break
        time.sleep(0.05)
    return out


def find_reports(
    code: str,
    org: str,
    start: str,
    end: str,
    types: Iterable[str] = ("annual", "h1", "q1", "q3"),
    session: requests.Session | None = None,
) -> dict[str, list[dict]]:
    """Find full (non-summary, non-English) periodic reports by type."""
    sess = session or requests.Session()
    out: dict[str, list[dict]] = {}
    for typ in types:
        rows = list_announcements(
            code, org, start, end, category=CATEGORIES[typ], session=sess
        )
        keep = []
        for row in rows:
            title = row["title"]
            if "摘要" in title or "英文" in title or "English" in title:
                continue
            if "报告" not in title:
                continue
            keep.append(row)
        out[typ] = keep
    return out


def find_monthly_sales(
    code: str,
    org: str,
    start: str,
    end: str,
    searchkey: str = "产销快报",
    session: requests.Session | None = None,
) -> list[dict]:
    rows = list_announcements(
        code,
        org,
        start,
        end,
        category="",
        searchkey=searchkey,
        session=session,
    )
    return [r for r in rows if "产销快报" in r["title"]]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _looks_like_pdf(path: Path, min_bytes: int = 20_000) -> bool:
    if not path.exists() or path.stat().st_size < min_bytes:
        return False
    with path.open("rb") as fh:
        return fh.read(5) == b"%PDF-"


def download_pdf(
    url: str,
    dest: Path,
    retries: int = 4,
    min_bytes: int = 20_000,
    session: requests.Session | None = None,
) -> Path:
    if _looks_like_pdf(dest, min_bytes=min_bytes):
        return dest
    sess = session or requests.Session()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            with sess.get(url, headers=HEADERS, timeout=180, stream=True) as resp:
                resp.raise_for_status()
                with tmp.open("wb") as fh:
                    for chunk in resp.iter_content(chunk_size=1 << 16):
                        if chunk:
                            fh.write(chunk)
            if not _looks_like_pdf(tmp, min_bytes=min_bytes):
                raise ValueError(f"not a valid PDF: {tmp.stat().st_size} bytes")
            tmp.replace(dest)
            return dest
        except Exception as exc:  # noqa: BLE001 - retry network and validation errors
            last = exc
            tmp.unlink(missing_ok=True)
            if attempt < retries:
                time.sleep(1.5 * attempt)
    raise RuntimeError(f"download failed after {retries} attempts: {url}") from last


def parse_report_period(title: str, typ: str) -> str:
    """Derive a canonical period label from an announcement title."""
    m = re.search(r"(20\d{2})\s*年", title)
    year = int(m.group(1)) if m else date.today().year
    if typ == "annual":
        return f"FY{year}"
    if typ == "h1":
        return f"H1_{year}"
    if typ == "q1":
        return f"Q1_{year}"
    if typ == "q3":
        return f"9M_{year}"
    return title


def monthly_period(title: str) -> tuple[str, int, int] | None:
    m = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月", title)
    if not m:
        return None
    year, month = int(m.group(1)), int(m.group(2))
    return f"{year}-{month:02d}", year, month
