"""Unified, self-contained research + agent + valuation cockpit.

The page consolidates the research memory layer, the agent workflow, the
governance views and the valuation consumption chain into one offline HTML
file.  It deliberately does not recompute models or call an LLM; every value is
read from the sovereign memory, the ontology bundle, or a PGlite report.

Existing specialised dashboards (valuation cockpit, ontology explorer, replay
chain) remain the source of truth for their domains and are linked from the
"相关视图" tab.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from finval.ontology.api import OntologyStore
from finval.paths import DATA_DIR, OUTPUT_DIR, ROOT, research_dir
from finval.research.conflicts import ConflictRegistrar
from finval.research.memory import SovereignMemory
from finval.research.source_plan import load_source_plan
from finval.research.verification import verification_summary


def _now() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8").strip()
    return [json.loads(line) for line in text.splitlines()] if text else []


def _latest_by_object(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        object_id = str(row.get("object_id") or "")
        if object_id:
            out[object_id] = row
    return out


def _role_info(memory: SovereignMemory, role_id: str) -> dict[str, Any]:
    return memory.roles.get(role_id) or {"name": role_id, "slug": role_id}


def _source_info(
    source_id: str,
    memory: SovereignMemory,
    docs: dict[str, dict[str, Any]],
    filings: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    registry = memory.source_registry.sources.get(source_id, {})
    doc = docs.get(source_id, {})
    filing = filings.get(source_id, {})
    if source_id.startswith("filing:"):
        source_type = "filing"
        publisher = filing.get("publisher") or "公司披露"
        published_at = filing.get("announce_date") or ""
    else:
        source_type = doc.get("source_type") or registry.get("source_type") or "document"
        publisher = doc.get("publisher") or ""
        published_at = doc.get("published_at") or ""
    return {
        "source_id": source_id,
        "source_type": source_type,
        "publisher": publisher,
        "published_at": published_at,
        "independence": registry.get("independence_class")
        or doc.get("independence_class")
        or "",
        "root_source_id": registry.get("root_source_id"),
        "parent_doc_id": registry.get("parent_doc_id"),
        "status": registry.get("status") or doc.get("status") or "active",
    }


def _cmb_rows(
    memory: SovereignMemory,
    docs: dict[str, dict[str, Any]],
    filings: dict[str, dict[str, Any]],
    verifications: list[dict[str, Any]],
    promotions: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    ver_by_cmb: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in verifications:
        ver_by_cmb[str(row.get("cmb_id") or "")].append(row)

    rows: list[dict[str, Any]] = []
    for cmb in memory.current_cmbs():
        cmb_id = cmb["object_id"]
        role = _role_info(memory, str(cmb.get("producer_role_id") or ""))
        evidence_rows = []
        for evidence in cmb.get("evidence_sources") or []:
            source_id = str(evidence.get("source_id") or "")
            meta = _source_info(source_id, memory, docs, filings)
            matched = [
                row
                for row in ver_by_cmb.get(cmb_id, [])
                if str(row.get("source_id") or "") == source_id
            ]
            latest = (
                max(matched, key=lambda row: int(row.get("version", 1)))
                if matched
                else {}
            )
            evidence_rows.append(
                {
                    **meta,
                    "locator": evidence.get("locator") or {},
                    "quote": str(evidence.get("quote") or ""),
                    "l1_status": latest.get("l1_status"),
                    "l1_reason": latest.get("l1_reason"),
                    "l2_verdict": latest.get("l2_verdict"),
                    "l2_rationale": latest.get("l2_rationale"),
                    "l3_class": latest.get("l3_class"),
                    "l3_root_source_id": latest.get("l3_root_source_id"),
                    "verified_status": latest.get("status"),
                }
            )
        summary = verification_summary(memory, cmb)
        effective = memory.effective_cmb(cmb_id) or cmb
        promotion = promotions.get(cmb_id) or {}
        claim = cmb.get("claim") or {}
        rows.append(
            {
                "object_id": cmb_id,
                "topic": cmb.get("topic"),
                "claim": claim.get("statement"),
                "claim_payload": claim,
                "claim_type": cmb.get("claim_type"),
                "confidence": cmb.get("confidence"),
                "confidence_basis": cmb.get("confidence_basis"),
                "counterfactual_conditions": cmb.get("counterfactual_conditions")
                or [],
                "applicable_time_window": cmb.get("applicable_time_window") or {},
                "lineage": cmb.get("lineage") or {},
                "producer_role_id": cmb.get("producer_role_id"),
                "producer_role": role.get("name"),
                "producer_slug": role.get("slug"),
                "producer_perspective": role.get("perspective"),
                "status": effective.get("status"),
                "promotion_tier": effective.get("promotion_tier"),
                "importance_score": cmb.get("importance_score"),
                "known_at": cmb.get("known_at"),
                "evidence": evidence_rows,
                "verification": summary,
                "promotion": {
                    "decision": promotion.get("decision"),
                    "tier": promotion.get("tier"),
                    "actor": promotion.get("actor"),
                    "human_approval": promotion.get("human_approval"),
                    "primary_sources": promotion.get("primary_sources"),
                    "access_count": promotion.get("access_count"),
                    "importance_score": promotion.get("importance_score"),
                },
            }
        )
    rows.sort(key=lambda row: (row.get("producer_slug") or "", row.get("topic") or ""))
    return rows


def _agent_cards(
    memory: SovereignMemory,
    cmb_rows: list[dict[str, Any]],
    verifications: list[dict[str, Any]],
    promotions: list[dict[str, Any]],
    conflicts: list[dict[str, Any]],
    views: list[dict[str, Any]],
    consumptions: list[dict[str, Any]],
    source_plan: dict[str, Any] | None,
    pglite: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    agents: list[dict[str, Any]] = []
    plan_rows = (source_plan or {}).get("sources") or []
    docs = memory.documents()

    # Source intake -----------------------------------------------------
    plan_available = sum(1 for row in plan_rows if row.get("status") == "available")
    plan_pending = sum(1 for row in plan_rows if row.get("status") == "pending")
    source_types = Counter(row.get("source_type") or row.get("kind") for row in docs)
    agents.append(
        {
            "id": "source_intake",
            "name": "来源摄入 / Source Contract",
            "kind": "control",
            "mandate": "把来源计划、快照、哈希、页码/段落和独立性注册为可引用证据；未注册来源不得引用。",
            "inputs": [
                f"来源计划：{len(plan_rows)} 条（available {plan_available} / pending {plan_pending}）",
                f"本地快照：{len(docs)} 份文档",
                "研究问题与 persona 来源偏好",
            ],
            "outputs": [
                f"{len(docs)} 条 Document / Filing 注册记录",
                f"{sum(len(row.get('evidence') or []) for row in cmb_rows)} 条共享证据引用",
                "L1 可定位的页码/段落 locator",
            ],
            "metrics": [
                {"label": "计划", "value": len(plan_rows)},
                {"label": "已摄入", "value": len(docs)},
                {"label": "pending", "value": plan_pending},
            ],
            "details": [
                {"label": "文档类型", "value": dict(sorted(source_types.items()))},
            ],
        }
    )

    # Personas ----------------------------------------------------------
    role_order = [
        "financial_conservative",
        "strategic_expansionist",
        "governance_skeptic",
    ]
    for role_id, role in memory.roles.items():
        slug = role.get("slug")
        if slug == "evidence_auditor":
            continue
        role_rows = [row for row in cmb_rows if row.get("producer_slug") == slug]
        sources = sorted(
            {
                evidence["source_id"]
                for row in role_rows
                for evidence in row.get("evidence") or []
            }
        )
        verdicts = Counter(
            evidence.get("l2_verdict")
            for row in role_rows
            for evidence in row.get("evidence") or []
        )
        corroborated = sum(
            1
            for row in role_rows
            if (row.get("verification") or {}).get("corroboration_status")
            == "corroborated"
        )
        agents.append(
            {
                "id": slug,
                "name": role.get("name") or slug,
                "kind": "persona",
                "mandate": role.get("mandate") or "",
                "inputs": [
                    f"共享来源包：{len(sources)} 个 source_id",
                    f"来源偏好：{', '.join(role.get('source_preferences') or []) or '-'}",
                    f"先验：{json.dumps(role.get('priors') or {}, ensure_ascii=False)}",
                ],
                "outputs": [
                    f"{row.get('topic')}：{row.get('claim')}"
                    for row in role_rows
                ],
                "metrics": [
                    {"label": "CMB", "value": len(role_rows)},
                    {"label": "corroborated", "value": corroborated},
                    {"label": "证据行", "value": sum(len(row.get("evidence") or []) for row in role_rows)},
                ],
                "details": [
                    {"label": "L2 判定", "value": dict(sorted(verdicts.items()))},
                    {"label": "perspective", "value": role.get("perspective")},
                ],
            }
        )

    # Evidence auditor --------------------------------------------------
    verdicts = Counter(row.get("l2_verdict") for row in verifications)
    l1_pass = sum(1 for row in verifications if row.get("l1_status") == "pass")
    contradictions = verdicts.get("contradicts", 0)
    roots = {
        row["cmb_id"]: int(
            (row.get("l3_signals") or {}).get("independent_source_count", 0)
        )
        for row in verifications
    }
    corroborated = sum(
        1
        for row in cmb_rows
        if (row.get("verification") or {}).get("corroboration_status")
        == "corroborated"
    )
    agents.append(
        {
            "id": "evidence_auditor",
            "name": "证据审计员 / Evidence Auditor",
            "kind": "control",
            "mandate": "核验引文存在性、支持性与独立性；不判断事实真假，不产出研究结论。",
            "inputs": [
                f"{len(cmb_rows)} 条 CMB 的 {len(verifications)} 条证据行",
                "Filing 原文页码 / Document 段落 locator",
                "来源注册表与 root_source_id / parent_doc_id",
            ],
            "outputs": [
                f"L1 通过：{l1_pass}/{len(verifications)}",
                f"L2：{dict(sorted(verdicts.items()))}",
                f"独立根分布：{dict(sorted(Counter(roots.values()).items()))}",
            ],
            "metrics": [
                {"label": "L1 pass", "value": f"{l1_pass}/{len(verifications)}"},
                {"label": "矛盾", "value": contradictions},
                {"label": "corroborated", "value": corroborated},
            ],
            "details": [
                {"label": "L2 rubric", "value": "heuristic-v1"},
                {"label": "L3 root 规则", "value": "root_source_id / parent_doc_id；转载不计独立"},
            ],
        }
    )

    # Conflict registrar ------------------------------------------------
    candidates = ConflictRegistrar(memory).detect()
    scenario_splits = sum(1 for row in conflicts if row.get("status") == "scenario-split")
    agents.append(
        {
            "id": "conflict_registrar",
            "name": "冲突登记员 / Conflict Registrar",
            "kind": "control",
            "mandate": "只登记显式分歧；同一 topic 的不同 claim 才构成候选；冲突不取均值。",
            "inputs": [
                f"{len(cmb_rows)} 条 CMB，按 topic 分组",
                f"同 topic 候选：{len(candidates)} 对",
            ],
            "outputs": [
                f"已登记冲突：{len(conflicts)} 条",
                f"scenario-split：{scenario_splits} 条",
            ],
            "metrics": [
                {"label": "候选", "value": len(candidates)},
                {"label": "登记", "value": len(conflicts)},
                {"label": "split", "value": scenario_splits},
            ],
            "details": [
                {
                    "label": "冲突 topic",
                    "value": sorted({row.get("topic") for row in conflicts}),
                }
            ],
        }
    )

    # Promotion gate ----------------------------------------------------
    promoted = sum(1 for row in promotions if row.get("decision") == "promoted")
    rejected = sum(1 for row in promotions if row.get("decision") == "rejected")
    agents.append(
        {
            "id": "promotion_gate",
            "name": "晋升门控 / Promotion Gate",
            "kind": "control",
            "mandate": "硬门控 schema、一手来源、L1/L2/独立根；人工批准可越过社交阈值，但不能越过硬门控。",
            "inputs": [
                f"{len(promotions)} 次晋升评审",
                "verification summary + access count + importance",
                "人工批准/拒绝决定",
            ],
            "outputs": [
                f"promoted：{promoted}；rejected：{rejected}",
                "shared 投影 + promotion/action 账本",
            ],
            "metrics": [
                {"label": "promoted", "value": promoted},
                {"label": "rejected", "value": rejected},
            ],
            "details": [
                {
                    "label": "review_access",
                    "value": any(int(row.get("access_count") or 0) > 0 for row in promotions),
                }
            ],
        }
    )

    # Governance views --------------------------------------------------
    view_types = Counter(row.get("view_type") for row in views)
    low_sample = sum(1 for row in views if row.get("low_sample"))
    agents.append(
        {
            "id": "governance_views",
            "name": "治理视图 / Governance Views",
            "kind": "control",
            "mandate": "把 shared CMB 与历史指标预计算成窄视图；n<5 只给范围/中位数，不输出伪分位数。",
            "inputs": [
                f"{len(cmb_rows)} 条 shared CMB",
                "历史 metric 序列",
                "conflict_index / coverage",
            ],
            "outputs": [
                f"{len(views)} 个视图：{dict(sorted(view_types.items()))}",
                f"low_sample 视图：{low_sample}",
            ],
            "metrics": [
                {"label": "views", "value": len(views)},
                {"label": "low_sample", "value": low_sample},
            ],
            "details": [
                {"label": "view keys", "value": [row.get("view_key") for row in views]}
            ],
        }
    )

    # Valuation agent ---------------------------------------------------
    accepted = sum(1 for row in consumptions if row.get("status") == "accepted")
    drafts = sum(1 for row in consumptions if row.get("status") == "draft")
    agents.append(
        {
            "id": "valuation_agent",
            "name": "估值 Agent / Assumption Deriver",
            "kind": "valuation",
            "mandate": "只读窄视图；字段级采信；条件化 bear/base/bull；不直接采信 CMB 置信度。",
            "inputs": [
                "driver_conditional view（n、low_sample、median/range、response_driver）",
                "coverage view（driver 覆盖数）",
                "conflict_index view（scenario mapping）",
                "视图 inputs 中引用的 CMB（反事实 → falsifier）",
            ],
            "outputs": [
                f"{len(consumptions)} 条 ConsumptionRecord（accepted {accepted} / draft {drafts}）",
                "新的 Scenario / Assumption",
                "approve / publish 后的 Valuation",
            ],
            "metrics": [
                {"label": "accepted", "value": accepted},
                {"label": "draft", "value": drafts},
            ],
            "details": [
                {
                    "label": "field decisions",
                    "value": [
                        "claim=accepted",
                        "evidence=accepted",
                        "confidence=rejected_and_replaced",
                        "counterfactual=accepted_as_falsifier",
                    ],
                }
            ],
        }
    )

    # Archive / checks --------------------------------------------------
    agents.append(
        {
            "id": "archive",
            "name": "归档与检查 / Archive + PGlite",
            "kind": "control",
            "mandate": "把 shared CMB、views、consumptions、actions 归档到 ontology bundle，并运行 PGlite 检查。",
            "inputs": [
                f"{len(memory.documents())} documents",
                f"{len(cmb_rows)} CMB / {len(views)} views / {len(consumptions)} consumptions",
            ],
            "outputs": [
                f"PGlite：{'PASS' if (pglite or {}).get('passed') else '未运行/失败'}",
                "objects.jsonl / links.jsonl / research_*.jsonl",
            ],
            "metrics": [
                {"label": "documents", "value": len(memory.documents())},
                {"label": "CMB", "value": len(cmb_rows)},
                {"label": "views", "value": len(views)},
                {"label": "consumptions", "value": len(consumptions)},
            ],
            "details": [
                {
                    "label": "research checks",
                    "value": (pglite or {}).get("research", {}).get("passed"),
                }
            ],
        }
    )
    return agents


def _workflow(
    agents: list[dict[str, Any]],
    cmb_rows: list[dict[str, Any]],
    verifications: list[dict[str, Any]],
    conflicts: list[dict[str, Any]],
    views: list[dict[str, Any]],
    consumptions: list[dict[str, Any]],
    promotions: list[dict[str, Any]],
    pglite: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    persona_agents = [row for row in agents if row.get("kind") == "persona"]
    verdicts = Counter(row.get("l2_verdict") for row in verifications)
    promoted = sum(1 for row in promotions if row.get("decision") == "promoted")
    source_metrics = {
        str(metric.get("label")): metric.get("value")
        for metric in (agents[0].get("metrics") or [])
    } if agents else {}
    return [
        {
            "title": "来源契约",
            "caption": "一手优先、可定位、可哈希",
            "nodes": [
                {"label": "来源计划", "value": source_metrics.get("计划", 0)},
                {"label": "Document", "value": source_metrics.get("已摄入", 0)},
            ],
        },
        {
            "title": "独立研究",
            "caption": "四个 persona 分区独立写入",
            "nodes": [
                {
                    "label": row["name"],
                    "value": next(
                        (
                            metric["value"]
                            for metric in row.get("metrics") or []
                            if metric.get("label") == "CMB"
                        ),
                        0,
                    ),
                }
                for row in persona_agents
            ],
        },
        {
            "title": "证据审计",
            "caption": "L1 / L2 / L3",
            "nodes": [
                {"label": "L1 pass", "value": sum(1 for row in verifications if row.get("l1_status") == "pass")},
                {"label": "L2 支持/部分", "value": verdicts.get("supports", 0) + verdicts.get("partially_supports", 0)},
                {"label": "矛盾", "value": verdicts.get("contradicts", 0)},
            ],
        },
        {
            "title": "冲突登记",
            "caption": "显式分歧，不取均值",
            "nodes": [
                {"label": "已登记", "value": len(conflicts)},
                {"label": "scenario-split", "value": sum(1 for row in conflicts if row.get("status") == "scenario-split")},
            ],
        },
        {
            "title": "晋升门控",
            "caption": "HITL + 核验硬门控",
            "nodes": [
                {"label": "promoted", "value": promoted},
                {"label": "rejected", "value": sum(1 for row in promotions if row.get("decision") == "rejected")},
            ],
        },
        {
            "title": "治理视图",
            "caption": "窄查询，不让估值全量重读",
            "nodes": [
                {"label": "views", "value": len(views)},
                {"label": "low_sample", "value": sum(1 for row in views if row.get("low_sample"))},
            ],
        },
        {
            "title": "估值消费",
            "caption": "条件化 + 字段级采信",
            "nodes": [
                {"label": "consumptions", "value": len(consumptions)},
                {"label": "accepted", "value": sum(1 for row in consumptions if row.get("status") == "accepted")},
            ],
        },
        {
            "title": "归档 / 检查",
            "caption": "ontology bundle + PGlite",
            "nodes": [
                {"label": "CMB", "value": len(cmb_rows)},
                {"label": "PGlite", "value": "PASS" if (pglite or {}).get("passed") else "—"},
            ],
        },
    ]


def _load_store(bundle_dir: Path | None) -> OntologyStore | None:
    if bundle_dir is None or not bundle_dir.exists():
        return None
    try:
        return OntologyStore.from_dir(bundle_dir)
    except Exception:  # noqa: BLE001 - dashboard should stay usable
        return None


def _load_pglite(
    bundle_dir: Path | None,
    company: str,
    explicit: str | Path | None,
    *,
    allow_default: bool = False,
) -> dict[str, Any] | None:
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    if bundle_dir:
        candidates.append(bundle_dir / "pglite_check.json")
    if allow_default:
        candidates.append(DATA_DIR / "ontology" / company / "pglite_check.json")
    for path in candidates:
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
    return None


def _links(
    company: str,
    bundle_dir: Path | None,
    *,
    root_dir: Path | None = None,
    valuation_dashboard: str | Path | None = None,
    ontology_dashboard: str | Path | None = None,
    replay_visual: str | Path | None = None,
    agent_trace: str | Path | None = None,
    review_dashboard: str | Path | None = None,
) -> list[dict[str, str]]:
    def _resolve(value: str | Path | None) -> Path | None:
        if value is None:
            return None
        path = Path(value)
        return path if path.is_absolute() else ROOT / path

    candidates: list[tuple[str, str, Path | None]] = [
        ("估值 cockpit", "历史估值、事件冲击、制造业运营", _resolve(valuation_dashboard)),
        ("本体浏览器", "Object / link / assumption / action explorer", _resolve(ontology_dashboard)),
        ("复盘决策链", "event → consensus → market cap → gap → trade", _resolve(replay_visual)),
        ("Agent trace", "本次全链路 Markdown 记录", _resolve(agent_trace)),
        ("复盘知识库", "事件—市场反应、逻辑链与反例", _resolve(review_dashboard)),
    ]
    # Auto-discover common outputs when the caller did not pass a path.
    if candidates[1][2] is None and bundle_dir is not None:
        candidate = bundle_dir / "ontology_dashboard.html"
        if candidate.exists():
            candidates[1] = (candidates[1][0], candidates[1][1], candidate)
    ontology_default = DATA_DIR / "ontology" / company / "ontology_dashboard.html"
    if candidates[1][2] is None and ontology_default.exists():
        candidates[1] = (candidates[1][0], candidates[1][1], ontology_default)
    if candidates[0][2] is None:
        matches = sorted(
            OUTPUT_DIR.glob(f"{company}/*/valuation_dashboard.html"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        if matches:
            candidates[0] = (candidates[0][0], candidates[0][1], matches[0])
    trace_default = ROOT / "docs" / "research" / "demo" / "agent_trace_2026-12-11.md"
    if candidates[3][2] is None and trace_default.exists():
        candidates[3] = (candidates[3][0], candidates[3][1], trace_default)
    if candidates[4][2] is None and root_dir is not None:
        review_default = Path(root_dir) / "review" / "review_dashboard.html"
        if review_default.exists():
            candidates[4] = (candidates[4][0], candidates[4][1], review_default)
    links = []
    for label, note, path in candidates:
        if path is None:
            continue
        resolved = path.resolve()
        if not resolved.exists():
            continue
        links.append({"label": label, "note": note, "href": resolved.as_uri()})
    return links


def build_data(
    company: str = "002594",
    *,
    root: str | Path | None = None,
    bundle_dir: str | Path | None = None,
    pglite_path: str | Path | None = None,
    valuation_dashboard: str | Path | None = None,
    ontology_dashboard: str | Path | None = None,
    replay_visual: str | Path | None = None,
    agent_trace: str | Path | None = None,
    review_dashboard: str | Path | None = None,
) -> dict[str, Any]:
    company = str(company).removeprefix("company:")
    memory = SovereignMemory(company, root=root)
    root_path = Path(root) if root else research_dir(company)
    bundle_path = Path(bundle_dir) if bundle_dir else DATA_DIR / "ontology" / company

    docs = {row["object_id"]: row for row in memory.documents()}
    filings = {
        row["object_id"]: row
        for row in _read_jsonl(bundle_path / "filings.jsonl")
        + _read_jsonl(DATA_DIR / "ontology" / company / "filings.jsonl")
    }
    verifications = memory.verifications()
    promotions_rows = memory.promotions()
    promotion_by_cmb = _latest_by_object(promotions_rows)
    conflicts = memory.conflicts()
    views = memory.views()
    consumptions = memory.consumptions()
    action_log = memory.action_log()
    cmb_rows = _cmb_rows(memory, docs, filings, verifications, promotion_by_cmb)
    pglite = _load_pglite(
        bundle_path,
        company,
        pglite_path,
        allow_default=bundle_dir is None,
    )
    source_plan = None
    try:
        source_plan = load_source_plan(company=company)
    except (FileNotFoundError, ValueError):
        pass

    agents = _agent_cards(
        memory,
        cmb_rows,
        verifications,
        promotions_rows,
        conflicts,
        views,
        consumptions,
        source_plan,
        pglite,
    )
    workflow = _workflow(
        agents, cmb_rows, verifications, conflicts, views, consumptions, promotions_rows, pglite
    )

    store = _load_store(bundle_path)
    assumption_ids = {
        str(row.get("resulting_assumption_id"))
        for row in consumptions
        if row.get("resulting_assumption_id")
    }
    assumptions = []
    scenarios = {}
    valuations = []
    if store is not None:
        scenarios = {
            row["object_id"]: {
                "name": row.get("name"),
                "version": row.get("scenario_version"),
                "status": row.get("status"),
            }
            for row in store.typed.get("scenario", [])
        }
        for row in store.typed.get("assumption", []):
            if row.get("object_id") not in assumption_ids:
                continue
            scenario = scenarios.get(row.get("scenario_id"), {})
            assumptions.append(
                {
                    "object_id": row.get("object_id"),
                    "metric_key": row.get("metric_key"),
                    "period": row.get("period"),
                    "value": row.get("value"),
                    "unit": row.get("unit"),
                    "scenario_id": row.get("scenario_id"),
                    "scenario_name": scenario.get("name"),
                    "scenario_version": scenario.get("version"),
                    "scenario_status": scenario.get("status"),
                }
            )
        scenario_ids = {row.get("scenario_id") for row in assumptions}
        for row in store.typed.get("valuation", []):
            if row.get("scenario_id") not in scenario_ids:
                continue
            valuations.append(
                {
                    "object_id": row.get("object_id"),
                    "scenario_id": row.get("scenario_id"),
                    "scenario_name": (scenarios.get(row.get("scenario_id")) or {}).get("name"),
                    "as_of": row.get("as_of"),
                    "price": row.get("price"),
                    "pe": row.get("pe"),
                    "pb": row.get("pb"),
                    "expected_return": row.get("expected_return"),
                    "status": row.get("status"),
                    "published_at": row.get("published_at"),
                    "supersedes_id": row.get("supersedes_id"),
                }
            )

    verdicts = Counter(row.get("l2_verdict") for row in verifications)
    roots = {
        row["cmb_id"]: int(
            (row.get("l3_signals") or {}).get("independent_source_count", 0)
        )
        for row in verifications
    }
    corroborated = sum(
        1
        for row in cmb_rows
        if (row.get("verification") or {}).get("corroboration_status")
        == "corroborated"
    )
    summary = {
        "documents": len(docs),
        "cmbs": len(cmb_rows),
        "shared_cmbs": sum(1 for row in cmb_rows if row.get("status") == "shared"),
        "evidence_rows": len(verifications),
        "l1_pass": sum(1 for row in verifications if row.get("l1_status") == "pass"),
        "l2_supports": verdicts.get("supports", 0),
        "l2_partial": verdicts.get("partially_supports", 0),
        "l2_contradictions": verdicts.get("contradicts", 0),
        "corroborated": corroborated,
        "single_source": len(cmb_rows) - corroborated,
        "promotions": len(promotions_rows),
        "promoted": sum(1 for row in promotions_rows if row.get("decision") == "promoted"),
        "conflicts": len(conflicts),
        "views": len(views),
        "consumptions": len(consumptions),
        "accepted_consumptions": sum(
            1 for row in consumptions if row.get("status") == "accepted"
        ),
        "actions": len(action_log),
        "pglite_passed": bool((pglite or {}).get("passed")),
    }

    return {
        "company": company,
        "generated_at": _now(),
        "root": str(root_path),
        "bundle": str(bundle_path),
        "summary": summary,
        "workflow": workflow,
        "agents": agents,
        "cmbs": cmb_rows,
        "verifications": verifications,
        "conflicts": conflicts,
        "views": views,
        "consumptions": consumptions,
        "assumptions": assumptions,
        "scenarios": scenarios,
        "valuations": valuations,
        "source_plan": source_plan,
        "pglite": pglite,
        "links": _links(
            company,
            bundle_path,
            root_dir=root_path,
            valuation_dashboard=valuation_dashboard,
            ontology_dashboard=ontology_dashboard,
            replay_visual=replay_visual,
            agent_trace=agent_trace,
            review_dashboard=review_dashboard,
        ),
    }


def build_dashboard(
    company: str = "002594",
    *,
    root: str | Path | None = None,
    bundle_dir: str | Path | None = None,
    out: str | Path | None = None,
    pglite_path: str | Path | None = None,
    valuation_dashboard: str | Path | None = None,
    ontology_dashboard: str | Path | None = None,
    replay_visual: str | Path | None = None,
    agent_trace: str | Path | None = None,
    review_dashboard: str | Path | None = None,
) -> dict[str, Any]:
    data = build_data(
        company,
        root=root,
        bundle_dir=bundle_dir,
        pglite_path=pglite_path,
        valuation_dashboard=valuation_dashboard,
        ontology_dashboard=ontology_dashboard,
        replay_visual=replay_visual,
        agent_trace=agent_trace,
        review_dashboard=review_dashboard,
    )
    destination = (
        Path(out)
        if out
        else Path(data["root"]) / "research_dashboard.html"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(_html(data), encoding="utf-8")
    return {
        "html": str(destination),
        "bytes": destination.stat().st_size,
        "summary": data["summary"],
        "generated_at": data["generated_at"],
    }


def _html(data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False, default=str).replace("</", "<\\/")
    page = TEMPLATE.replace("__DATA__", payload)
    try:
        from finval.report.dashboard import _embed_font_face

        page = _embed_font_face(page)
    except Exception:  # noqa: BLE001 - keep the page usable without embedding
        page = page.replace("__FONT_FACE__", "")
    return page


TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>BYD Research + Valuation Cockpit</title>
<style>
__FONT_FACE__
:root{
  --bg:#f5f7fa; --surface:#fff; --surface2:#f0f4f9; --ink:#17202b; --muted:#5d6b7c;
  --line:#dfe5ec; --accent:#1f6feb; --accent2:#0f9d76; --accent-soft:#e8f0ff;
  --warn:#9a6700; --warn-soft:#fff4d6; --bad:#b42318; --bad-soft:#fdecea;
  --good:#137a4b; --good-soft:#e7f6ee; --shadow:0 8px 24px rgba(18,32,52,.06);
}
@media (prefers-color-scheme: dark){
  :root{
    --bg:#0e141b; --surface:#151d26; --surface2:#1b2531; --ink:#e8eef6; --muted:#9aa8b8;
    --line:#283545; --accent:#7db4ff; --accent2:#5ed3ad; --accent-soft:#1a2b44;
    --warn:#f0c36a; --warn-soft:#34280e; --bad:#ff8b82; --bad-soft:#3a1715;
    --good:#66d19e; --good-soft:#123526; --shadow:none;
  }
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.55 "Dashboard CJK",-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans SC","Microsoft YaHei",sans-serif}
a{color:var(--accent);text-decoration:none}
a:hover{text-decoration:underline}
.wrap{max-width:1320px;margin:0 auto;padding:0 22px}
header{background:linear-gradient(135deg,var(--surface),var(--accent-soft));border-bottom:1px solid var(--line)}
header .wrap{padding-top:26px;padding-bottom:16px}
.eyebrow{color:var(--accent);font-size:12px;font-weight:750;letter-spacing:.12em;text-transform:uppercase}
h1{font-size:28px;line-height:1.2;margin:6px 0 6px}
h2{font-size:20px;margin:0 0 4px}
h3{font-size:15px;margin:0 0 8px}
p{margin:6px 0}
.muted{color:var(--muted)}
.small{font-size:12px}
.stats{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:10px;margin:16px 0 6px}
.stat{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:11px 12px;box-shadow:var(--shadow)}
.stat .n{font-size:22px;font-weight:780;font-variant-numeric:tabular-nums}
.stat .l{color:var(--muted);font-size:12px;margin-top:2px}
.tabs{display:flex;gap:6px;flex-wrap:wrap;margin-top:14px}
.tabs button{font:inherit;color:var(--muted);background:transparent;border:1px solid transparent;border-radius:9px;padding:7px 11px;cursor:pointer}
.tabs button.active{color:var(--accent);background:var(--surface);border-color:var(--line);box-shadow:var(--shadow)}
main{padding:20px 0 50px}
.panel{display:none}
.panel.active{display:block}
section.card{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:16px;margin:0 0 16px;box-shadow:var(--shadow)}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
.grid4{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
.badge{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--accent-soft);color:var(--accent);font-size:11px;font-weight:650}
.badge.good{background:var(--good-soft);color:var(--good)}
.badge.warn{background:var(--warn-soft);color:var(--warn)}
.badge.bad{background:var(--bad-soft);color:var(--bad)}
.badge.muted{background:var(--surface2);color:var(--muted)}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:11px;color:var(--muted);font-weight:700;white-space:nowrap;text-transform:uppercase;letter-spacing:.04em}
td.num,th.num{text-align:right;white-space:nowrap}
tr:last-child td{border-bottom:0}
tbody tr.click{cursor:pointer}
tbody tr.click:hover{background:var(--accent-soft)}
.controls{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:8px 0 12px}
input,select,button{font:inherit;color:var(--ink);background:var(--surface);border:1px solid var(--line);border-radius:9px;padding:6px 9px}
input{min-width:220px}
button{cursor:pointer}
button.primary{background:var(--accent);color:#fff;border-color:var(--accent)}
.flow{display:flex;gap:0;overflow-x:auto;padding:4px 0 12px}
.flow-stage{min-width:152px;flex:1;position:relative;padding:0 9px}
.flow-stage:not(:last-child)::after{content:"→";position:absolute;right:-2px;top:50%;transform:translateY(-50%);color:var(--muted);font-size:18px}
.flow-title{font-size:12px;font-weight:760;color:var(--accent);margin-bottom:2px}
.flow-caption{font-size:11px;color:var(--muted);min-height:30px;margin-bottom:6px}
.flow-node{background:var(--surface2);border:1px solid var(--line);border-radius:10px;padding:8px 9px;margin:6px 0}
.flow-node .lv{font-size:11px;color:var(--muted)}
.flow-node .nv{font-size:15px;font-weight:720;font-variant-numeric:tabular-nums}
.agent{display:grid;grid-template-columns:1.1fr 1fr 1fr;gap:14px}
.agent-head{grid-column:1/-1;display:flex;justify-content:space-between;gap:10px;align-items:flex-start;flex-wrap:wrap}
.agent h3{margin:0}
.agent ul{margin:6px 0 0 18px;padding:0}
.agent li{margin:4px 0}
.metrics{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
.metric{background:var(--surface2);border:1px solid var(--line);border-radius:10px;padding:7px 9px;min-width:88px}
.metric .mv{font-size:18px;font-weight:760;font-variant-numeric:tabular-nums}
.metric .ml{font-size:11px;color:var(--muted)}
.cmb-layout{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(360px,.9fr);gap:14px}
.cmb-table-wrap{overflow:auto;max-height:620px;border:1px solid var(--line);border-radius:12px}
.cmb-detail{position:sticky;top:14px;max-height:80vh;overflow:auto;background:var(--surface2);border:1px solid var(--line);border-radius:12px;padding:14px}
.kv{display:grid;grid-template-columns:110px 1fr;gap:6px 10px;margin:8px 0}
.kv dt{color:var(--muted);font-size:12px}
.kv dd{margin:0}
pre{white-space:pre-wrap;word-break:break-word;background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:10px;max-height:340px;overflow:auto;font-size:12px}
.lineage{display:grid;grid-template-columns:150px 1fr;gap:0;align-items:stretch;margin-top:8px}
.lineage-root{background:var(--accent-soft);border:1px solid var(--accent);border-radius:10px;padding:10px;font-weight:700;display:flex;align-items:center}
.lineage-list{display:grid;gap:6px;margin-left:12px;border-left:2px solid var(--accent);padding-left:12px}
.lineage-item{background:var(--surface);border:1px solid var(--line);border-radius:9px;padding:7px 9px;font-size:12px}
.note{border-left:3px solid var(--accent);background:var(--accent-soft);border-radius:0 10px 10px 0;padding:9px 12px;margin:8px 0}
.empty{color:var(--muted);padding:18px;text-align:center;border:1px dashed var(--line);border-radius:12px}
.link-card{display:flex;justify-content:space-between;gap:12px;align-items:center;border:1px solid var(--line);border-radius:12px;padding:12px;margin:8px 0;background:var(--surface2)}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px}
footer{color:var(--muted);font-size:12px;padding:10px 0 30px}
@media (max-width:1100px){.stats{grid-template-columns:repeat(3,1fr)}.agent{grid-template-columns:1fr}.cmb-layout{grid-template-columns:1fr}.cmb-detail{position:static;max-height:none}}
@media (max-width:700px){.stats{grid-template-columns:repeat(2,1fr)}.grid2,.grid3,.grid4{grid-template-columns:1fr}.wrap{padding:0 14px}}
</style>
</head>
<body>
<header><div class="wrap">
  <div class="eyebrow">BYD Research + Valuation Cockpit</div>
  <h1>研究记忆 · Agent 工作流 · 估值消费</h1>
  <p class="muted">统一只读视图：来源契约 → 独立研究 → 证据审计 → 冲突 → 晋升 → 视图 → 估值 → 归档。数据生成于 <span id="generated"></span>。</p>
  <div class="stats" id="stats"></div>
  <nav class="tabs" id="tabs">
    <button data-tab="overview" class="active">总览</button>
    <button data-tab="workflow">工作流</button>
    <button data-tab="agents">Agent 工作台</button>
    <button data-tab="cmbs">CMB</button>
    <button data-tab="verification">证据核验</button>
    <button data-tab="conflicts">冲突</button>
    <button data-tab="views">视图</button>
    <button data-tab="valuation">估值消费</button>
    <button data-tab="archive">归档 / 检查</button>
    <button data-tab="links">相关视图</button>
  </nav>
</div></header>
<main class="wrap">
  <section class="panel active" data-panel="overview">
    <div class="grid2">
      <div class="card">
        <h2>研究记忆概览</h2>
        <p class="muted small">所有数字来自 SovereignMemory、ontology bundle 与 PGlite 报告；页面不重算模型。</p>
        <div id="overview-summary"></div>
      </div>
      <div class="card">
        <h2>核验与佐证</h2>
        <div id="overview-verification"></div>
      </div>
    </div>
    <div class="card" style="margin-top:14px">
      <h2>本次运行的关键判断</h2>
      <div id="overview-notes"></div>
    </div>
  </section>

  <section class="panel" data-panel="workflow">
    <div class="card">
      <h2>全工作流示意图</h2>
      <p class="muted small">逻辑流程；实际执行由 LangGraph 编排，promotion 前暂停等待人工批准。</p>
      <div class="flow" id="flow"></div>
      <div class="note small">来源契约约束所有 persona；证据审计不判断事实真假；冲突不取均值；估值只读窄视图。</div>
    </div>
  </section>

  <section class="panel" data-panel="agents">
    <div class="card">
      <h2>Agent 工作台：输入 / 输出</h2>
      <p class="muted small">每个 Agent 的输入、输出和关键指标；persona 只写自己的主权分区。</p>
      <div id="agents"></div>
    </div>
  </section>

  <section class="panel" data-panel="cmbs">
    <div class="card">
      <h2>CMB 浏览器</h2>
      <p class="muted small">点击一行查看七字段、证据原文、L1/L2/L3 与 CITES 谱系。</p>
      <div class="controls">
        <select id="cmb-role"><option value="">全部角色</option></select>
        <select id="cmb-corroboration">
          <option value="">全部佐证状态</option>
          <option value="corroborated">corroborated</option>
          <option value="single_source">single_source</option>
        </select>
        <input id="cmb-search" placeholder="搜索 topic / claim / object_id">
        <span class="muted small" id="cmb-count"></span>
      </div>
      <div class="cmb-layout">
        <div class="cmb-table-wrap"><table><thead><tr><th>角色</th><th>topic</th><th>claim</th><th>confidence</th><th>佐证</th><th>状态</th></tr></thead><tbody id="cmb-rows"></tbody></table></div>
        <div class="cmb-detail" id="cmb-detail"><p class="muted">选择一条 CMB。</p></div>
      </div>
    </div>
  </section>

  <section class="panel" data-panel="verification">
    <div class="card">
      <h2>证据核验账本</h2>
      <div class="controls">
        <select id="ver-l1"><option value="">全部 L1</option><option value="pass">pass</option><option value="fail">fail</option></select>
        <select id="ver-l2"><option value="">全部 L2</option><option value="supports">supports</option><option value="partially_supports">partially_supports</option><option value="not_supporting">not_supporting</option><option value="contradicts">contradicts</option><option value="ambiguous">ambiguous</option></select>
        <span class="muted small" id="ver-count"></span>
      </div>
      <div style="overflow:auto;max-height:680px;border:1px solid var(--line);border-radius:12px">
        <table><thead><tr><th>CMB</th><th>来源</th><th>locator</th><th>L1</th><th>L2</th><th>L3</th><th>root</th><th>rationale</th></tr></thead><tbody id="ver-rows"></tbody></table>
      </div>
    </div>
  </section>

  <section class="panel" data-panel="conflicts">
    <div class="card">
      <h2>冲突与情景映射</h2>
      <p class="muted small">显式冲突只做 scenario-split，不取均值。</p>
      <div id="conflicts"></div>
    </div>
  </section>

  <section class="panel" data-panel="views">
    <div class="card">
      <h2>治理视图</h2>
      <p class="muted small">窄视图：coverage / conflict_index / driver_conditional；n&lt;5 标记 low_sample。</p>
      <div id="views"></div>
    </div>
  </section>

  <section class="panel" data-panel="valuation">
    <div class="card">
      <h2>估值消费链</h2>
      <p class="muted small">ConsumptionRecord → Assumption → Valuation；字段级采信，不直接采信 CMB 置信度。</p>
      <div id="valuation-summary"></div>
      <h3 style="margin-top:18px">消费记录</h3>
      <div style="overflow:auto;max-height:420px;border:1px solid var(--line);border-radius:12px">
        <table><thead><tr><th>object</th><th>status</th><th>scenario</th><th>assigned value</th><th>confidence</th><th>CMB</th><th>assumption</th></tr></thead><tbody id="consumption-rows"></tbody></table>
      </div>
      <div class="grid2" style="margin-top:14px">
        <div><h3>Assumptions</h3><div style="overflow:auto;max-height:300px;border:1px solid var(--line);border-radius:12px"><table><thead><tr><th>metric</th><th>period</th><th class="num">value</th><th>scenario</th></tr></thead><tbody id="assumption-rows"></tbody></table></div></div>
        <div><h3>Published Valuations</h3><div style="overflow:auto;max-height:300px;border:1px solid var(--line);border-radius:12px"><table><thead><tr><th>object</th><th>scenario</th><th class="num">price</th><th class="num">P/E</th><th>status</th></tr></thead><tbody id="valuation-rows"></tbody></table></div></div>
      </div>
    </div>
  </section>

  <section class="panel" data-panel="archive">
    <div class="card">
      <h2>归档与 PGlite 检查</h2>
      <div id="archive"></div>
      <h3 style="margin-top:16px">Research checks</h3>
      <div style="overflow:auto;max-height:420px;border:1px solid var(--line);border-radius:12px">
        <table><thead><tr><th>检查</th><th>结果</th><th>expected</th><th>actual</th></tr></thead><tbody id="check-rows"></tbody></table>
      </div>
    </div>
  </section>

  <section class="panel" data-panel="links">
    <div class="card">
      <h2>相关视图</h2>
      <p class="muted small">保留现有专门页面；本 cockpit 负责研究记忆与 Agent 工作流。</p>
      <div id="links"></div>
    </div>
  </section>
</main>
<footer class="wrap">只读页面 · 数据源：SovereignMemory / ontology bundle / PGlite · 不是投资建议</footer>
<script>
const DATA = __DATA__;
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = (v, d=2) => (v === null || v === undefined || v === '' || Number.isNaN(Number(v))) ? '—' : Number(v).toLocaleString('zh-CN', {maximumFractionDigits:d});
const pct = (v) => (v === null || v === undefined) ? '—' : (Number(v)*100).toFixed(2)+'%';
const loc = (l) => !l ? '—' : (l.page ? 'p.'+l.page : (l.paragraph ? '¶'+l.paragraph : JSON.stringify(l)));
const verdictBadge = (v) => {
  const cls = v === 'supports' ? 'good' : (v === 'contradicts' ? 'bad' : (v === 'partially_supports' ? 'warn' : 'muted'));
  return `<span class="badge ${cls}">${esc(v || '—')}</span>`;
};
const statusBadge = (v) => `<span class="badge ${v === 'shared' || v === 'accepted' || v === 'published' || v === 'PASS' ? 'good' : (v === 'rejected' || v === 'failed' || v === 'FAIL' ? 'bad' : 'muted')}">${esc(v || '—')}</span>`;

function renderStats(){
  const s = DATA.summary;
  const items = [
    ['documents','来源文档',s.documents], ['cmbs','CMB',s.cmbs], ['shared','shared',s.shared_cmbs],
    ['evidence','证据行',s.evidence_rows], ['corroborated','corroborated',s.corroborated],
    ['promoted','promoted',s.promoted], ['views','views',s.views], ['consumptions','消费记录',s.consumptions]
  ];
  document.getElementById('stats').innerHTML = items.map(([k,l,v]) => `<div class="stat"><div class="n">${fmt(v,0)}</div><div class="l">${l}</div></div>`).join('');
  document.getElementById('generated').textContent = DATA.generated_at.slice(0,10);
}
function renderOverview(){
  const s = DATA.summary;
  document.getElementById('overview-summary').innerHTML = `
    <div class="kv">
      <dt>公司</dt><dd>${esc(DATA.company)}</dd>
      <dt>研究根</dt><dd class="mono">${esc(DATA.root)}</dd>
      <dt>Ontology</dt><dd class="mono">${esc(DATA.bundle)}</dd>
      <dt>CMB</dt><dd>${s.cmbs} 条，shared ${s.shared_cmbs} 条</dd>
      <dt>佐证</dt><dd>${s.corroborated} corroborated / ${s.single_source} single_source</dd>
      <dt>动作</dt><dd>${s.actions} 条</dd>
      <dt>PGlite</dt><dd>${statusBadge(s.pglite_passed ? 'PASS' : '—')}</dd>
    </div>`;
  document.getElementById('overview-verification').innerHTML = `
    <div class="kv">
      <dt>L1</dt><dd>${s.l1_pass}/${s.evidence_rows} 通过</dd>
      <dt>L2</dt><dd>${s.l2_supports} supports · ${s.l2_partial} partially_supports</dd>
      <dt>矛盾</dt><dd>${s.l2_contradictions}</dd>
      <dt>冲突</dt><dd>${s.conflicts}</dd>
      <dt>视图</dt><dd>${s.views}</dd>
      <dt>消费</dt><dd>${s.accepted_consumptions} accepted / ${s.consumptions} total</dd>
    </div>`;
  const notes = [];
  notes.push(`<div class="note"><strong>分工：</strong>四个 persona 独立产出 CMB；evidence auditor 只核验，不产出研究结论。</div>`);
  notes.push(`<div class="note"><strong>晋升：</strong>hard gate 检查 L1/L2/独立根；人工批准只越过社交阈值。</div>`);
  notes.push(`<div class="note"><strong>估值：</strong>只读 driver_conditional / coverage / conflict_index；不读全量 CMB。</div>`);
  document.getElementById('overview-notes').innerHTML = notes.join('');
}
function renderWorkflow(){
  document.getElementById('flow').innerHTML = DATA.workflow.map(stage => `
    <div class="flow-stage">
      <div class="flow-title">${esc(stage.title)}</div>
      <div class="flow-caption">${esc(stage.caption)}</div>
      ${(stage.nodes || []).map(n => `<div class="flow-node"><div class="lv">${esc(n.label)}</div><div class="nv">${esc(n.value)}</div></div>`).join('')}
    </div>`).join('');
}
function renderAgents(){
  document.getElementById('agents').innerHTML = DATA.agents.map(a => `
    <section class="agent card" style="margin:0 0 14px">
      <div class="agent-head">
        <div><h3>${esc(a.name)}</h3><p class="muted small">${esc(a.mandate)}</p></div>
        <span class="badge ${a.kind === 'persona' ? '' : (a.kind === 'valuation' ? 'warn' : 'muted')}">${esc(a.kind)}</span>
      </div>
      <div><h4>输入</h4><ul>${(a.inputs || []).map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>
      <div><h4>输出</h4><ul>${(a.outputs || []).map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>
      <div><h4>指标</h4><div class="metrics">${(a.metrics || []).map(m => `<div class="metric"><div class="mv">${esc(m.value)}</div><div class="ml">${esc(m.label)}</div></div>`).join('')}</div>
        ${(a.details || []).map(d => `<p class="small muted"><strong>${esc(d.label)}:</strong> ${esc(JSON.stringify(d.value))}</p>`).join('')}</div>
    </section>`).join('');
}
function cmbFiltered(){
  const role = document.getElementById('cmb-role').value;
  const corr = document.getElementById('cmb-corroboration').value;
  const q = document.getElementById('cmb-search').value.trim().toLowerCase();
  return DATA.cmbs.filter(c => {
    const status = (c.verification || {}).corroboration_status || 'none';
    if (role && c.producer_slug !== role) return false;
    if (corr && status !== corr) return false;
    if (q && !(`${c.topic} ${c.claim} ${c.object_id}`.toLowerCase().includes(q))) return false;
    return true;
  });
}
function renderCMBs(){
  const roleSel = document.getElementById('cmb-role');
  if (roleSel.options.length === 1) {
    [...new Set(DATA.cmbs.map(c => c.producer_slug))].forEach(slug => {
      const name = (DATA.cmbs.find(c => c.producer_slug === slug) || {}).producer_role || slug;
      roleSel.insertAdjacentHTML('beforeend', `<option value="${esc(slug)}">${esc(name)}</option>`);
    });
  }
  const rows = cmbFiltered();
  document.getElementById('cmb-count').textContent = `${rows.length} / ${DATA.cmbs.length} 条`;
  document.getElementById('cmb-rows').innerHTML = rows.map(c => {
    const corr = (c.verification || {}).corroboration_status || 'none';
    return `<tr class="click" data-id="${esc(c.object_id)}">
      <td>${esc(c.producer_role)}</td><td>${esc(c.topic)}</td><td>${esc(c.claim)}</td>
      <td>${esc(c.confidence)}</td><td>${statusBadge(corr)}</td><td>${statusBadge(c.status)}</td></tr>`;
  }).join('') || `<tr><td colspan="6" class="muted">无匹配 CMB</td></tr>`;
  document.querySelectorAll('#cmb-rows tr[data-id]').forEach(tr => tr.onclick = () => showCMB(tr.dataset.id));
  if (rows.length) showCMB(rows[0].object_id);
}
function showCMB(id){
  const c = DATA.cmbs.find(x => x.object_id === id);
  if (!c) return;
  const v = c.verification || {};
  const evidence = (c.evidence || []).map(e => `
    <div class="lineage-item">
      <strong>${esc(e.source_id)}</strong> <span class="muted">@ ${esc(loc(e.locator))}</span>
      ${verdictBadge(e.l2_verdict)} <span class="badge muted">${esc(e.l3_class || '—')}</span>
      <div class="muted small">${esc(e.publisher || '')} ${e.independence ? '· '+esc(e.independence) : ''}</div>
      <div style="margin-top:4px">“${esc(e.quote)}”</div>
      <div class="small muted">L1 ${esc(e.l1_status || '—')} · L3 root ${esc(e.l3_root_source_id || '—')}</div>
    </div>`).join('');
  document.getElementById('cmb-detail').innerHTML = `
    <h3>${esc(c.topic)}</h3>
    <p class="muted small mono">${esc(c.object_id)}</p>
    <div class="metrics">
      <div class="metric"><div class="mv">${esc(c.confidence)}</div><div class="ml">confidence</div></div>
      <div class="metric"><div class="mv">${fmt(v.independent_source_count,0)}</div><div class="ml">独立根</div></div>
      <div class="metric"><div class="mv">${esc(v.corroboration_status || '—')}</div><div class="ml">佐证</div></div>
      <div class="metric"><div class="mv">${fmt(c.importance_score,2)}</div><div class="ml">importance</div></div>
    </div>
    <dl class="kv">
      <dt>claim</dt><dd>${esc(c.claim)}</dd>
      <dt>类型</dt><dd>${esc(c.claim_type)} · ${esc(c.producer_role)} / ${esc(c.producer_perspective || '')}</dd>
      <dt>置信依据</dt><dd>${esc(c.confidence_basis)}</dd>
      <dt>时间窗</dt><dd>${esc(JSON.stringify(c.applicable_time_window))}</dd>
      <dt>反事实</dt><dd>${esc(JSON.stringify(c.counterfactual_conditions))}</dd>
      <dt>lineage</dt><dd class="mono">${esc(JSON.stringify(c.lineage))}</dd>
      <dt>晋升</dt><dd>${statusBadge(c.status)} · primary ${fmt((c.promotion||{}).primary_sources,0)} · access ${fmt((c.promotion||{}).access_count,0)}</dd>
    </dl>
    <h4>CITES 谱系</h4>
    <div class="lineage">
      <div class="lineage-root">CMB<br><span class="small">${esc(c.topic)}</span></div>
      <div class="lineage-list">${evidence || '<div class="muted">无证据</div>'}</div>
    </div>`;
}
function renderVerification(){
  const l1 = document.getElementById('ver-l1').value;
  const l2 = document.getElementById('ver-l2').value;
  const rows = DATA.verifications.filter(r => (!l1 || r.l1_status === l1) && (!l2 || r.l2_verdict === l2));
  document.getElementById('ver-count').textContent = `${rows.length} / ${DATA.verifications.length} 条`;
  const cmbMap = Object.fromEntries(DATA.cmbs.map(c => [c.object_id, c]));
  document.getElementById('ver-rows').innerHTML = rows.map(r => {
    const c = cmbMap[r.cmb_id] || {};
    return `<tr><td>${esc(c.topic || r.cmb_id)}</td><td class="mono">${esc(r.source_id)}</td><td>${esc(loc(r.locator))}</td>
      <td>${statusBadge(r.l1_status)}</td><td>${verdictBadge(r.l2_verdict)}</td><td><span class="badge muted">${esc(r.l3_class || '—')}</span></td>
      <td class="mono">${esc(r.l3_root_source_id || '—')}</td><td class="small muted">${esc(r.l2_rationale || '')}</td></tr>`;
  }).join('') || `<tr><td colspan="8" class="muted">无匹配记录</td></tr>`;
}
function renderConflicts(){
  const el = document.getElementById('conflicts');
  if (!DATA.conflicts.length) {
    el.innerHTML = `<div class="empty">当前研究集没有登记冲突。<br><span class="small">真实种子 topic 彼此不同；同 topic 分歧才会进入 conflict registrar。</span></div>`;
    return;
  }
  el.innerHTML = DATA.conflicts.map(c => `
    <section class="card" style="margin:0 0 12px">
      <h3>${esc(c.topic)} <span class="badge ${c.status==='scenario-split'?'warn':'muted'}">${esc(c.status)}</span></h3>
      <p class="muted small">${esc(c.dimension)} · materiality ${esc(c.materiality)} · ${esc(c.object_id)}</p>
      <p>${esc(c.rationale || '')}</p>
      <div class="kv"><dt>parties</dt><dd class="mono">${esc(JSON.stringify(c.party_object_ids))}</dd>
      <dt>scenario mapping</dt><dd class="mono">${esc(JSON.stringify(c.scenario_mapping || {}))}</dd></div>
    </section>`).join('');
}
function renderViews(){
  document.getElementById('views').innerHTML = DATA.views.map(v => `
    <section class="card" style="margin:0 0 12px">
      <h3>${esc(v.view_type)} <span class="badge muted">${esc(v.view_key)}</span> ${v.low_sample ? '<span class="badge warn">low_sample</span>' : ''}</h3>
      <p class="muted small">${esc(v.object_id)} · sample_size ${fmt(v.sample_size,0)} · as_of ${esc(v.as_of)}</p>
      <p class="small"><strong>inputs:</strong> <span class="mono">${esc(JSON.stringify(v.inputs || []))}</span></p>
      <pre>${esc(JSON.stringify(v.payload || {}, null, 2))}</pre>
    </section>`).join('') || '<div class="empty">暂无视图</div>';
}
function renderValuation(){
  const s = DATA.summary;
  document.getElementById('valuation-summary').innerHTML = `
    <div class="metrics">
      <div class="metric"><div class="mv">${s.consumptions}</div><div class="ml">消费记录</div></div>
      <div class="metric"><div class="mv">${s.accepted_consumptions}</div><div class="ml">accepted</div></div>
      <div class="metric"><div class="mv">${DATA.assumptions.length}</div><div class="ml">assumptions</div></div>
      <div class="metric"><div class="mv">${DATA.valuations.length}</div><div class="ml">valuations</div></div>
    </div>`;
  document.getElementById('consumption-rows').innerHTML = DATA.consumptions.map(c => {
    const d = c.field_decisions || {};
    return `<tr><td class="mono small">${esc(c.object_id)}</td><td>${statusBadge(c.status)}</td><td>${esc(d.scenario)}</td>
      <td class="num">${fmt(d.assigned_value,4)}</td><td>${esc(d.assigned_confidence)}</td>
      <td class="mono small">${esc(c.cmb_id || '—')}</td><td class="mono small">${esc(c.resulting_assumption_id || '—')}</td></tr>`;
  }).join('') || `<tr><td colspan="7" class="muted">暂无消费记录</td></tr>`;
  document.getElementById('assumption-rows').innerHTML = DATA.assumptions.map(a => `
    <tr><td class="mono">${esc(a.metric_key)}</td><td>${esc(a.period)}</td><td class="num">${fmt(a.value,4)} ${esc(a.unit)}</td>
    <td>${esc(a.scenario_name)} v${esc(a.scenario_version)}</td></tr>`).join('') || `<tr><td colspan="4" class="muted">暂无</td></tr>`;
  document.getElementById('valuation-rows').innerHTML = DATA.valuations.map(v => `
    <tr><td class="mono small">${esc(v.object_id)}</td><td>${esc(v.scenario_name)}</td><td class="num">${fmt(v.price,2)}</td>
    <td class="num">${fmt(v.pe,2)}</td><td>${statusBadge(v.status)}</td></tr>`).join('') || `<tr><td colspan="5" class="muted">暂无</td></tr>`;
}
function renderArchive(){
  const s = DATA.summary;
  const p = DATA.pglite || {};
  document.getElementById('archive').innerHTML = `
    <div class="metrics">
      <div class="metric"><div class="mv">${s.documents}</div><div class="ml">documents</div></div>
      <div class="metric"><div class="mv">${s.cmbs}</div><div class="ml">CMB</div></div>
      <div class="metric"><div class="mv">${s.views}</div><div class="ml">views</div></div>
      <div class="metric"><div class="mv">${s.consumptions}</div><div class="ml">consumptions</div></div>
      <div class="metric"><div class="mv">${s.actions}</div><div class="ml">actions</div></div>
      <div class="metric"><div class="mv">${p.passed ? 'PASS' : '—'}</div><div class="ml">PGlite</div></div>
    </div>
    <div class="kv" style="margin-top:12px">
      <dt>研究根</dt><dd class="mono">${esc(DATA.root)}</dd>
      <dt>Bundle</dt><dd class="mono">${esc(DATA.bundle)}</dd>
      <dt>PGlite 计数</dt><dd>${esc(JSON.stringify((p.research || {}).counts || {}))}</dd>
    </div>`;
  const checks = ((p.research || {}).checks || []);
  document.getElementById('check-rows').innerHTML = checks.map(c => `
    <tr><td class="mono">${esc(c.name)}</td><td>${statusBadge(c.passed ? 'PASS' : (c.known_gap ? 'GAP' : 'FAIL'))}</td>
    <td class="num">${esc(JSON.stringify(c.expected))}</td><td class="num">${esc(JSON.stringify(c.actual))}</td></tr>`).join('')
    || `<tr><td colspan="4" class="muted">未找到 PGlite research 检查</td></tr>`;
}
function renderLinks(){
  document.getElementById('links').innerHTML = DATA.links.map(l => `
    <div class="link-card"><div><strong>${esc(l.label)}</strong><div class="muted small">${esc(l.note)}</div></div><a class="badge" href="${esc(l.href)}" target="_blank" rel="noopener">打开</a></div>`).join('')
    || '<div class="empty">没有可链接的现有视图。生成 dashboard/ontology-dashboard 后重新运行本页。</div>';
}
function switchTab(name, updateHash = true){
  document.querySelectorAll('.tabs button').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
  document.querySelectorAll('.panel').forEach(p => p.classList.toggle('active', p.dataset.panel === name));
  if (name === 'cmbs') renderCMBs();
  if (name === 'verification') renderVerification();
  if (updateHash && location.hash !== '#' + name) {
    try { history.replaceState(null, '', '#' + name); } catch (e) {}
  }
}
document.getElementById('tabs').addEventListener('click', e => {
  const btn = e.target.closest('button[data-tab]');
  if (btn) switchTab(btn.dataset.tab);
});
['cmb-role','cmb-corroboration'].forEach(id => document.getElementById(id).addEventListener('change', renderCMBs));
document.getElementById('cmb-search').addEventListener('input', renderCMBs);
['ver-l1','ver-l2'].forEach(id => document.getElementById(id).addEventListener('change', renderVerification));
renderStats(); renderOverview(); renderWorkflow(); renderAgents(); renderCMBs(); renderVerification(); renderConflicts(); renderViews(); renderValuation(); renderArchive(); renderLinks();
const initialTab = location.hash.slice(1);
if (initialTab && document.querySelector(`.panel[data-panel="${initialTab}"]`)) {
  switchTab(initialTab, false);
}
window.addEventListener('hashchange', () => {
  const name = location.hash.slice(1) || 'overview';
  if (document.querySelector(`.panel[data-panel="${name}"]`)) switchTab(name, false);
});
</script>
</body>
</html>
"""


__all__ = ["build_data", "build_dashboard"]
