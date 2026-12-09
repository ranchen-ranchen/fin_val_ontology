from __future__ import annotations

import pytest

from finval.paths import extracted_dir

pytestmark = pytest.mark.requires_extracted


def test_fy2025_golden_values(ds):
    assert ds.value("FY2025", "is", "revenue") == 803_964_958
    assert ds.value("FY2025", "is", "net_profit_parent") == 32_619_022
    assert ds.value("FY2025", "bs", "total_assets") == 883_729_883
    assert ds.value("FY2025", "bs", "total_liabilities") == 625_190_698
    assert ds.value("FY2025", "bs", "total_equity") == 258_539_185
    assert ds.value("FY2025", "bs", "inventory") == 138_420_580


def test_other_periods(ds):
    assert ds.value("FY2022", "is", "revenue") == 424_060_635
    assert ds.value("FY2023", "is", "revenue") == 602_315_354
    assert ds.value("FY2024", "is", "revenue") == 777_102_455
    assert ds.value("H1_2026", "is", "revenue") == 344_815_421
    assert ds.value("9M_2026", "is", "revenue") == 566_303_672
    assert ds.value("9M_2026", "is", "net_profit_parent") == 22_344_978


def test_identities_from_audit():
    import json

    path = extracted_dir("002594") / "extract_audit.json"
    audit = json.loads(path.read_text(encoding="utf-8"))
    max_delta = 0.0
    for filing in audit["filings"]:
        for check in filing["identities"].values():
            max_delta = max(max_delta, abs(check["delta"]))
    assert max_delta < 1.0


def test_volume_cross_ties(ds):
    assert ds.volume_for_period("FY2025") == 4_602_436
    assert ds.volume_for_period("H1_2026") == 1_808_511
    assert ds.volume_for_period("9M_2026") == 3_131_576
    assert ds.volume_quarter("Q3_2026") == 1_323_065


def test_statement_totals(ds):
    for period in ("FY2022", "FY2023", "FY2024", "FY2025", "H1_2026", "9M_2026"):
        assets = ds.value(period, "bs", "total_assets")
        liabilities = ds.value(period, "bs", "total_liabilities")
        equity = ds.value(period, "bs", "total_equity")
        if assets is not None:
            assert abs(assets - liabilities - equity) < 1.0
        op = ds.value(period, "is", "operating_profit")
        pbt = ds.value(period, "is", "profit_before_tax")
        if op is not None and pbt is not None:
            nonop = ds.value_or_zero(period, "is", "non_operating_income") - ds.value_or_zero(
                period, "is", "non_operating_expense"
            )
            assert abs(op + nonop - pbt) < 1.0


def test_cross_report_ties():
    import json

    from finval.paths import extracted_dir

    audit = json.loads((extracted_dir("002594") / "extract_audit.json").read_text(encoding="utf-8"))
    for tie in audit.get("cross_report_ties", []):
        assert tie["max_abs_delta_kyuan"] < 1.0
    for tie in audit.get("volume_cross_ties", []):
        assert abs(tie["delta"]) < 1.0
