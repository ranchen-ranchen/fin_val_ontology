"""Normalize scenario-driver overrides for CLI, HTTP and agent tool callers.

Two override shapes are supported, and both are normalized into a deep-merged
copy of the scenario YAML driver block:

1. **Nested config fragment** — same shape as ``config/scenarios/*.yaml``::

       {"years": {"2027": {"volume_growth": -0.01}}}

2. **Flat driver list** — unit-aware and friendlier for LLM output::

       [{"metric": "volume_growth", "period": "FY2027E", "value": -1}]

For ``%`` drivers the flat value is expressed in **percentage points** (the
same convention as Assumption objects), so ``-1`` means -1.0pp and is stored
as ``-0.01`` in the scenario config.  Drivers with units such as ``天``,
``亿元`` or ``千元/辆`` are stored as-is.

The input config is never mutated.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import yaml

from finval.config import DRIVER_REGISTRY_PATH, load_driver_registry

_NESTED_KEYS = {"q4_2026", "years", "label", "name"}
_FLAT_KEYS = {"metric", "metric_key", "driver", "period", "value"}


def load_override_file(path: str | Path) -> Any:
    """Load a JSON or YAML override file."""
    source = Path(path)
    text = source.read_text(encoding="utf-8")
    if source.suffix.lower() in {".yaml", ".yml"}:
        return yaml.safe_load(text)
    return json.loads(text)


def _deep_merge(base: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in overrides.items():
        if key == "years" and isinstance(value, dict):
            # YAML parses an unquoted 2027 as an int; scenario configs use str.
            value = {str(year): section for year, section in value.items()}
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _copy_config(base_config: dict[str, Any]) -> dict[str, Any]:
    """Deep-copy a config and normalize ``years`` keys to strings."""
    config = copy.deepcopy(base_config)
    years = config.get("years")
    if isinstance(years, dict):
        config["years"] = {str(year): section for year, section in years.items()}
    return config


def _driver_names() -> set[str]:
    return {
        key[len("driver_") :] if key.startswith("driver_") else key
        for key in load_driver_registry()
    }


def _validate_nested(base_config: dict[str, Any], overrides: dict[str, Any]) -> None:
    """Reject typos in nested fragments instead of silently ignoring them."""
    unknown_top = set(overrides) - _NESTED_KEYS
    if unknown_top:
        raise ValueError(
            f"unknown scenario override keys: {sorted(unknown_top)}; "
            f"allowed: {sorted(_NESTED_KEYS)}"
        )
    drivers = _driver_names()
    q4 = overrides.get("q4_2026")
    if q4 is not None:
        if not isinstance(q4, dict):
            raise ValueError("q4_2026 override must be an object")
        unknown = set(q4) - drivers
        if unknown:
            raise ValueError(f"unknown q4_2026 drivers: {sorted(unknown)}")
    years = overrides.get("years")
    if years is not None:
        if not isinstance(years, dict):
            raise ValueError("years override must be an object")
        base_years = set((base_config.get("years") or {}).keys())
        for year, section in years.items():
            year_text = str(year)
            if year_text not in base_years:
                raise KeyError(
                    f"scenario has no year {year_text!r}; available years: {sorted(base_years)}"
                )
            if not isinstance(section, dict):
                raise ValueError(f"years.{year_text} override must be an object")
            unknown = set(section) - drivers
            if unknown:
                raise ValueError(f"unknown drivers in years.{year_text}: {sorted(unknown)}")


def _period_section(config: dict[str, Any], period: str) -> tuple[dict[str, Any], str]:
    text = str(period)
    if text == "Q4_2026":
        return config.setdefault("q4_2026", {}), "q4_2026"
    if text.startswith("FY") and text.endswith("E"):
        year = text[2:-1]
    elif text.isdigit():
        year = text
    else:
        raise ValueError(
            f"unsupported period {period!r}; use Q4_2026, FY2027E..FY2030E, or a year such as 2027"
        )
    years = config.get("years")
    if not isinstance(years, dict) or year not in years:
        available = sorted(years) if isinstance(years, dict) else []
        raise KeyError(f"scenario has no year {year!r}; available years: {available}")
    return years[year], f"years.{year}"


def _flat_item(
    item: dict[str, Any],
    config: dict[str, Any],
    registry: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    raw_metric = item.get("metric") or item.get("metric_key") or item.get("driver")
    if not raw_metric:
        raise ValueError(f"override item needs 'metric' (or 'driver'): {item!r}")
    metric = str(raw_metric)
    driver = metric[len("driver:") :] if metric.startswith("driver:") else metric
    driver = driver[len("driver_") :] if driver.startswith("driver_") else driver
    metric_key = f"driver_{driver}"

    if "period" not in item:
        raise ValueError(f"override item needs 'period': {item!r}")
    if "value" not in item:
        raise ValueError(f"override item needs 'value': {item!r}")
    period = str(item["period"])
    section, path = _period_section(config, period)

    meta = registry.get(metric_key)
    if meta is None:
        raise ValueError(
            f"unknown scenario driver {metric_key!r}; see config/ontology/scenario_driver_registry.yaml"
        )
    if driver not in section:
        available = sorted(section)
        raise KeyError(f"driver {driver!r} is not present in {path}; available: {available}")

    unit = item.get("unit") or meta.get("unit")
    value = float(item["value"])
    applied_value = value / 100.0 if unit == "%" else value
    section[driver] = applied_value
    return {
        "mode": "flat",
        "metric_key": metric_key,
        "period": period,
        "path": f"{path}.{driver}",
        "value": value,
        "unit": unit,
        "applied_value": applied_value,
    }


def resolve_overrides(
    base_config: dict[str, Any],
    overrides: Any,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return ``(merged_config, applied_records)``.

    ``overrides`` may be ``None``, a nested config fragment, a flat list, or a
    wrapper ``{"overrides": [...]}``.  The returned config is always a fresh
    deep copy.
    """
    config = _copy_config(base_config)
    if overrides is None or overrides == {} or overrides == []:
        return config, []

    if isinstance(overrides, dict):
        if isinstance(overrides.get("overrides"), list):
            rest = {key: value for key, value in overrides.items() if key != "overrides"}
            if rest:
                _validate_nested(config, rest)
                config = _deep_merge(config, rest)
            merged, applied = resolve_overrides(config, overrides["overrides"])
            if rest:
                applied = [
                    {"mode": "nested", "paths": sorted(rest)},
                    *applied,
                ]
            return merged, applied
        if _NESTED_KEYS.intersection(overrides):
            _validate_nested(config, overrides)
            return _deep_merge(config, overrides), [
                {"mode": "nested", "paths": sorted(overrides)}
            ]
        if _FLAT_KEYS.intersection(overrides):
            return resolve_overrides(config, [overrides])
        raise ValueError(
            "override object must be a nested scenario fragment (years/q4_2026), "
            "a flat driver item (metric/period/value), or {'overrides': [...]}"
        )

    if isinstance(overrides, list):
        registry = load_driver_registry()
        applied: list[dict[str, Any]] = []
        for item in overrides:
            if not isinstance(item, dict):
                raise ValueError(f"each override must be an object, got {type(item).__name__}")
            applied.append(_flat_item(item, config, registry))
        return config, applied

    raise ValueError(f"unsupported overrides type: {type(overrides).__name__}")
