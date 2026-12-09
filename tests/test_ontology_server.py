from __future__ import annotations

import json
import threading
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import urlopen

import pytest

from finval.cli import build_parser
from finval.ontology.api import OntologyStore
from finval.ontology.serve import make_server
from finval.paths import DATA_DIR

pytestmark = pytest.mark.requires_extracted


@pytest.fixture(scope="module")
def server():
    store = OntologyStore.from_dir(DATA_DIR / "ontology" / "002594")
    dashboard = DATA_DIR / "ontology" / "002594" / "ontology_dashboard.html"
    httpd = make_server("002594", port=0, store=store, dashboard=dashboard)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def _get(server, path):
    with urlopen(f"http://127.0.0.1:{server.server_port}{path}", timeout=20) as response:
        body = response.read()
        return response.status, response.headers.get("Content-Type", ""), body


def _json(server, path):
    status, content_type, body = _get(server, path)
    assert status == 200
    assert "application/json" in content_type
    return json.loads(body)


def test_summary_and_health(server):
    summary = _json(server, "/api/summary")
    assert summary["objects"] >= 6285
    assert summary["links"] >= 7385
    assert summary["assumptions"] >= 504
    assert summary["actions"] >= 3
    assert sum(summary["objects_by_type"].values()) == summary["objects"]
    assert sum(summary["links_by_type"].values()) == summary["links"]
    assert summary["pglite"]["passed"] is True
    assert _json(server, "/api/health")["ok"] is True


def test_acceptance_and_events(server):
    q1 = _json(server, "/api/acceptance?question=q1")
    assert q1["metrics"]["event_pe_jump_20d"]["value"] == pytest.approx(-16.8475, rel=1e-4)
    events = _json(server, "/api/events?type=earnings")["events"]
    assert len(events) == 19
    event_id = events[0]["event_id"]
    detail = _json(server, f"/api/events/{quote(event_id, safe='')}")
    assert len(detail["metrics"]) == 14


def test_assumptions_actions_and_checks(server):
    query = urlencode({"scenario_id": "scenario:base:v1", "period": "FY2027E"})
    assumptions = _json(server, f"/api/assumptions?{query}")["assumptions"]
    assert len(assumptions) == 25
    assert all(row["unit"] in {"%", "天", "亿元", "千元/辆"} for row in assumptions)
    actions = _json(server, "/api/actions")["actions"]
    assert len(actions) == 3
    checks = _json(server, "/api/checks")
    assert checks["passed"] is True
    assert len(checks["checks"]) == 32


def test_objects_search_lineage_and_dashboard(server):
    obj = _json(server, "/api/objects/company:BYD")
    assert obj["object"]["object_type"] == "Company"
    search = _json(server, f"/api/search?q={quote('毛利率')}")
    assert search["objects"]
    lineage = _json(server, "/api/lineage/metric:pe_ttm_a:2026-06-30:v1")
    dependency_ids = {row["dependency_id"] for row in lineage["lineage"]}
    assert len(dependency_ids) == 7
    assert any(item.startswith("fact:") for item in dependency_ids)
    status, content_type, body = _get(server, "/")
    assert status == 200
    assert "text/html" in content_type
    assert "比亚迪估值 + 事件本体" in body.decode("utf-8")


def test_ttm_valuation_and_rollforward(server):
    ttm = _json(server, "/api/ttm?period=H1_2026&account_key=net_profit_parent")
    assert ttm["value_kyuan"] == pytest.approx(29_433_897.0)
    query = urlencode(
        {
            "security_id": "security:002594.SZ",
            "scenario_id": "scenario:base:v1",
            "as_of": "2026-12-01",
        }
    )
    valuation = _json(server, f"/api/valuation?{query}")["valuation"]
    assert valuation["pe"] == pytest.approx(18.5832, rel=1e-4)
    roll = _json(server, f"/api/scenarios/{quote('scenario:base:v1', safe='')}/rollforward")
    assert roll["periods"]["FY2027E"]["net_profit_parent_yi"] == pytest.approx(373.5543, rel=1e-4)


def test_drivers_and_rollforward_overrides(server):
    drivers = _json(server, "/api/drivers")["drivers"]
    assert len(drivers) == 28
    assert any(
        row["key"] == "driver_auto_gross_margin" and row["unit"] == "%"
        for row in drivers
    )

    overrides = json.dumps(
        [{"metric": "volume_growth", "period": "FY2027E", "value": -1}]
    )
    path = (
        f"/api/scenarios/{quote('scenario:base:v1', safe='')}/rollforward?"
        + urlencode({"overrides": overrides})
    )
    roll = _json(server, path)
    assert roll["overrides"][0]["mode"] == "flat"
    assert roll["overrides"][0]["applied_value"] == pytest.approx(-0.01)
    assert roll["periods"]["FY2027E"]["net_profit_parent_yi"] == pytest.approx(
        349.823193, rel=1e-6
    )


def test_invalid_overrides_is_400(server):
    overrides = json.dumps({"years": {"2099": {"volume_growth": 0.1}}})
    path = (
        f"/api/scenarios/{quote('scenario:base:v1', safe='')}/rollforward?"
        + urlencode({"overrides": overrides})
    )
    with pytest.raises(HTTPError) as exc:
        _get(server, path)
    assert exc.value.code == 400


def test_unknown_endpoint_is_404(server):
    with pytest.raises(Exception) as exc:
        _get(server, "/api/nope")
    assert "404" in str(exc.value)


def test_server_cli_parser():
    args = build_parser().parse_args(["ontology-serve", "--port", "8123"])
    assert args.command == "ontology-serve"
    assert args.port == 8123
    assert args.func.__name__ == "cmd_ontology_serve"
