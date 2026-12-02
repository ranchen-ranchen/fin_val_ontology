from __future__ import annotations


def test_monthly_cross_ties(ds):
    assert ds.ytd_sales("2025-12") == 4_602_436
    assert ds.ytd_sales("2026-06") == 1_808_511
    assert ds.ytd_sales("2026-09") == 3_131_576
    assert ds.ytd_sales("2026-10") == 3_621_744
    assert ds.sales_month("2026-10") == 490_168
    assert ds.volume_quarter("Q3_2026") == 1_323_065


def test_exports(ds):
    assert ds.monthly_row("2026-06")["export_units"] == 175_349
    assert ds.monthly_row("2026-10")["export_units"] == 170_194
