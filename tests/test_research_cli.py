from __future__ import annotations

import json

from finval.cli import build_parser
from finval.ontology.ids import role_id
from finval.research.models import new_cmb


def _cmb() -> dict:
    return new_cmb(
        company="002594",
        role="financial_conservative",
        topic="vertical integration",
        claim={"statement": "vertical integration lowers battery cost"},
        evidence_sources=[
            {
                "source_id": "filing:fy2025_annual",
                "locator": {"page": 126},
                "quote": "vertical integration lowers battery cost",
                "verification_level": "L1",
                "support": "yes",
                "independence": "independent",
            }
        ],
        confidence="medium",
        confidence_basis="test basis",
        counterfactual_conditions=[
            {"metric": "gross_margin", "threshold": 0.15, "window": "4Q"}
        ],
        applicable_time_window={"valid_from": "2011-01-01"},
        lineage={"evidence_depth": 1},
        importance_score=0.7,
        known_at="2026-12-10T00:00:00Z",
    )


def test_research_commands_are_registered():
    parser = build_parser()
    cases = {
        "research-status": ["research-status"],
        "research-record": ["research-record", "--payload", "{}"],
        "research-query": [
            "research-query",
            "--requester-role",
            role_id("strategic_expansionist"),
        ],
        "research-promote": ["research-promote", "--cmb-id", "cmb:test"],
        "research-conflict": ["research-conflict", "--detect"],
        "research-run": ["research-run", "--brief", "brief.json"],
        "research-resume": ["research-resume", "--run-id", "run-1"],
        "research-run-status": ["research-run-status", "--run-id", "run-1"],
        "research-runs": ["research-runs"],
        "research-views": ["research-views"],
        "research-archive": ["research-archive"],
        "research-consume": [
            "research-consume",
            "--driver",
            "driver_auto_gross_margin",
        ],
        "research-consumptions": ["research-consumptions"],
        "research-evaluate": ["research-evaluate"],
        "research-dashboard": ["research-dashboard"],
        "research-invalidate-source": [
            "research-invalidate-source",
            "--source-id",
            "filing:test",
        ],
        "research-source-add": ["research-source-add", "--file", "doc.txt"],
        "research-source-list": ["research-source-list"],
        "research-source-plan": ["research-source-plan"],
        "research-source-ingest": ["research-source-ingest"],
        "research-seed": ["research-seed"],
        "research-promote-all": ["research-promote-all"],
        "research-verify": ["research-verify", "--all"],
        "research-backfill": ["research-backfill"],
    }
    for command, argv in cases.items():
        args = parser.parse_args(argv)
        assert args.command == command
        assert args.func.__name__.startswith("cmd_research_")

    review = parser.parse_args(["review-run"])
    assert review.command == "review-run"
    assert review.func.__name__.startswith("cmd_review_")

    promote = parser.parse_args(["review-promote", "--card-id", "card:test"])
    assert promote.command == "review-promote"
    assert promote.func.__name__ == "cmd_review_promote"


def test_cross_driver_cli_options():
    parser = build_parser()
    views = parser.parse_args(
        [
            "research-views",
            "--response-driver",
            "driver_capex_pct_revenue",
            "--response-metric",
            "capex_to_revenue",
        ]
    )
    assert views.response_driver == "driver_capex_pct_revenue"
    assert views.response_metric == "capex_to_revenue"

    consume = parser.parse_args(
        [
            "research-consume",
            "--driver",
            "driver_capex_pct_revenue",
            "--condition-driver",
            "driver_auto_gross_margin",
        ]
    )
    assert consume.driver == "driver_capex_pct_revenue"
    assert consume.condition_driver == "driver_auto_gross_margin"


def test_research_cli_end_to_end(tmp_path, capsys):
    cmb = _cmb()
    path = tmp_path / "cmb.json"
    path.write_text(json.dumps(cmb, ensure_ascii=False), encoding="utf-8")
    parser = build_parser()

    args = parser.parse_args(
        ["research-record", "--root", str(tmp_path), "--file", str(path)]
    )
    assert args.func(args) == 0
    recorded = json.loads(capsys.readouterr().out)
    assert recorded["recorded"] == 1
    assert recorded["cmbs"][0]["object_id"] == cmb["object_id"]

    args = parser.parse_args(
        [
            "research-query",
            "--root",
            str(tmp_path),
            "--requester-role",
            role_id("strategic_expansionist"),
        ]
    )
    assert args.func(args) == 0
    private = json.loads(capsys.readouterr().out)
    assert private["count"] == 0

    args = parser.parse_args(
        [
            "research-promote",
            "--root",
            str(tmp_path),
            "--cmb-id",
            cmb["object_id"],
            "--approve",
            "--actor",
            "approver:test",
            "--reason",
            "human review",
        ]
    )
    assert args.func(args) == 0
    decision = json.loads(capsys.readouterr().out)
    assert decision["decision"] == "promoted"

    args = parser.parse_args(
        [
            "research-query",
            "--root",
            str(tmp_path),
            "--requester-role",
            role_id("strategic_expansionist"),
        ]
    )
    assert args.func(args) == 0
    visible = json.loads(capsys.readouterr().out)
    assert visible["count"] == 1
    assert visible["cmbs"][0]["trust_tier"] == "shared"

    args = parser.parse_args(["research-status", "--root", str(tmp_path)])
    assert args.func(args) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["cmbs"] == 1
    assert status["shared_cmbs"] == 1

    args = parser.parse_args(["research-views", "--root", str(tmp_path)])
    assert args.func(args) == 0
    views = json.loads(capsys.readouterr().out)["views"]
    assert len(views) == 2
    assert {row["view_type"] for row in views} == {"conflict_index", "coverage"}
    assert all(row["low_sample"] is True for row in views)

    report_dir = tmp_path / "report"
    args = parser.parse_args(
        [
            "research-evaluate",
            "--root",
            str(tmp_path),
            "--out",
            str(report_dir),
        ]
    )
    assert args.func(args) == 0
    metrics = json.loads(capsys.readouterr().out)
    assert metrics["cmbs"]["total"] == 1
    assert metrics["views"]["total"] == 2
    assert (report_dir / "evaluation.json").exists()
    assert (report_dir / "evaluation.md").exists()


