"""Research memory layer: sovereign CMB stores, federation and promotion.

The package is deliberately separate from the deterministic valuation engine:
research agents write CMBs to role-owned stores, governance promotes them, and
valuation consumes only effective (shared/approved) CMBs or precomputed views.
"""
from __future__ import annotations

from finval.research.archive import archive_research
from finval.research.backfill import backfill, render_markdown as render_backfill_markdown, write_report as write_backfill_report
from finval.research.conflicts import ConflictRegistrar
from finval.research.dashboard import build_dashboard, build_data
from finval.research.consumption import (
    AssumptionDeriver,
    ResearchProposalError,
    latest_scenario_ids,
    validate_research_proposal,
)
from finval.research.documents import DocumentStore
from finval.research.evaluation import evaluate_memory, render_markdown, write_report
from finval.research.lifecycle import invalidate_source
from finval.research.memory import SovereignMemory
from finval.research.models import new_cmb, normalize_cmb, quote_hash, utc_now
from finval.research.promotion import PromotionGate
from finval.research.roles import load_roles
from finval.research.seed import build_seed_cmbs, load_seed, seed_cmbs
from finval.research.source_plan import load_source_plan
from finval.research.sources import SourceRegistry
from finval.research.validation import (
    CMBValidationError,
    primary_source_count,
    score_importance,
    validate_cmb,
)
from finval.research.verification import (
    IndependenceAnalyzer,
    L1Verifier,
    LLMSupportJudge,
    RuleBasedSupportJudge,
    verification_summary,
    verify_all,
    verify_cmb,
)
from finval.research.views import (
    GovernanceViewBuilder,
    historical_driver_observations,
)

__all__ = [
    "AssumptionDeriver",
    "CMBValidationError",
    "ConflictRegistrar",
    "DocumentStore",
    "GovernanceViewBuilder",
    "IndependenceAnalyzer",
    "L1Verifier",
    "LLMSupportJudge",
    "PromotionGate",
    "ResearchProposalError",
    "RuleBasedSupportJudge",
    "SourceRegistry",
    "SovereignMemory",
    "archive_research",
    "backfill",
    "build_dashboard",
    "build_data",
    "build_seed_cmbs",
    "evaluate_memory",
    "historical_driver_observations",
    "invalidate_source",
    "latest_scenario_ids",
    "load_roles",
    "load_seed",
    "load_source_plan",
    "new_cmb",
    "normalize_cmb",
    "primary_source_count",
    "quote_hash",
    "render_backfill_markdown",
    "render_markdown",
    "score_importance",
    "seed_cmbs",
    "utc_now",
    "validate_cmb",
    "validate_research_proposal",
    "verification_summary",
    "verify_all",
    "verify_cmb",
    "write_backfill_report",
    "write_report",
]
