"""Configuration loading."""
from __future__ import annotations

from functools import lru_cache
from typing import Any

import yaml

from finval.paths import CONFIG_DIR, company_config_path

DRIVER_REGISTRY_PATH = CONFIG_DIR / "ontology" / "scenario_driver_registry.yaml"


@lru_cache(maxsize=8)
def load_company(code: str) -> dict[str, Any]:
    with company_config_path(code).open("r", encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    cfg["code"] = str(cfg.get("code", code)).zfill(6)
    return cfg


@lru_cache(maxsize=1)
def load_chart_of_accounts() -> dict[str, Any]:
    with (CONFIG_DIR / "chart_of_accounts.yaml").open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


@lru_cache(maxsize=1)
def load_driver_registry() -> dict[str, dict[str, Any]]:
    """Return ``driver_key -> registry metadata`` for scenario drivers."""
    raw = yaml.safe_load(DRIVER_REGISTRY_PATH.read_text(encoding="utf-8")) or {}
    out: dict[str, dict[str, Any]] = {}
    for item in raw.get("metrics", []):
        key = item.get("key")
        if key:
            out[str(key)] = dict(item)
    return out


def account_index(statement: str) -> dict[str, dict[str, Any]]:
    """Return normalized alias -> account metadata for one statement."""
    chart = load_chart_of_accounts()
    out: dict[str, dict[str, Any]] = {}
    for item in chart["statements"][statement]["accounts"]:
        meta = dict(item)
        for alias in item.get("aliases", []):
            out[normalize_label(alias)] = meta
    return out


def normalize_label(label: str) -> str:
    """Normalize a Chinese statement label for alias matching.

    Keeps the semantic text, drops enumeration / 其中 / 减 / 加 prefixes and
    whitespace.  Raw labels are retained separately for audit.
    """
    import re

    s = (label or "").strip()
    s = s.replace("　", " ").replace("\xa0", " ")
    s = re.sub(r"\s+", "", s)
    s = s.replace("（", "(").replace("）", ")").replace("：", ":")
    # A split continuation line can be glued to the next numbered account:
    # "填列）三、营业利润…" or "（净亏损以“-”号填列）2.少数股东损益…".
    # Drop the leading fragment so the numbered account can be normalized.
    s = re.sub(
        r"^[^一二三四五六七八九十]{0,40}?\)(?=[一二三四五六七八九十]+、)",
        "",
        s,
    )
    s = re.sub(r"^[^0-9]{0,40}?\)(?=\d+[、.．])", "", s)
    # Remove common prefixes repeatedly (e.g. "减：营业成本", "其中：利息费用").
    prefixes = [
        r"^[一二三四五六七八九十]+、",
        r"^\([一二三四五六七八九十]+\)",
        r"^\d+[、.．]",
        r"^\(?\d+\)?[、.．]?",
        r"^其中:",
        r"^减:",
        r"^加:",
        r"^加：",
        r"^减：",
        r"^-+",
    ]
    changed = True
    while changed:
        changed = False
        for pat in prefixes:
            new = re.sub(pat, "", s)
            if new != s:
                s = new
                changed = True
    s = s.replace("：", ":")
    # Chinese statements often append presentation hints such as
    # "（损失以“－”号填列）" or "（净亏损以“-”号填列）"; they are not part
    # of the account name.
    s = re.sub(r"[（(][^（）()]*?填列[^（）()]*?[）)]", "", s)
    # Some quarterly reports wrap "（亏损总额以“－”号填列）" across two text
    # lines, leaving an unmatched opening parenthesis.  Drop that trailing
    # presentation hint so the account still matches its canonical alias.
    s = re.sub(r"[（(][^（）()]*?(?:填列|亏损|损失)[^（）()]*$", "", s)
    # A trailing parenthetical note reference such as "(附注七)" is not part of
    # the account name; keep it if it is semantically meaningful.
    s = s.rstrip(":")
    return s