def test_research_source_verify_promote_cli(tmp_path, capsys):
    doc_path = tmp_path / "src" / "interview.txt"
    doc_path.parent.mkdir(parents=True, exist_ok=True)
    doc_path.write_text(
        "Vertical integration lowers battery cost.", encoding="utf-8"
    )
    parser = build_parser()

    args = parser.parse_args(
        [
            "research-source-add",
            "--root",
            str(tmp_path),
            "--file",
            str(doc_path),
            "--doc-id",
            "interview",
            "--source-type",
            "interview",
            "--independence-class",
            "company_primary",
        ]
    )
    assert args.func(args) == 0
    document = json.loads(capsys.readouterr().out)
    assert document["object_id"] == "doc:interview"

    cmb = new_cmb(
        company="002594",
        role="financial_conservative",
        topic="vertical integration",
        claim={"statement": "vertical integration lowers battery cost"},
        evidence_sources=[
            {
                "source_id": "doc:interview",
                "locator": {"paragraph": 1},
                "quote": "Vertical integration lowers battery cost.",
                "verification_level": "L1",
                "support": "yes",
                "independence": "independent",
            }
        ],
        confidence="medium",
        confidence_basis="test",
        counterfactual_conditions=[
            {"metric": "gross_margin", "threshold": 15, "window": "4Q"}
        ],
        applicable_time_window={"valid_from": "2011-01-01"},
        lineage={"evidence_depth": 1},
        importance_score=0.7,
        known_at="2026-12-10T00:00:00Z",
    )
    cmb_path = tmp_path / "cmb.json"
    cmb_path.write_text(json.dumps(cmb, ensure_ascii=False), encoding="utf-8")
    args = parser.parse_args(
        ["research-record", "--root", str(tmp_path), "--file", str(cmb_path)]
    )
    assert args.func(args) == 0
    capsys.readouterr()

    args = parser.parse_args(
        [
            "research-verify",
            "--root",
            str(tmp_path),
            "--cmb-id",
            cmb["object_id"],
        ]
    )
    assert args.func(args) == 0
    verification = json.loads(capsys.readouterr().out)
    assert verification["status"] == "verified"
    assert verification["l2_verdicts"] == {"supports": 1}

    args = parser.parse_args(
        [
            "research-promote",
            "--root",
            str(tmp_path),
            "--cmb-id",
            cmb["object_id"],
            "--approve",
            "--require-verification",
            "--actor",
            "approver:test",
        ]
    )
    assert args.func(args) == 0
    decision = json.loads(capsys.readouterr().out)
    assert decision["decision"] == "promoted"

    args = parser.parse_args(["research-source-list", "--root", str(tmp_path)])
    assert args.func(args) == 0
    sources = json.loads(capsys.readouterr().out)
    assert sources["count"] == 1


def test_research_run_resume_cli(tmp_path, capsys):
    brief = {
        "company": "002594",
        "topic": "vertical integration",
        "as_of": "2026-12-10",
        "known_at": "2026-12-10T00:00:00Z",
        "roles": ["financial_conservative"],
        "source_pack": [
            {
                "source_id": "filing:fy2025_annual",
                "locator": {"page": 126},
                "quote": "垂直整合",
                "verification_level": "L1",
                "support": "yes",
                "independence": "independent",
            }
        ],
        "claims": {
            "financial_conservative": [
                {
                    "topic": "vertical integration",
                    "statement": "vertical integration lowers battery cost",
                    "source_index": 0,
                    "driver_key": "driver_auto_gross_margin",
                    "confidence": "medium",
                    "confidence_basis": "annual report",
                    "counterfactual_conditions": [
                        {"metric": "gross_margin", "threshold": 15, "window": "4Q"}
                    ],
                    "importance_score": 0.7,
                }
            ]
        },
        "conflict_policy": "detect_only",
    }
    brief_path = tmp_path / "brief.json"
    brief_path.write_text(json.dumps(brief, ensure_ascii=False), encoding="utf-8")
    parser = build_parser()

    args = parser.parse_args(
        [
            "research-run",
            "--root",
            str(tmp_path),
            "--brief",
            str(brief_path),
            "--run-id",
            "cli-run",
        ]
    )
    assert args.func(args) == 0
    run = json.loads(capsys.readouterr().out)
    assert run["status"] == "awaiting_promotion"
    assert run["cmbs"] == 1

    args = parser.parse_args(
        [
            "research-resume",
            "--root",
            str(tmp_path),
            "--run-id",
            "cli-run",
            "--approve-all",
            "--actor",
            "approver:test",
        ]
    )
    assert args.func(args) == 0
    resumed = json.loads(capsys.readouterr().out)
    assert resumed["status"] == "completed"
    assert resumed["promoted"] == 1

    args = parser.parse_args(
        ["research-run-status", "--root", str(tmp_path), "--run-id", "cli-run"]
    )
    assert args.func(args) == 0
    state = json.loads(capsys.readouterr().out)
    assert state["status"] == "completed"
    assert len(state["promotions"]) == 1

    args = parser.parse_args(["research-runs", "--root", str(tmp_path)])
    assert args.func(args) == 0
    runs = json.loads(capsys.readouterr().out)
    assert len(runs["runs"]) == 1
