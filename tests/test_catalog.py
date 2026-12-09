from __future__ import annotations

from pathlib import Path

import pytest

from finval.filings.catalog import _portable_path, _resolve_catalog_path, load_catalog
from finval.paths import ROOT, raw_dir

pytestmark = pytest.mark.requires_raw


def test_catalog_rebases_old_absolute_paths():
    old = "/tmp/legacy-workspace/data/raw/002594/h1/002594_2026_h1.pdf"
    resolved = _resolve_catalog_path("002594", old)
    assert Path(resolved) == (raw_dir("002594") / "h1" / "002594_2026_h1.pdf").resolve()
    assert Path(resolved).exists()


def test_catalog_stores_portable_paths():
    path = raw_dir("002594") / "h1" / "002594_2026_h1.pdf"
    portable = _portable_path(path)
    assert portable == "data/raw/002594/h1/002594_2026_h1.pdf"
    assert (ROOT / portable).exists()


def test_load_catalog_resolves_all_existing_filings():
    catalog = load_catalog("002594")
    assert catalog["filings"]
    missing = [
        doc_id
        for doc_id, item in catalog["filings"].items()
        if not Path(item["path"]).exists()
    ]
    assert missing == []
