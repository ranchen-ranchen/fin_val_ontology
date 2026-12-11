"""Event-reaction review agent: conditional reactions and logic-chain cards.

The review layer is deliberately separate from valuation.  It consumes events,
prices, indices and research CMBs, then produces conditional price/volume
reaction distributions and knowledge cards with candidate logic chains,
assumptions, mechanisms and counterexamples.  It does not run significance
tests or claim causal identification.
"""
from __future__ import annotations

from finval.review.data import load_events, load_review_frame
from finval.review.engine import run_review
from finval.review.dashboard import build_review_dashboard

__all__ = [
    "build_review_dashboard",
    "load_events",
    "load_review_frame",
    "run_review",
]
