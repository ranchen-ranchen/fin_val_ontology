from __future__ import annotations

import pytest

from finval.ontology.ids import role_id
from finval.research.conflicts import ConflictRegistrar
from finval.research.memory import SovereignMemory
from finval.research.models import new_cmb
from finval.research.roles import load_roles
from finval.research.sources import SourceRegistry
from finval.research.views import (
    GovernanceViewBuilder,
    historical_driver_observations,
)

COMPANY = "002594"
KNOWN_AT = "2026-12-10T00:00:00Z"
ROLE_FIN = role_id("financial_conservative")
ROLE_STR = role_id("strategic_expansionist")


def _registry() -> SourceRegistry:
    return SourceRegistry(
        {
            "filing:test_annual": {
                "kind": "filing",
                "independence_class": "company_primary",
                "status": "active",
            }
        }
    )


def _memory(tmp_path) -> SovereignMemory:
    return SovereignMemory(
        COMPANY,
        root=tmp_path,
        roles=load_roles(COMPANY),
        source_registry=_registry(),
    )


def _cmb(
    *,
    role: str = "financial_conservative",
    topic: str = "vertical integration",
    claim: str = "margin mean-reverts",
    driver_key: str = "driver_auto_gross_margin",
) -> dict:
    return new_cmb(
        company=COMPANY,
        role=role,
        topic=topic,
        claim={"statement": claim, "driver_key": driver_key},
        evidence_sources=[
            {
                "source_id": "filing:test_annual",
                "locator": {"page": 126},
                "quote": "vertical integration lowers battery cost",
                "verification_level": "L1",
                "support": "yes",
                "independence": "independent",
            }
        ],
        confidence="medium",
        confidence_basis="test basis",
        counterfactual_conditions=[
            {"metric": "gross_margin", "threshold": 15, "window": "4Q"}
        ],
        applicable_time_window={"valid_from": "2011-01-01"},
        lineage={"evidence_depth": 1, "driver_keys": [driver_key]},
        importance_score=0.7,
        known_at=KNOWN_AT,
    )


def _approve(memory: SovereignMemory, cmb: dict) -> None:
    memory.record_cmb(cmb)
    memory.record_promotion(
        {
            "object_id": cmb["object_id"],
            "tier": "shared",
            "decision": "promoted",
            "status": "shared",
            "created_at": KNOWN_AT,
        }
    )


def _observations() -> list[dict]:
    return [
        {
            "period": f"FY{2020 + index}",
            "value": 20.0 + index,
            "response": 8.0 + index * 0.5,
            "source_id": "cmb:test",
        }
        for index in range(6)
    ]


def test_driver_conditional_quantiles_and_low_sample(tmp_path):
    builder = GovernanceViewBuilder(_memory(tmp_path))
    full = builder.driver_conditional(
        driver="driver_auto_gross_margin",
        observations=_observations(),
        condition={"op": ">=", "threshold": 15},
        as_of="2026-12-10",
    )
    assert full["sample_size"] == 6
    assert full["low_sample"] is False
    assert full["payload"]["quantiles"]["p50"] == pytest.approx(9.25)
    assert full["payload"]["quantiles"]["p10"] == pytest.approx(8.25)
    assert full["payload"]["quantiles"]["p90"] == pytest.approx(10.25)

    small = builder.driver_conditional(
        driver="driver_auto_gross_margin",
        observations=_observations()[:2],
        condition={"op": ">=", "threshold": 15},
        as_of="2026-12-10",
    )
    assert small["sample_size"] == 2
    assert small["low_sample"] is True
    assert "quantiles" not in small["payload"]
    assert small["payload"]["median"] == pytest.approx(8.25)


def test_driver_conditional_filters_by_condition(tmp_path):
    builder = GovernanceViewBuilder(_memory(tmp_path))
    observations = _observations()
    observations[0]["value"] = 5
    view = builder.driver_conditional(
        driver="driver_auto_gross_margin",
        observations=observations,
        condition={"op": ">=", "threshold": 15},
        as_of="2026-12-10",
    )
    assert view["sample_size"] == 5
    assert view["payload"]["n"] == 5
    assert all(item["value"] >= 15 for item in view["payload"]["observations"])


def test_cross_driver_views_with_different_responses_coexist(tmp_path):
    memory = _memory(tmp_path)
    builder = GovernanceViewBuilder(memory)
    capex = builder.driver_conditional(
        driver="driver_auto_gross_margin",
        response_driver="driver_capex_pct_revenue",
        observations=_observations(),
        condition={"op": ">=", "threshold": 15},
        as_of="2026-12-10",
    )
    volume = builder.driver_conditional(
        driver="driver_auto_gross_margin",
        response_driver="driver_volume_growth",
        observations=_observations(),
        condition={"op": ">=", "threshold": 15},
        as_of="2026-12-10",
    )
    assert capex["view_key"] == (
        "driver_auto_gross_margin->driver_capex_pct_revenue"
    )
    assert volume["view_key"] == (
        "driver_auto_gross_margin->driver_volume_growth"
    )
    assert capex["payload"]["response_driver"] == (
        "driver_capex_pct_revenue"
    )
    assert capex["object_id"] != volume["object_id"]
    keys = {
        row["view_key"]
        for row in memory.views(view_type="driver_conditional")
    }
    assert keys == {
        "driver_auto_gross_margin->driver_capex_pct_revenue",
        "driver_auto_gross_margin->driver_volume_growth",
    }


