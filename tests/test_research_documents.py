from __future__ import annotations

import pymupdf
import pytest

from finval.research.documents import DocumentStore


def _write(path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_register_text_document_and_locate_quote(tmp_path):
    store = DocumentStore("002594", root=tmp_path)
    path = tmp_path / "src" / "interview.txt"
    _write(
        path,
        "Vertical integration lowers battery cost.\n\n"
        "The company also expanded overseas capacity.",
    )
    row = store.add_path(
        path,
        doc_id="interview",
        source_type="interview",
        publisher="test",
        independence_class="independent_media",
        author="analyst",
    )
    assert row["object_id"] == "doc:interview"
    assert len(row["sha256"]) == 64
    assert len(row["content_hash"]) == 64
    assert row["access_method"] == "manual"
    assert row["root_source_id"] == "doc:interview"
    assert (tmp_path / "documents" / "interview" / "text.json").exists()
    assert (tmp_path / "documents" / "interview" / "interview.txt").exists()

    found = store.find_quote(
        "doc:interview",
        {"paragraph": 1},
        "vertical integration lowers battery cost",
    )
    assert found["ok"] is True
    missing = store.find_quote(
        "doc:interview", {"paragraph": 2}, "vertical integration lowers battery cost"
    )
    assert missing["ok"] is False
    wrong = store.find_quote(
        "doc:interview", {"paragraph": 1}, "the company will double revenue"
    )
    assert wrong["ok"] is False


def test_duplicate_file_returns_existing(tmp_path):
    store = DocumentStore("002594", root=tmp_path)
    path = tmp_path / "src" / "a.txt"
    _write(path, "A source sentence for the test.")
    first = store.add_path(path, doc_id="a")
    second = store.add_path(path, doc_id="a-copy")
    assert second["duplicate"] is True
    assert second["object_id"] == first["object_id"]
    assert len(store.list()) == 1


def test_html_document_uses_paragraph_locator(tmp_path):
    store = DocumentStore("002594", root=tmp_path)
    path = tmp_path / "src" / "site.html"
    _write(
        path,
        "<html><body><h1>History</h1><p>Vertical integration lowers cost.</p>"
        "<p>Overseas capacity expanded.</p></body></html>",
    )
    row = store.add_path(path, doc_id="site", source_type="website")
    assert row["access_method"] == "html"
    found = store.find_quote(
        "doc:site", {"paragraph": 2}, "vertical integration lowers cost"
    )
    assert found["ok"] is True


def test_pdf_document_uses_page_locator(tmp_path):
    store = DocumentStore("002594", root=tmp_path)
    path = tmp_path / "src" / "filing.pdf"
    path.parent.mkdir(parents=True, exist_ok=True)
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Vertical integration lowers battery cost.")
    document.save(path)
    document.close()
    row = store.add_path(path, doc_id="pdfdoc", source_type="annual_report")
    assert row["access_method"] == "pdf_text"
    found = store.find_quote(
        "doc:pdfdoc", {"page": 1}, "vertical integration lowers battery cost"
    )
    assert found["ok"] is True
    missing = store.find_quote(
        "doc:pdfdoc", {"page": 2}, "vertical integration lowers battery cost"
    )
    assert missing["ok"] is False


def test_syndication_detection_sets_root(tmp_path):
    store = DocumentStore("002594", root=tmp_path)
    original = tmp_path / "src" / "original.txt"
    _write(
        original,
        "Vertical integration lowers battery cost significantly. "
        "The company expanded capacity in 2024 and 2025.",
    )
    first = store.add_path(original, doc_id="original")
    reprint = tmp_path / "src" / "reprint.txt"
    _write(
        reprint,
        "Vertical integration lowers battery cost significantly. "
        "The company expanded capacity in 2024 and 2025. "
        "Reprinted by another outlet.",
    )
    second = store.add_path(
        reprint, doc_id="reprint", independence_class="independent_media"
    )
    assert second["parent_doc_id"] == "original"
    assert second["root_source_id"] == first["object_id"]
    registry = store.to_source_registry()
    assert registry.sources["doc:reprint"]["root_source_id"] == "doc:original"


def test_missing_file_is_rejected(tmp_path):
    store = DocumentStore("002594", root=tmp_path)
    with pytest.raises(FileNotFoundError):
        store.add_path(tmp_path / "missing.txt")


def test_gb2312_html_is_decoded_without_mojibake(tmp_path):
    store = DocumentStore("002594", root=tmp_path)
    path = tmp_path / "src" / "gb2312.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        (
            '<html><head><meta charset="gb2312"></head><body>'
            "<p>刀片电池于2020年3月发布。</p></body></html>"
        ).encode("gb2312")
    )
    row = store.add_path(path, doc_id="gb2312", source_type="media")
    text = store.document_text(row)
    assert "刀片电池" in text
    assert "2020年3月" in text
    found = store.find_quote(
        "doc:gb2312", {"paragraph": 1}, "刀片电池于2020年3月发布。"
    )
    assert found["ok"] is True
