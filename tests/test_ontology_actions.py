from __future__ import annotations

import copy
import json

import pytest

from finval.cli import build_parser
from finval.ontology.actions import ActionService
from finval.ontology.api import OntologyStore

pytestmark = pytest.mark.requires_extracted


@pytest.fixture
def action_store(ontology_bundle):
    return OntologyStore.from_bundle(copy.deepcopy(ontology_bundle))


def test_update_assumption_creates_new_scenario_version(action_store, tmp_path):
    service = ActionService(store=action_store, out_dir=tmp_path)
    result = service.update_assumption(
        "scenario:base:v1",
        "driver_auto_gross_margin",
        "FY2027E",
        22.5,
        actor="analyst:test",
        reason="test update",
        demo=True,
        created_at="2026-12-02T01:00:00Z",
    )
    assert result["new_scenario_id"] == "scenario:base:v2"
    assert result["assumption_count"] == 126
    v1 = action_store.scenario_by_id["scenario:base:v1"]
    assert v1["status"] == "superseded"
    v2 = action_store.scenario_by_id["scenario:base:v2"]
    assert v2["status"] == "draft"
    assert v2["supersedes_id"] == "scenario:base:v1"
    assert v2["drivers"]["years"]["2027"]["auto_gross_margin"] == pytest.approx(0.225)
    changed = [
        row
        for row in action_store.typed["assumption"]
        if row["scenario_id"] == "scenario:base:v2"
        and row["metric_key"] == "driver_auto_gross_margin"
        and row["period"] == "FY2027E"
    ]
    assert len(changed) == 1
    assert changed[0]["value"] == pytest.approx(22.5)
    assert changed[0]["supersedes_id"] == (
        "assumption:base:v1:driver:driver_auto_gross_margin:FY2027E"
    )
    assert result["impact"]["FY2027E"]["delta_net_profit_parent_yi"] > 0
    assert result["impact"]["FY2027E"]["delta_value_at_exit_pe"] > 0


