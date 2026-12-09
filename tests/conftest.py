from __future__ import annotations

import pytest

from finval.paths import extracted_dir, raw_dir

EXTRACTED_STATUS = extracted_dir("002594") / "statements_wide.json"
RAW_STATUS = raw_dir("002594") / "h1" / "002594_2026_h1.pdf"

_SKIP_REASONS = {
    "requires_extracted": "run `python -m finval extract --company 002594` first",
    "requires_raw": "run `python -m finval fetch --company 002594` first",
}


def pytest_collection_modifyitems(config, items):
    """Skip data-dependent tests when the generated inputs are absent."""
    for marker, status in (
        ("requires_extracted", EXTRACTED_STATUS),
        ("requires_raw", RAW_STATUS),
    ):
        if status.exists():
            continue
        skip = pytest.mark.skip(reason=_SKIP_REASONS[marker])
        for item in items:
            if marker in item.keywords:
                item.add_marker(skip)


@pytest.fixture(scope="session")
def ds():
    from finval.normalize.dataset import load_dataset

    if not EXTRACTED_STATUS.exists():
        pytest.skip(_SKIP_REASONS["requires_extracted"])
    return load_dataset("002594")


@pytest.fixture(scope="session")
def ontology_bundle():
    from finval.ontology.mapping import build_bundle

    if not (extracted_dir("002594") / "facts.csv").exists():
        pytest.skip(_SKIP_REASONS["requires_extracted"])
    return build_bundle(generated_at="2026-12-02T00:00:00Z")


@pytest.fixture(scope="session")
def ontology_store(ontology_bundle):
    from finval.ontology.api import OntologyStore

    return OntologyStore.from_bundle(ontology_bundle)
