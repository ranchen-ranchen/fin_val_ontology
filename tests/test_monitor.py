from __future__ import annotations

import json

import pytest

from finval.agent.monitor import build_monitor_report, main
from finval.llm.citations import CitationVerifier
from finval.llm.validation import validate_proposals

pytestmark = pytest.mark.requires_extracted


def test_monitor_flags_expected_checks_and_candidates():
    report = build_monitor_report("002594", "scenario:base:v1")
    checks = {row["key"]: row for row in report["checks"]}
    assert set(checks) == {
        "monthly_sales_ytd",
        "inventory_days",
        "receivable_days",
        "capex_intensity",
        "rnd_intensity",
        "auto_gross_margin",
        "contract_liability_days",
        "free_cash_flow",
    }
    assert report["summary"]["triggered_keys"] == [
        "monthly_sales_ytd",
        "inventory_days",
        "capex_intensity",
        "free_cash_flow",
    ]
    assert report["summary"]["critical"] == 1
    assert checks["monthly_sales_ytd"]["actual"] == pytest.approx(-2.16, abs=0.01)
    assert checks["monthly_sales_ytd"]["delta"] == pytest.approx(-6.16, abs=0.01)
    assert checks["inventory_days"]["actual"] == pytest.approx(131.09, abs=0.01)
    assert checks["inventory_days"]["delta"] == pytest.approx(11.09, abs=0.01)
    assert checks["capex_intensity"]["actual"] == pytest.approx(15.43, abs=0.01)
    assert checks["free_cash_flow"]["actual"] < 0
    assert checks["free_cash_flow"]["triggered"] is True
    assert checks["free_cash_flow"]["severity"] == "critical"

    candidates = {row["metric_key"]: row for row in report["candidate_proposals"]}
    assert set(candidates) == {
        "driver_volume_growth",
        "driver_dio",
        "driver_capex_pct_revenue",
    }
    assert report["candidate_validation"]["valid"] == 3
    assert report["candidate_validation"]["rejected"] == 0
    assert all(row["citations"] for row in candidates.values())


def test_monitor_unknown_scenario_is_rejected():
    with pytest.raises(KeyError):
        build_monitor_report("002594", "scenario:nope")


def test_monitor_proposals_pass_phase1_validation():
    report = build_monitor_report("002594", "scenario:base:v1")
    result = validate_proposals(
        report["candidate_proposals"],
        company="002594",
        verify_citations=True,
        verifier=CitationVerifier("002594"),
    )
    assert result["summary"]["total"] == 3
    assert result["summary"]["valid"] == 3
    assert result["summary"]["citation_checks_passed"] == 3


def test_monitor_cli_writes_report_and_proposals(tmp_path, capsys):
    report_path = tmp_path / "monitor.json"
    proposals_path = tmp_path / "monitor_proposals.json"
    rc = main(
        [
            "check",
            "--company",
            "002594",
            "--scenario",
            "scenario:base:v1",
            "--out",
            str(report_path),
            "--proposals-out",
            str(proposals_path),
        ]
    )
    assert rc == 0
    stdout = json.loads(capsys.readouterr().out)
    assert stdout["summary"]["triggered"] == 4
    report = json.loads(report_path.read_text(encoding="utf-8"))
    proposals = json.loads(proposals_path.read_text(encoding="utf-8"))
    assert len(proposals["proposals"]) == len(report["candidate_proposals"])
    assert proposals["source"] == "finval.agent.monitor"