def test_event_response_quantiles_and_low_sample(tmp_path):
    builder = GovernanceViewBuilder(_memory(tmp_path))
    observations = [
        {"event_id": f"e{index}", "lag": 2 + index % 3, "magnitude": 1.0 + index}
        for index in range(6)
    ]
    full = builder.event_response(
        event_class="product_launch",
        observations=observations,
        as_of="2026-12-10",
    )
    assert full["sample_size"] == 6
    assert full["low_sample"] is False
    assert full["payload"]["lag_quantiles"]["p50"] is not None
    assert full["payload"]["magnitude_quantiles"]["p50"] == pytest.approx(3.5)

    small = builder.event_response(
        event_class="product_launch",
        observations=observations[:2],
        as_of="2026-12-10",
    )
    assert small["low_sample"] is True
    assert "lag_quantiles" not in small["payload"]
    assert small["payload"]["lag_range"] is not None


def test_conflict_index_and_coverage(tmp_path):
    memory = _memory(tmp_path)
    first = _cmb(claim="margin mean-reverts")
    second = _cmb(role="strategic_expansionist", claim="scale sustains margins")
    _approve(memory, first)
    _approve(memory, second)
    ConflictRegistrar(memory).register(
        topic="vertical integration",
        party_object_ids=[first["object_id"], second["object_id"]],
        actor="curator:test",
        dimension="causal",
        materiality="high",
        status="scenario-split",
        scenario_mapping={"bear": ROLE_FIN, "bull": ROLE_STR},
        rationale="different causal interpretation",
        known_at=KNOWN_AT,
    )

    builder = GovernanceViewBuilder(memory)
    conflict_view = builder.conflict_index(as_of="2026-12-10")
    assert conflict_view["sample_size"] == 1
    assert conflict_view["low_sample"] is False
    assert conflict_view["payload"]["count"] == 1
    assert set(conflict_view["inputs"]) == {
        first["object_id"],
        second["object_id"],
    }

    coverage = builder.coverage(as_of="2026-12-10")
    assert coverage["sample_size"] == 2
    assert coverage["low_sample"] is True
    assert coverage["payload"]["total"] == 2
    assert coverage["payload"]["by_driver"]["driver_auto_gross_margin"] == 2
    assert coverage["inputs"]


def test_views_are_versioned_and_queryable(tmp_path):
    memory = _memory(tmp_path)
    builder = GovernanceViewBuilder(memory)
    first = builder.coverage(as_of="2026-12-10")
    second = builder.coverage(as_of="2026-12-10")
    assert first["version"] == 1
    assert second["version"] == 2
    assert first["object_id"] != second["object_id"]

    latest = memory.views(view_type="coverage", view_key="all", as_of="2026-12-10")
    assert len(latest) == 1
    assert latest[0]["version"] == 2
    assert memory.view(first["object_id"])["version"] == 1
    assert memory.status()["views"] == 1


@pytest.mark.requires_extracted
def test_historical_driver_observations_are_honest(tmp_path):
    from finval.analysis.historical import metrics_table
    from finval.normalize.dataset import load_dataset

    observations = historical_driver_observations("002594")
    assert observations
    assert all(item["value"] is not None for item in observations)
    assert all(item["response"] is not None for item in observations)

    rows = [
        row
        for row in metrics_table(load_dataset("002594")).to_dict(
            orient="records"
        )
        if str(row.get("period", "")).startswith("FY")
    ]
    rows.sort(key=lambda row: str(row.get("period")))
    first_response = rows[1].get("auto_gross_margin")
    if first_response is None:
        first_response = rows[1].get("gross_margin")
    assert observations[0]["response"] == pytest.approx(
        float(first_response) * 100.0
    )

    cross = historical_driver_observations(
        "002594", response_driver="driver_capex_pct_revenue"
    )
    assert cross
    assert cross[0]["response"] == pytest.approx(
        float(rows[1]["capex_to_revenue"]) * 100.0
    )
    raw = historical_driver_observations(
        "002594", response_metric="capex_to_revenue"
    )
    assert raw[0]["response"] == pytest.approx(cross[0]["response"])

    # The available annual history is short; the view must flag low sample.
    builder = GovernanceViewBuilder(SovereignMemory("002594", root=tmp_path))
    view = builder.driver_conditional(
        driver="driver_auto_gross_margin",
        observations=observations,
        condition={"op": ">=", "threshold": 0},
        as_of="2026-12-10",
    )
    assert view["low_sample"] is True
    assert "quantiles" not in view["payload"]
