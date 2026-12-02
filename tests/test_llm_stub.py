from __future__ import annotations

import pytest

from finval.llm.proposal import LLMConfig, config_from_env, propose_assumptions


def test_config_repr_redacts_api_key(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-secret-value")
    cfg = config_from_env()
    assert cfg.api_key == "sk-test-secret-value"
    assert "sk-test-secret-value" not in repr(cfg)
    assert "api_key" not in repr(cfg)


def test_stub_does_not_make_an_implicit_llm_call(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-secret-value")
    with pytest.raises(NotImplementedError):
        propose_assumptions(
            company="BYD",
            period="FY2025",
            extracted_text="test text",
        )


def test_default_config_has_no_key_without_env(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    cfg = LLMConfig()
    assert cfg.api_key is None
