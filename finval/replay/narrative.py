"""Narrative layer for replay reasoning records.

The default path is a deterministic template: it explains the event, reaction,
decision and postmortem using only fields present in the reasoning record.  An
optional LLM path is gated behind ``ENABLE_LLM``, an API key and an explicit
``--allow-data-egress`` flag.  LLM citations are validated against the field
paths of the reasoning record; arithmetic is never delegated to the model.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from finval.llm.client import OpenAICompatibleClient
from finval.llm.proposal import config_from_env
from finval.ontology.ids import slug

PROMPT_VERSION = "narrative-v1"
TEMPLATE_MODEL = "template:v1"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8").strip()
    return [json.loads(line) for line in text.splitlines()] if text else []


def _write_jsonl(path: Path, rows: list[dict[str, Any]], key) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for row in sorted(rows, key=key):
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def _event_type(record: dict[str, Any]) -> str:
    if record.get("event_type"):
        return str(record["event_type"])
    event = record.get("event", {})
    if "actual_sales" in event:
        return "monthly"
    if str(event.get("source", "")).endswith(".pdf"):
        return "guidance"
    return "earnings"


def _fmt(value: Any, *, unit: str) -> str:
    if value is None:
        return "n/a"
    if unit == "辆":
        return f"{float(value):,.0f}"
    return f"{float(value):,.2f}"


def _pct(value: Any) -> str:
    return "n/a" if value is None else f"{float(value):+.1%}"


def _ratio(value: Any) -> str:
    return "n/a" if value is None else f"{float(value):.2f}x"


def _date(value: Any) -> str:
    return "n/a" if not value else str(value)[:10]


def flatten_paths(value: Any, prefix: str = "") -> set[str]:
    """All dotted paths to scalar leaves; used to validate LLM citations."""
    paths: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            paths.add(path)
            paths |= flatten_paths(item, path)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            paths |= flatten_paths(item, f"{prefix}[{index}]")
    else:
        paths.add(prefix)
    return paths


def evidence_refs(record: dict[str, Any]) -> list[str]:
    """Core filing/fact evidence IDs derivable from the reasoning record.

    These are stronger than field-path citations: they identify the exact
    core object (filing, PDF page, fact cell) behind the snapshot.  Only IDs
    already present in the record are returned; nothing is inferred here.
    """
    refs: list[str] = []
    event = record.get("event", {})
    filing = event.get("filing_id")
    if filing:
        filing_key = str(filing).removeprefix("filing:")
        refs.append(f"filing:{filing_key}")
        page = event.get("pdf_page")
        if page is not None:
            refs.append(f"filing:{filing_key}:page:{page}")
        digest = event.get("filing_sha256")
        if digest:
            refs.append(f"filing:{filing_key}:sha256:{digest}")
    framework = record.get("framework", {})
    if framework.get("source_filing_id"):
        refs.append(str(framework["source_filing_id"]))
    for key in ("ttm_np_components", "ttm_revenue_components"):
        for fact_id in framework.get(key) or []:
            refs.append(str(fact_id))
    if framework.get("parent_equity_fact_id"):
        refs.append(str(framework["parent_equity_fact_id"]))
    return list(dict.fromkeys(refs))


def template_narrative(record: dict[str, Any]) -> tuple[str, list[str]]:
    """Deterministic Chinese narrative built only from reasoning fields."""
    event = record.get("event", {})
    event_type = _event_type(record)
    reaction = record.get("reaction", {})
    assessment = record.get("assessment", {})
    decision = record.get("decision", {})
    trade = record.get("trade")
    postmortem = record.get("postmortem", {})
    framework = record.get("framework", {})
    consensus = record.get("consensus", {})
    unit = "辆" if event_type == "monthly" else "亿元"
    label = {"monthly": "月度销量", "earnings": "财报", "guidance": "业绩预告"}.get(
        event_type, event_type
    )
    actual_key = "actual_sales" if event_type == "monthly" else "actual_np_yi"
    expected_key = "expected_sales" if event_type == "monthly" else "expected_np_yi"
    low_key = "expected_low" if event_type == "monthly" else "expected_low_yi"
    high_key = "expected_high" if event_type == "monthly" else "expected_high_yi"
    actual = event.get(actual_key)
    expected = event.get(expected_key)
    low = event.get(low_key)
    high = event.get(high_key)
    surprise = event.get("surprise")
    parts = [
        f"{record.get('as_of')} {label}事件（{event.get('period', '')}）："
        f"实际 {_fmt(actual, unit=unit)} {unit}，预期 {_fmt(expected, unit=unit)} "
        f"{unit}（区间 {_fmt(low, unit=unit)}–{_fmt(high, unit=unit)}），"
        f"惊喜 {_pct(surprise)}。"
    ]
    parts.append(
        f"事件日股价 {_pct(reaction.get('stock_return'))}，"
        f"市场 {_pct(reaction.get('market_return'))}，"
        f"异常收益 {_pct(reaction.get('abnormal_market'))}；"
        f"原始反应比率 {_ratio(reaction.get('raw_ratio'))}，"
        f"调整后 {_ratio(reaction.get('ratio'))}，"
        f"分类为 {assessment.get('label', 'n/a')}。"
    )
    parts.append(
        f"决策：{'交易' if decision.get('trade') else '不交易'}，"
        f"原因：{decision.get('reason', 'n/a')}。"
    )
    if trade and trade.get("executed"):
        parts.append(
            f"纸面交易：{_date(trade.get('entry_day'))} 以 {trade.get('entry_price'):.2f} 买入，"
            f"{_date(trade.get('exit_day'))} 以 {trade.get('exit_price'):.2f} 卖出，"
            f"收益 {_pct(trade.get('trade_return'))}，退出原因 {trade.get('exit_reason')}。"
        )
    parts.append(
        f"复盘：{postmortem.get('outcome', 'n/a')}，"
        f"归因 {postmortem.get('attribution', 'n/a')}；"
        f"{postmortem.get('lessons', '')}"
    )
    if framework or consensus:
        parts.append(
            f"事件前框架：最新报告 {framework.get('latest_report', 'n/a')}，"
            f"TTM 净利 {_fmt(framework.get('ttm_np_yi'), unit='亿元')} 亿元，"
            f"P/E {_fmt(framework.get('pe_ttm'), unit='ratio')}，"
            f"P/B {_fmt(framework.get('pb'), unit='ratio')}；"
            f"市场隐含 ROE {_pct(consensus.get('implied_roe'))}。"
        )
    citations = [
        path
        for path in (
            f"event.{actual_key}",
            f"event.{expected_key}",
            f"event.{low_key}",
            f"event.{high_key}",
            "event.surprise",
            "reaction.stock_return",
            "reaction.market_return",
            "reaction.abnormal_market",
            "reaction.raw_ratio",
            "reaction.ratio",
            "assessment.label",
            "decision.trade",
            "decision.reason",
            "postmortem.outcome",
            "postmortem.attribution",
            "postmortem.lessons",
            "framework.latest_report",
            "framework.ttm_np_yi",
            "framework.pe_ttm",
            "framework.pb",
            "consensus.implied_roe",
        )
        if path in flatten_paths(record)
    ]
    if trade and trade.get("executed"):
        citations += [
            "trade.entry_day",
            "trade.entry_price",
            "trade.exit_day",
            "trade.exit_price",
            "trade.trade_return",
            "trade.exit_reason",
        ]
    citations += [
        path
        for path in (
            "event.filing_id",
            "event.pdf_page",
            "event.filing_sha256",
            "framework.source_filing_id",
            "framework.source_filing_sha256",
        )
        if path in flatten_paths(record)
    ]
    citations += evidence_refs(record)
    return " ".join(parts), list(dict.fromkeys(citations))


def build_narrative_prompt(record: dict[str, Any]) -> list[dict[str, str]]:
    system = (
        "你是一名严谨的卖方研究助理。只使用用户提供的 JSON 推理记录，"
        "不得编造任何数字或事实。用中文写一段 4-6 句的复盘叙述，"
        "解释事件、市场反应、决策和复盘。"
        "返回严格 JSON：{\"narrative\": \"...\", \"citations\": [\"字段路径\", ...]}；"
        "citations 只能使用输入 JSON 中真实存在的字段路径，例如 event.surprise、"
        "reaction.ratio、decision.reason；也可以引用记录中出现的证据 ID，"
        "形式为 filing:<doc_id>、filing:<doc_id>:page:<n> 或 fact:<...>。"
        "不要输出 JSON 以外的文字。"
    )
    user = json.dumps(record, ensure_ascii=False, sort_keys=True)
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def _parse_llm_payload(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("LLM response is not a JSON object")
    return json.loads(text[start : end + 1])


def _llm_narrative(record: dict[str, Any]) -> tuple[str, list[str], str]:
    config = config_from_env()
    if not config.enabled:
        raise RuntimeError(
            "LLM narrative requires ENABLE_LLM=1 and DEEPSEEK_API_KEY"
        )
    client = OpenAICompatibleClient(config)
    response = client.chat.completions.create(
        model=config.model,
        temperature=0.0,
        max_tokens=900,
        messages=build_narrative_prompt(record),
    )
    payload = _parse_llm_payload(response.choices[0].message.content)
    narrative = payload.get("narrative")
    citations = payload.get("citations")
    if not isinstance(narrative, str) or not narrative.strip():
        raise ValueError("LLM narrative is empty")
    if not isinstance(citations, list) or not all(
        isinstance(item, str) for item in citations
    ):
        raise ValueError("LLM citations must be a list of strings")
    allowed = flatten_paths(record) | set(evidence_refs(record))
    bad = [citation for citation in citations if citation not in allowed]
    if bad:
        raise ValueError(f"LLM citations not in reasoning record: {bad[:5]}")
    return narrative.strip(), citations, config.model


def narrate_replay(
    run_dir: str | Path,
    *,
    out: str | Path | None = None,
    use_llm: bool = False,
    allow_data_egress: bool = False,
) -> dict[str, Any]:
    """Generate draft narratives for a replay run.

    Existing approved narratives are preserved; drafts are regenerated.  The
    default path is deterministic and makes no network call.
    """
    source = Path(run_dir)
    reasoning = _read_jsonl(source / "reasoning.jsonl")
    if not reasoning:
        raise FileNotFoundError(f"no reasoning.jsonl in {source}")
    summary = json.loads((source / "summary.json").read_text(encoding="utf-8"))
    run_id = str(summary.get("run_id") or source.name)
    destination = Path(out) if out else source / "narratives.jsonl"
    existing = {
        row.get("reasoning_id"): row for row in _read_jsonl(destination)
    }
    if use_llm:
        if not allow_data_egress:
            raise ValueError("--llm requires --allow-data-egress")
        if not config_from_env().enabled:
            raise RuntimeError(
                "LLM narrative requires ENABLE_LLM=1 and DEEPSEEK_API_KEY"
            )

    rows: list[dict[str, Any]] = []
    drafted = 0
    skipped_approved = 0
    for record in reasoning:
        event = record.get("event", {})
        event_type = _event_type(record)
        period = str(event.get("period", ""))
        as_of = str(record.get("as_of"))
        reasoning_id = record.get("reasoning_id") or (
            f"reasoning:{run_id}:{as_of}:{event_type}:{slug(period)}"
        )
        previous = existing.get(reasoning_id)
        if previous and previous.get("status") == "approved":
            rows.append(previous)
            skipped_approved += 1
            continue
        model = TEMPLATE_MODEL
        error = None
        if use_llm:
            try:
                narrative, citations, model = _llm_narrative(record)
            except Exception as exc:  # noqa: BLE001 - fall back to template
                narrative, citations = template_narrative(record)
                error = str(exc)
                model = TEMPLATE_MODEL
        else:
            narrative, citations = template_narrative(record)
        rows.append(
            {
                "narrative_id": (
                    f"narrative:{run_id}:{as_of}:{event_type}:{slug(period)}:v1"
                ),
                "reasoning_id": reasoning_id,
                "company": record.get("company", "002594"),
                "event_type": event_type,
                "period": period,
                "as_of": as_of,
                "narrative": narrative,
                "citations": citations,
                "evidence": evidence_refs(record),
                "model": model,
                "prompt_version": PROMPT_VERSION,
                "generated_at": _now(),
                "status": "draft",
                "reviewed_by": None,
                "reviewed_at": None,
                "llm_error": error,
            }
        )
        drafted += 1
    _write_jsonl(
        destination,
        rows,
        lambda row: (row.get("as_of", ""), row.get("event_type", ""), row.get("period", "")),
    )
    markdown = destination.with_suffix(".md")
    lines = [
        "# Replay Narratives",
        "",
        f"- Run: `{run_id}`",
        f"- Records: {len(rows)}；drafted: {drafted}；approved retained: {skipped_approved}",
        f"- Model: {TEMPLATE_MODEL if not use_llm else 'LLM with template fallback'}",
        "",
        "| as_of | type | period | status | narrative |",
        "|---|---|---|---|---|",
    ]
    for row in rows:
        text = row["narrative"].replace("|", "\\|")
        lines.append(
            f"| {row['as_of']} | {row['event_type']} | {row['period']} | "
            f"{row['status']} | {text} |"
        )
    markdown.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "path": str(destination),
        "markdown": str(markdown),
        "records": len(rows),
        "drafted": drafted,
        "skipped_approved": skipped_approved,
        "model": TEMPLATE_MODEL if not use_llm else "llm",
    }


def review_narratives(
    path: str | Path,
    *,
    approve: bool = False,
    reviewer: str = "human:reviewer",
    reason: str = "",
) -> dict[str, Any]:
    """Approve draft narratives after human review."""
    destination = Path(path)
    rows = _read_jsonl(destination)
    approved = 0
    retained = 0
    for row in rows:
        if row.get("status") == "approved":
            retained += 1
            continue
        if approve:
            row["status"] = "approved"
            row["reviewed_by"] = reviewer
            row["reviewed_at"] = _now()
            row["review_reason"] = reason
            approved += 1
    _write_jsonl(
        destination,
        rows,
        lambda row: (row.get("as_of", ""), row.get("event_type", ""), row.get("period", "")),
    )
    return {
        "path": str(destination),
        "records": len(rows),
        "approved": approved,
        "already_approved": retained,
    }
