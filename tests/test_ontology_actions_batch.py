from __future__ import annotations

import copy
import json
import math

import pytest

from finval.ontology.actions import ActionService
from finval.ontology.api import OntologyStore

pytestmark = pytest.mark.requires_extracted


@pytest.fixture
def action_store(ontology_bundle):
    return OntologyStore.from_bundle(copy.deepcopy(ontology_bundle))


def _changes():
    return [
        {
            "metric_key": "driver_auto_gross_margin",
            "period": "FY2027E",
            "value": 22.5,
            "proposal_id": "proposal:a",
            "citations": [
                {"filing_id": "h1_2026", "page": 26, "quote": "汽车毛利率 22.33%"}
            ],
            "rationale": "test margin",
            "falsifier": "margin < 20%",
        },
        {
            "metric_key": "driver_volume_growth",
            "period": "FY2027E",
            "value": 3.0,
            "proposal_id": "proposal:b",
            "citations": [],
            "rationale": "test volume",
            "falsifier": "volume < 0",
        },
    ]


def test_batch_update_creates_one_new_version(action_store, tmp_path):
    service = ActionService(store=action_store, out_dir=tmp_path)
    result = service.update_assumptions_batch(
        "scenario:base:v1",
        _changes(),
        actor="analyst:test",
        reason="batch test",
        batch_id="batch:test",
        agent={"agent_id": "finval-assumptions", "model": "fake"},
        created_at="2026-12-02T01:00:00Z",
    )
    assert result["new_scenario_id"] == "scenario:base:v2"
    assert result["change_count"] == 2
    assert result["assumption_count"] == 126
    assert result["batch_id"] == "batch:test"
    assert action_store.scenario_by_id["scenario:base:v1"]["status"] == "superseded"
    v2 = action_store.scenario_by_id["scenario:base:v2"]
    assert v2["status"] == "draft"
    assert v2["supersedes_id"] == "scenario:base:v1"
    assert v2["drivers"]["years"]["2027"]["auto_gross_margin"] == pytest.approx(0.225)
    assert v2["drivers"]["years"]["2027"]["volume_growth"] == pytest.approx(0.03)

    changed = [
        row
        for row in action_store.typed["assumption"]
        if row["scenario_id"] == "scenario:base:v2"
        and row["period"] == "FY2027E"
        and row["metric_key"] in {"driver_auto_gross_margin", "driver_volume_growth"}
    ]
    by_key = {row["metric_key"]: row for row in changed}
    assert by_key["driver_auto_gross_margin"]["value"] == pytest.approx(22.5)
    assert by_key["driver_volume_growth"]["value"] == pytest.approx(3.0)
    assert by_key["driver_auto_gross_margin"]["supersedes_id"].endswith(
        "driver_auto_gross_margin:FY2027E"
    )

    log = [
        json.loads(line)
        for line in (tmp_path / "action_log.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(log) == 1
    action = log[0]
    assert action["action_type"] == "UpdateAssumptions"
    assert action["input"]["batch_id"] == "batch:test"
    assert len(action["input"]["changes"]) == 2
    assert action["input"]["agent"]["agent_id"] == "finval-assumptions"
    assert action["input"]["changes"][0]["proposal_id"] == "proposal:a"


def test_batch_rejects_bad_changes_without_writing(action_store, tmp_path):
    service = ActionService(store=action_store, out_dir=tmp_path)
    with pytest.raises(ValueError, match="duplicate change"):
        service.update_assumptions_batch(
            "scenario:base:v1",
            [_changes()[0], _changes()[0]],
            actor="analyst:test",
        )
    with pytest.raises(ValueError, match="unsupported metric"):
        service.update_assumptions_batch(
            "scenario:base:v1",
            [{"metric_key": "not_driver", "period": "FY2027E", "value": 1}],
            actor="analyst:test",
        )
    with pytest.raises(ValueError, match="unsupported assumption period"):
        service.update_assumptions_batch(
            "scenario:base:v1",
            [{"metric_key": "driver_volume_growth", "period": "H1_2027", "value": 1}],
            actor="analyst:test",
        )
    with pytest.raises(ValueError, match="finite"):
        service.update_assumptions_batch(
            "scenario:base:v1",
            [
                {
                    "metric_key": "driver_volume_growth",
                    "period": "FY2027E",
                    "value": math.nan,
                }
            ],
            actor="analyst:test",
        )
    with pytest.raises(PermissionError):
        service.update_assumptions_batch(
            "scenario:base:v1", _changes(), actor="viewer:test", role="viewer"
        )
    assert service.action_log == []
    assert "scenario:base:v2" not in service.store.scenario_by_id


def test_batch_q5_exposes_each_change_and_approval_chain(action_store, tmp_path):
    service = ActionService(store=action_store, out_dir=tmp_path)
    result = service.update_assumptions_batch(
        "scenario:base:v1",
        _changes(),
        actor="analyst:test",
        batch_id="batch:q5",
        agent={"agent_id": "finval-assumptions"},
        created_at="2026-12-02T01:00:00Z",
    )
    approval = service.approve_scenario(
        result["new_scenario_id"],
        actor="approver:test",
        batch_id="batch:q5",
        agent={"agent_id": "finval-assumptions"},
        created_at="2026-12-02T01:05:00Z",
    )
    publication = service.publish_scenario_valuation(
        result["new_scenario_id"],
        actor="approver:test",
        batch_id="batch:q5",
        agent={"agent_id": "finval-assumptions"},
        created_at="2026-12-02T01:10:00Z",
    )
    assert approval["input"]["batch_id"] == "batch:q5"
    assert publication["action"]["input"]["batch_id"] == "batch:q5"

    reloaded = OntologyStore.from_bundle(copy.deepcopy(action_store))
    reloaded.load_actions(tmp_path)
    q5 = reloaded.acceptance("q5")
    assert q5["available"] is True
    assert len(q5["changes"]) == 2
    assert {row["proposal_id"] for row in q5["changes"]} == {
        "proposal:a",
        "proposal:b",
    }
    assert all(row["batch_id"] == "batch:q5" for row in q5["changes"])
    assert all(row["agent"]["agent_id"] == "finval-assumptions" for row in q5["changes"])
    assert all(row["impact"]["FY2027E"]["delta_net_profit_parent_yi"] for row in q5["changes"])


def test_batch_rollback_reverts_all_changes_in_one_version(action_store, tmp_path):
    service = ActionService(store=action_store, out_dir=tmp_path)
    service.update_assumptions_batch(
        "scenario:base:v1",
        _changes(),
        actor="analyst:test",
        batch_id="batch:rollback",
        created_at="2026-12-02T01:00:00Z",
    )
    rollback = service.rollback_last_update(
        actor="analyst:test", created_at="2026-12-02T02:00:00Z"
    )
    assert rollback["change_count"] == 2
    assert rollback["new_scenario_id"] == "scenario:base:v3"
    v3 = action_store.scenario_by_id["scenario:base:v3"]
    assert v3["drivers"]["years"]["2027"]["auto_gross_margin"] == pytest.approx(0.215)
    assert v3["drivers"]["years"]["2027"]["volume_growth"] == pytest.approx(0.04)
    log = service.action_log
    assert log[-1]["action_type"] == "UpdateAssumptions"
    by_key = {
        change["metric_key"]: change for change in log[-1]["input"]["changes"]
    }
    assert by_key["driver_auto_gross_margin"]["new_value"] == pytest.approx(21.5)
    assert by_key["driver_volume_growth"]["new_value"] == pytest.approx(4.0)
