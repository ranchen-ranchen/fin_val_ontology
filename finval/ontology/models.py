"""Ontology vocabulary for the BYD valuation + event MVP.

These constants are the code-level mirror of
``docs/ontology/BYD_valuation_event_mvp.md``.  They are intentionally small:
the MVP has ten object types, ten link types, three actions and six functions.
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
}

LINK_TYPES: dict[str, str] = {
    "HAS_SECURITY": "Company -> Security",
    "HAS_SEGMENT": "Company -> Segment",
    "SOURCED_FROM": "Fact -> Filing",
    "DERIVED_FROM": "Metric -> Fact / Metric",
    "AFFECTS": "Event -> Company / Segment / Security",
    "HAS_IMPACT": "Event -> Metric",
    "ASSUMES": "Scenario -> Assumption",
    "TARGETS": "Assumption -> Metric / Segment",
    "USES": "Valuation -> Scenario / Metric / Security",
    "AS_OF": "Valuation -> effective date (temporal property/link)",
}

# Endpoint type constraints used by the migration validator and the database
# trigger.  AS_OF is intentionally non-materialized (see Valuation.as_of).
LINK_ENDPOINTS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "HAS_SECURITY": (frozenset({"Company"}), frozenset({"Security"})),
    "HAS_SEGMENT": (frozenset({"Company"}), frozenset({"Segment"})),
    "SOURCED_FROM": (frozenset({"Fact"}), frozenset({"Filing"})),
    "DERIVED_FROM": (frozenset({"Metric"}), frozenset({"Fact", "Metric"})),
    "AFFECTS": (frozenset({"Event"}), frozenset({"Company", "Segment", "Security"})),
    "HAS_IMPACT": (frozenset({"Event"}), frozenset({"Metric"})),
    "ASSUMES": (frozenset({"Scenario"}), frozenset({"Assumption"})),
    "TARGETS": (frozenset({"Assumption"}), frozenset({"Metric", "Segment"})),
    "USES": (
        frozenset({"Valuation"}),
        frozenset({"Scenario", "Metric", "Security"}),
    ),
    "AS_OF": (frozenset({"Valuation"}), frozenset()),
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
}

ASSERTION_TYPES = {"observed", "derived", "estimated", "not_disclosed"}
EVENT_TYPES = {"earnings", "guidance", "policy", "rate", "corporate"}
SCENARIO_STATUSES = {"draft", "submitted", "approved", "published", "superseded"}
VALUATION_STATUSES = {"draft", "published", "superseded"}
EVENT_STATUSES = {"draft", "confirmed", "archived"}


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
