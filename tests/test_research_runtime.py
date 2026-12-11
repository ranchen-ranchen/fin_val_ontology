from __future__ import annotations

import json

from finval.ontology.ids import role_id
from finval.research.roles import load_roles
from finval.research.runtime import (
    LLMResearchAgent,
    ResearchRuntime,
    normalize_brief,
)
from finval.research.sources import SourceRegistry

COMPANY = "002594"
KNOWN_AT = "2026-12-10T00:00:00Z"
ROLE_FIN = role_id("financial_conservative")
ROLE_STR = role_id("strategic_expansionist")
ROLE_GOV = role_id("governance_skeptic")
ALL_ROLES = [ROLE_FIN, ROLE_STR, ROLE_GOV]


def _registry() -> SourceRegistry:
    return SourceRegistry(
        {
            f"filing:test_annual_{index}": {
                "kind": "filing",
                "independence_class": "company_primary",
                "status": "active",
            }
            for index in range(3)
        }
    )


def _source_pack() -> list[dict]:
    return [
        {
            "source_id": f"filing:test_annual_{index}",
            "locator": {"page": 100 + index},
            "quote": f"source quote {index}",
            "verification_level": "L1",
            "support": "yes",
            "independence": "independent",
        }
        for index in range(3)
    ]


def _claim(
    topic: str,
    statement: str,
    *,
    source_index: int = 0,
    driver_key: str = "driver_auto_gross_margin",
    importance: float = 0.7,
) -> dict:
    return {
        "topic": topic,
        "statement": statement,
        "source_index": source_index,
        "driver_key": driver_key,
        "confidence": "medium",
        "confidence_basis": "shared source pack",
        "counterfactual_conditions": [
            {"metric": "gross_margin", "threshold": 15, "window": "4Q"}
        ],
        "importance_score": importance,
    }


def _brief(
    roles: list[str],
    claims: dict[str, list[dict]],
    *,
    conflict_policy: str = "detect_only",
    review_access: bool = False,
) -> dict:
    return normalize_brief(
        {
            "company": COMPANY,
            "topic": "vertical integration",
            "as_of": "2026-12-10",
            "known_at": KNOWN_AT,
            "questions": ["does vertical integration lower cost?"],
            "roles": roles,
            "source_pack": _source_pack(),
            "claims": claims,
            "conflict_policy": conflict_policy,
            "review_access": review_access,
        }
    )


def _runtime(tmp_path, *, use_langgraph: bool = True) -> ResearchRuntime:
    return ResearchRuntime(
        COMPANY,
        root=tmp_path,
        source_registry=_registry(),
        use_langgraph=use_langgraph,
    )


def _big_brief() -> dict:
    topics = [f"topic-{index}" for index in range(12)]
    claims = {}
    for role in ALL_ROLES:
        claims[role] = [
            _claim(
                topic,
                f"{role} view on {topic}",
                source_index=index % 3,
            )
            for index, topic in enumerate(topics)
        ]
    return _brief(ALL_ROLES, claims, conflict_policy="detect_only")


def test_runtime_runs_36_independent_cmbs_and_pauses(tmp_path):
    runtime = _runtime(tmp_path)
    result = runtime.run(_big_brief(), run_id="run-big")
    state = result["state"]

    assert result["status"] == "awaiting_promotion"
    assert result["engine"] == "langgraph"
    assert result["next"] == ["promotion"]
    assert len(state["cmb_ids"]) == 36
    assert len(state["candidate_conflicts"]) == 36
    assert state["conflict_ids"] == []
    assert state["errors"] == []
    assert (tmp_path / "runs" / "run-big" / "langgraph.sqlite").exists()
    assert (tmp_path / "runs" / "run-big" / "state.json").exists()

    persona_counts = {
        role: len(ids) for role, ids in state["persona_results"].items()
    }
    assert persona_counts == {ROLE_FIN: 12, ROLE_STR: 12, ROLE_GOV: 12}
    assert len(runtime.memory.current_cmbs()) == 36
    producers = {
        row["producer_role_id"] for row in runtime.memory.current_cmbs()
    }
    assert producers == set(ALL_ROLES)


def test_runtime_resume_promotes_and_recovers_across_instances(tmp_path):
    runtime = _runtime(tmp_path)
    runtime.run(_big_brief(), run_id="run-big")

    # A new runtime instance must resume from the SQLite checkpoint.
    resumed = _runtime(tmp_path)
    result = resumed.resume(
        "run-big",
        approve_all=True,
        actor="approver:test",
        reason="human review",
    )
    assert result["status"] == "completed"
    assert result["engine"] == "langgraph"
    promotions = result["state"]["promotions"]
    assert len(promotions) == 36
    assert sum(1 for row in promotions if row["decision"] == "promoted") == 36

    effective = resumed.memory.effective_cmbs()
    assert len(effective) == 36
    assert all(row["status"] == "shared" for row in effective)
    shared_rows = [
        json.loads(line)
        for line in (
            tmp_path / "shared" / "cmb.jsonl"
        ).read_text(encoding="utf-8").splitlines()
    ]
    assert len(shared_rows) == 36
    assert resumed.status("run-big")["status"] == "completed"


