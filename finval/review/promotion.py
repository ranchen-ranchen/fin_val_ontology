"""Human approval for review knowledge cards.

Cards are never auto-approved.  A card must be structurally complete
(``status=documented``), contain a price+volume reaction, a candidate logic
chain, assumptions, mechanisms, and a documented counterexample search, and
receive explicit human approval.  There is no p/q/significance gate: the card
is a conditional case record, not a statistical hypothesis test.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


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


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def latest_cards(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for row in cards:
        card_id = str(row.get("card_id") or "")
        if not card_id:
            continue
        existing = latest.get(card_id)
        if existing is None or int(row.get("version", 1)) > int(
            existing.get("version", 1)
        ):
            latest[card_id] = row
    return sorted(latest.values(), key=lambda row: row["card_id"])


def promote_card(
    review_dir: str | Path,
    card_id: str,
    *,
    actor: str,
    reason: str = "",
    human_approval: bool = False,
) -> dict[str, Any]:
    directory = Path(review_dir)
    path = directory / "cards.jsonl"
    rows = _read_jsonl(path)
    cards = latest_cards(rows)
    card = next((row for row in cards if row.get("card_id") == card_id), None)
    if card is None:
        return {
            "card_id": card_id,
            "decision": "rejected",
            "errors": [f"unknown card: {card_id}"],
        }
    errors = []
    if not human_approval:
        errors.append("human approval is required")
    if card.get("status") != "documented":
        errors.append(
            f"card status is {card.get('status')!r}, expected 'documented'"
        )
    promotion = card.get("promotion") or {}
    if not promotion.get("eligible_for_human_approval"):
        errors.extend(promotion.get("blocking_reasons") or ["promotion gate blocked"])
    decision = "approved" if not errors else "rejected"
    reaction = card.get("market_reaction") or {}
    record = {
        "promotion_id": f"card-promotion:{card_id}:{_now()}",
        "card_id": card_id,
        "card_version": card.get("version", 1),
        "decision": decision,
        "errors": errors,
        "actor": actor,
        "reason": reason,
        "human_approval": bool(human_approval),
        "known_at": _now(),
        "logic_chain_steps": len(card.get("logic_chain") or []),
        "assumptions": len(card.get("assumptions") or []),
        "mechanisms": len(card.get("mechanisms") or []),
        "counterexamples": len(card.get("counterexamples") or []),
        "observed_pattern": (reaction.get("observed_pattern") or {}).get(
            "summary"
        ),
    }
    (directory / "card_promotions.jsonl").parent.mkdir(parents=True, exist_ok=True)
    with (directory / "card_promotions.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    if decision == "approved":
        approved = dict(card)
        approved["version"] = int(card.get("version", 1)) + 1
        approved["status"] = "approved"
        approved["supersedes_version"] = int(card.get("version", 1))
        approved["approved_at"] = _now()
        approved["approved_by"] = actor
        approved["approval_reason"] = reason
        rows.append(approved)
        _write_jsonl(path, rows)
    return record
