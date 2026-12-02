from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from finval.llm.proposal import (
    LLMConfig,
    build_prompt,
    config_from_env,
    propose_assumptions,
)


class FakeCompletions:
    def __init__(self, content: str) -> None:
        self.content = content
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))]
        )


class FakeClient:
    def __init__(self, content: str) -> None:
        self.completions = FakeCompletions(content)
        self.chat = SimpleNamespace(completions=self.completions)


def _row(**overrides):
    row = {
        "driver": "driver_auto_gross_margin",
        "period": "FY2027E",
        "value": 22.0,
        "unit": "%",
        "rationale": "H1 汽车毛利率 22.33%。",
        "citations": [
            {"filing_id": "h1_2026", "page": 26, "quote": "汽车毛利率 22.33%"}
        ],
        "falsifier": "毛利率连续两个季度低于 20%。",
        "confidence": "medium",
    }
    row.update(overrides)
    return row


def test_propose_parses_json_array_with_fake_client():
    client = FakeClient(json.dumps([_row()]))
    proposals = propose_assumptions(
        company="002594",
        period="H1_2026",
        extracted_text="报告文本",
        filing_id="h1_2026",
        client=client,
    )
    assert len(proposals) == 1
    assert proposals[0].driver == "driver_auto_gross_margin"
    assert proposals[0].period == "FY2027E"
    assert proposals[0].citations[0]["page"] == 26
    assert client.completions.calls[0]["messages"][1]["content"]


def test_propose_parses_fenced_wrapper_object():
    content = "```json\n" + json.dumps({"proposals": [_row()]}) + "\n```"
    proposals = propose_assumptions(
        company="002594",
        period="H1_2026",
        extracted_text="报告文本",
        client=FakeClient(content),
    )
    assert len(proposals) == 1


def test_propose_rejects_malformed_json():
    with pytest.raises(ValueError, match="not valid JSON"):
        propose_assumptions(
            company="002594",
            period="H1_2026",
            extracted_text="报告文本",
            client=FakeClient("not json"),
        )


def test_build_prompt_includes_drivers_and_rules():
    prompt = build_prompt(
        company="002594",
        period="H1_2026",
        extracted_text="营业收入 344,815,421",
        filing_id="h1_2026",
        scenario_config={"years": {"2027": {"volume_growth": 0.04}}},
    )
    assert "driver_auto_gross_margin" in prompt
    assert "Q4_2026" in prompt and "FY2030E" in prompt
    assert "h1_2026" in prompt
    assert "营业收入 344,815,421" in prompt
    assert "不要计算任何收入" in prompt


def test_no_client_without_enable_llm_raises(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.delenv("ENABLE_LLM", raising=False)
    with pytest.raises(NotImplementedError):
        propose_assumptions(
            company="002594",
            period="H1_2026",
            extracted_text="text",
        )


def test_enabled_llm_requires_explicit_data_egress(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("ENABLE_LLM", "1")
    with pytest.raises(PermissionError, match="allow_data_egress"):
        propose_assumptions(
            company="002594",
            period="H1_2026",
            extracted_text="text",
        )


def test_config_rejects_unknown_base_url(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://evil.example.com")
    with pytest.raises(ValueError, match="unsupported LLM base_url"):
        config_from_env()


def test_config_accepts_trailing_slash_and_flags(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/")
    monkeypatch.setenv("ENABLE_LLM", "true")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    cfg = config_from_env()
    assert cfg.base_url == "https://api.deepseek.com"
    assert cfg.enabled is True
    assert "sk-test" not in repr(cfg)


def test_llm_config_defaults_are_disabled():
    cfg = LLMConfig()
    assert cfg.enabled is False
    assert cfg.timeout > 0
