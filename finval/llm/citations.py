"""Verify that an LLM citation points to a real PDF page and exact quote.

Citations are the main anti-hallucination control for the assumption
compiler.  A proposal is rejected unless its ``filing_id`` exists in the
catalog, the page is within the PDF, and the normalized quote appears on that
page.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Callable

from finval.filings.catalog import load_catalog

PageTextFn = Callable[[str, int], str | None]
PageCountFn = Callable[[str], int | None]


def normalize_text(text: str) -> str:
    """Normalize PDF/quote text for substring matching.

    Removes all whitespace (PDFs split lines/words arbitrarily) and applies
    NFKC so full-width punctuation and digits compare consistently.
    """
    normalized = unicodedata.normalize("NFKC", text or "")
    normalized = normalized.replace("\u200b", "").replace("\ufeff", "")
    return re.sub(r"\s+", "", normalized)


class CitationVerifier:
    def __init__(
        self,
        code: str = "002594",
        *,
        page_text_fn: PageTextFn | None = None,
        page_count_fn: PageCountFn | None = None,
        catalog: dict[str, Any] | None = None,
    ) -> None:
        self.code = code
        self._page_text_fn = page_text_fn
        self._page_count_fn = page_count_fn
        self._catalog = catalog
        self._text_cache: dict[tuple[str, int], str | None] = {}
        self._count_cache: dict[str, int | None] = {}

    @property
    def catalog(self) -> dict[str, Any]:
        if self._catalog is None:
            self._catalog = load_catalog(self.code)
        return self._catalog

    def filing(self, filing_id: str) -> dict[str, Any] | None:
        return (self.catalog.get("filings") or {}).get(filing_id)

    def page_count(self, filing_id: str) -> int | None:
        if self._page_count_fn is not None:
            return self._page_count_fn(filing_id)
        if filing_id in self._count_cache:
            return self._count_cache[filing_id]
        filing = self.filing(filing_id)
        if not filing or not filing.get("path"):
            self._count_cache[filing_id] = None
            return None
        import pymupdf

        with pymupdf.open(str(filing["path"])) as doc:
            count = doc.page_count
        self._count_cache[filing_id] = count
        return count

    def page_text(self, filing_id: str, page: int) -> str | None:
        key = (filing_id, page)
        if key in self._text_cache:
            return self._text_cache[key]
        if self._page_text_fn is not None:
            text = self._page_text_fn(filing_id, page)
        else:
            filing = self.filing(filing_id)
            if not filing or not filing.get("path"):
                text = None
            else:
                import pymupdf

                with pymupdf.open(str(filing["path"])) as doc:
                    text = doc[page - 1].get_text("text")
        self._text_cache[key] = text
        return text

    def verify(self, citation: dict[str, Any]) -> dict[str, Any]:
        filing_id = citation.get("filing_id") or citation.get("doc_id")
        raw_page = citation.get("page")
        quote = str(citation.get("quote") or "")
        result: dict[str, Any] = {
            "ok": False,
            "filing_id": filing_id,
            "page": raw_page,
            "quote": quote,
            "reason": "",
            "normalized_quote_length": len(normalize_text(quote)),
        }
        if not filing_id:
            result["reason"] = "missing filing_id"
            return result
        if result["normalized_quote_length"] < 4:
            result["reason"] = "quote is too short"
            return result
        try:
            page = int(raw_page)
        except (TypeError, ValueError):
            result["reason"] = "page is not an integer"
            return result
        if page < 1:
            result["reason"] = "page must be 1-based"
            return result
        result["page"] = page
        if self.filing(str(filing_id)) is None:
            result["reason"] = f"unknown filing: {filing_id}"
            return result
        count = self.page_count(str(filing_id))
        if count is not None and page > count:
            result["reason"] = f"page {page} exceeds {filing_id} page count {count}"
            return result
        text = self.page_text(str(filing_id), page)
        if not text:
            result["reason"] = "page text is unavailable"
            return result
        if normalize_text(quote) not in normalize_text(text):
            result["reason"] = "quote not found on cited page"
            return result
        result["ok"] = True
        return result

    def verify_many(self, citations: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [self.verify(citation) for citation in citations]
