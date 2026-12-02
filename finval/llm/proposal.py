"""Optional LLM assumption compiler interface.

This module is deliberately a stub in the deterministic phase.  If enabled
later, the LLM should only *propose* driver assumptions with citations and
falsifiers; it must never compute revenue, profit, cash flow or valuation.
The deterministic engine in ``finval.model.forecast`` remains the only place
where arithmetic happens.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any


@dataclass
class LLMConfig:
    # repr=False prevents accidental key exposure in logs/tracebacks.
    api_key: str | None = field(default=None, repr=False)
    base_url: str = "https://api.deepseek.com"
    model: str = "deepseek-chat"
    temperature: float = 0.0
    max_tokens: int = 2048


@dataclass
class AssumptionProposal:
    driver: str
    value: Any
    unit: str
    rationale: str
    citations: list[dict[str, Any]] = field(default_factory=list)
    falsifier: str = ""
    confidence: str = "medium"


def config_from_env() -> LLMConfig:
    return LLMConfig(
        api_key=os.getenv("DEEPSEEK_API_KEY"),
        base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
    )


def build_prompt(
    *,
    company: str,
    period: str,
    extracted_text: str,
    historical_metrics: dict[str, Any] | None = None,
) -> str:
    metrics = json.dumps(historical_metrics or {}, ensure_ascii=False, indent=2)
    return f"""你是财务假设编译器，不是估值计算器。请只根据下面的官方报告文本，提出可审计的驱动假设。

公司：{company}
报告期：{period}

历史数据（已由确定性引擎计算，仅供校准）：
{metrics}

报告文本（来自官方公告/定期报告）：
{extracted_text[:20000]}

要求：
1. 只提出假设，不要计算任何收入、利润、现金流或估值。
2. 每条假设必须包含：driver、value、unit、rationale、citations（页码/原文短句）、falsifier（什么数据会证明它错）、confidence。
3. 不得编造未在文本中出现的数据；找不到依据时写“judgment”，并说明理由。
4. 以 JSON 数组返回。"""


def propose_assumptions(
    *,
    company: str,
    period: str,
    extracted_text: str,
    historical_metrics: dict[str, Any] | None = None,
    config: LLMConfig | None = None,
    client: Any | None = None,
) -> list[AssumptionProposal]:
    """Call an OpenAI-compatible chat model and parse structured proposals.

    ``client`` may be an object with ``chat.completions.create`` (OpenAI SDK)
    for testing.  If no client is supplied, this function raises
    ``NotImplementedError`` rather than making an implicit network call.
    """
    cfg = config or config_from_env()
    if client is None:
        raise NotImplementedError(
            "LLM proposal is a stub in this phase. Pass an OpenAI-compatible "
            "client or set DEEPSEEK_API_KEY and implement the call explicitly."
        )
    prompt = build_prompt(
        company=company,
        period=period,
        extracted_text=extracted_text,
        historical_metrics=historical_metrics,
    )
    resp = client.chat.completions.create(
        model=cfg.model,
        temperature=cfg.temperature,
        max_tokens=cfg.max_tokens,
        messages=[
            {"role": "system", "content": "你只输出合法 JSON，不输出解释。"},
            {"role": "user", "content": prompt},
        ],
    )
    content = resp.choices[0].message.content
    data = json.loads(content)
    out: list[AssumptionProposal] = []
    for row in data:
        out.append(
            AssumptionProposal(
                driver=row.get("driver", ""),
                value=row.get("value"),
                unit=row.get("unit", ""),
                rationale=row.get("rationale", ""),
                citations=row.get("citations", []),
                falsifier=row.get("falsifier", ""),
                confidence=row.get("confidence", "medium"),
            )
        )
    return out
