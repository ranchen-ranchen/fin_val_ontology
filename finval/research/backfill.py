"""Backfill L1/L2/L3 verification for all current CMBs."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from finval.research.documents import DocumentStore
from finval.research.memory import SovereignMemory
from finval.research.models import utc_now
from finval.research.verification import RuleBasedSupportJudge, verify_all


def backfill(
    memory: SovereignMemory,
    *,
    documents: DocumentStore | None = None,
    registry: Any | None = None,
    judge: Any | None = None,
    actor: str = "auditor:backfill",
) -> dict[str, Any]:
    documents = documents or DocumentStore(memory.company, root=memory.root)
    judge = judge or RuleBasedSupportJudge()
    results = verify_all(
        memory,
        documents=documents,
        registry=registry,
        judge=judge,
        actor=actor,
    )
    verdicts = Counter()
    for row in results:
        for verdict, count in (row.get("l2_verdicts") or {}).items():
            verdicts[verdict] += count
    summary = {
        "total": len(results),
        "verified": sum(1 for row in results if row.get("status") == "verified"),
        "partial": sum(1 for row in results if row.get("status") == "partial"),
        "failed": sum(1 for row in results if row.get("status") == "failed"),
        "l1_pass": sum(int(row.get("l1_pass", 0)) for row in results),
        "l1_fail": sum(int(row.get("l1_fail", 0)) for row in results),
        "l2_verdicts": dict(sorted(verdicts.items())),
        "corroborated": sum(
            1 for row in results if row.get("corroboration_status") == "corroborated"
        ),
        "single_source": sum(
            1 for row in results if row.get("corroboration_status") == "single_source"
        ),
    }
    return {
        "company": memory.company,
        "generated_at": utc_now(),
        "root": str(memory.root),
        "summary": summary,
        "results": results,
    }


def render_markdown(payload: dict[str, Any]) -> str:
    summary = payload["summary"]
    lines = [
        "# 研究证据回填报告",
        "",
        f"- 公司：{payload.get('company')}",
        f"- 生成时间：{payload.get('generated_at')}",
        f"- 研究根目录：{payload.get('root')}",
        "",
        "## 汇总",
        "",
        "| 指标 | 值 |",
        "|---|---:|",
        f"| CMB | {summary['total']} |",
        f"| verified | {summary['verified']} |",
        f"| partial | {summary['partial']} |",
        f"| failed | {summary['failed']} |",
        f"| L1 通过/失败 | {summary['l1_pass']} / {summary['l1_fail']} |",
        f"| L2 判定 | {summary['l2_verdicts']} |",
        f"| 独立根佐证 | {summary['corroborated']} |",
        f"| 单源 | {summary['single_source']} |",
        "",
        "## 逐条结果",
        "",
        "| CMB | 状态 | L1 通过 | L2 判定 | 独立根 | 佐证状态 |",
        "|---|---|---:|---|---:|---|",
    ]
    for row in payload.get("results") or []:
        lines.append(
            f"| {row.get('cmb_id')} | {row.get('status')} | "
            f"{row.get('l1_pass')}/{row.get('l1_pass', 0) + row.get('l1_fail', 0)} | "
            f"{row.get('l2_verdicts')} | {row.get('independent_source_count')} | "
            f"{row.get('corroboration_status')} |"
        )
    lines += [
        "",
        "## 说明",
        "",
        "- L1 失败表示引文未在指定页码/段落找到，或来源未注册/已撤回。",
        "- L2 是引文支持性判断，不是事实真假判断。",
        "- 单源不等于错误；它表示尚无可独立佐证。",
        "- 本报告是证据质量报告，不是投资收益回测。",
    ]
    return "\n".join(lines) + "\n"


def write_report(payload: dict[str, Any], out_dir: str | Path) -> dict[str, str]:
    destination = Path(out_dir)
    destination.mkdir(parents=True, exist_ok=True)
    json_path = destination / "backfill.json"
    md_path = destination / "backfill.md"
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    md_path.write_text(render_markdown(payload), encoding="utf-8")
    return {"json": str(json_path), "markdown": str(md_path)}
