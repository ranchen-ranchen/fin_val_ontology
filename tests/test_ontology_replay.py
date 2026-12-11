"""Tests for the replay ontology extension and as-of queries."""
from __future__ import annotations

import json
from pathlib import Path

from finval.ontology.replay import (
    COMPANY_ID,
    SECURITY_ID,
    ReplayStore,
    archive_replay,
)


def _record() -> dict:
    return {
        "as_of": "2025-03-04",
        "company": "002594",
        "event_type": "monthly",
        "event": {
            "period": "2025-02",
            "title": "2025年2月产销快报",
            "announce_date": "2025-03-03",
            "actual_sales": 322846.0,
            "expected_sales": 184630.0,
            "expected_low": 184630.0,
            "expected_high": 188248.0,
            "confidence": "normal",
            "confidence_reason": "outside range",
            "surprise": 0.7486,
            "pdf_page": 1,
        },
        "framework": {
            "latest_report": "9M_2024",
            "latest_report_date": "2024-10-31",
            "ttm_np_yi": 339.1,
            "pe_ttm": 30.9,
            "pb": 6.74,
            "np_per_vehicle_kyuan": 9.93,
            "persistence_months": 3,
        },
        "consensus": {
            "price": 360.21,
            "shares": 2909265855.0,
            "market_cap_yi": 10479.5,
            "pe_ttm": 30.9,
            "pb": 6.74,
            "implied_roe": 0.50,
            "implied_np_2030_yi": {"12x": 873.3},
            "assumptions": {},
        },
        "impact": {
            "surprise_units": 138215.9,
            "persistence_months": 3,
            "np_per_vehicle_kyuan": 9.93,
            "delta_np_yi": 41.19,
            "exit_pe": 12.0,
            "delta_value_yi": 494.23,
        },
        "reaction": {
            "pre_price": 118.39,
            "reaction_price": 113.26,
            "actual_delta_mc_yi": -454.09,
            "ratio": -0.9188,
            "raw_ratio": -0.9188,
            "stock_return": -0.0433,
            "market_return": -0.0010,
            "abnormal_market": -0.0422,
            "beta_market": 1.08,
            "price_basis": "adjusted",
        },
        "assessment": {
            "label": "sign_mismatch",
            "reason": "market moved against the surprise direction",
        },
        "decision": {
            "trade": True,
            "reason": "test trade",
            "entry_day": "2025-03-05",
            "entry_price": 116.3,
        },
        "trade": {
            "executed": True,
            "direction": "long",
            "entry_day": "2025-03-05",
            "entry_price": 116.3,
            "exit_day": "2025-03-20",
            "exit_price": 120.0,
            "exit_reason": "target",
            "holding_days": 11,
            "position_value": 10.0,
            "trade_return": 0.0318,
            "pnl": 0.318,
            "equity_before": 100.0,
            "equity_after": 100.318,
            "cost": 0.002,
        },
        "postmortem": {
            "outcome": "win",
            "attribution": "signal_worked",
            "lessons": "test",
        },
    }


