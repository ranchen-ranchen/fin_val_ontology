from __future__ import annotations

import json
from pathlib import Path

import pytest

from finval.agent.assumptions import main

pytestmark = pytest.mark.requires_raw

DEMO = Path(__file__).parent / "fixtures" / "assumption_proposals_demo.json"


def test_validate_cli_accepts_demo(capsys):
    assert main(["validate", "--company", "002594", "--file", str(DEMO)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["summary"]["total"] == 10
    assert report["summary"]["valid"] == 10
    assert report["summary"]["citation_checks_passed"] == 10


def test_evaluate_cli_compares_with_base(capsys):
    assert (
        main(
            [
                "evaluate",
                "--company",
                "002594",
                "--file",
                str(DEMO),
                "--scenario",
                "scenario:base:v1",
            ]
        )
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert report["summary"]["valid"] == 10
    assert report["summary"]["changed"] == 7
    by_key = {row["metric_key"]: row for row in report["proposals"]}
    assert by_key["driver_auto_gross_margin"]["baseline_value"] == 21.5
    assert by_key["driver_auto_gross_margin"]["delta"] == 0.5


def test_apply_requires_human_approval(tmp_path, capsys):
    actions = tmp_path / "actions"
    rc = main(
        [
            "apply",
            "--company",
            "002594",
            "--file",
            str(DEMO),
            "--scenario",
            "scenario:base:v1",
            "--actor",
            "analyst:test",
            "--out-actions",
            str(actions),
        ]
    )
    assert rc == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"] == "human approval required"
    assert not (actions / "action_log.jsonl").exists()


def test_apply_writes_audited_ledger(tmp_path, capsys):
    actions = tmp_path / "actions"
    rc = main(
        [
            "apply",
            "--company",
            "002594",
            "--file",
            str(DEMO),
            "--scenario",
            "scenario:base:v1",
            "--actor",
            "analyst:test",
            "--approve",
            "--out-actions",
            str(actions),
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["applied"]) == 10
    assert payload["change_count"] == 10
    assert payload["final_scenario_id"] == "scenario:base:v2"
    assert payload["batch_id"].startswith("batch:")
    log = [
        json.loads(line)
        for line in (actions / "action_log.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(log) == 1
    action = log[0]
    assert action["action_type"] == "UpdateAssumptions"
    assert action["actor"] == "analyst:test"
    assert action["input"]["batch_id"] == payload["batch_id"]
    assert len(action["input"]["changes"]) == 10
    assert all(
        row["proposal_id"].startswith("proposal:")
        and row["citations"]
        for row in action["input"]["changes"]
    )
    assert action["input"]["agent"]["agent_id"] == "finval-assumptions"
    assert action["input"]["agent"]["source_file"] == str(DEMO)


def test_apply_refuses_duplicate_batch(tmp_path, capsys):
    demo = json.loads(DEMO.read_text(encoding="utf-8"))
    demo["proposals"] = [demo["proposals"][0]]
    single = tmp_path / "single.json"
    single.write_text(json.dumps(demo), encoding="utf-8")
    actions = tmp_path / "actions"
    args = [
        "apply",
        "--company",
        "002594",
        "--file",
        str(single),
        "--scenario",
        "scenario:base:v1",
        "--actor",
        "analyst:test",
        "--approve",
        "--out-actions",
        str(actions),
    ]
    assert main(args) == 0
    capsys.readouterr()
    assert main(args) == 1
    assert "already been applied" in capsys.readouterr().err
    log = (actions / "action_log.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(log) == 1


def test_apply_refuses_rejected_proposals_without_partial(tmp_path, capsys):
    proposals = json.loads(DEMO.read_text(encoding="utf-8"))
    proposals["proposals"][0]["driver"] = "driver_not_a_driver"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(proposals), encoding="utf-8")
    actions = tmp_path / "actions"
    rc = main(
        [
            "apply",
            "--company",
            "002594",
            "--file",
            str(bad),
            "--scenario",
            "scenario:base:v1",
            "--actor",
            "analyst:test",
            "--approve",
            "--out-actions",
            str(actions),
        ]
    )
    assert rc == 1
    assert not (actions / "action_log.jsonl").exists()


def test_propose_is_disabled_without_enable_llm(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("ENABLE_LLM", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_BASE_URL", raising=False)
    rc = main(
        [
            "propose",
            "--company",
            "002594",
            "--filing",
            "h1_2026",
            "--pages",
            "25",
            "--allow-data-egress",
            "--out",
            str(tmp_path / "proposals.json"),
        ]
    )
    assert rc == 1
    captured = capsys.readouterr()
    assert "NotImplementedError" in captured.err
    assert not (tmp_path / "proposals.json").exists()
