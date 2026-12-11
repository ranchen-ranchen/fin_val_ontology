"""Document ingestion and locator-based text retrieval.

Documents are stored as immutable snapshots with a file hash, a normalized
content hash, page/paragraph text, and optional syndication metadata.  The
same registry powers L1 quote verification and L3 source-root analysis.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterable

from finval.llm.citations import normalize_text
from finval.ontology.ids import document_id, slug
from finval.paths import ROOT, research_dir

_BLOCK_TAGS = {
    "p",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "li",
    "td",
    "th",
    "blockquote",
    "br",
    "div",
}
_SKIP_TAGS = {"script", "style", "noscript"}


class _HTMLBlocks(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.blocks: list[str] = []
        self.current: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in _SKIP_TAGS:
            self.skip += 1
        if tag in _BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            self.skip = max(0, self.skip - 1)
        if tag in _BLOCK_TAGS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self.skip:
            return
        text = data.strip()
        if text:
            self.current.append(text)

    def _flush(self) -> None:
        text = " ".join(self.current).strip()
        if text:
            self.blocks.append(text)
        self.current = []

    def close(self) -> None:
        self._flush()
        super().close()


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _text_hash(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def _detected_encodings(raw: bytes) -> list[str]:
    encodings: list[str] = []
    match = re.search(
        rb"charset=[\"']?([\w-]+)", raw[:4096], re.IGNORECASE
    )
    if match:
        declared = match.group(1).decode("ascii", "ignore").lower()
        if declared in {"gb2312", "gbk"}:
            declared = "gb18030"
        encodings.append(declared)
    encodings.extend(("utf-8", "gb18030"))
    return list(dict.fromkeys(encodings))


def _read_text(path: Path) -> str:
    # Chinese news sites commonly serve GB2312/GBK pages.  Decoding as UTF-8
    # with errors="ignore" silently produces mojibake, so honor the declared
    # charset first and fall back to UTF-8/GB18030.
    raw = path.read_bytes()
    for encoding in _detected_encodings(raw):
        try:
            return raw.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", errors="ignore")


def _parse_pdf(path: Path) -> dict[str, Any]:
    import pymupdf

    pages = []
    with pymupdf.open(str(path)) as doc:
        for index, page in enumerate(doc, start=1):
            pages.append({"page": index, "text": page.get_text("text")})
    return {"kind": "pdf", "pages": pages}


def _parse_html(text: str) -> dict[str, Any]:
    parser = _HTMLBlocks()
    parser.feed(text)
    parser.close()
    blocks = [
        {"paragraph": index, "text": block}
        for index, block in enumerate(parser.blocks, start=1)
    ]
    return {"kind": "html", "blocks": blocks}


def _parse_text(text: str) -> dict[str, Any]:
    chunks = [
        chunk.strip()
        for chunk in re.split(r"\n\s*\n", text)
        if chunk.strip()
    ]
    if not chunks:
        chunks = [line.strip() for line in text.splitlines() if line.strip()]
    blocks = [
        {"paragraph": index, "text": chunk}
        for index, chunk in enumerate(chunks, start=1)
    ]
    return {"kind": "text", "blocks": blocks}


def _text_from_parsed(parsed: dict[str, Any]) -> str:
    if parsed.get("kind") == "pdf":
        return "\n".join(page.get("text") or "" for page in parsed.get("pages", []))
    return "\n".join(block.get("text") or "" for block in parsed.get("blocks", []))


def _shingles(text: str, size: int = 5) -> set[str]:
    normalized = normalize_text(text)
    if len(normalized) <= size:
        return {normalized} if normalized else set()
    return {normalized[i : i + size] for i in range(len(normalized) - size + 1)}


def _similarity(first: set[str], second: set[str]) -> float:
    if not first or not second:
        return 0.0
    # Reprints usually contain most of the original's shingles; containment is
    # a better signal than Jaccard when the copy adds a paragraph or footer.
    return len(first & second) / min(len(first), len(second))


class DocumentStore:
    def __init__(self, company: str = "002594", *, root: str | Path | None = None) -> None:
        self.company = str(company).removeprefix("company:")
        self.root = Path(root) if root else research_dir(self.company)
        self.documents_path = self.root / "documents.jsonl"
        self.blobs_dir = self.root / "documents"
        self.blobs_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Registry
    # ------------------------------------------------------------------

    def list(self) -> list[dict[str, Any]]:
        if not self.documents_path.exists():
            return []
        text = self.documents_path.read_text(encoding="utf-8").strip()
        return [json.loads(line) for line in text.splitlines()] if text else []

    def get(self, value: str) -> dict[str, Any] | None:
        key = str(value)
        for row in self.list():
            if row.get("object_id") == key or row.get("doc_id") == key:
                return row
        return None

    def get_by_hash(self, sha256: str) -> dict[str, Any] | None:
        for row in self.list():
            if row.get("sha256") == sha256:
                return row
        return None

    def to_source_registry(self):
        from finval.research.sources import SourceRegistry

        sources = {}
        for row in self.list():
            sources[row["object_id"]] = {
                "kind": "document",
                "independence_class": row.get("independence_class")
                or "derivative",
                "status": row.get("status") or "active",
                "root_source_id": row.get("root_source_id"),
                "parent_doc_id": row.get("parent_doc_id"),
                "content_hash": row.get("content_hash"),
                "canonical_url": row.get("canonical_url"),
                "source_type": row.get("source_type"),
                "publisher": row.get("publisher"),
            }
        return SourceRegistry(sources)

    def _append(self, row: dict[str, Any]) -> None:
        self.documents_path.parent.mkdir(parents=True, exist_ok=True)
        with self.documents_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

    def _text_path(self, doc_id: str) -> Path:
        return self.blobs_dir / doc_id / "text.json"

    def _snapshot_path(self, doc_id: str, filename: str) -> Path:
        return self.blobs_dir / doc_id / filename

    # ------------------------------------------------------------------
    # Ingestion
    # ------------------------------------------------------------------

    def add_path(
        self,
        path: str | Path,
        *,
        doc_id: str | None = None,
        source_type: str = "media",
        publisher: str | None = None,
        published_at: str | None = None,
        url: str | None = None,
        canonical_url: str | None = None,
        independence_class: str = "derivative",
        quality_tier: str = "B",
        license_flag: str = "local_only",
        author: str | None = None,
        parent_doc_id: str | None = None,
        root_source_id: str | None = None,
        ocr_quality: str = "unknown",
        detect_syndication: bool = True,
        company_id: str = "company:BYD",
    ) -> dict[str, Any]:
        source = Path(path)
        if not source.exists():
            raise FileNotFoundError(source)
        sha256 = _file_hash(source)
        duplicate = self.get_by_hash(sha256)
        if duplicate is not None:
            return {**duplicate, "duplicate": True}

        key = slug((doc_id or source.stem).removeprefix("doc:"))
        existing_ids = {row.get("doc_id") for row in self.list()}
        if key in existing_ids:
            key = f"{key}-{sha256[:8]}"
        object_id = document_id(key)

        suffix = source.suffix.lower()
        if suffix == ".pdf":
            parsed = _parse_pdf(source)
            access_method = "pdf_text"
        elif suffix in {".html", ".htm"}:
            parsed = _parse_html(_read_text(source))
            access_method = "html"
        else:
            parsed = _parse_text(_read_text(source))
            access_method = "manual"
        text = _text_from_parsed(parsed)
        content_hash = _text_hash(text)

        snapshot = self._snapshot_path(key, source.name)
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, snapshot)
        text_path = self._text_path(key)
        text_path.write_text(
            json.dumps(parsed, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        parent = parent_doc_id
        root = root_source_id
        if detect_syndication and not parent:
            best = None
            shingles = _shingles(text)
            for row in self.list():
                if row.get("content_hash") == content_hash:
                    best = (1.0, row)
                    break
                other_text = self.document_text(row)
                if not other_text:
                    continue
                similarity = _similarity(shingles, _shingles(other_text))
                if similarity >= 0.85 and (best is None or similarity > best[0]):
                    best = (similarity, row)
            if best is not None:
                parent = best[1].get("doc_id")
                root = (
                    best[1].get("root_source_id")
                    or best[1].get("object_id")
                    or document_id(str(parent))
                )
        if parent and not root:
            parent_row = self.get(str(parent))
            root = (
                (parent_row or {}).get("root_source_id")
                or (parent_row or {}).get("object_id")
                or document_id(str(parent))
            )
        if not root:
            root = object_id

        row = {
            "object_id": object_id,
            "version": 1,
            "company_id": company_id,
            "doc_id": key,
            "source_type": source_type,
            "publisher": publisher,
            "published_at": published_at,
            "retrieved_at": datetime.now(timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z"),
            "url": url,
            "canonical_url": canonical_url or url,
            "local_path": str(source),
            "sha256": sha256,
            "content_hash": content_hash,
            "parent_doc_id": parent,
            "root_source_id": root,
            "author": author,
            "access_method": access_method,
            "ocr_quality": ocr_quality,
            "snapshot_at": datetime.now(timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z"),
            "text_path": str(text_path.relative_to(self.root)),
            "language": "zh",
            "independence_class": independence_class,
            "quality_tier": quality_tier,
            "license_flag": license_flag,
            "status": "active",
            "supersedes_id": None,
        }
        self._append(row)
        return row

    def add_bytes(
        self,
        data: bytes,
        filename: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        incoming = self.blobs_dir / "_incoming"
        incoming.mkdir(parents=True, exist_ok=True)
        target = incoming / filename
        target.write_bytes(data)
        try:
            return self.add_path(target, **kwargs)
        finally:
            target.unlink(missing_ok=True)

    def add_url(self, url: str, *, filename: str | None = None, **kwargs: Any) -> dict[str, Any]:
        import requests

        response = requests.get(url, timeout=60)
        response.raise_for_status()
        name = filename or Path(url.split("?")[0]).name or "download"
        return self.add_bytes(
            response.content,
            name,
            url=url,
            canonical_url=url,
            **kwargs,
        )

    def ingest_plan(
        self,
        plan: dict[str, Any],
        *,
        fetch: bool = False,
        company_id: str = "company:BYD",
    ) -> list[dict[str, Any]]:
        """Ingest available entries from a source plan; keep pending explicit."""
        results = []
        for item in plan.get("sources") or []:
            if not isinstance(item, dict):
                continue
            source_id = str(item.get("source_id") or "")
            if not source_id:
                continue
            kind = str(item.get("kind") or "")
            if kind == "filing" or source_id.startswith("filing:"):
                results.append(
                    {"source_id": source_id, "status": "filing_catalog"}
                )
                continue
            local_path = item.get("local_path")
            path = None
            if local_path:
                path = Path(str(local_path))
                if not path.is_absolute():
                    path = ROOT / path
            if path is not None and path.exists():
                try:
                    row = self.add_path(
                        path,
                        doc_id=source_id.removeprefix("doc:"),
                        source_type=str(item.get("source_type") or "media"),
                        publisher=item.get("publisher"),
                        published_at=item.get("published_at"),
                        url=item.get("url"),
                        canonical_url=item.get("canonical_url"),
                        independence_class=str(
                            item.get("independence_class") or "derivative"
                        ),
                        quality_tier=str(item.get("quality_tier") or "B"),
                        license_flag=str(
                            item.get("license_flag") or "local_only"
                        ),
                        author=item.get("author"),
                        parent_doc_id=item.get("parent_doc_id"),
                        root_source_id=item.get("root_source_id"),
                        company_id=company_id,
                    )
                    results.append(
                        {
                            "source_id": source_id,
                            "status": "ingested",
                            "object_id": row["object_id"],
                            "duplicate": bool(row.get("duplicate")),
                        }
                    )
                except Exception as exc:  # noqa: BLE001 - report per source
                    results.append(
                        {
                            "source_id": source_id,
                            "status": "error",
                            "error": f"{type(exc).__name__}: {exc}",
                        }
                    )
                continue
            if item.get("url") and fetch:
                try:
                    row = self.add_url(
                        str(item["url"]),
                        filename=item.get("filename"),
                        doc_id=source_id.removeprefix("doc:"),
                        source_type=str(item.get("source_type") or "media"),
                        publisher=item.get("publisher"),
                        published_at=item.get("published_at"),
                        independence_class=str(
                            item.get("independence_class") or "derivative"
                        ),
                        quality_tier=str(item.get("quality_tier") or "B"),
                        license_flag=str(
                            item.get("license_flag") or "local_only"
                        ),
                        author=item.get("author"),
                    )
                    results.append(
                        {
                            "source_id": source_id,
                            "status": "ingested",
                            "object_id": row["object_id"],
                            "duplicate": bool(row.get("duplicate")),
                        }
                    )
                except Exception as exc:  # noqa: BLE001 - report per source
                    results.append(
                        {
                            "source_id": source_id,
                            "status": "error",
                            "error": f"{type(exc).__name__}: {exc}",
                        }
                    )
                continue
            results.append(
                {
                    "source_id": source_id,
                    "status": str(item.get("status") or "pending"),
                }
            )
        return results

    # ------------------------------------------------------------------
    # Text and L1 lookup
    # ------------------------------------------------------------------

    def document_text(self, document: dict[str, Any]) -> str:
        text_path = document.get("text_path")
        if not text_path:
            return ""
        path = self.root / str(text_path)
        if not path.exists():
            return ""
        parsed = json.loads(path.read_text(encoding="utf-8"))
        return _text_from_parsed(parsed)

    def find_quote(
        self,
        value: str,
        locator: dict[str, Any] | str,
        quote: str,
    ) -> dict[str, Any]:
        document = self.get(value)
        if document is None:
            return {"ok": False, "reason": f"document not found: {value}"}
        if document.get("status") == "retracted":
            return {"ok": False, "reason": "document is retracted"}
        text_path = document.get("text_path")
        if not text_path:
            return {"ok": False, "reason": "document has no text snapshot"}
        parsed = json.loads((self.root / str(text_path)).read_text(encoding="utf-8"))
        context = ""
        if isinstance(locator, dict):
            if locator.get("page") is not None and parsed.get("kind") == "pdf":
                page = int(locator["page"])
                entry = next(
                    (item for item in parsed.get("pages", []) if item.get("page") == page),
                    None,
                )
                if entry is None:
                    return {"ok": False, "reason": f"page not found: {page}"}
                context = entry.get("text") or ""
            elif locator.get("paragraph") is not None:
                paragraph = int(locator["paragraph"])
                entry = next(
                    (
                        item
                        for item in parsed.get("blocks", [])
                        if item.get("paragraph") == paragraph
                    ),
                    None,
                )
                if entry is None:
                    return {
                        "ok": False,
                        "reason": f"paragraph not found: {paragraph}",
                    }
                context = entry.get("text") or ""
            elif locator.get("quote") is not None:
                context = str(locator["quote"])
        if not context:
            return {"ok": False, "reason": "locator is not resolvable for this document"}
        ok = (
            normalize_text(quote).lower()
            in normalize_text(context).lower()
        )
        return {
            "ok": ok,
            "reason": "quote found" if ok else "quote not found at locator",
            "context": context,
        }
