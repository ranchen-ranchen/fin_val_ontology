from __future__ import annotations

import json
from pathlib import Path

import pytest

from finval.cli import build_parser
from finval.ontology.migrate import write_bundle

pytestmark = pytest.mark.requires_extracted


def test_write_bundle_outputs_all_sections(ontology_bundle, tmp_path):
    result = write_bundle(ontology_bundle, tmp_path)
    expected_files = {
        "objects.jsonl",
        "links.jsonl",
        "metric_definitions.jsonl",
        "companies.jsonl",
        "securities.jsonl",
        "segments.jsonl",
        "filings.jsonl",
        "facts.jsonl",
        "metric_values.jsonl",
        "events.jsonl",
        "scenarios.jsonl",
        "valuations.jsonl",
        "assumptions.jsonl",
        "documents.jsonl",
        "research_roles.jsonl",
        "research_sessions.jsonl",
        "cognitive_blocks.jsonl",
        "research_views.jsonl",
        "conflicts.jsonl",
        "consumption_records.jsonl",
        "manifest.json",
        "parity.json",
        "MIGRATION.md",
    }
    assert expected_files == {path.name for path in tmp_path.iterdir()}
    assert result["parity_passed"] is True
    assert result["files"]["facts.jsonl"]["rows"] == 4513
    assert result["files"]["assumptions.jsonl"]["rows"] == 378
    for name in (
        "documents.jsonl",
        "research_roles.jsonl",
        "research_sessions.jsonl",
        "cognitive_blocks.jsonl",
        "research_views.jsonl",
        "conflicts.jsonl",
        "consumption_records.jsonl",
    ):
        assert result["files"][name]["rows"] == 0


def test_manifest_and_parity_are_loadable(ontology_bundle, tmp_path):
    write_bundle(ontology_bundle, tmp_path)
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    parity = json.loads((tmp_path / "parity.json").read_text(encoding="utf-8"))
    assert manifest["company"] == "002594"
    assert manifest["schema_version"] == "0.5.0"
    assert manifest["metric_registry_version"] == 2
    assert manifest["parity"]["passed"] is True
    assert manifest["parity"]["failed_checks"] == []
    assert manifest["files"]["facts.jsonl"]["path"] == "facts.jsonl"
    assert manifest["counts"]["objects"] == len(ontology_bundle.objects)
    assert parity["passed"] is True


def test_jsonl_lines_reload_and_are_sorted(ontology_bundle, tmp_path):
    write_bundle(ontology_bundle, tmp_path)
    facts = [
        json.loads(line)
        for line in (tmp_path / "facts.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(facts) == 4513
    assert [row["object_id"] for row in facts] == sorted(row["object_id"] for row in facts)
    links = [
        json.loads(line)
        for line in (tmp_path / "links.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(links) == len(ontology_bundle.links)
    assert all("from_object_id" in link and "to_object_id" in link for link in links)


def test_migration_notes_include_deferred_items(ontology_bundle, tmp_path):
    write_bundle(ontology_bundle, tmp_path)
    notes = (tmp_path / "MIGRATION.md").read_text(encoding="utf-8")
    assert "Assumption" in notes
    assert "Scenario.drivers" in notes
    assert "4,513" in notes
    assert "全部检查通过" in notes


def test_cli_parser_exposes_ontology_migrate():
    args = build_parser().parse_args(["ontology-migrate", "--company", "002594", "--out", "/tmp/x"])
    assert args.command == "ontology-migrate"
    assert args.company == "002594"
    assert args.out == "/tmp/x"
    assert args.func.__name__ == "cmd_ontology_migrate"
