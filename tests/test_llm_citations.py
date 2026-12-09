from __future__ import annotations

import pytest

from finval.llm.citations import CitationVerifier, normalize_text

pytestmark = pytest.mark.requires_raw


def test_normalize_text_removes_whitespace_and_normalizes_width():
    assert normalize_text("  营业 收入\n（千元） ") == "营业收入(千元)"
    assert normalize_text("ＡＢＣ １２３") == "ABC123"


def test_real_pdf_citation_is_accepted():
    verifier = CitationVerifier("002594")
    result = verifier.verify(
        {
            "filing_id": "h1_2026",
            "page": 26,
            "quote": "汽车、汽车相关产品及其他产品 275,341,358,000.00 213,863,297,000.00 22.33%",
        }
    )
    assert result["ok"] is True
    assert result["reason"] == ""


def test_wrong_page_and_quote_are_rejected():
    verifier = CitationVerifier("002594")
    wrong_page = verifier.verify(
        {
            "filing_id": "h1_2026",
            "page": 25,
            "quote": "汽车、汽车相关产品及其他产品 275,341,358,000.00 213,863,297,000.00 22.33%",
        }
    )
    assert wrong_page["ok"] is False
    assert "quote not found" in wrong_page["reason"]

    wrong_quote = verifier.verify(
        {"filing_id": "h1_2026", "page": 26, "quote": "完全不存在的句子"}
    )
    assert wrong_quote["ok"] is False

    unknown = verifier.verify(
        {"filing_id": "nope", "page": 1, "quote": "营业收入"}
    )
    assert unknown["ok"] is False
    assert "unknown filing" in unknown["reason"]


def test_page_bounds_and_short_quote():
    verifier = CitationVerifier("002594")
    assert verifier.verify({"filing_id": "h1_2026", "page": 0, "quote": "营业收入"})[
        "ok"
    ] is False
    assert verifier.verify({"filing_id": "h1_2026", "page": 9999, "quote": "营业收入"})[
        "ok"
    ] is False
    assert verifier.verify({"filing_id": "h1_2026", "page": 26, "quote": "短"})[
        "ok"
    ] is False


def test_injected_page_text_avoids_pdf_dependency():
    catalog = {"filings": {"fake": {"path": ""}}}
    verifier = CitationVerifier(
        "002594",
        catalog=catalog,
        page_text_fn=lambda filing_id, page: "营业收入 1,234",
        page_count_fn=lambda filing_id: 1,
    )
    assert verifier.verify(
        {"filing_id": "fake", "page": 1, "quote": "营业收入 1,234"}
    )["ok"] is True
    assert verifier.verify(
        {"filing_id": "fake", "page": 2, "quote": "营业收入 1,234"}
    )["ok"] is False
