from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest

from finval.paths import ROOT

pytestmark = pytest.mark.requires_extracted

TOOL = ROOT / "tools" / "ontology_pglite"


@pytest.mark.skipif(
    shutil.which("node") is None or not (TOOL / "node_modules").exists(),
    reason="run `npm install` in tools/ontology_pglite first",
)
def test_pglite_schema_load_and_acceptance_queries(ontology_bundle, tmp_path):
    # Build an isolated bundle + action ledger so the test does not mutate or
    # depend on the demo ledger in data/ontology/002594/actions.
    from finval.ontology.actions import ActionService
    from finval.ontology.api import OntologyStore
    from finval.ontology.migrate import write_bundle

    write_bundle(ontology_bundle, tmp_path)
    store = OntologyStore.from_dir(tmp_path)
    service = ActionService(store=store, out_dir=tmp_path / "actions")
    update = service.update_assumption(
        "scenario:base:v1",
        "driver_auto_gross_margin",
        "FY2027E",
        22.5,
        actor="analyst:test",
        reason="pglite integration test",
        created_at="2026-12-02T01:00:00Z",
    )
    service.approve_scenario(
        update["new_scenario_id"],
        actor="approver:test",
        created_at="2026-12-02T01:05:00Z",
    )
    service.publish_scenario_valuation(
        update["new_scenario_id"],
        actor="approver:test",
        created_at="2026-12-02T01:10:00Z",
    )

    check_path = tmp_path / "pglite_check.json"
    # Do not hand Claude/LLM credentials to a third-party node process.
    safe_env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("ANTHROPIC_", "CLAUDE_", "DEEPSEEK_", "OPENAI_"))
    }
    result = subprocess.run(
        ["node", str(TOOL / "load_and_check.mjs"), str(tmp_path), str(check_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        env=safe_env,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    report = json.loads(check_path.read_text(encoding="utf-8"))
    assert report["passed"] is True
    assert report["known_gaps"] == []
    assert len(report["checks"]) == 32
    assert sum(1 for check in report["checks"] if check["passed"]) == 32
    assert report["counts"]["action_log"] == 3
    assert report["counts"]["scenarios"] == 4
    assert report["counts"]["valuations"] == 4
    assert report["counts"]["objects"] > 6_000
    assert report["counts"]["links"] > 7_000
    names = {check["name"] for check in report["checks"]}
    assert "fact_value_parity_kyuan" in names
    assert "ttm_function_h1_2026" in names
    assert "ttm_function_no_lookahead" in names
    assert "event_impact_function_rows" in names
    assert "valuation_function_rows" in names
    assert "acceptance_q1_h1_2026_windows" in names
    assert "acceptance_q4_split_is_mechanical" in names
