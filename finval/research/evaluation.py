"""Research-layer evaluation metrics and a small Markdown report."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from finval.research.memory import SovereignMemory
from finval.research.models import utc_now
from finval.research.validation import find_driver_keys


def evaluate_memory(memory: SovereignMemory) -> dict[str, Any]:
    current = memory.current_cmbs()
    effective = memory.effective_cmbs()
    citations: list[dict[str, Any]] = []
    for cmb in current:
        for evidence in cmb.get("evidence_sources") or []:
            if isinstance(evidence, dict):
                citations.append(evidence)
    primary = sum(
        1
        for evidence in citations
        if memory.source_registry.is_primary(
            str(evidence.get("source_id") or "")
        )
    )
    internal = sum(
        1
        for evidence in citations
        if str(evidence.get("source_id") or "").startswith("cmb:")
    )
    derived = sum(
        1
        for cmb in current
        if (cmb.get("lineage") or {}).get("derived_from")
    )
    promotions = memory.promotions()
    conflicts = memory.conflicts()
    views = memory.views()
    consumptions = memory.consumptions()
    accepted = [row for row in consumptions if row.get("status") == "accepted"]
    required_fields = {
        "claim",
        "evidence",
        "confidence",
        "counterfactual",
        "time_window",
        "lineage",
    }
    field_complete = sum(
        1
        for row in accepted
        if required_fields.issubset((row.get("field_decisions") or {}).keys())
    )
    by_driver: Counter[str] = Counter()
    for cmb in effective:
        for key in find_driver_keys(cmb):
            by_driver[key] += 1
    verifications = memory.verifications()
    l2_verdicts = Counter(
        row.get("l2_verdict") for row in verifications
    )
    roots_by_cmb: dict[str, set[str]] = {}
    corroboration_by_cmb: dict[str, str] = {}
    for row in verifications:
        cmb_id = str(row.get("cmb_id") or "")
        root = row.get("l3_root_source_id")
        if cmb_id and root:
            roots_by_cmb.setdefault(cmb_id, set()).add(str(root))
        status = (row.get("l3_signals") or {}).get("corroboration_status")
        if cmb_id and status:
            corroboration_by_cmb[cmb_id] = str(status)
    verified_cmbs = {
        str(row.get("cmb_id"))
        for row in verifications
        if row.get("status") == "verified"
    }
    return {
        "generated_at": utc_now(),
        "company": memory.company,
        "root": str(memory.root),
        "cmbs": {
            "total": len(current),
            "effective": len(effective),
            "by_status": dict(
                sorted(Counter(row.get("status") for row in effective).items())
            ),
            "by_role": dict(
                sorted(
                    Counter(
                        row.get("producer_role_id") for row in current
                    ).items()
                )
            ),
            "by_driver": dict(sorted(by_driver.items())),
        },
        "evidence": {
            "citations": len(citations),
            "primary": primary,
            "primary_rate": primary / len(citations) if citations else 0.0,
            "verification_levels": dict(
                sorted(
                    Counter(
                        row.get("verification_level") for row in citations
                    ).items()
                )
            ),
            "internal_citation_closure": (
                internal / len(citations) if citations else 0.0
            ),
        },
        "lineage": {
            "derived_cmbs": derived,
            "derived_ratio": derived / len(current) if current else 0.0,
        },
        "verifications": {
            "total": len(verifications),
            "verified_cmbs": len(verified_cmbs),
            "l1_pass": sum(
                1 for row in verifications if row.get("l1_status") == "pass"
            ),
            "l1_fail": sum(
                1 for row in verifications if row.get("l1_status") != "pass"
            ),
            "l2_verdicts": dict(sorted(l2_verdicts.items())),
            "l2_contradictions": l2_verdicts.get("contradicts", 0),
            "independent_roots_distribution": dict(
                sorted(
                    Counter(
                        len(roots) for roots in roots_by_cmb.values()
                    ).items()
                )
            ),
            "corroboration_status": dict(
                sorted(Counter(corroboration_by_cmb.values()).items())
            ),
        },
        "promotions": {
            "total": len(promotions),
            "promoted": sum(
                1 for row in promotions if row.get("decision") == "promoted"
            ),
            "rejected": sum(
                1 for row in promotions if row.get("decision") == "rejected"
            ),
            "demoted": sum(
                1 for row in promotions if row.get("decision") == "demoted"
            ),
        },
        "conflicts": {
            "total": len(conflicts),
            "by_status": dict(
                sorted(Counter(row.get("status") for row in conflicts).items())
            ),
            "by_dimension": dict(
                sorted(Counter(row.get("dimension") for row in conflicts).items())
            ),
            "scenario_splits": sum(
                1 for row in conflicts if row.get("status") == "scenario-split"
            ),
        },
        "views": {
            "total": len(views),
            "by_type": dict(
                sorted(Counter(row.get("view_type") for row in views).items())
            ),
            "low_sample": sum(1 for row in views if row.get("low_sample")),
            "invalidated": sum(
                1 for row in views if row.get("status") == "invalidated"
            ),
        },
        "consumptions": {
            "total": len(consumptions),
            "draft": sum(
                1 for row in consumptions if row.get("status") == "draft"
            ),
            "accepted": len(accepted),
            "rejected": sum(
                1 for row in consumptions if row.get("status") == "rejected"
            ),
            "field_complete": field_complete,
            "field_complete_rate": (
                field_complete / len(accepted) if accepted else 0.0
            ),
            "basis_invalidated": sum(
                1
                for row in consumptions
                if (row.get("field_decisions") or {}).get("basis_invalidated")
            ),
        },
        "actions": {
            "total": len(memory.action_log()),
            "by_type": dict(
                sorted(
                    Counter(
                        row.get("action_type") for row in memory.action_log()
                    ).items()
                )
            ),
        },
        "access": {"federated_queries": len(memory.access_log())},
    }


def render_markdown(metrics: dict[str, Any]) -> str:
    lines = [
        "# 研究记忆层评估报告",
        "",
        f"- 公司：{metrics.get('company')}",
        f"- 生成时间：{metrics.get('generated_at')}",
        f"- 存储：{metrics.get('root')}",
        "",
        "## CMB",
        "",
        "| 指标 | 值 |",
        "|---|---:|",
        f"| 当前 CMB | {metrics['cmbs']['total']} |",
        f"| 生效 CMB | {metrics['cmbs']['effective']} |",
        f"| 状态 | {metrics['cmbs']['by_status']} |",
        f"| 角色 | {metrics['cmbs']['by_role']} |",
        f"| Driver | {metrics['cmbs']['by_driver']} |",
        "",
        "## 证据",
        "",
        "| 指标 | 值 |",
        "|---|---:|",
        f"| 引文 | {metrics['evidence']['citations']} |",
        f"| 一手引文 | {metrics['evidence']['primary']} |",
        f"| 一手比例 | {metrics['evidence']['primary_rate']:.1%} |",
        f"| 核验级别 | {metrics['evidence']['verification_levels']} |",
        f"| 内部引用闭环 | {metrics['evidence']['internal_citation_closure']:.1%} |",
        f"| 派生 CMB | {metrics['lineage']['derived_cmbs']} |",
        "",
        "## 证据核验",
        "",
        "| 指标 | 值 |",
        "|---|---:|",
        f"| 核验记录 | {metrics['verifications']['total']} |",
        f"| 已核验 CMB | {metrics['verifications']['verified_cmbs']} |",
        f"| L1 通过/失败 | {metrics['verifications']['l1_pass']} / {metrics['verifications']['l1_fail']} |",
        f"| L2 判定 | {metrics['verifications']['l2_verdicts']} |",
        f"| L2 矛盾 | {metrics['verifications']['l2_contradictions']} |",
        f"| 独立根分布 | {metrics['verifications']['independent_roots_distribution']} |",
        f"| 佐证状态 | {metrics['verifications']['corroboration_status']} |",
        "",
        "## 治理",
        "",
        "| 指标 | 值 |",
        "|---|---:|",
        f"| 晋升 | {metrics['promotions']} |",
        f"| 冲突 | {metrics['conflicts']} |",
        f"| 视图 | {metrics['views']} |",
        f"| 消费记录 | {metrics['consumptions']} |",
        f"| 动作 | {metrics['actions']} |",
        f"| 联邦查询 | {metrics['access']['federated_queries']} |",
        "",
        "## 消费质量",
        "",
        f"- accepted：{metrics['consumptions']['accepted']}",
        f"- 字段完整率：{metrics['consumptions']['field_complete_rate']:.1%}",
        f"- 因来源撤回失效：{metrics['consumptions']['basis_invalidated']}",
        "",
        "## 边界",
        "",
        "- 本报告是研究层运行指标，不是投资收益回测。",
        "- 低样本视图不应被解读为统计显著。",
        "- L2 支持性/L3 独立性核验已自动化，但 L2 当前以启发式为主；"
        "跨脚本/长引文需人工复核或 LLM judge。",
    ]
    return "\n".join(lines) + "\n"


def write_report(
    metrics: dict[str, Any],
    out_dir: str | Path,
) -> dict[str, str]:
    destination = Path(out_dir)
    destination.mkdir(parents=True, exist_ok=True)
    json_path = destination / "evaluation.json"
    md_path = destination / "evaluation.md"
    json_path.write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    md_path.write_text(render_markdown(metrics), encoding="utf-8")
    return {"json": str(json_path), "markdown": str(md_path)}
