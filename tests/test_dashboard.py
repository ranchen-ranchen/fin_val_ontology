from __future__ import annotations

from pathlib import Path

import pytest

from finval.report.dashboard import build_dashboard

pytestmark = pytest.mark.requires_extracted


def test_dashboard_is_offline_and_has_data(tmp_path: Path):
    out = build_dashboard("002594", out_dir=tmp_path)
    page = Path(out["html"]).read_text(encoding="utf-8")
    assert "valuation_dashboard.html" in out["html"]
    assert "plotly-graph-div" in page
    assert '<script src="http' not in page
    assert "data-type='earnings'" in page
    assert "data-type='guidance'" in page
    assert "data-type='policy'" in page
    assert "data-type='rate'" in page
    assert page.count("plotly-graph-div") >= 3
    assert (tmp_path / "valuation_history_zh.html").exists()
    assert (tmp_path / "valuation_history_events.csv").exists()
