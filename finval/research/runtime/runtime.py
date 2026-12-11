"""LangGraph research runtime with a deterministic fallback.

Phases:
    intake -> persona research -> conflict registration -> [HITL] promotion

The graph pauses before ``promotion``.  The caller resumes with explicit
per-CMB decisions.  Checkpoints live in ``runs/<run_id>/langgraph.sqlite``;
a JSON state snapshot is written for inspection and for the fallback engine.
"""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any

from finval.research.conflicts import ConflictRegistrar
from finval.research.memory import SovereignMemory
from finval.research.models import utc_now
from finval.research.promotion import PromotionGate
from finval.research.roles import find_role
from finval.research.runtime.agents import SeededPersonaAgent
from finval.research.runtime.brief import normalize_brief
from finval.research.runtime.state import ResearchState
from finval.research.validation import CMBValidationError

try:  # pragma: no cover - exercised through the installed dependency
    from langgraph.checkpoint.sqlite import SqliteSaver
    from langgraph.graph import END, START, StateGraph

    LANGGRAPH_AVAILABLE = True
except Exception:  # noqa: BLE001 - optional dependency
    SqliteSaver = None  # type: ignore[assignment]
    StateGraph = None  # type: ignore[assignment]
    START = END = None  # type: ignore[assignment]
    LANGGRAPH_AVAILABLE = False


def _safe_run_id(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value)).strip("-")
    return cleaned or f"run-{uuid.uuid4().hex[:8]}"


