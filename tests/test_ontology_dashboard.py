from __future__ import annotations

import json
import re

import pytest

from finval.cli import build_parser
from finval.ontology.dashboard import build_dashboard

pytestmark = pytest.mark.requires_extracted


def test_dashboard_is_self_contained_and_has_answers(tmp_path):
    out = tmp_path / "ontology_dashboard.html"
    result = build_dashboard("002594", out=out)
    assert result["bytes"] > 100_000
    text = out.read_text(encoding="utf-8")
    assert "比亚迪估值 + 事件本体" in text
    assert "Q1 · H1 2026 财报窗口" in text
    assert "Q5 · 假设变更审计" in text
    assert "const DATA = " in text
    assert "<script src=" not in text
    assert "<link" not in text
    payload = re.search(r"const DATA = (.*?);\nconst METRIC", text, re.S).group(1)
    data = json.loads(payload.replace("<\\/", "</"))
    assert data["counts"]["objects"] >= 6285
    assert data["counts"]["links"] >= 7385
    assert data["counts"]["assumptions"] >= 504
    assert data["counts"]["actions"] >= 3
    assert sum(data["counts"]["objects_by_type"].values()) == data["counts"]["objects"]
    assert sum(data["counts"]["links_by_type"].values()) == data["counts"]["links"]
    assert data["acceptance"]["q5"]["available"] is True
    assert data["pglite"]["passed"] is True
    assert len(data["events"]) == 51
    assert any(event["type"] == "earnings" for event in data["events"])


def test_dashboard_cli_parser():
    args = build_parser().parse_args(["ontology-dashboard", "--out", "/tmp/x.html"])
    assert args.command == "ontology-dashboard"
    assert args.out == "/tmp/x.html"
    assert args.func.__name__ == "cmd_ontology_dashboard"
