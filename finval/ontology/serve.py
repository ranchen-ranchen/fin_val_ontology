"""Local read-only JSON API for the ontology demo.

The server binds to 127.0.0.1 only.  It is deliberately unauthenticated: the
project is a personal/demo tool, not a multi-user service.  Do not expose it
on a LAN or the public internet.
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from finval.ontology.api import OntologyStore
from finval.paths import DATA_DIR


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(
        payload, ensure_ascii=False, default=str, allow_nan=False
    ).encode("utf-8")


def _summary(store: OntologyStore, code: str) -> dict[str, Any]:
    from collections import Counter

    checks = None
    path = DATA_DIR / "ontology" / code / "pglite_check.json"
    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))
        checks = {
            "passed": raw.get("passed"),
            "checks": len(raw.get("checks", [])),
            "known_gaps": raw.get("known_gaps", []),
        }
    return {
        "company": code,
        "objects": len(store.objects),
        "links": len(store.links),
        "objects_by_type": dict(sorted(Counter(o["object_type"] for o in store.objects).items())),
        "links_by_type": dict(sorted(Counter(l["link_type"] for l in store.links).items())),
        "facts": len(store.typed["fact"]),
        "filings": len(store.typed["filing"]),
        "events": len(store.typed["event"]),
        "assumptions": len(store.typed["assumption"]),
        "actions": len(store.action_log),
        "pglite": checks,
    }


def _event_list(store: OntologyStore, event_type: str | None) -> list[dict[str, Any]]:
    rows = []
    for event in store.typed["event"]:
        if event_type and event["event_type"] != event_type:
            continue
        impact = store.event_impact(event["object_id"])
        metrics = impact["metrics"]
        rows.append(
            {
                "event_id": event["object_id"],
                "date": event["announce_date"],
                "reaction_date": event["market_reaction_date"],
                "type": event["event_type"],
                "title": event["title"],
                "mechanical": event["mechanical"],
                "direction": event["direction"],
                "price_1d": (metrics.get("event_price_1d") or {}).get("value"),
                "pe_jump_1d": (metrics.get("event_pe_jump_1d") or {}).get("value"),
                "mc_change_yi": (metrics.get("event_mc_change_yi") or {}).get("value"),
            }
        )
    rows.sort(key=lambda row: (row["date"], row["event_id"]), reverse=True)
    return rows


def make_server(
    code: str = "002594",
    *,
    port: int = 8001,
    dashboard: str | Path | None = None,
    store: OntologyStore | None = None,
) -> ThreadingHTTPServer:
    store = store or OntologyStore.from_dir(DATA_DIR / "ontology" / code)
    dashboard_path = Path(dashboard) if dashboard else DATA_DIR / "ontology" / code / "ontology_dashboard.html"

    class Handler(BaseHTTPRequestHandler):
        server_version = "finval-ontology/0.1"

        def _send(self, payload: bytes, status: int = 200, content_type: str = "application/json; charset=utf-8") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        def _json(self, payload: Any, status: int = 200) -> None:
            self._send(_json_bytes(payload), status)

        def _error(self, status: int, message: str) -> None:
            self._json({"error": message}, status)

        def do_GET(self) -> None:  # noqa: N802 - http.server API
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            query = parse_qs(parsed.query)
            try:
                if path in {"/", "/index.html"}:
                    if dashboard_path.exists():
                        data = dashboard_path.read_bytes()
                        self._send(data, content_type="text/html; charset=utf-8")
                    else:
                        self._json(_summary(store, code))
                    return
                if path == "/api/summary":
                    self._json(_summary(store, code))
                    return
                if path == "/api/health":
                    self._json({"ok": True})
                    return
                if path == "/api/checks":
                    checks_path = DATA_DIR / "ontology" / code / "pglite_check.json"
                    if not checks_path.exists():
                        self._error(404, "pglite_check.json not found")
                        return
                    self._json(json.loads(checks_path.read_text(encoding="utf-8")))
                    return
                if path == "/api/acceptance":
                    question = (query.get("question") or ["all"])[0]
                    if question not in {"all", "q1", "q2", "q3", "q4", "q5"}:
                        self._error(400, f"unknown question: {question}")
                        return
                    cache = getattr(self.server, "acceptance_cache", None)
                    if cache is None:
                        cache = {}
                        self.server.acceptance_cache = cache
                    if question not in cache:
                        cache[question] = store.acceptance(question)
                    self._json(cache[question])
                    return
                if path == "/api/events":
                    event_type = (query.get("type") or [None])[0]
                    self._json({"events": _event_list(store, event_type)})
                    return
                if path.startswith("/api/events/"):
                    event_id = unquote(path.removeprefix("/api/events/"))
                    try:
                        self._json(store.event_impact(event_id))
                    except KeyError:
                        self._error(404, f"event not found: {event_id}")
                    return
                if path == "/api/drivers":
                    from finval.agent.overrides import load_driver_registry

                    self._json({"drivers": list(load_driver_registry().values())})
                    return
                if path == "/api/scenarios":
                    include_drivers = (query.get("drivers") or ["0"])[0] in {"1", "true", "yes"}
                    rows = []
                    for row in store.typed["scenario"]:
                        item = {
                            key: row[key]
                            for key in (
                                "object_id",
                                "name",
                                "scenario_version",
                                "status",
                                "as_of",
                                "owner",
                                "currency",
                                "supersedes_id",
                                "approved_by",
                                "approved_at",
                            )
                        }
                        if include_drivers:
                            item["drivers"] = row.get("drivers")
                        rows.append(item)
                    self._json({"scenarios": rows})
                    return
                if path == "/api/assumptions":
                    scenario_id = (query.get("scenario_id") or [None])[0]
                    period = (query.get("period") or [None])[0]
                    metric_key = (query.get("metric_key") or [None])[0]
                    rows = []
                    for row in store.typed["assumption"]:
                        if scenario_id and row["scenario_id"] != scenario_id:
                            continue
                        if period and row["period"] != period:
                            continue
                        if metric_key and row["metric_key"] != metric_key:
                            continue
                        rows.append(
                            {
                                "object_id": row["object_id"],
                                "scenario_id": row["scenario_id"],
                                "metric_key": row["metric_key"],
                                "period": row["period"],
                                "value": row["value"],
                                "unit": row["unit"],
                                "method": row["method"],
                                "confidence": row["confidence"],
                                "owner": row["owner"],
                                "supersedes_id": row["supersedes_id"],
                            }
                        )
                    rows.sort(key=lambda row: (row["scenario_id"], row["period"], row["metric_key"]))
                    self._json({"assumptions": rows})
                    return
                if path == "/api/actions":
                    self._json({"actions": store.action_log})
                    return
                if path == "/api/ttm":
                    period = (query.get("period") or [None])[0]
                    account_key = (query.get("account_key") or [None])[0]
                    if not period or not account_key:
                        self._error(400, "period and account_key are required")
                        return
                    statement = (query.get("statement") or ["is"])[0]
                    known_at = (query.get("known_at") or [None])[0]
                    self._json(
                        {
                            "period": period,
                            "account_key": account_key,
                            "statement": statement,
                            "known_at": known_at,
                            "value_kyuan": store.ttm(period, account_key, statement, known_at),
                        }
                    )
                    return
                if path == "/api/valuation":
                    security_id = (query.get("security_id") or [None])[0]
                    scenario_id = (query.get("scenario_id") or [None])[0]
                    as_of = (query.get("as_of") or [None])[0]
                    if not security_id or not scenario_id or not as_of:
                        self._error(400, "security_id, scenario_id and as_of are required")
                        return
                    row = store.valuation(security_id, scenario_id, as_of)
                    if row is None:
                        self._error(404, "valuation not found")
                        return
                    self._json({"valuation": row})
                    return
                if path.startswith("/api/scenarios/") and path.endswith("/rollforward"):
                    scenario_id = unquote(path.removeprefix("/api/scenarios/").removesuffix("/rollforward"))
                    if scenario_id not in store.scenario_by_id:
                        self._error(404, f"scenario not found: {scenario_id}")
                        return
                    exit_pe = float((query.get("exit_pe") or ["15"])[0])
                    overrides_raw = (query.get("overrides") or [None])[0]
                    overrides = None
                    if overrides_raw:
                        try:
                            overrides = json.loads(overrides_raw)
                        except json.JSONDecodeError as exc:
                            self._error(400, f"overrides must be valid JSON: {exc}")
                            return
                    self._json(
                        store.scenario_rollforward(
                            scenario_id, overrides, exit_pe=exit_pe
                        )
                    )
                    return
                if path == "/api/search":
                    text = (query.get("q") or [""])[0].strip().lower()
                    limit = int((query.get("limit") or ["20"])[0])
                    limit = max(1, min(limit, 100))
                    rows = []
                    for obj in store.objects:
                        haystack = f"{obj['object_id']} {obj.get('display_name', '')} {obj.get('object_type', '')}".lower()
                        if text and text not in haystack:
                            continue
                        rows.append(
                            {
                                "object_id": obj["object_id"],
                                "object_type": obj["object_type"],
                                "display_name": obj.get("display_name"),
                            }
                        )
                        if len(rows) >= limit:
                            break
                    self._json({"objects": rows, "query": text})
                    return
                if path.startswith("/api/objects/"):
                    object_id = unquote(path.removeprefix("/api/objects/"))
                    obj = store.object_by_id.get(object_id)
                    if obj is None:
                        self._error(404, f"object not found: {object_id}")
                        return
                    outgoing = [
                        link
                        for link in store.links_by_from.get(object_id, [])
                    ]
                    incoming = [
                        link for link in store.links if link["to_object_id"] == object_id
                    ]
                    self._json({"object": obj, "outgoing": outgoing, "incoming": incoming})
                    return
                if path.startswith("/api/lineage/"):
                    metric_id = unquote(path.removeprefix("/api/lineage/"))
                    self._json({"metric_id": metric_id, "lineage": store.lineage(metric_id)})
                    return
                self._error(404, f"unknown endpoint: {path}")
            except (ValueError, KeyError) as exc:
                self._error(400, str(exc))
            except Exception as exc:  # noqa: BLE001 - API should return JSON
                self._error(500, f"{type(exc).__name__}: {exc}")

        def log_message(self, fmt: str, *args: Any) -> None:
            print(f"[ontology-api] {self.address_string()} {fmt % args}")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server


def serve(
    code: str = "002594",
    *,
    port: int = 8001,
    dashboard: str | Path | None = None,
) -> None:
    server = make_server(code, port=port, dashboard=dashboard)
    print(f"ontology API: http://127.0.0.1:{server.server_port}")
    print("read-only, local-only, no authentication; press Ctrl+C to stop")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
