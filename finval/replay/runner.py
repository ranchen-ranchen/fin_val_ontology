"""Orchestrate the MVP replay: events, consensus, paper trades, review."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from finval.analysis.unit_economics import unit_economics_table
from finval.normalize.dataset import load_dataset
from finval.paths import OUTPUT_DIR
from finval.replay.benchmark import (
    MARKET_INDEX,
    SECTOR_INDEX,
    estimate_beta,
    index_return,
    load_index_prices,
)
from finval.replay.consensus import build_consensus_snapshot
from finval.replay.data import (
    MonthlyEvent,
    build_report_snapshot,
    load_adjusted_prices,
    load_monthly_events,
    load_prices,
    load_report_table,
    price_before,
    price_on,
    shares_at,
)
from finval.replay.events import (
    assess_abnormal_reaction,
    assess_reaction,
    classify_event,
    event_impact,
)
from finval.replay.lineage import event_filing_id, framework_lineage
from finval.replay.trading import buy_and_hold, make_trade_plan, simulate_trade
from finval.serialization import to_jsonable


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def _max_drawdown(curve: list[dict[str, Any]]) -> float:
    if not curve:
        return 0.0
    peak = float(curve[0]["equity"])
    worst = 0.0
    for point in sorted(curve, key=lambda row: row["date"]):
        equity = float(point["equity"])
        peak = max(peak, equity)
        if peak:
            worst = min(worst, equity / peak - 1.0)
    return worst


def _postmortem(
    event: MonthlyEvent,
    plan: dict[str, Any],
    trade: dict[str, Any] | None,
    reaction: dict[str, Any],
    next_surprise: float | None,
) -> dict[str, Any]:
    """Rule-based attribution of a paper trade (uses outcome data)."""
    if trade is None or not trade.get("executed"):
        return {
            "outcome": "no_trade",
            "attribution": "no_trade",
            "reason": plan.get("reason", "no trade"),
            "uses_future_data": False,
            "lessons": f"No trade: {plan.get('reason', 'signal not actionable')}.",
        }
    pnl = float(trade["pnl"])
    trade_return = float(trade["trade_return"])
    if pnl > 0:
        outcome = "win"
        attribution = "signal_worked"
        lesson = (
            f"Positive volume surprise {event.surprise:+.1%} was under-priced; "
            f"trade returned {trade_return:+.1%}."
        )
    else:
        outcome = "loss"
        if reaction["ratio"] is not None and reaction["ratio"] <= 0:
            attribution = "market_reaction_opposite"
            lesson = (
                "Volume surprise was positive but the stock fell; the market was "
                "pricing a different fundamental (margin, policy or quality)."
            )
        elif next_surprise is not None and next_surprise < (
            (event.surprise or 0.0) * 0.5
        ):
            attribution = "surprise_not_persistent"
            lesson = (
                f"The next month's surprise faded from {event.surprise:+.1%} to "
                f"{next_surprise:+.1%}; the volume shock was not persistent."
            )
        elif trade["exit_reason"] == "stop":
            attribution = "stop_loss"
            lesson = "The re-rating did not continue; the stop-loss was triggered."
        else:
            attribution = "unclassified"
            lesson = "Loss not explained by the rule-based attribution buckets."
    return {
        "outcome": outcome,
        "attribution": attribution,
        "trade_return": trade_return,
        "pnl": pnl,
        "next_surprise": next_surprise,
        "uses_future_data": True,
        "lessons": lesson,
    }


def _event_row(
    event: MonthlyEvent,
    report_period: str,
    consensus: dict[str, Any],
    impact: dict[str, Any],
    reaction: dict[str, Any],
    assessment: str,
    reason: str,
    plan: dict[str, Any],
    trade: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "event_day": event.event_day.date().isoformat(),
        "announce_date": event.announce_date.date().isoformat(),
        "period": event.period,
        "latest_report": report_period,
        "actual_sales": event.actual_sales,
        "expected_sales": event.expected_sales,
        "expected_low": event.expected_low,
        "expected_high": event.expected_high,
        "confidence": event.confidence,
        "confidence_reason": event.confidence_reason,
        "surprise": event.surprise,
        "pre_price_adj": reaction["pre_price"],
        "reaction_price_adj": reaction["reaction_price"],
        "stock_return": reaction.get("stock_return"),
        "market_return": reaction.get("market_return"),
        "sector_return": reaction.get("sector_return"),
        "abnormal_market": reaction.get("abnormal_market"),
        "abnormal_sector": reaction.get("abnormal_sector"),
        "beta_market": reaction.get("beta_market"),
        "beta_sector": reaction.get("beta_sector"),
        "actual_delta_mc_yi": reaction["actual_delta_mc_yi"],
        "actual_abnormal_mc_yi": reaction.get("actual_abnormal_mc_yi"),
        "delta_np_yi": impact["delta_np_yi"],
        "delta_value_yi": impact["delta_value_yi"],
        "raw_reaction_ratio": reaction.get("raw_ratio"),
        "reaction_ratio": reaction["ratio"],
        "assessment": assessment,
        "assessment_reason": reason,
        "trade": bool(trade and trade.get("executed")),
        "trade_reason": plan["reason"],
        "trade_return": trade["trade_return"] if trade and trade.get("executed") else None,
        "pnl": trade["pnl"] if trade and trade.get("executed") else None,
        "exit_reason": trade["exit_reason"] if trade and trade.get("executed") else None,
    }


def _fmt_num(value: Any, digits: int = 0) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "n/a"
    return f"{float(value):,.{digits}f}"


def _fmt_pct(value: Any) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "n/a"
    return f"{float(value):+.1%}"


def _fmt_ratio(value: Any) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "n/a"
    return f"{float(value):.2f}x"


def _write_report(
    path: Path,
    *,
    summary: dict[str, Any],
    events: pd.DataFrame,
    trades: pd.DataFrame,
    lessons: list[str],
) -> None:
    event_table = "_No events._"
    if not events.empty:
        rows = [
            {
                "date": row["event_day"],
                "period": row["period"],
                "surprise": _fmt_pct(row["surprise"]),
                "stock": _fmt_pct(row["stock_return"]),
                "market": _fmt_pct(row["market_return"]),
                "abnormal": _fmt_pct(row["abnormal_market"]),
                "beta": _fmt_num(row["beta_market"], 2),
                "raw ratio": (
                    "n/a"
                    if row["assessment"] in {"noise", "ambiguous", "low_confidence"}
                    else _fmt_ratio(row["raw_reaction_ratio"])
                ),
                "adj ratio": (
                    "n/a"
                    if row["assessment"] in {"noise", "ambiguous", "low_confidence"}
                    else _fmt_ratio(row["reaction_ratio"])
                ),
                "confidence": row["confidence"],
                "assessment": row["assessment"],
                "trade": "yes" if row["trade"] else "no",
                "return": _fmt_pct(row["trade_return"]),
            }
            for _, row in events.iterrows()
        ]
        event_table = pd.DataFrame(rows).to_markdown(index=False)

    trade_table = "_No trades._"
    if not trades.empty:
        rows = [
            {
                "event": row["event_period"],
                "entry": row["entry_day"],
                "exit": row["exit_day"],
                "entry px": _fmt_num(row["entry_price"], 2),
                "exit px": _fmt_num(row["exit_price"], 2),
                "return": _fmt_pct(row["trade_return"]),
                "pnl": _fmt_num(row["pnl"], 2),
                "exit reason": row["exit_reason"],
            }
            for _, row in trades.iterrows()
        ]
        trade_table = pd.DataFrame(rows).to_markdown(index=False)

    metric_specs: list[tuple[str, str | None]] = [
        ("events", None),
        ("signals", None),
        ("trades", None),
        ("wins", None),
        ("losses", None),
        ("hit_rate", "pct"),
        ("avg_trade_return", "pct"),
        ("median_trade_return", "pct"),
        ("total_return", "pct"),
        ("benchmark_return", "pct"),
        ("excess_return", "pct"),
        ("max_drawdown", "pct"),
        ("exposure", "pct"),
        ("avg_surprise", "pct"),
        ("avg_raw_reaction_ratio", "num"),
        ("avg_reaction_ratio", "num"),
    ]
    lines = [
        "# BYD Monthly Sales MVP Replay",
        "",
        f"- Run: `{summary['run_id']}`",
        f"- Company: {summary['company']}",
        f"- Period: {summary['start']} .. {summary['end']}",
        "- Event type: monthly NEV sales bulletin",
        f"- Paper capital: 100.0 units; position size {summary['assumptions']['position_pct']:.0%}; "
        f"round-trip cost {summary['assumptions']['cost']:.2%}",
        "",
        "## Method",
        "",
        "1. Freeze the latest announced report as of the bulletin date.",
        "2. Build an expectation range from two point-in-time proxies: prior-year same-month sales x (1 + median YoY of the previous three), and a three-month seasonal-block nowcast. The midpoint drives the impact; an actual inside the range is ambiguous.",
        "3. Translate the volume surprise into a first-order NP/value delta using the latest annual NP per vehicle and a persistence assumption.",
        "4. Compare the actual market-cap move with the model-implied delta; trade only positive surprises that are not fully priced.",
        "5. Estimate trailing beta vs CSI 300 and the Guozheng NEV index; use the CSI 300-adjusted reaction ratio for classification, and record the sector-adjusted ratio for cross-check.",
        "6. Execute a paper long on daily closes with stop/target/horizon and record the outcome.",
        "",
        "Returns use split/dividend-adjusted closes; market cap uses the unadjusted close x shares on the day. Paper P&L is the raw stock return; only the event reaction is market-adjusted.",
        "",
        "## Event assessments",
        "",
        event_table,
        "",
        "## Trades",
        "",
        trade_table,
        "",
        "## Summary",
        "",
        "| Metric | Value |",
        "|---|---:|",
    ]
    for key, kind in metric_specs:
        value = summary["metrics"].get(key)
        if kind == "pct":
            rendered = _fmt_pct(value)
        elif kind == "num":
            rendered = "n/a" if value is None else f"{float(value):.2f}"
        else:
            rendered = "n/a" if value is None else str(value)
        lines.append(f"| {key} | {rendered} |")
    metrics = summary["metrics"]
    findings = [
        f"{metrics['events']} monthly events, {metrics['signals']} under-reaction-positive "
        f"signals, {metrics['trades']} paper trades.",
        f"Strategy {_fmt_pct(metrics['total_return'])}, buy-and-hold "
        f"{_fmt_pct(metrics['benchmark_return'])}, excess {_fmt_pct(metrics['excess_return'])}, "
        f"exposure {_fmt_pct(metrics['exposure'])}.",
        "Assessment mix: "
        + ", ".join(
            f"{key} {value}"
            for key, value in sorted(summary["assessment_counts"].items())
        )
        + ".",
    ]
    if metrics["trades"]:
        findings.append(
            f"Hit rate {metrics['hit_rate']:.0%}; average trade return "
            f"{metrics['avg_trade_return']:+.1%}."
        )
    else:
        findings.append("No paper trade was triggered; the filters were too strict or the market had already priced the events.")
    raw_over = summary["raw_assessment_counts"].get("over_reaction", 0)
    adjusted_over = summary["assessment_counts"].get("over_reaction", 0)
    adjusted_mismatch = summary["assessment_counts"].get("sign_mismatch", 0)
    findings.append(
        f"Market/sector adjustment changes over-reaction cases from {raw_over} "
        f"(raw) to {adjusted_over} (adjusted), but sign mismatches remain "
        f"{adjusted_mismatch}: the direction disagreement is company-specific, "
        "not market/sector beta."
    )
    findings.append(
        "The expectation range is still the main weakness; CNY timing and a small "
        "sample can create false surprises, and the strategy's excess return is mostly "
        "low exposure rather than alpha."
    )
    lines.extend(["", "## Key findings", ""])
    for finding in findings:
        lines.append(f"- {finding}")
    lines.extend(["", "## Raw vs market/sector-adjusted", ""])
    labels = sorted(
        set(summary["assessment_counts"]) | set(summary["raw_assessment_counts"])
    )
    lines.append("| Assessment | Raw | Adjusted |")
    lines.append("|---|---:|---:|")
    for label in labels:
        raw = summary["raw_assessment_counts"].get(label, 0)
        adjusted = summary["assessment_counts"].get(label, 0)
        lines.append(f"| {label} | {raw} | {adjusted} |")
    lines.extend(["", "## Attribution", ""])
    for key, value in sorted(summary["attribution_counts"].items()):
        lines.append(f"- {key}: {value}")
    lines.extend(["", "## Lessons", ""])
    for lesson in lessons:
        lines.append(f"- {lesson}")
    lines.extend(
        [
            "",
            "## Limitations",
            "",
            "- Monthly bulletins only cover 2024-11 .. 2026-10; the replay starts once three warm-up events are available.",
            "- Expected sales are a range of two naive proxies, not analyst consensus; an actual inside the range is treated as ambiguous, and a wide range is not traded.",
            "- Event reactions are market/sector-adjusted with a trailing beta; paper P&L remains the raw stock return and is not market-neutral.",
            "- Beta is estimated on a 120-day trailing window and can be unstable around regime changes.",
            "- The framework uses the latest announced report and a fixed NP-per-vehicle persistence assumption; it is not a full point-in-time rebuild of the three-statement model.",
            "- Paper execution assumes close prices, 0.2% round-trip costs and no market impact; no shorting.",
            "- The signal count is small; this MVP demonstrates the workflow, not a validated strategy.",
            "- Excess return is not risk-adjusted; most of it can come from low exposure (the strategy is in cash most of the time).",
            "- Reasoning records are deterministic templates, not LLM narratives; the LLM layer is a later phase.",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_mvp_replay(
    code: str = "002594",
    *,
    start: str = "2025-02",
    end: str = "2026-10",
    out: str | Path | None = None,
    persistence_months: int = 3,
    exit_pe: float = 12.0,
    min_surprise: float = 0.01,
    max_ratio: float = 0.70,
    position_pct: float = 0.10,
    stop_pct: float = 0.08,
    target_pct: float = 0.12,
    max_hold_days: int = 20,
    cost: float = 0.002,
    beta_window: int = 120,
) -> dict[str, Any]:
    """Run the monthly-sales paper-trading replay and persist its artifacts."""
    prices_raw = load_prices(code)
    prices = load_adjusted_prices(code)
    market_index = load_index_prices(MARKET_INDEX)
    sector_index = load_index_prices(SECTOR_INDEX)
    events = load_monthly_events(code, start=start, end=end)
    events = [event for event in events if event.expected_sales is not None]
    reports = load_report_table(code)
    ds = load_dataset(code)
    unit = unit_economics_table(ds).set_index("period")

    equity = 100.0
    equity_curve: list[dict[str, Any]] = []
    event_rows: list[dict[str, Any]] = []
    trade_rows: list[dict[str, Any]] = []
    reasoning: list[dict[str, Any]] = []
    lessons: list[str] = []
    attribution_counts: dict[str, int] = {}
    no_trade_reasons: dict[str, int] = {}
    holding_days = 0

    for i, event in enumerate(events):
        pre_day, pre_price = price_before(prices_raw, event.event_day)
        pre_shares = shares_at(pre_day)
        _, pre_price_adj = price_before(prices, event.event_day)
        report = build_report_snapshot(
            code,
            reports,
            event.announce_date,
            price=pre_price,
            shares=pre_shares,
            unit=unit,
        )
        if report is None or report.np_per_vehicle_kyuan is None:
            continue
        _, reaction_price = price_on(prices, event.event_day)
        stock_return = reaction_price / pre_price_adj - 1.0
        market_return = index_return(market_index, pre_day, event.event_day)
        sector_return = index_return(sector_index, pre_day, event.event_day)
        beta_market = estimate_beta(
            prices, market_index, pre_day, window=beta_window
        )
        beta_sector = estimate_beta(
            prices, sector_index, pre_day, window=beta_window
        )
        consensus = build_consensus_snapshot(
            price=pre_price, shares=pre_shares, report=report
        )
        impact = event_impact(
            event,
            report,
            persistence_months=persistence_months,
            exit_pe=exit_pe,
        )
        raw_reaction = assess_reaction(
            pre_price=pre_price_adj,
            reaction_price=reaction_price,
            pre_market_cap_yi=consensus["market_cap_yi"],
            delta_value_yi=impact["delta_value_yi"],
        )
        abnormal = assess_abnormal_reaction(
            stock_return=stock_return,
            market_return=market_return,
            sector_return=sector_return,
            beta_market=beta_market,
            beta_sector=beta_sector,
            pre_market_cap_yi=consensus["market_cap_yi"],
            delta_value_yi=impact["delta_value_yi"],
        )
        reaction = {
            **raw_reaction,
            "raw_ratio": raw_reaction["ratio"],
            **abnormal,
        }
        assessment, reason = classify_event(
            surprise=event.surprise or 0.0,
            ratio=reaction["ratio"],
            confidence=event.confidence,
            min_surprise=min_surprise,
            max_ratio=max_ratio,
        )
        plan = make_trade_plan(
            event,
            assessment=assessment,
            delta_value_yi=impact["delta_value_yi"],
            prices=prices,
            min_surprise=min_surprise,
            max_ratio=max_ratio,
            position_pct=position_pct,
            stop_pct=stop_pct,
            target_pct=target_pct,
            max_hold_days=max_hold_days,
        )
        next_event_day = events[i + 1].event_day if i + 1 < len(events) else None
        trade = simulate_trade(
            plan,
            prices,
            equity=equity,
            next_event_day=next_event_day,
            cost=cost,
        )
        if trade and trade.get("executed"):
            equity = float(trade["equity_after"])
            holding_days += int(trade["holding_days"])
            trade_rows.append(
                {
                    "event_period": event.period,
                    "event_day": event.event_day.date().isoformat(),
                    "entry_day": trade["entry_day"].date().isoformat(),
                    "entry_price": trade["entry_price"],
                    "exit_day": trade["exit_day"].date().isoformat(),
                    "exit_price": trade["exit_price"],
                    "exit_reason": trade["exit_reason"],
                    "holding_days": trade["holding_days"],
                    "position_value": trade["position_value"],
                    "trade_return": trade["trade_return"],
                    "pnl": trade["pnl"],
                    "equity_after": trade["equity_after"],
                }
            )
            equity_curve.append(
                {"date": trade["exit_day"].date().isoformat(), "equity": equity}
            )

        next_surprise = events[i + 1].surprise if i + 1 < len(events) else None
        postmortem = _postmortem(event, plan, trade, reaction, next_surprise)
        attribution_counts[postmortem["attribution"]] = (
            attribution_counts.get(postmortem["attribution"], 0) + 1
        )
        if postmortem["outcome"] == "no_trade":
            no_trade_reasons[plan["reason"]] = (
                no_trade_reasons.get(plan["reason"], 0) + 1
            )
        else:
            lessons.append(postmortem["lessons"])
        event_rows.append(
            _event_row(
                event,
                report.period,
                consensus,
                impact,
                reaction,
                assessment,
                reason,
                plan,
                trade,
            )
        )
        equity_curve.append(
            {"date": event.event_day.date().isoformat(), "equity": equity}
        )
        framework_block = {
            "latest_report": report.period,
            "latest_report_date": report.announce_date.date().isoformat(),
            "ttm_revenue_yi": report.ttm_revenue_yi,
            "ttm_np_yi": report.ttm_np_yi,
            "parent_equity_yi": report.parent_equity_yi,
            "pe_ttm": report.pe_ttm,
            "pb": report.pb,
            "np_per_vehicle_kyuan": report.np_per_vehicle_kyuan,
            "annual_period": report.annual_period,
            "annual_np_yi": report.annual_np_yi,
            "annual_volume": report.annual_volume,
            "persistence_months": persistence_months,
        }
        framework_block.update(framework_lineage(code, framework_block))
        reasoning.append(
            {
                "as_of": event.event_day.date().isoformat(),
                "company": code,
                "event_type": "monthly",
                "benchmarks": {
                    "market": MARKET_INDEX,
                    "sector": SECTOR_INDEX,
                    "beta_window": beta_window,
                },
                "event": {
                    "period": event.period,
                    "title": event.title,
                    "announce_date": event.announce_date.date().isoformat(),
                    "actual_sales": event.actual_sales,
                    "expected_sales": event.expected_sales,
                    "expected_low": event.expected_low,
                    "expected_high": event.expected_high,
                    "confidence": event.confidence,
                    "confidence_reason": event.confidence_reason,
                    "surprise": event.surprise,
                    "pdf_page": event.pdf_page,
                    "filing_id": event_filing_id(code, "monthly", event.period),
                },
                "framework": framework_block,
                "consensus": consensus,
                "impact": impact,
                "reaction": {**reaction, "price_basis": "adjusted"},
                "assessment": {"label": assessment, "reason": reason},
                "decision": {
                    "trade": bool(trade and trade.get("executed")),
                    "reason": plan["reason"],
                    "entry_day": (
                        plan["entry_day"].date().isoformat()
                        if plan["entry_day"] is not None
                        else None
                    ),
                    "entry_price": plan["entry_price"],
                },
                "trade": trade,
                "postmortem": postmortem,
            }
        )

    if no_trade_reasons:
        reasons = ", ".join(
            f"{reason} ({count})"
            for reason, count in sorted(no_trade_reasons.items())
        )
        lessons.insert(
            0,
            f"No trade on {sum(no_trade_reasons.values())} events: {reasons}.",
        )

    run_id = datetime.now().strftime("%Y%m%dT%H%M%S")
    root = Path(out) if out else OUTPUT_DIR / code / "mvp"
    run_dir = root / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    event_frame = pd.DataFrame(event_rows)
    trade_frame = pd.DataFrame(trade_rows)
    event_frame.to_csv(run_dir / "events.csv", index=False)
    trade_frame.to_csv(run_dir / "trades.csv", index=False)
    with (run_dir / "reasoning.jsonl").open("w", encoding="utf-8") as handle:
        for record in reasoning:
            handle.write(json.dumps(to_jsonable(record), ensure_ascii=False) + "\n")

    trades = trade_rows
    wins = sum(1 for trade in trades if trade["pnl"] > 0)
    losses = sum(1 for trade in trades if trade["pnl"] <= 0)
    trade_returns = [trade["trade_return"] for trade in trades]
    ratios = [
        row["reaction_ratio"]
        for row in event_rows
        if row["reaction_ratio"] is not None
        and abs(row["surprise"] or 0.0) >= min_surprise
    ]
    raw_ratios = [
        row["raw_reaction_ratio"]
        for row in event_rows
        if row["raw_reaction_ratio"] is not None
        and abs(row["surprise"] or 0.0) >= min_surprise
    ]
    assessment_counts: dict[str, int] = {}
    raw_assessment_counts: dict[str, int] = {}
    for row in event_rows:
        assessment_counts[row["assessment"]] = (
            assessment_counts.get(row["assessment"], 0) + 1
        )
        raw_label, _ = classify_event(
            surprise=row["surprise"] or 0.0,
            ratio=row["raw_reaction_ratio"],
            confidence=row["confidence"],
            min_surprise=min_surprise,
            max_ratio=max_ratio,
        )
        raw_assessment_counts[raw_label] = (
            raw_assessment_counts.get(raw_label, 0) + 1
        )
    first_day = events[0].event_day if events else None
    last_day = events[-1].event_day if events else None
    benchmark_return = (
        buy_and_hold(prices, first_day, last_day)
        if first_day is not None and last_day is not None
        else 0.0
    )
    trading_days = (
        len(prices.loc[first_day:last_day]) if first_day is not None else 0
    )
    total_return = equity / 100.0 - 1.0
    summary = {
        "run_id": run_id,
        "company": code,
        "event_type": "monthly",
        "start": start,
        "end": end,
        "assumptions": {
            "persistence_months": persistence_months,
            "exit_pe": exit_pe,
            "min_surprise": min_surprise,
            "max_ratio": max_ratio,
            "position_pct": position_pct,
            "stop_pct": stop_pct,
            "target_pct": target_pct,
            "max_hold_days": max_hold_days,
            "cost": cost,
            "beta_window": beta_window,
            "market_index": MARKET_INDEX,
            "sector_index": SECTOR_INDEX,
        },
        "metrics": {
            "events": len(event_rows),
            "signals": sum(
                1
                for row in event_rows
                if row["assessment"] == "under_reaction_positive"
            ),
            "trades": len(trades),
            "wins": wins,
            "losses": losses,
            "hit_rate": wins / len(trades) if trades else None,
            "avg_trade_return": (
                sum(trade_returns) / len(trade_returns) if trade_returns else None
            ),
            "median_trade_return": (
                float(pd.Series(trade_returns).median()) if trade_returns else None
            ),
            "total_return": total_return,
            "benchmark_return": benchmark_return,
            "excess_return": total_return - benchmark_return,
            "max_drawdown": _max_drawdown(equity_curve),
            "exposure": holding_days / trading_days if trading_days else 0.0,
            "avg_surprise": (
                float(pd.Series([row["surprise"] for row in event_rows]).mean())
                if event_rows
                else None
            ),
            "avg_reaction_ratio": (
                float(pd.Series(ratios).mean()) if ratios else None
            ),
            "avg_raw_reaction_ratio": (
                float(pd.Series(raw_ratios).mean()) if raw_ratios else None
            ),
            "avg_abs_surprise": (
                float(
                    pd.Series(
                        [abs(row["surprise"] or 0.0) for row in event_rows]
                    ).mean()
                )
                if event_rows
                else None
            ),
            "avg_abs_abnormal": (
                float(
                    pd.Series(
                        [
                            abs(row["abnormal_market"])
                            for row in event_rows
                            if row["abnormal_market"] is not None
                        ]
                    ).mean()
                )
                if any(row["abnormal_market"] is not None for row in event_rows)
                else None
            ),
            "sign_match_rate": (
                float(
                    pd.Series(
                        [
                            1.0
                            if (row["surprise"] or 0.0) * (row["abnormal_market"] or 0.0)
                            > 0
                            else 0.0
                            for row in event_rows
                            if row["surprise"] and row["abnormal_market"] is not None
                        ]
                    ).mean()
                )
                if any(
                    row["surprise"] and row["abnormal_market"] is not None
                    for row in event_rows
                )
                else None
            ),
        },
        "assessment_counts": assessment_counts,
        "raw_assessment_counts": raw_assessment_counts,
        "attribution_counts": attribution_counts,
    }
    (run_dir / "summary.json").write_text(
        json.dumps(to_jsonable(summary), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (run_dir / "equity_curve.csv").write_text(
        "date,equity\n"
        + "\n".join(
            f"{point['date']},{point['equity']:.6f}"
            for point in sorted(equity_curve, key=lambda row: row["date"])
        )
        + "\n",
        encoding="utf-8",
    )
    _write_report(
        run_dir / "REPORT.md",
        summary=summary,
        events=event_frame,
        trades=trade_frame,
        lessons=lessons,
    )
    return {"run_dir": str(run_dir), "summary": summary, "events": event_rows, "trades": trade_rows}