def test_action_files_reload_and_q5(action_store, tmp_path):
    service = ActionService(store=action_store, out_dir=tmp_path)
    service.update_assumption(
        "scenario:base:v1",
        "driver_auto_gross_margin",
        "FY2027E",
        22.5,
        actor="analyst:test",
        reason="test update",
        demo=True,
        created_at="2026-12-02T01:00:00Z",
    )
    for name in ("action_log.jsonl", "objects.jsonl", "links.jsonl", "scenarios.jsonl", "assumptions.jsonl", "status.json"):
        assert (tmp_path / name).exists()
    reloaded = OntologyStore.from_bundle(copy.deepcopy(action_store))
    reloaded.load_actions(tmp_path)
    q5 = reloaded.acceptance("q5")
    assert q5["available"] is True
    change = q5["changes"][0]
    assert change["actor"] == "analyst:test"
    assert change["old_value"] == pytest.approx(21.5)
    assert change["new_value"] == pytest.approx(22.5)
    assert change["impact"]["FY2027E"]["delta_value_at_exit_pe"] > 0
    assert reloaded.scenario_by_id["scenario:base:v1"]["status"] == "superseded"
    assert reloaded.scenario_by_id["scenario:base:v2"]["status"] == "draft"
    log = [
        json.loads(line)
        for line in (tmp_path / "action_log.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert log[0]["action_type"] == "UpdateAssumption"
    assert log[0]["input"]["supersedes_id"]


def test_approve_and_publish_actions(action_store, tmp_path):
    service = ActionService(store=action_store, out_dir=tmp_path)
    update = service.update_assumption(
        "scenario:base:v1",
        "driver_auto_gross_margin",
        "FY2027E",
        22.5,
        actor="analyst:test",
        reason="test update",
        created_at="2026-12-02T01:00:00Z",
    )
    approval = service.approve_scenario(
        update["new_scenario_id"],
        actor="approver:test",
        created_at="2026-12-02T01:05:00Z",
    )
    assert approval["action_type"] == "ApproveScenario"
    assert action_store.scenario_by_id["scenario:base:v2"]["status"] == "approved"
    assert action_store.scenario_by_id["scenario:base:v2"]["approved_by"] == "approver:test"
    assert action_store.scenario_by_id["scenario:base:v1"]["status"] == "superseded"

    publication = service.publish_scenario_valuation(
        update["new_scenario_id"],
        actor="approver:test",
        created_at="2026-12-02T01:10:00Z",
    )
    assert publication["action"]["action_type"] == "PublishValuation"
    valuation_id = publication["valuation_id"]
    assert valuation_id == "valuation:002594.SZ:base:v2:2026-12-01"
    row = next(item for item in action_store.valuation_rows if item["object_id"] == valuation_id)
    assert row["status"] == "published"
    assert row["published_at"] == "2026-12-02T01:10:00Z"
    assert row["scenario_id"] == "scenario:base:v2"
    old_valuation = next(
        item
        for item in action_store.valuation_rows
        if item["object_id"] == "valuation:002594.SZ:base:v1:2026-12-01"
    )
    assert old_valuation["status"] == "draft"
    status = json.loads((tmp_path / "status.json").read_text(encoding="utf-8"))
    assert status["scenarios"]["scenario:base:v2"]["status"] == "approved"
    assert status["valuations"][valuation_id]["status"] == "published"


def test_superseded_scenario_cannot_be_updated_or_approved(action_store, tmp_path):
    service = ActionService(store=action_store, out_dir=tmp_path)
    service.update_assumption(
        "scenario:base:v1",
        "driver_auto_gross_margin",
        "FY2027E",
        22.5,
        actor="analyst:test",
        created_at="2026-12-02T01:00:00Z",
    )
    with pytest.raises(ValueError):
        service.update_assumption(
            "scenario:base:v1",
            "driver_auto_gross_margin",
            "FY2027E",
            23.5,
            actor="analyst:test",
            created_at="2026-12-02T01:05:00Z",
        )
    with pytest.raises(ValueError):
        service.approve_scenario(
            "scenario:base:v1",
            actor="approver:test",
            created_at="2026-12-02T01:05:00Z",
        )


def test_publish_requires_approved_scenario(action_store, tmp_path):
    service = ActionService(store=action_store, out_dir=tmp_path)
    update = service.update_assumption(
        "scenario:base:v1",
        "driver_auto_gross_margin",
        "FY2027E",
        22.5,
        actor="analyst:test",
        created_at="2026-12-02T01:00:00Z",
    )
    with pytest.raises(ValueError):
        service.publish_scenario_valuation(
            update["new_scenario_id"],
            actor="approver:test",
            created_at="2026-12-02T01:05:00Z",
        )
    # Publishing the old v1 draft also fails because v1 is superseded.
    with pytest.raises(ValueError):
        service.publish_valuation(
            "valuation:002594.SZ:base:v1:2026-12-01",
            actor="approver:test",
            created_at="2026-12-02T01:05:00Z",
        )


def test_action_roles_are_enforced(action_store, tmp_path):
    service = ActionService(store=action_store, out_dir=tmp_path)
    with pytest.raises(PermissionError):
        service.update_assumption(
            "scenario:base:v1",
            "driver_auto_gross_margin",
            "FY2027E",
            22.5,
            actor="viewer:test",
            role="viewer",
        )
    with pytest.raises(PermissionError):
        service.approve_scenario("scenario:base:v1", actor="analyst:test", role="analyst")
    with pytest.raises(PermissionError):
        service.publish_valuation(
            "valuation:002594.SZ:base:v1:2026-12-01",
            actor="analyst:test",
            role="analyst",
        )


def test_rollback_creates_reverse_action(action_store, tmp_path):
    service = ActionService(store=action_store, out_dir=tmp_path)
    first = service.update_assumption(
        "scenario:base:v1",
        "driver_auto_gross_margin",
        "FY2027E",
        22.5,
        actor="analyst:test",
        reason="increase margin",
        created_at="2026-12-02T01:00:00Z",
    )
    rollback = service.rollback_last_update(
        actor="analyst:test",
        reason="rollback margin",
        created_at="2026-12-02T01:10:00Z",
    )
    assert rollback["new_scenario_id"] == "scenario:base:v3"
    v3 = [
        row
        for row in action_store.typed["assumption"]
        if row["scenario_id"] == "scenario:base:v3"
        and row["metric_key"] == "driver_auto_gross_margin"
        and row["period"] == "FY2027E"
    ][0]
    assert v3["value"] == pytest.approx(21.5)
    assert len([a for a in action_store.action_log if a["action_type"] == "UpdateAssumption"]) == 2
    assert first["new_scenario_id"] == "scenario:base:v2"


def test_cli_parser_exposes_ontology_action():
    args = build_parser().parse_args(
        [
            "ontology-action",
            "--scenario",
            "scenario:base:v1",
            "--metric",
            "driver_auto_gross_margin",
            "--period",
            "FY2027E",
            "--new-value",
            "22.5",
            "--actor",
            "analyst:test",
        ]
    )
    assert args.command == "ontology-action"
    assert args.func.__name__ == "cmd_ontology_action"
