"""Tests for the replay narrative and review workflow."""
from __future__ import annotations

import json
from pathlib import Path

from finval.ontology.replay import ReplayStore, archive_replay
from finval.replay.narrative import narrate_replay, review_narratives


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
            "filing_id": "filing:monthly_2025_02",
            "filing_sha256": (
                "0bfb0032ebd62d9245fb130bfafe500911c0090595b02e9c8eb1047117e17197"
            ),
        },
        "framework": {
            "latest_report": "9M_2024",
            "ttm_np_yi": 339.1,
            "pe_ttm": 30.9,
            "pb": 6.74,
        },
        "consensus": {"implied_roe": 0.50},
        "reaction": {
            "stock_return": -0.043,
            "market_return": -0.001,
            "abnormal_market": -0.042,
            "raw_ratio": -0.93,
            "ratio": -0.91,
            "price_basis": "adjusted",
        },
        "assessment": {
            "label": "sign_mismatch",
            "reason": "market moved against the surprise direction",
        },
        "decision": {
            "trade": False,
            "reason": "assessment is sign_mismatch (long-only MVP)",
        },
        "trade": None,
        "postmortem": {
            "outcome": "no_trade",
            "attribution": "no_trade",
            "lessons": "No trade: assessment is sign_mismatch.",
        },
    }


def _write_run(root: Path) -> Path:
    run = root / "narrative_run"
    run.mkdir(parents=True)
    (run / "summary.json").write_text(
        json.dumps(
            {
                "run_id": "narrative_run",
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


def test_template_narrative_and_citations(tmp_path: Path) -> None:
    run = _write_run(tmp_path)
    result = narrate_replay(run)
    assert result["records"] == 1
    rows = [
        json.loads(line)
        for line in (run / "narratives.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert rows[0]["status"] == "draft"
    assert rows[0]["model"] == "template:v1"
    narrative = rows[0]["narrative"]
    assert "+74.9%" in narrative
    assert "sign_mismatch" in narrative
    assert "不交易" in narrative
    assert "event.surprise" in rows[0]["citations"]
    assert "reaction.ratio" in rows[0]["citations"]
    assert "decision.reason" in rows[0]["citations"]
    assert "filing:monthly_2025_02:page:1" in rows[0]["citations"]
    assert "filing:monthly_2025_02" in rows[0]["evidence"]
    assert any(
        citation.startswith("filing:monthly_2025_02:sha256:")
        for citation in rows[0]["citations"]
    )


def test_review_approves_drafts(tmp_path: Path) -> None:
    run = _write_run(tmp_path)
    narrate_replay(run)
    result = review_narratives(
        run / "narratives.jsonl",
        approve=True,
        reviewer="human:test",
        reason="checked against reasoning fields",
    )
    assert result["approved"] == 1
    row = json.loads(
        (run / "narratives.jsonl").read_text(encoding="utf-8").splitlines()[0]
    )
    assert row["status"] == "approved"
    assert row["reviewed_by"] == "human:test"


def test_archive_includes_only_approved_narratives(tmp_path: Path) -> None:
    run = _write_run(tmp_path)
    narrate_replay(run)
    review_narratives(run / "narratives.jsonl", approve=True, reviewer="human:test")
    result = archive_replay(run, out_dir=tmp_path / "archive")
    assert result["parity"]["passed"]
    assert result["counts"]["narratives"] == 1
    assert result["counts"]["narratives_skipped_draft"] == 0
    archive_dir = Path(result["run_dir"])
    assert (archive_dir / "narratives.jsonl").exists()
    actions = [
        json.loads(line)
        for line in (archive_dir / "action_log.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert any(
        action["action_type"] == "ApproveNarrative" for action in actions
    )
    store = ReplayStore.from_dir(tmp_path / "archive")
    timeline = store.timeline(as_of="2025-03-06")
    assert timeline[0]["narrative"]["status"] == "approved"
    assert "sign_mismatch" in timeline[0]["narrative"]["narrative"]


def test_draft_narratives_are_not_archived(tmp_path: Path) -> None:
    run = _write_run(tmp_path)
    narrate_replay(run)
    result = archive_replay(run, out_dir=tmp_path / "archive")
    assert result["counts"]["narratives"] == 0
    assert result["counts"]["narratives_skipped_draft"] == 1
    store = ReplayStore.from_dir(tmp_path / "archive")
    timeline = store.timeline(as_of="2025-03-06")
    assert timeline[0]["narrative"] is None
