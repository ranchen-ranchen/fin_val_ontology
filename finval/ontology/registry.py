"""Load and validate the versioned metric registry for the ontology MVP."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from finval.ontology.models import ASSERTION_TYPES
from finval.paths import CONFIG_DIR

DEFAULT_PATH = CONFIG_DIR / "ontology" / "metric_registry.yaml"
METRIC_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
REGISTRY_STATUSES = {"draft", "active", "retired"}


@dataclass(frozen=True)
class MetricDefinition:
    key: str
    label: str
    unit: str
    grain: str
    assertion_type: str
    formula: str
    depends_on_metrics: tuple[str, ...]
    inputs: tuple[str, ...]
    source: str
    description: str


@dataclass(frozen=True)
class MetricRegistry:
    version: int
    owner: str
    status: str
    metrics: dict[str, MetricDefinition]

    def require(self, key: str) -> MetricDefinition:
        if key not in self.metrics:
            raise KeyError(f"unknown metric: {key}")
        return self.metrics[key]

    def keys(self) -> list[str]:
        return sorted(self.metrics)

    def topological_order(self) -> list[str]:
        """Return dependencies before dependents."""
        ordered: list[str] = []
        seen: set[str] = set()
        visiting: set[str] = set()

        def visit(key: str) -> None:
            if key in seen:
                return
            if key in visiting:
                raise ValueError(f"metric dependency cycle at {key}")
            visiting.add(key)
            for dep in self.metrics[key].depends_on_metrics:
                visit(dep)
            visiting.remove(key)
            seen.add(key)
            ordered.append(key)

        for key in self.metrics:
            visit(key)
        return ordered


def _require_text(item: dict[str, Any], field: str) -> str:
    value = item.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"metric {item.get('key', '?')}: missing {field}")
    return value.strip()


def _validate(data: dict[str, Any], source: Path) -> MetricRegistry:
    if not isinstance(data, dict):
        raise ValueError(f"{source}: registry must be a mapping")
    metrics_raw = data.get("metrics")
    if not isinstance(metrics_raw, list) or not metrics_raw:
        raise ValueError(f"{source}: metrics must be a non-empty list")
    try:
        version = int(data.get("version", 1))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{source}: version must be an integer") from exc
    if version < 1:
        raise ValueError(f"{source}: version must be positive")
    owner = str(data.get("owner", "")).strip()
    if not owner:
        raise ValueError(f"{source}: owner is required")
    status = str(data.get("status", "draft")).strip()
    if status not in REGISTRY_STATUSES:
        raise ValueError(f"{source}: invalid registry status {status}")
    metrics: dict[str, MetricDefinition] = {}
    for item in metrics_raw:
        if not isinstance(item, dict):
            raise ValueError(f"{source}: metric entry must be a mapping")
        key = _require_text(item, "key")
        if not METRIC_KEY_PATTERN.fullmatch(key):
            raise ValueError(
                f"{source}: invalid metric key {key!r}; expected lowercase snake_case"
            )
        if key in metrics:
            raise ValueError(f"{source}: duplicate metric key {key}")
        assertion_type = _require_text(item, "assertion_type")
        if assertion_type not in ASSERTION_TYPES:
            raise ValueError(f"{source}: {key}: invalid assertion_type {assertion_type}")
        depends = item.get("depends_on_metrics") or []
        inputs = item.get("inputs") or []
        if not isinstance(depends, list) or not all(isinstance(x, str) for x in depends):
            raise ValueError(f"{source}: {key}: depends_on_metrics must be a list of strings")
        if not isinstance(inputs, list) or not all(isinstance(x, str) for x in inputs):
            raise ValueError(f"{source}: {key}: inputs must be a list of strings")
        metrics[key] = MetricDefinition(
            key=key,
            label=_require_text(item, "label"),
            unit=_require_text(item, "unit"),
            grain=_require_text(item, "grain"),
            assertion_type=assertion_type,
            formula=_require_text(item, "formula"),
            depends_on_metrics=tuple(depends),
            inputs=tuple(inputs),
            source=_require_text(item, "source"),
            description=str(item.get("description", "")).strip(),
        )
    for key, metric in metrics.items():
        unknown = [dep for dep in metric.depends_on_metrics if dep not in metrics]
        if unknown:
            raise ValueError(f"{source}: {key}: unknown metric dependencies {unknown}")
        if key in metric.depends_on_metrics:
            raise ValueError(f"{source}: {key}: metric depends on itself")
    registry = MetricRegistry(version=version, owner=owner, status=status, metrics=metrics)
    registry.topological_order()
    return registry


@lru_cache(maxsize=4)
def load_metric_registry(path: str | Path | None = None) -> MetricRegistry:
    source = Path(path) if path else DEFAULT_PATH
    with source.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    return _validate(data, source)