def test_runtime_human_decisions_can_reject_one_cmb(tmp_path):
    claims = {
        ROLE_FIN: [
            _claim("topic-a", "margin mean-reverts"),
            _claim("topic-b", "capex discipline holds"),
        ]
    }
    brief = _brief([ROLE_FIN], claims)
    runtime = _runtime(tmp_path)
    run = runtime.run(brief, run_id="run-decisions")
    first, second = run["state"]["cmb_ids"]

    result = runtime.resume(
        "run-decisions",
        decisions={
            first: {"approved": True, "tier": "shared", "reason": "accepted"},
            second: {"approved": False, "tier": "shared", "reason": "weak evidence"},
        },
    )
    assert result["status"] == "completed"
    promotions = {
        row["object_id"]: row for row in result["state"]["promotions"]
    }
    assert promotions[first]["decision"] == "promoted"
    assert promotions[second]["decision"] == "rejected"
    assert runtime.memory.effective_cmb(first)["status"] == "shared"
    assert runtime.memory.effective_cmb(second)["status"] == "private"


def test_runtime_auto_registers_conflicts(tmp_path):
    claims = {
        ROLE_FIN: [_claim("topic-a", "margins mean-revert")],
        ROLE_STR: [_claim("topic-a", "scale sustains margins")],
    }
    brief = _brief([ROLE_FIN, ROLE_STR], claims, conflict_policy="auto_register")
    runtime = _runtime(tmp_path)
    result = runtime.run(brief, run_id="run-conflict")

    assert result["state"]["candidate_conflicts"]
    assert len(result["state"]["conflict_ids"]) == 1
    conflicts = runtime.memory.conflicts()
    assert len(conflicts) == 1
    assert conflicts[0]["status"] == "open"
    assert len(conflicts[0]["party_object_ids"]) == 2


def test_runtime_source_contract_error_is_isolated(tmp_path):
    brief = _brief(
        [ROLE_FIN],
        {ROLE_FIN: [_claim("topic-a", "unsupported claim", source_index=0)]},
    )
    brief["source_pack"][0]["source_id"] = "doc:not_registered"
    runtime = _runtime(tmp_path)
    result = runtime.run(brief, run_id="run-bad-source")

    assert result["status"] == "awaiting_promotion"
    assert result["state"]["cmb_ids"] == []
    assert any(
        "not registered" in str(error.get("error"))
        for error in result["state"]["errors"]
    )


def test_runtime_fallback_engine(tmp_path):
    claims = {
        ROLE_FIN: [
            _claim("topic-a", "margin mean-reverts"),
            _claim("topic-b", "capex discipline holds"),
        ]
    }
    brief = _brief([ROLE_FIN], claims)
    runtime = _runtime(tmp_path, use_langgraph=False)
    result = runtime.run(brief, run_id="run-fallback")
    assert result["engine"] == "fallback"
    assert result["status"] == "awaiting_promotion"
    assert result["next"] == ["promotion"]

    resumed = _runtime(tmp_path, use_langgraph=False)
    final = resumed.resume("run-fallback", approve_all=True)
    assert final["status"] == "completed"
    assert final["engine"] == "fallback"
    assert len(final["state"]["promotions"]) == 2


def test_runtime_status_and_list_runs(tmp_path):
    runtime = _runtime(tmp_path)
    runtime.run(_brief([ROLE_FIN], {ROLE_FIN: [_claim("a", "x")]}), run_id="run-list")
    rows = runtime.list_runs()
    assert len(rows) == 1
    assert rows[0]["run_id"] == "run-list"
    assert rows[0]["cmbs"] == 1
    assert runtime.status("run-list")["status"] == "awaiting_promotion"


class _StubMessage:
    def __init__(self, content: str) -> None:
        self.content = content


class _StubChoice:
    def __init__(self, content: str) -> None:
        self.message = _StubMessage(content)


class _StubResponse:
    def __init__(self, content: str) -> None:
        self.choices = [_StubChoice(content)]


class _StubCompletions:
    def __init__(self, content: str) -> None:
        self.content = content

    def create(self, **kwargs):
        return _StubResponse(self.content)


class _StubChat:
    def __init__(self, content: str) -> None:
        self.completions = _StubCompletions(content)


class _StubClient:
    def __init__(self, content: str) -> None:
        self.chat = _StubChat(content)


def test_llm_agent_parses_stub_output(tmp_path):
    content = json.dumps(
        [
            {
                "statement": "vertical integration lowers battery cost",
                "source_index": 0,
                "driver_key": "driver_auto_gross_margin",
                "confidence": "medium",
                "confidence_basis": "stub source",
                "counterfactual_conditions": [
                    {"metric": "gross_margin", "threshold": 15, "window": "4Q"}
                ],
                "importance_score": 0.7,
            }
        ]
    )
    role = load_roles(COMPANY)[ROLE_FIN]
    brief = _brief([ROLE_FIN], {})
    agent = LLMResearchAgent(client=_StubClient(content))
    cmbs, errors = agent.research(role, brief, brief["source_pack"])
    assert errors == []
    assert len(cmbs) == 1
    assert cmbs[0]["producer_role_id"] == ROLE_FIN
    assert cmbs[0]["claim"]["statement"] == "vertical integration lowers battery cost"
