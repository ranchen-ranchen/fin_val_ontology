"""Paper-trade replay for earnings and guidance events."""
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
    build_report_snapshot,
    load_adjusted_prices,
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
)
from finval.replay.fundamental import (
    FundamentalEvent,
    fundamental_impact,
    load_earnings_events,
    load_guidance_events,
)
from finval.replay.lineage import event_filing_id, framework_lineage
from finval.replay.runner import (
    _fmt_num,
    _fmt_pct,
    _fmt_ratio,
    _max_drawdown,
    _postmortem,
)
from finval.replay.trading import buy_and_hold, make_trade_plan, simulate_trade
from finval.serialization import to_jsonable


def _event_row(
    event: FundamentalEvent,
    report_period: str,
    consensus: dict[str, Any],
    impact: dict[str, Any],
    reaction: dict[str, Any],
    assessment: str,
    reason: str,
    trade: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "event_day": event.event_day.date().isoformat(),
        "announce_date": event.announce_date.date().isoformat(),
        "period": event.period,
        "event_type": event.event_type,
        "latest_report": report_period,
        "actual_np_yi": event.actual_np_yi,
        "expected_np_yi": event.expected_np_yi,
        "expected_low_yi": event.expected_low_yi,
        "expected_high_yi": event.expected_high_yi,
        "confidence": event.confidence,
        "confidence_reason": event.confidence_reason,
        "surprise": event.surprise,
        "stock_return": reaction.get("stock_return"),
        "market_return": reaction.get("market_return"),
        "sector_return": reaction.get("sector_return"),
        "abnormal_market": reaction.get("abnormal_market"),
        "abnormal_sector": reaction.get("abnormal_sector"),
        "beta_market": reaction.get("beta_market"),
        "beta_sector": reaction.get("beta_sector"),
        "actual_delta_mc_yi": reaction.get("actual_delta_mc_yi"),
        "actual_abnormal_mc_yi": reaction.get("actual_abnormal_mc_yi"),
        "delta_np_yi": impact["delta_np_yi"],
        "delta_value_yi": impact["delta_value_yi"],
        "raw_reaction_ratio": reaction.get("raw_ratio"),
        "reaction_ratio": reaction.get("ratio"),
        "assessment": assessment,
        "assessment_reason": reason,
        "trade": bool(trade and trade.get("executed")),
        "trade_return": trade["trade_return"] if trade and trade.get("executed") else None,
        "pnl": trade["pnl"] if trade and trade.get("executed") else None,
        "exit_reason": trade["exit_reason"] if trade and trade.get("executed") else None,
    }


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
                "type": row["event_type"],
                "actual NP": _fmt_num(row["actual_np_yi"], 1),
                "expected NP": _fmt_num(row["expected_np_yi"], 1),
                "range": (
                    f"{_fmt_num(row['expected_low_yi'], 1)}–{_fmt_num(row['expected_high_yi'], 1)}"
                ),
                "surprise": _fmt_pct(row["surprise"]),
                "stock": _fmt_pct(row["stock_return"]),
                "market": _fmt_pct(row["market_return"]),
                "abnormal": _fmt_pct(row["abnormal_market"]),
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
        f"# BYD {summary['event_type'].title()} Event Replay",
        "",
        f"- Run: `{summary['run_id']}`",
        f"- Company: {summary['company']}",
        f"- Event type: {summary['event_type']}",
        f"- Period: {summary['start']} .. {summary['end']}",
        f"- Paper capital: 100.0 units; position size {summary['assumptions']['position_pct']:.0%}; "
        f"round-trip cost {summary['assumptions']['cost']:.2%}",
        "",
        "## Method",
        "",
        "1. Freeze the latest announced report as of the event date.",
        "2. Build an expectation from management guidance when available; otherwise use a range from prior-year same-period growth and the latest report growth.",
        "3. Compare the NP surprise with the raw and market/sector-adjusted market-cap move.",
        "4. Trade only positive under-reaction signals; stop -8%, target +12%, max 20 trading days.",
        "5. Execute a paper long on daily closes and record the outcome.",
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
    lines.extend(["", "## Assessment counts", ""])
    for key, value in sorted(summary["assessment_counts"].items()):
        lines.append(f"- {key}: {value}")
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
            "- Earnings expectations are guidance-anchored when possible; otherwise a two-proxy trend range, not analyst consensus.",
            "- A wide or ambiguous expectation range is not traded.",
            "- Event reactions are market/sector-adjusted with a trailing 120-day beta; paper P&L remains the raw stock return.",
            "- Quarterly events are sparse; the sample is small and windows differ from the monthly replay.",
            "- Paper execution assumes close prices, 0.2% round-trip costs and no market impact; no shorting.",
            "- Reasoning records are deterministic templates, not LLM narratives.",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_fundamental_replay(
    code: str = "002594",
    event_type: str = "earnings",
    *,
    start: str = "2022-01",
    end: str = "2026-10",
    out: str | Path | None = None,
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
    """Run an earnings or guidance paper-trading replay."""
    if event_type == "earnings":
        events = load_earnings_events(code, start=start, end=end)
    elif event_type == "guidance":
        events = load_guidance_events(code, start=start, end=end)
    else:
        raise ValueError("event_type must be 'earnings' or 'guidance'")

    prices_raw = load_prices(code)
    prices = load_adjusted_prices(code)
    market_index = load_index_prices(MARKET_INDEX)
    sector_index = load_index_prices(SECTOR_INDEX)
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
            event.announce_date - pd.Timedelta(days=1),
            price=pre_price,
            shares=pre_shares,
            unit=unit,
        )
        if report is None:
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
        impact = fundamental_impact(event, exit_pe=exit_pe)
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
                    "event_type": event.event_type,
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
        }
        framework_block.update(framework_lineage(code, framework_block))
        reasoning.append(
            {
                "as_of": event.event_day.date().isoformat(),
                "company": code,
                "event_type": event.event_type,
                "benchmarks": {
                    "market": MARKET_INDEX,
                    "sector": SECTOR_INDEX,
                    "beta_window": beta_window,
                },
                "event": {
                    "period": event.period,
                    "title": event.title,
                    "announce_date": event.announce_date.date().isoformat(),
                    "actual_np_yi": event.actual_np_yi,
                    "expected_np_yi": event.expected_np_yi,
                    "expected_low_yi": event.expected_low_yi,
                    "expected_high_yi": event.expected_high_yi,
                    "confidence": event.confidence,
                    "confidence_reason": event.confidence_reason,
                    "surprise": event.surprise,
                    "source": event.source,
                    "filing_id": (
                        event_filing_id(code, event.event_type, event.period)
                        if event.event_type == "earnings"
                        else None
                    ),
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
            0, f"No trade on {sum(no_trade_reasons.values())} events: {reasons}."
        )

    run_id = datetime.now().strftime("%Y%m%dT%H%M%S")
    root = Path(out) if out else OUTPUT_DIR / code / "mvp"
    run_dir = root / f"{run_id}_{event_type}"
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
    for row in event_rows:
        assessment_counts[row["assessment"]] = (
            assessment_counts.get(row["assessment"], 0) + 1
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
        "run_id": run_dir.name,
        "company": code,
        "event_type": event_type,
        "start": start,
        "end": end,
        "assumptions": {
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
    return {
        "run_dir": str(run_dir),
        "summary": summary,
        "events": event_rows,
        "trades": trade_rows,
    }
