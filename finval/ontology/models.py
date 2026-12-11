"""Ontology vocabulary for the BYD valuation + event MVP and research layer.

These constants are the code-level mirror of
``docs/ontology/BYD_valuation_event_mvp.md`` and ``docs/research/``.  The MVP
has ten core object types plus four replay types and seven research-memory
types, twenty-seven link types, four core actions, eight research actions and
eight functions; the replay action ledger adds three archive-time actions.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


OBJECT_TYPES: dict[str, dict[str, Any]] = {
    "Company": {"id_prefix": "company", "description": "集团或上市主体"},
    "Security": {"id_prefix": "security", "description": "A/H 上市证券"},
    "Segment": {"id_prefix": "segment", "description": "报告分部"},
    "Filing": {"id_prefix": "filing", "description": "公告/定期报告"},
    "Fact": {"id_prefix": "fact", "description": "带引证的最小事实"},
    "Metric": {"id_prefix": "metric", "description": "估值/事件指标"},
    "Event": {"id_prefix": "event", "description": "财报/指引/政策/利率/公司事件"},
    "Scenario": {"id_prefix": "scenario", "description": "估值情景"},
    "Assumption": {"id_prefix": "assumption", "description": "情景假设"},
    "Valuation": {"id_prefix": "valuation", "description": "估值快照"},
    # Replay extension: point-in-time research and paper-trading records.
    "FrameworkSnapshot": {"id_prefix": "framework", "description": "某时点的估值框架快照"},
    "ConsensusSnapshot": {"id_prefix": "consensus", "description": "某时点市值隐含共识快照"},
    "EventAssessment": {"id_prefix": "assessment", "description": "事件冲击与共识反应判断"},
    "TradeRecord": {"id_prefix": "trade", "description": "纸面交易记录"},
    # Research memory layer: sovereign research outputs and governance.
    "Document": {"id_prefix": "doc", "description": "研究来源文档（非公告语料）"},
    "CognitiveBlock": {"id_prefix": "cmb", "description": "认知记忆块"},
    "ResearchRole": {"id_prefix": "role", "description": "研究角色/persona 定义"},
    "ResearchSession": {"id_prefix": "research", "description": "一次独立研究的结构化过程记录"},
    "Conflict": {"id_prefix": "conflict", "description": "研究结论冲突节点"},
    "ConsumptionRecord": {"id_prefix": "consume", "description": "估值消费研究结论的字段级采信记录"},
    "ResearchView": {"id_prefix": "view", "description": "治理层预计算研究视图"},
}

LINK_TYPES: dict[str, str] = {
    "HAS_SECURITY": "Company -> Security",
    "HAS_SEGMENT": "Company -> Segment",
    "SOURCED_FROM": "Fact -> Filing",
    "DERIVED_FROM": "Metric / FrameworkSnapshot / ConsensusSnapshot -> Fact / Metric",
    "AFFECTS": "Event -> Company / Segment / Security",
    "HAS_IMPACT": "Event -> Metric",
    "ASSUMES": "Scenario -> Assumption",
    "TARGETS": "Assumption -> Metric / Segment",
    "USES": "Valuation -> Scenario / Metric / Security",
    "AS_OF": "Valuation -> effective date (temporal property/link)",
    # Replay extension links.
    "FRAMEWORK_OF": "FrameworkSnapshot -> Company",
    "CONSENSUS_OF": "ConsensusSnapshot -> FrameworkSnapshot",
    "ASSESSES": "EventAssessment -> Event",
    "USES_CONSENSUS": "EventAssessment -> ConsensusSnapshot",
    "EXECUTES": "TradeRecord -> EventAssessment",
    "TRADES_SECURITY": "TradeRecord -> Security",
    "EVIDENCED_BY": "Event -> Filing",
    "CONSENSUS_FOR": "ConsensusSnapshot -> Security",
    # Research memory extension links.
    "CITES": "CognitiveBlock -> Filing / Document",
    "ABOUT": "CognitiveBlock -> Company / Segment / Event / Metric",
    "PRODUCED_BY": "CognitiveBlock -> ResearchSession",
    "CONFLICT_PARTY": "Conflict -> CognitiveBlock",
    "CONFLICT_OVER": "Conflict -> Company / Segment / Event / Metric",
    "BASIS_OF": "ConsumptionRecord -> Assumption / CognitiveBlock / ResearchView",
    "INFORMED_BY": "Assumption -> ConsumptionRecord / CognitiveBlock",
    "VIEW_USES": "ResearchView -> CognitiveBlock / Fact / Metric / Event",
    "INVALIDATES": "Document / CognitiveBlock -> CognitiveBlock / ResearchView",
}

# Endpoint type constraints used by the migration validator and the database
# trigger.  AS_OF is intentionally non-materialized (see Valuation.as_of).
LINK_ENDPOINTS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "HAS_SECURITY": (frozenset({"Company"}), frozenset({"Security"})),
    "HAS_SEGMENT": (frozenset({"Company"}), frozenset({"Segment"})),
    "SOURCED_FROM": (frozenset({"Fact"}), frozenset({"Filing"})),
    "DERIVED_FROM": (
        frozenset({"Metric", "FrameworkSnapshot", "ConsensusSnapshot"}),
        frozenset({"Fact", "Metric"}),
    ),
    "AFFECTS": (frozenset({"Event"}), frozenset({"Company", "Segment", "Security"})),
    "HAS_IMPACT": (frozenset({"Event"}), frozenset({"Metric"})),
    "ASSUMES": (frozenset({"Scenario"}), frozenset({"Assumption"})),
    "TARGETS": (frozenset({"Assumption"}), frozenset({"Metric", "Segment"})),
    "USES": (
        frozenset({"Valuation"}),
        frozenset({"Scenario", "Metric", "Security"}),
    ),
    "AS_OF": (frozenset({"Valuation"}), frozenset()),
    "FRAMEWORK_OF": (frozenset({"FrameworkSnapshot"}), frozenset({"Company"})),
    "CONSENSUS_OF": (frozenset({"ConsensusSnapshot"}), frozenset({"FrameworkSnapshot"})),
    "ASSESSES": (frozenset({"EventAssessment"}), frozenset({"Event"})),
    "USES_CONSENSUS": (frozenset({"EventAssessment"}), frozenset({"ConsensusSnapshot"})),
    "EXECUTES": (frozenset({"TradeRecord"}), frozenset({"EventAssessment"})),
    "TRADES_SECURITY": (frozenset({"TradeRecord"}), frozenset({"Security"})),
    "EVIDENCED_BY": (frozenset({"Event"}), frozenset({"Filing"})),
    "CONSENSUS_FOR": (frozenset({"ConsensusSnapshot"}), frozenset({"Security"})),
    # Research memory extension links.
    "CITES": (frozenset({"CognitiveBlock"}), frozenset({"Filing", "Document"})),
    "ABOUT": (
        frozenset({"CognitiveBlock"}),
        frozenset({"Company", "Segment", "Event", "Metric"}),
    ),
    "PRODUCED_BY": (frozenset({"CognitiveBlock"}), frozenset({"ResearchSession"})),
    "CONFLICT_PARTY": (frozenset({"Conflict"}), frozenset({"CognitiveBlock"})),
    "CONFLICT_OVER": (
        frozenset({"Conflict"}),
        frozenset({"Company", "Segment", "Event", "Metric"}),
    ),
    "BASIS_OF": (
        frozenset({"ConsumptionRecord"}),
        frozenset({"Assumption", "CognitiveBlock", "ResearchView"}),
    ),
    "INFORMED_BY": (
        frozenset({"Assumption"}),
        frozenset({"ConsumptionRecord", "CognitiveBlock"}),
    ),
    "VIEW_USES": (
        frozenset({"ResearchView"}),
        frozenset({"CognitiveBlock", "Fact", "Metric", "Event"}),
    ),
    "INVALIDATES": (
        frozenset({"Document", "CognitiveBlock"}),
        frozenset({"CognitiveBlock", "ResearchView"}),
    ),
}

ACTION_TYPES: dict[str, dict[str, Any]] = {
    "UpdateAssumption": {
        "description": "修改单个情景假设，生成新的 draft 版本",
        "role": "analyst",
        "writes": ["Assumption", "Scenario"],
    },
    "UpdateAssumptions": {
        "description": "批量修改情景假设，一次生成一个新的 draft 版本",
        "role": "analyst",
        "writes": ["Assumption", "Scenario"],
    },
    "ApproveScenario": {
        "description": "批准情景版本，冻结假设",
        "role": "approver",
        "writes": ["Scenario"],
    },
    "PublishValuation": {
        "description": "发布不可变估值快照",
        "role": "approver",
        "writes": ["Valuation"],
    },
}

FUNCTION_TYPES: dict[str, dict[str, Any]] = {
    "ttm": {"description": "FY + 本期累计 - 上年同期累计"},
    "valuation": {"description": "证券 + 情景 + as-of 的倍数/价值"},
    "event_impact": {"description": "事件 1/5/20 日收益、P/E 跳变、市值桥"},
    "scenario_rollforward": {"description": "情景驱动三表/估值联动"},
    "lineage": {"description": "对象依赖图：指标 -> 事实 -> 文件"},
    "as_of": {"description": "按 known_at 返回对象快照"},
    "cmb_lineage": {"description": "认知块 -> 证据/文档的依赖图"},
    "research_as_of": {"description": "按 known_at 返回研究层对象快照"},
}

RESEARCH_ACTION_TYPES: dict[str, dict[str, Any]] = {
    "RecordCMB": {
        "description": "记录一条认知记忆块",
        "role": "researcher",
        "writes": ["CognitiveBlock"],
    },
    "VerifyEvidence": {
        "description": "核验引文的存在性/支持性/独立性",
        "role": "auditor",
        "writes": ["CognitiveBlock"],
    },
    "RegisterConflict": {
        "description": "登记研究结论冲突",
        "role": "curator",
        "writes": ["Conflict"],
    },
    "PromoteCMB": {
        "description": "晋升认知块到共享/批准层",
        "role": "approver",
        "writes": ["CognitiveBlock"],
    },
    "DemoteCMB": {
        "description": "降级或撤回认知块",
        "role": "approver",
        "writes": ["CognitiveBlock"],
    },
    "ConsumeCMB": {
        "description": "记录估值对研究结论的字段级采信",
        "role": "valuation_agent",
        "writes": ["ConsumptionRecord"],
    },
    "DeriveAssumption": {
        "description": "从研究视图推导估值假设",
        "role": "valuation_agent",
        "writes": ["Assumption"],
    },
    "ApproveAssumption": {
        "description": "批准研究推导的估值假设",
        "role": "approver",
        "writes": ["Assumption"],
    },
}

ASSERTION_TYPES = {"observed", "derived", "estimated", "not_disclosed"}
EVENT_TYPES = {
    "earnings",
    "guidance",
    "monthly",
    "policy",
    "rate",
    "corporate",
    # Research-layer historical event types.
    "product",
    "capacity",
    "financing",
    "governance",
    "partnership",
    "crisis",
    "market_entry",
}
SCENARIO_STATUSES = {"draft", "submitted", "approved", "published", "superseded"}
VALUATION_STATUSES = {"draft", "published", "superseded"}
EVENT_STATUSES = {"draft", "confirmed", "archived"}

DOCUMENT_STATUSES = {"active", "retracted"}
DOCUMENT_SOURCE_TYPES = {
    "annual_report",
    "prospectus",
    "announcement",
    "website",
    "interview",
    "media",
    "industry_report",
    "book",
    "patent",
    "market_data",
}
SOURCE_INDEPENDENCE_CLASSES = {
    "company_primary",
    "regulator_primary",
    "independent_media",
    "sell_side",
    "derivative",
}
EVIDENCE_VERIFICATION_LEVELS = {"L1", "L2", "L3"}

RESEARCH_ROLE_STATUSES = {"draft", "active", "retired"}
RESEARCH_SESSION_STATUSES = {"draft", "completed", "reviewed"}
CLAIM_TYPES = {"observation", "causal", "strategic", "risk", "constraint"}
CMB_STATUSES = {
    "private",
    "candidate",
    "shared",
    "approved",
    "disputed",
    "superseded",
    "retracted",
}
CMB_PROMOTION_TIERS = {"private", "candidate", "shared", "approved"}
CONFLICT_DIMENSIONS = {
    "factual",
    "causal",
    "magnitude",
    "timing",
    "confidence",
    "scope",
}
CONFLICT_STATUSES = {
    "open",
    "evidence-needed",
    "scenario-split",
    "resolved",
    "unresolvable",
}
CONFLICT_MATERIALITIES = {"high", "medium", "low"}
CONSUMPTION_STATUSES = {"draft", "accepted", "overridden", "rejected"}
RESEARCH_VIEW_STATUSES = {"fresh", "stale", "invalidated"}
RESEARCH_VIEW_TYPES = {
    "driver_conditional",
    "event_response",
    "conflict_index",
    "coverage",
    "assumption_prior",
}


@dataclass(frozen=True)
class OntologyObject:
    object_id: str
    object_type: str
    display_name: str
    properties: dict[str, Any] = field(default_factory=dict)
    valid_from: str | None = None
    valid_to: str | None = None
    known_at: str | None = None


@dataclass(frozen=True)
class Link:
    from_object_id: str
    link_type: str
    to_object_id: str
    valid_from: str | None = None
    valid_to: str | None = None
    known_at: str | None = None
    properties: dict[str, Any] = field(default_factory=dict)
