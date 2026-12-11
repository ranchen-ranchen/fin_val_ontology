"""Research role/persona configuration."""
from __future__ import annotations

from functools import lru_cache
from typing import Any

import yaml

from finval.ontology.ids import role_id
from finval.paths import CONFIG_DIR

DEFAULT_ROLES: tuple[dict[str, Any], ...] = (
    {
        "slug": "financial_conservative",
        "name": "财务保守派",
        "mandate": "margin mean reversion, capex discipline, downside risk",
        "perspective": "conservative",
        "source_preferences": ["annual_report", "prospectus", "announcement"],
        "priors": {},
        "status": "active",
    },
    {
        "slug": "strategic_expansionist",
        "name": "战略扩张派",
        "mandate": "product cycle, capacity expansion, overseas growth",
        "perspective": "expansionary",
        "source_preferences": ["annual_report", "announcement", "website"],
        "priors": {},
        "status": "active",
    },
    {
        "slug": "governance_skeptic",
        "name": "治理怀疑派",
        "mandate": "capital allocation, related-party risk, dilution",
        "perspective": "skeptical",
        "source_preferences": ["announcement", "annual_report", "independent_media"],
        "priors": {},
        "status": "active",
    },
    {
        "slug": "evidence_auditor",
        "name": "证据审计员",
        "mandate": "verify citation existence, support and independence; no research conclusions",
        "perspective": "control",
        "source_preferences": [],
        "priors": {},
        "status": "active",
    },
)


@lru_cache(maxsize=8)
def load_roles(company: str = "002594") -> dict[str, dict[str, Any]]:
    """Return ``role_id -> role metadata`` for one company."""
    path = CONFIG_DIR / "research" / company / "roles.yaml"
    if path.exists():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    else:
        data = {"roles": list(DEFAULT_ROLES)}
    out: dict[str, dict[str, Any]] = {}
    for item in data.get("roles", []):
        slug = str(item.get("slug") or "").strip()
        if not slug:
            continue
        rid = role_id(slug)
        row = dict(item)
        row["role_id"] = rid
        row["role_version"] = 1
        row.setdefault("status", "active")
        out[rid] = row
    return out


def role_slug(role_id_value: str) -> str:
    parts = str(role_id_value or "").split(":")
    return parts[1] if len(parts) > 1 else str(role_id_value)


def find_role(roles: dict[str, dict[str, Any]], value: str) -> dict[str, Any] | None:
    """Resolve a role by full ID or slug."""
    text = str(value or "").strip()
    if text in roles:
        return roles[text]
    wanted = role_slug(text)
    for rid, row in roles.items():
        if row.get("slug") == wanted or role_slug(rid) == wanted:
            return row
    return None
