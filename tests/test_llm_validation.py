from __future__ import annotations

import json
from pathlib import Path

import pytest

from finval.llm.citations import CitationVerifier
from finval.llm.validation import (
    ProposalValidationError,
    load_proposal_file,
    validate_proposal,
    validate_proposals,
    write_proposal_file,
)

pytestmark = pytest.mark.requires_raw

DEMO = Path(__file__).parent / "fixtures" / "assumption_proposals_demo.json"


def _proposal(**overrides):
    base = {
        "driver": "driver_auto_gross_margin",
        "period": "FY2027E",
        "value": 22.0,
        "unit": "%",
        "rationale": "2026H1 汽车毛利率 22.33%，假设小幅上调。",
        "citations": [
            {
                "filing_id": "h1_2026",
                "page": 26,
                "quote": "汽车、汽车相关产品及其他产品 275,341,358,000.00 213,863,297,000.00 22.33%",
            }
        ],
        "falsifier": "若汽车毛利率连续两个季度低于 20%，则证伪。",
        "confidence": "medium",
    }
    base.update(overrides)
    return base


def test_validate_proposal_normalizes_fields():
    result = validate_proposal(_proposal(), company="002594")
    assert result["metric_key"] == "driver_auto_gross_margin"
    assert result["driver"] == "auto_gross_margin"
    assert result["period"] == "FY2027E"
    assert result["value"] == 22.0
    assert result["unit"] == "%"
    assert result["proposal_id"].startswith("proposal:")


def test_validate_proposal_accepts_driver_without_prefix():
    result = validate_proposal(
        _proposal(driver="auto_gross_margin"), company="002594"
    )
    assert result["metric_key"] == "driver_auto_gross_margin"


@pytest.mark.parametrize(
    "raw, expected",
    [(0.7, "high"), (0.55, "medium"), (0.3, "low"), ("HIGH", "high"), ("0.55", "medium")],
)
def test_validate_proposal_normalizes_confidence(raw, expected):
    result = validate_proposal(
        _proposal(confidence=raw), company="002594"
    )
    assert result["confidence"] == expected


def test_validate_proposal_accepts_high_growth_rate():
    result = validate_proposal(
        _proposal(
            driver="driver_other_revenue_growth",
            period="Q4_2026",
            value=124.44,
            unit="%",
        ),
        company="002594",
    )
    assert result["value"] == pytest.approx(124.44)


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"driver": "not_a_driver"}, "unknown scenario driver"),
        ({"period": "H1_2027"}, "period must be one of"),
        ({"unit": "亿元"}, "does not match registry unit"),
        ({"value": 999.0}, "outside allowed range"),
        ({"confidence": "certain"}, "confidence must be one of"),
        ({"rationale": ""}, "rationale is required"),
        ({"falsifier": ""}, "falsifier is required"),
        ({"citations": []}, "at least one citation"),
        (
            {
                "citations": [
                    {"filing_id": "h1_2026", "page": 26, "quote": "短"}
                ]
            },
            "quote must be a non-empty",
        ),
    ],
)
def test_validate_proposal_rejects_invalid(overrides, message):
    with pytest.raises(ProposalValidationError) as exc:
        validate_proposal(_proposal(**overrides), company="002594")
    assert any(message in error for error in exc.value.errors)


def test_validate_proposals_detects_duplicates():
    report = validate_proposals(
        [_proposal(), _proposal(value=21.0)], company="002594"
    )
    assert report["summary"]["valid"] == 1
    assert report["summary"]["rejected"] == 1
    assert "duplicate proposal" in report["rejected"][0]["errors"][0]


def test_validate_proposals_verifies_citations():
    proposal = _proposal()
    report = validate_proposals(
        [proposal],
        company="002594",
        verify_citations=True,
        verifier=CitationVerifier("002594"),
    )
    assert report["summary"]["valid"] == 1
    assert report["summary"]["citation_checks_passed"] == 1
    assert report["valid"][0]["citation_checks"][0]["ok"] is True


def test_validate_proposals_rejects_bad_citation():
    proposal = _proposal(
        citations=[
            {"filing_id": "h1_2026", "page": 26, "quote": "这句话不在这一页"}
        ]
    )
    report = validate_proposals(
        [proposal],
        company="002594",
        verify_citations=True,
        verifier=CitationVerifier("002594"),
    )
    assert report["summary"]["valid"] == 0
    assert report["summary"]["rejected"] == 1
    assert "quote not found" in report["rejected"][0]["errors"][0]


def test_write_proposal_file_creates_parent_directories(tmp_path):
    out = tmp_path / "nested" / "proposals.json"
    write_proposal_file(out, [_proposal()])
    assert out.exists()
    assert json.loads(out.read_text(encoding="utf-8"))["proposals"][0]["driver"] == (
        "driver_auto_gross_margin"
    )


def test_demo_fixture_validates_and_roundtrips(tmp_path):
    proposals, metadata = load_proposal_file(DEMO)
    assert len(proposals) == 10
    assert metadata["filing_id"] == "h1_2026"
    report = validate_proposals(
        proposals,
        company="002594",
        verify_citations=True,
        verifier=CitationVerifier("002594"),
    )
    assert report["summary"]["valid"] == 10
    assert report["summary"]["rejected"] == 0

    out = tmp_path / "proposals.json"
    write_proposal_file(out, proposals, metadata=metadata)
    loaded, loaded_meta = load_proposal_file(out)
    assert len(loaded) == 10
    assert loaded_meta["filing_id"] == "h1_2026"
    json.loads(out.read_text(encoding="utf-8"))
