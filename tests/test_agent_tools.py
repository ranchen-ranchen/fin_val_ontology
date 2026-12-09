from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from finval.agent.tools import (
    TOOLS,
    call_tool,
    forecast,
    get_object,
    lineage,
    list_drivers,
    list_events,
    main,
    rollforward,
    search_objects,
    summary,
    ttm,
)
from finval.serialization import to_jsonable

pytestmark = pytest.mark.requires_extracted


def test_summary_and_driver_registry():
    result = summary("002594")
    assert result["objects"] >= 6285
    assert result["facts"] == 4513
    assert result["pglite"]["passed"] is True
    assert sum(result["objects_by_type"].values()) == result["objects"]

    drivers = list_drivers()
    assert len(drivers) == 28
    by_key = {row["key"]: row for row in drivers}
    assert by_key["driver_auto_gross_margin"]["unit"] == "%"
    assert by_key["driver_dio"]["unit"] == "天"


def test_rollforward_accepts_flat_overrides():
    result = rollforward(
        "002594",
        "scenario:base:v1",
        [{"metric": "volume_growth", "period": "FY2027E", "value": -1}],
    )
    assert result["overrides"][0]["applied_value"] == pytest.approx(-0.01)
    assert result["periods"]["FY2027E"]["net_profit_parent_yi"] == pytest.approx(
        349.823193, rel=1e-6
    )
    assert result["checks"]["max_balance_delta"] < 1e-5
    assert result["checks"]["max_cash_flow_delta"] < 1e-5


def test_forecast_returns_tables_and_override_audit():
    result = forecast(
        "002594",
        "base",
        [{"metric": "volume_growth", "period": "FY2027E", "value": -1}],
    )
    assert set(result["tables"]) == {"is", "bs", "cf", "checks"}
    converted = to_jsonable(result)
    rows = {row["period"]: row for row in converted["tables"]["is"]}
    assert rows["FY2027E"]["net_profit_parent"] == pytest.approx(
        34_982_319.26194, rel=1e-9
    )
    assert result["overrides_applied"][0]["unit"] == "%"
    json.dumps(converted, allow_nan=False)


def test_event_and_lineage_tools():
    events = list_events("002594", "earnings")
    assert len(events) == 19
    assert events[0]["type"] == "earnings"

    result = lineage("002594", "metric:pe_ttm_a:2026-06-30:v1")
    ids = {row["dependency_id"] for row in result["lineage"]}
    assert any(item.startswith("fact:") for item in ids)

    ttm_result = ttm("002594", "H1_2026", "net_profit_parent")
    assert ttm_result["value_kyuan"] == pytest.approx(29_433_897.0)

    objects = search_objects("002594", "毛利率", limit=5)
    assert objects
    obj = get_object("002594", "company:BYD")
    assert obj["object"]["object_type"] == "Company"
    assert obj["outgoing"]


def test_to_jsonable_is_strict_json():
    payload = {
        "nan": float("nan"),
        "inf": float("inf"),
        "ts": pd.Timestamp("2026-12-02"),
        "np_int": np.int64(3),
        "np_float": np.float64(1.5),
        "df": pd.DataFrame([{"a": 1.0, "b": float("nan")}]),
        "series": pd.Series({"x": 1, "y": 2}),
    }
    converted = to_jsonable(payload)
    assert converted["nan"] is None
    assert converted["inf"] is None
    assert converted["ts"].startswith("2026-12-02")
    assert converted["np_int"] == 3
    assert converted["np_float"] == 1.5
    assert converted["df"] == [{"a": 1.0, "b": None}]
    assert converted["series"] == {"x": 1, "y": 2}
    json.dumps(converted, allow_nan=False)


def test_call_tool_unknown_name():
    with pytest.raises(KeyError):
        call_tool("does-not-exist", {})
    assert "rollforward" in TOOLS


def test_tools_cli_list_and_call(capsys):
    assert main(["list"]) == 0
    listing = json.loads(capsys.readouterr().out)
    assert "rollforward" in listing
    assert "summary" in listing

    assert main(["call", "summary"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["facts"] == 4513

    assert main(["call", "does-not-exist"]) == 1
    error = capsys.readouterr().err
    assert "unknown tool" in error
