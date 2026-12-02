from __future__ import annotations

import pytest

from finval.paths import extracted_dir


@pytest.fixture(scope="session")
def ds():
    from finval.normalize.dataset import load_dataset

    path = extracted_dir("002594") / "statements_wide.json"
    if not path.exists():
        pytest.skip("run `python -m finval extract --company 002594` first")
    return load_dataset("002594")


@pytest.fixture(scope="session")
def ontology_bundle():
    from finval.ontology.mapping import build_bundle

    return build_bundle(generated_at="2026-12-02T00:00:00Z")


@pytest.fixture(scope="session")
def ontology_store(ontology_bundle):
    from finval.ontology.api import OntologyStore

    return OntologyStore.from_bundle(ontology_bundle)