def _write_run(root: Path) -> Path:
    run = root / "test_run"
    run.mkdir(parents=True)
    (run / "summary.json").write_text(
        json.dumps(
            {
                "run_id": "test_run",
                "company": "002594",
                "event_type": "monthly",
                "metrics": {"events": 1},
            }
        ),
        encoding="utf-8",
    )
    (run / "reasoning.jsonl").write_text(
        json.dumps(_record(), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return run


def test_archive_creates_four_object_types(tmp_path: Path) -> None:
    run = _write_run(tmp_path)
    result = archive_replay(run, out_dir=tmp_path / "archive")
    assert result["parity"]["passed"]
    assert result["counts"]["reasoning"] == 1
    objects_by_type = result["counts"]["objects_by_type"]
    assert objects_by_type["FrameworkSnapshot"] == 1
    assert objects_by_type["ConsensusSnapshot"] == 1
    assert objects_by_type["EventAssessment"] == 1
    assert objects_by_type["TradeRecord"] == 1
    assert objects_by_type["Event"] == 1
    assert "Company" not in objects_by_type
    assert "Security" not in objects_by_type
    for name in (
        "objects.jsonl",
        "links.jsonl",
        "frameworks.jsonl",
        "consensuses.jsonl",
        "assessments.jsonl",
        "trades.jsonl",
        "external_objects.jsonl",
        "action_log.jsonl",
        "reasoning.jsonl",
        "manifest.json",
    ):
        assert (Path(result["run_dir"]) / name).exists(), name


def test_as_of_hides_trade_until_exit(tmp_path: Path) -> None:
    run = _write_run(tmp_path)
    archive_replay(run, out_dir=tmp_path / "archive")
    store = ReplayStore.from_dir(tmp_path / "archive")
    before = store.timeline(as_of="2025-03-06")
    assert len(before) == 1
    assert before[0]["trade"] is None
    assert before[0]["reasoning"]["postmortem"]["outcome"] == "win"
    after = store.timeline(as_of="2025-03-21")
    assert len(after) == 1
    assert after[0]["trade"] is not None
    assert after[0]["trade"]["trade_return"] == 0.0318


def test_store_resolves_links_and_summary(tmp_path: Path) -> None:
    run = _write_run(tmp_path)
    result = archive_replay(run, out_dir=tmp_path / "archive")
    store = ReplayStore.from_dir(tmp_path / "archive")
    assert store.get(COMPANY_ID) is not None
    assert store.get(SECURITY_ID) is not None
    summary = store.summary()
    assert summary["objects"] == 5
    assert summary["links"] == 15
    assert summary["external_objects"] == 7
    assert summary["action_records"] == 2
    assert summary["events_by_type"] == {"monthly": 1}
    manifest = json.loads(
        (Path(result["run_dir"]) / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["as_of_min"] == "2025-03-04"
    assert manifest["parity"]["passed"] is True
    assert manifest["lineage"]["frameworks_with_source_filing"] == 1
    assert manifest["lineage"]["events_with_filing"] == 1
    assert manifest["lineage"]["derived_fact_links"] == 6


def test_framework_lineage_points_at_core_facts() -> None:
    from finval.replay.lineage import core_fact_ids, framework_lineage

    lineage = framework_lineage(
        "002594",
        {
            "latest_report": "9M_2024",
            "ttm_np_yi": 339.1,
            "ttm_revenue_yi": 6822.9,
            "parent_equity_yi": 1554.6,
        },
    )
    known = core_fact_ids("002594")
    assert known is not None
    assert lineage["source_filing_id"] == "filing:9m_2024"
    assert lineage["source_filing_sha256"]
    assert len(lineage["ttm_np_components"]) == 3
    assert len(lineage["ttm_revenue_components"]) == 3
    assert all(fact_id in known for fact_id in lineage["ttm_np_components"])
    assert all(
        fact_id in known for fact_id in lineage["ttm_revenue_components"]
    )
    assert lineage["parent_equity_fact_id"] in known
    assert lineage["ttm_np_components"][-1].endswith(":prior")


def test_rearchive_creates_version_chain(tmp_path: Path) -> None:
    run = _write_run(tmp_path)
    first = archive_replay(run, out_dir=tmp_path / "archive")
    second = archive_replay(run, out_dir=tmp_path / "archive")
    assert first["run_dir"] != second["run_dir"]
    frameworks = [
        json.loads(line)
        for line in (
            Path(second["run_dir"]) / "frameworks.jsonl"
        ).read_text(encoding="utf-8").splitlines()
    ]
    assert frameworks[0]["version"] == 2
    assert frameworks[0]["supersedes_version"] is None
    assert frameworks[0]["supersedes_id"].endswith(":v1")
    assert frameworks[0]["object_id"].endswith(":v2")
    store = ReplayStore.from_dir(tmp_path / "archive")
    assert len(store.timeline()) == 1
    assert store.summary()["object_versions"] == 10
    assert store.summary()["objects"] == 5


def test_timeline_cli_json(tmp_path: Path, capsys) -> None:
    run = _write_run(tmp_path)
    archive_replay(run, out_dir=tmp_path / "archive")

    from finval.cli import main

    code = main(
        [
            "mvp-timeline",
            "--store",
            str(tmp_path / "archive"),
            "--as-of",
            "2025-03-21",
            "--json",
        ]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["reasoning_records"] == 1
    assert len(payload["timeline"]) == 1
    assert payload["timeline"][0]["trade"] is not None