class ResearchRuntime:
    def __init__(
        self,
        company: str = "002594",
        *,
        root: str | Path | None = None,
        memory: SovereignMemory | None = None,
        agents: dict[str, Any] | None = None,
        source_registry: Any | None = None,
        use_langgraph: bool | None = None,
        require_verification: bool = False,
    ) -> None:
        self.memory = memory or SovereignMemory(
            company, root=root, source_registry=source_registry
        )
        self.root = Path(root) if root else self.memory.root
        self.runs_dir = self.root / "runs"
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.agents = dict(agents or {})
        self.default_agent = SeededPersonaAgent()
        self.registrar = ConflictRegistrar(self.memory)
        self.gate = PromotionGate(
            self.memory, require_verification=require_verification
        )
        self.use_langgraph = (
            LANGGRAPH_AVAILABLE
            if use_langgraph is None
            else bool(use_langgraph and LANGGRAPH_AVAILABLE)
        )

    # ------------------------------------------------------------------
    # Phase functions (also used by the fallback engine)
    # ------------------------------------------------------------------

    def _agent_for(self, role: dict[str, Any]):
        role_id_value = role.get("role_id")
        for key in (role_id_value, role.get("slug"), "*"):
            if key and key in self.agents:
                return self.agents[key]
        return self.default_agent

    def intake_phase(self, state: ResearchState) -> dict[str, Any]:
        errors = list(state.get("errors") or [])
        brief = state["brief"]
        for value in brief.get("roles") or []:
            if find_role(self.memory.roles, value) is None:
                errors.append({"phase": "intake", "error": f"unknown role: {value}"})
        return {"status": "researching", "errors": errors}

    def research_phase(self, state: ResearchState) -> dict[str, Any]:
        brief = state["brief"]
        source_pack = brief["source_pack"]
        errors = list(state.get("errors") or [])
        cmb_ids: list[str] = []
        persona_results: dict[str, list[str]] = {}
        for value in brief.get("roles") or []:
            role = find_role(self.memory.roles, value)
            if role is None:
                continue
            agent = self._agent_for(role)
            cmbs, agent_errors = agent.research(role, brief, source_pack)
            errors.extend(agent_errors)
            recorded: list[str] = []
            for cmb in cmbs:
                try:
                    row = self.memory.record_cmb(
                        cmb, actor=role["role_id"]
                    )
                    recorded.append(row["object_id"])
                except (CMBValidationError, ValueError) as exc:
                    errors.append(
                        {
                            "phase": "record_cmb",
                            "role": role["role_id"],
                            "object_id": cmb.get("object_id"),
                            "error": f"{type(exc).__name__}: {exc}",
                        }
                    )
            persona_results[role["role_id"]] = recorded
            cmb_ids.extend(recorded)
        return {
            "status": "conflicts",
            "persona_results": persona_results,
            "cmb_ids": cmb_ids,
            "errors": errors,
        }

    def conflicts_phase(self, state: ResearchState) -> dict[str, Any]:
        brief = state["brief"]
        errors = list(state.get("errors") or [])
        # Claim-level topics are the conflict grouping; the brief topic is the
        # umbrella research theme and would filter out all sub-topics.
        candidates = self.registrar.detect()
        conflict_ids: list[str] = []
        if brief.get("conflict_policy") == "auto_register":
            for candidate in candidates:
                try:
                    row = self.registrar.register(
                        topic=candidate["topic"],
                        party_object_ids=candidate["party_object_ids"],
                        actor="runtime:conflict_registrar",
                        dimension="causal",
                        materiality="medium",
                        status="open",
                        rationale="runtime-detected disagreement; review required",
                    )
                    conflict_ids.append(row["object_id"])
                except Exception as exc:  # noqa: BLE001 - keep the run moving
                    errors.append(
                        {
                            "phase": "register_conflict",
                            "topic": candidate.get("topic"),
                            "parties": candidate.get("party_object_ids"),
                            "error": f"{type(exc).__name__}: {exc}",
                        }
                    )
        if brief.get("review_access"):
            for cmb_id in state.get("cmb_ids") or []:
                cmb = self.memory.get_cmb(cmb_id)
                if not cmb:
                    continue
                producer = cmb.get("producer_role_id")
                for value in brief.get("roles") or []:
                    role = find_role(self.memory.roles, value)
                    if role and role["role_id"] != producer:
                        self.memory.record_access(
                            role["role_id"],
                            cmb_id,
                            producer_role=producer,
                            purpose="post-research review",
                        )
        return {
            "status": "awaiting_promotion",
            "candidate_conflicts": candidates,
            "conflict_ids": conflict_ids,
            "errors": errors,
        }

    def promotion_phase(self, state: ResearchState) -> dict[str, Any]:
        brief = state["brief"]
        decisions = (
            state.get("promotion_decisions")
            or brief.get("promotion_decisions")
            or {}
        )
        if not decisions:
            return {"status": "awaiting_promotion"}
        errors = list(state.get("errors") or [])
        promotions: list[dict[str, Any]] = []
        for cmb_id in state.get("cmb_ids") or []:
            decision = decisions.get(cmb_id) or {}
            if isinstance(decision, bool):
                decision = {"approved": decision}
            approved = bool(decision.get("approved", False))
            tier = str(decision.get("tier") or "shared")
            try:
                result = self.gate.evaluate(
                    cmb_id,
                    target_tier=tier,
                    actor=str(decision.get("actor") or "human:reviewer"),
                    reason=str(decision.get("reason") or ""),
                    human_approval=approved,
                )
                promotions.append(result)
            except Exception as exc:  # noqa: BLE001 - one CMB cannot stop the batch
                errors.append(
                    {
                        "phase": "promotion",
                        "object_id": cmb_id,
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )
        return {"status": "completed", "promotions": promotions, "errors": errors}

    # ------------------------------------------------------------------
    # Graph and persistence
    # ------------------------------------------------------------------

    def _compile(self, checkpointer: Any) -> Any:
        if not LANGGRAPH_AVAILABLE:
            raise RuntimeError("LangGraph is not available")
        graph = StateGraph(ResearchState)
        graph.add_node("intake", self.intake_phase)
        graph.add_node("research", self.research_phase)
        graph.add_node("conflicts", self.conflicts_phase)
        graph.add_node("promotion", self.promotion_phase)
        graph.add_edge(START, "intake")
        graph.add_edge("intake", "research")
        graph.add_edge("research", "conflicts")
        graph.add_edge("conflicts", "promotion")
        graph.add_edge("promotion", END)
        return graph.compile(
            checkpointer=checkpointer,
            interrupt_before=["promotion"],
        )

    def _run_dir(self, run_id: str) -> Path:
        return self.runs_dir / _safe_run_id(run_id)

    def _write_json(self, path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )

    def _read_json(self, path: Path) -> dict[str, Any]:
        return json.loads(path.read_text(encoding="utf-8"))

    def _initial_state(
        self, brief: dict[str, Any], run_id: str
    ) -> ResearchState:
        return {
            "run_id": run_id,
            "company": brief["company"],
            "topic": brief["topic"],
            "brief": brief,
            "status": "intake",
            "persona_results": {},
            "cmb_ids": [],
            "errors": [],
            "candidate_conflicts": [],
            "conflict_ids": [],
            "promotion_decisions": {},
            "promotions": [],
        }

    def _snapshot_state(self, run_id: str, state: dict[str, Any]) -> dict[str, Any]:
        self._write_json(self._run_dir(run_id) / "state.json", state)
        return state

    def run(
        self,
        brief: dict[str, Any],
        *,
        run_id: str | None = None,
        use_langgraph: bool | None = None,
    ) -> dict[str, Any]:
        normalized = normalize_brief(brief)
        run_id = _safe_run_id(
            run_id or normalized.get("run_id") or f"run-{uuid.uuid4().hex[:8]}"
        )
        run_dir = self._run_dir(run_id)
        run_dir.mkdir(parents=True, exist_ok=True)
        self._write_json(run_dir / "brief.json", normalized)
        initial = self._initial_state(normalized, run_id)
        use_lg = (
            self.use_langgraph
            if use_langgraph is None
            else bool(use_langgraph and LANGGRAPH_AVAILABLE)
        )
        if use_lg:
            db_path = run_dir / "langgraph.sqlite"
            with SqliteSaver.from_conn_string(str(db_path)) as saver:
                app = self._compile(saver)
                config = {"configurable": {"thread_id": run_id}}
                app.invoke(initial, config)
                snapshot = app.get_state(config)
                state = dict(snapshot.values)
                state["next"] = list(snapshot.next)
                state["checkpoint"] = str(db_path)
                state["engine"] = "langgraph"
                self._snapshot_state(run_id, state)
                return {
                    "run_id": run_id,
                    "status": state.get("status"),
                    "next": list(snapshot.next),
                    "checkpoint": str(db_path),
                    "engine": "langgraph",
                    "state": state,
                }
        state: ResearchState = dict(initial)
        for phase in (
            self.intake_phase,
            self.research_phase,
            self.conflicts_phase,
        ):
            state.update(phase(state))
        state["next"] = ["promotion"]
        state["checkpoint"] = str(run_dir / "state.json")
        state["engine"] = "fallback"
        self._snapshot_state(run_id, state)
        return {
            "run_id": run_id,
            "status": state.get("status"),
            "next": ["promotion"],
            "checkpoint": str(run_dir / "state.json"),
            "engine": "fallback",
            "state": state,
        }

    def _normalize_decisions(
        self,
        cmb_ids: list[str],
        decisions: dict[str, Any] | None,
        *,
        approve_all: bool,
        reject_all: bool,
        tier: str,
        actor: str,
        reason: str,
    ) -> dict[str, dict[str, Any]]:
        if decisions is None:
            decisions = {}
            if approve_all:
                decisions = {
                    cmb_id: {"approved": True, "tier": tier}
                    for cmb_id in cmb_ids
                }
            elif reject_all:
                decisions = {
                    cmb_id: {"approved": False, "tier": tier}
                    for cmb_id in cmb_ids
                }
        out: dict[str, dict[str, Any]] = {}
        for cmb_id, decision in decisions.items():
            if isinstance(decision, bool):
                decision = {"approved": decision}
            row = dict(decision or {})
            row.setdefault("tier", tier)
            row.setdefault("actor", actor)
            row.setdefault("reason", reason)
            out[str(cmb_id)] = row
        return out

    def resume(
        self,
        run_id: str,
        *,
        decisions: dict[str, Any] | None = None,
        approve_all: bool = False,
        reject_all: bool = False,
        tier: str = "shared",
        actor: str = "human:reviewer",
        reason: str = "",
        use_langgraph: bool | None = None,
    ) -> dict[str, Any]:
        run_dir = self._run_dir(run_id)
        state_path = run_dir / "state.json"
        if not state_path.exists():
            raise FileNotFoundError(f"unknown run: {run_id}")
        state = self._read_json(state_path)
        if state.get("status") == "completed":
            return {
                "run_id": run_id,
                "status": "completed",
                "already_completed": True,
                "state": state,
            }
        cmb_ids = list(state.get("cmb_ids") or [])
        normalized_decisions = self._normalize_decisions(
            cmb_ids,
            decisions,
            approve_all=approve_all,
            reject_all=reject_all,
            tier=tier,
            actor=actor,
            reason=reason,
        )
        use_lg = (
            self.use_langgraph
            if use_langgraph is None
            else bool(use_langgraph and LANGGRAPH_AVAILABLE)
        )
        db_path = run_dir / "langgraph.sqlite"
        if use_lg and db_path.exists():
            with SqliteSaver.from_conn_string(str(db_path)) as saver:
                app = self._compile(saver)
                config = {"configurable": {"thread_id": _safe_run_id(run_id)}}
                app.update_state(
                    config,
                    {
                        "promotion_decisions": normalized_decisions,
                        "status": "promotion_ready",
                    },
                )
                app.invoke(None, config)
                snapshot = app.get_state(config)
                final = dict(snapshot.values)
                final["next"] = list(snapshot.next)
                final["checkpoint"] = str(db_path)
                final["engine"] = "langgraph"
                self._snapshot_state(run_id, final)
                return {
                    "run_id": run_id,
                    "status": final.get("status"),
                    "next": list(snapshot.next),
                    "checkpoint": str(db_path),
                    "engine": "langgraph",
                    "state": final,
                }
        state["promotion_decisions"] = normalized_decisions
        state["status"] = "promotion_ready"
        state.update(self.promotion_phase(state))
        state["next"] = []
        state["checkpoint"] = str(state_path)
        state["engine"] = "fallback"
        self._snapshot_state(run_id, state)
        return {
            "run_id": run_id,
            "status": state.get("status"),
            "next": [],
            "checkpoint": str(state_path),
            "engine": "fallback",
            "state": state,
        }

    def status(self, run_id: str) -> dict[str, Any]:
        return self._read_json(self._run_dir(run_id) / "state.json")

    def list_runs(self) -> list[dict[str, Any]]:
        rows = []
        for path in sorted(self.runs_dir.glob("*/state.json")):
            state = self._read_json(path)
            rows.append(
                {
                    "run_id": path.parent.name,
                    "status": state.get("status"),
                    "topic": state.get("topic"),
                    "cmbs": len(state.get("cmb_ids") or []),
                    "conflicts": len(state.get("conflict_ids") or []),
                    "errors": len(state.get("errors") or []),
                    "checkpoint": state.get("checkpoint"),
                }
            )
        return rows
