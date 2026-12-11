"""Self-contained HTML visualization of the replay decision chain.

The page turns one replay run's ``reasoning.jsonl`` into the six-stage chain:

    event -> model-implied consensus change -> market-cap reaction
          -> arbitrage gap -> trade plan -> trade result

It deliberately uses only fields already present in the reasoning record; the
visual layer never recomputes the model or invents numbers.  Charts are Plotly
figures with light/dark variants, and a table view carries every value so the
page remains readable without hover.
"""
from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any

import pandas as pd
import plotly.graph_objects as go
from plotly.offline import get_plotlyjs
from plotly.subplots import make_subplots

from finval.paths import OUTPUT_DIR
from finval.replay.data import load_adjusted_prices
from finval.report.dashboard import FONT_FAMILY, _embed_font_face

# The reference palette, stepped for each surface.  The categorical hues used
# together are slots 1-3 (blue/orange/aqua), which pass the all-pairs gate.
LIGHT = {
    "surface": "#ffffff",
    "page": "#f9f9f9",
    "text": "#191919",
    "muted": "#666666",
    "grid": "#e7e7e7",
    "zero": "#c2c2c2",
    "border": "rgba(11,11,11,0.10)",
    "blue": "#257de0",
    "orange": "#f47230",
    "aqua": "#00b894",
    "red": "#ec4647",
    "gray": "#8a8a8a",
    "good": "#0aac23",
    "warning": "#fbb315",
    "critical": "#dc3c3d",
}
DARK = {
    "surface": "#191919",
    "page": "#0b0b0b",
    "text": "#efefef",
    "muted": "#9c9c9c",
    "grid": "#303030",
    "zero": "#474747",
    "border": "rgba(255,255,255,0.10)",
    "blue": "#338ced",
    "orange": "#e76624",
    "aqua": "#00a888",
    "red": "#eb6263",
    "gray": "#9c9c9c",
    "good": "#0aac23",
    "warning": "#fbb315",
    "critical": "#dc3c3d",
}

GROUP_LABEL = {
    "actionable": "可交易",
    "under": "反应不足",
    "conflict": "反向/过度",
    "neutral": "中性/低置信",
}
ASSESSMENT_GROUP = {
    "under_reaction_positive": "actionable",
    "under_reaction_negative": "under",
    "sign_mismatch": "conflict",
    "over_reaction": "conflict",
    "ambiguous": "neutral",
    "fully_priced": "neutral",
    "noise": "neutral",
    "low_confidence": "neutral",
    "unclassified": "neutral",
}
EXIT_LABEL = {
    "next_event": "下一事件前退出",
    "stop": "止损",
    "target": "目标价",
    "horizon": "持有到期",
}
ATTRIBUTION_LABEL = {
    "surprise_not_persistent": "惊喜未持续",
    "signal_worked": "信号兑现",
    "stop_hit": "触发止损",
    "target_hit": "触及目标",
    "no_trade": "未交易",
}
REASON_ZH = {
    "positive surprise not fully priced": "正惊喜尚未被充分定价",
    "negative surprise not fully priced": "负惊喜尚未被充分定价",
    "market moved against the surprise direction": "市场方向与惊喜相反",
    "actual value inside the expectation range": "实际值落在预期区间内",
    "expectation range too wide to trade": "预期区间过宽，不交易",
    "expectation anchor too weak to trade": "预期锚过弱，不交易",
    "volume surprise below threshold": "惊喜幅度低于阈值",
    "model-implied value delta is zero": "模型隐含价值变化为零",
    "market move exceeds model-implied value delta": "市场反应超过模型隐含变化",
    "market move broadly matches model-implied delta": "市场反应与模型隐含变化基本一致",
    "positive volume surprise under-reacted": "正销量惊喜，市场反应不足",
    "signal not actionable": "信号不可执行",
    "no expectation": "没有预期值",
    "no trading day after the event": "事件后没有交易日",
}


def _reason_zh(value: Any) -> str:
    text = "" if value is None else str(value)
    return REASON_ZH.get(text, text)


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8").strip()
    return [json.loads(line) for line in text.splitlines()] if text else []


def _event_type(record: dict[str, Any], summary: dict[str, Any]) -> str:
    if record.get("event_type"):
        return str(record["event_type"])
    if summary.get("event_type"):
        return str(summary["event_type"])
    return "monthly" if "actual_sales" in record.get("event", {}) else "earnings"


def _unit(event_type: str) -> str:
    return "辆" if event_type == "monthly" else "亿元"


def _fmt_num(value: float | None, digits: int = 0) -> str:
    return "n/a" if value is None else f"{value:,.{digits}f}"


def _fmt_pct(value: float | None, digits: int = 1) -> str:
    return "n/a" if value is None else f"{value * 100:+.{digits}f}%"


def _fmt_rate(value: float | None, digits: int = 1) -> str:
    return "n/a" if value is None else f"{value * 100:.{digits}f}%"


def _fmt_ratio(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}x"


def _fmt_yi(value: float | None, digits: int = 1) -> str:
    return "n/a" if value is None else f"{value:+,.{digits}f} 亿"


def _safe(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _median(values: list[float]) -> float | None:
    clean = [float(value) for value in values if value is not None]
    return median(clean) if clean else None


def _load_rows(run_dir: Path, summary: dict[str, Any]) -> list[dict[str, Any]]:
    records = _read_jsonl(run_dir / "reasoning.jsonl")
    rows: list[dict[str, Any]] = []
    for record in records:
        event = record.get("event", {})
        event_type = _event_type(record, summary)
        reaction = record.get("reaction", {})
        impact = record.get("impact", {})
        consensus = record.get("consensus", {})
        framework = record.get("framework", {})
        assessment = record.get("assessment", {})
        decision = record.get("decision", {})
        trade = record.get("trade") or {}
        label = str(assessment.get("label", "unknown"))
        group = ASSESSMENT_GROUP.get(label, "neutral")
        pre_market_cap = consensus.get("market_cap_yi")
        delta_value = impact.get("delta_value_yi")
        implied_return = (
            float(delta_value) / float(pre_market_cap)
            if delta_value is not None and pre_market_cap
            else None
        )
        abnormal = reaction.get("abnormal_market")
        gap = (
            float(implied_return) - float(abnormal)
            if implied_return is not None and abnormal is not None
            else None
        )
        rows.append(
            {
                "as_of": str(record.get("as_of", "")),
                "event_type": event_type,
                "period": str(event.get("period", "")),
                "title": str(event.get("title", "")),
                "announce_date": event.get("announce_date"),
                "actual": event.get(
                    "actual_sales" if event_type == "monthly" else "actual_np_yi"
                ),
                "expected": event.get(
                    "expected_sales"
                    if event_type == "monthly"
                    else "expected_np_yi"
                ),
                "expected_low": event.get(
                    "expected_low" if event_type == "monthly" else "expected_low_yi"
                ),
                "expected_high": event.get(
                    "expected_high"
                    if event_type == "monthly"
                    else "expected_high_yi"
                ),
                "surprise": event.get("surprise"),
                "confidence": event.get("confidence", "normal"),
                "confidence_reason": event.get("confidence_reason", ""),
                "pre_market_cap_yi": pre_market_cap,
                "price": consensus.get("price"),
                "shares": consensus.get("shares"),
                "pe_ttm": framework.get("pe_ttm"),
                "pb": framework.get("pb"),
                "implied_roe": consensus.get("implied_roe"),
                "implied_np_2030": consensus.get("implied_np_2030_yi", {}),
                "latest_report": framework.get("latest_report"),
                "latest_report_date": framework.get("latest_report_date"),
                "delta_np_yi": impact.get("delta_np_yi"),
                "delta_value_yi": delta_value,
                "exit_pe": impact.get("exit_pe"),
                "implied_return": implied_return,
                "stock_return": reaction.get("stock_return"),
                "market_return": reaction.get("market_return"),
                "sector_return": reaction.get("sector_return"),
                "abnormal_market": abnormal,
                "abnormal_sector": reaction.get("abnormal_sector"),
                "actual_abnormal_mc_yi": reaction.get("actual_abnormal_mc_yi"),
                "actual_delta_mc_yi": reaction.get("actual_delta_mc_yi"),
                "ratio": reaction.get("ratio"),
                "raw_ratio": reaction.get("raw_ratio"),
                "label": label,
                "group": group,
                "assessment_reason": assessment.get("reason", ""),
                "decision_trade": bool(decision.get("trade")),
                "decision_reason": decision.get("reason", ""),
                "entry_day": decision.get("entry_day"),
                "entry_price": decision.get("entry_price"),
                "trade": trade,
                "postmortem": record.get("postmortem", {}),
                "gap": gap,
            }
        )
    rows.sort(key=lambda row: (row["as_of"], row["event_type"], row["period"]))
    return rows


def _row_label(row: dict[str, Any]) -> str:
    return f"{row['period']} {row['event_type']}"


def _base_layout(
    theme: dict[str, str],
    *,
    height: int,
    title: str | None = None,
    margin: dict[str, int] | None = None,
) -> dict[str, Any]:
    layout: dict[str, Any] = {
        "height": height,
        "paper_bgcolor": theme["surface"],
        "plot_bgcolor": theme["surface"],
        "font": {"family": FONT_FAMILY, "color": theme["text"], "size": 12},
        "margin": margin or {"l": 62, "r": 34, "t": 58, "b": 48},
        "hoverlabel": {
            "bgcolor": theme["surface"],
            "bordercolor": theme["grid"],
            "font": {"family": FONT_FAMILY, "color": theme["text"], "size": 12},
        },
        "showlegend": False,
        "hovermode": "closest",
    }
    if title:
        layout["title"] = {
            "text": title,
            "font": {"family": FONT_FAMILY, "color": theme["text"], "size": 15},
            "x": 0.01,
            "xanchor": "left",
        }
    return layout


def _style_axes(fig: go.Figure, theme: dict[str, str]) -> None:
    fig.update_xaxes(
        gridcolor=theme["grid"],
        linecolor=theme["zero"],
        zerolinecolor=theme["zero"],
        tickfont={"color": theme["muted"], "size": 11},
        title_font={"color": theme["muted"], "size": 11},
        showgrid=False,
    )
    fig.update_yaxes(
        gridcolor=theme["grid"],
        linecolor=theme["zero"],
        zerolinecolor=theme["zero"],
        tickfont={"color": theme["muted"], "size": 11},
        title_font={"color": theme["muted"], "size": 11},
        gridwidth=1,
        showgrid=True,
    )


def _fig_events(rows: list[dict[str, Any]], theme: dict[str, str]) -> dict[str, Any]:
    dates = [row["as_of"] for row in rows]
    surprise = [
        (row["surprise"] * 100) if row["surprise"] is not None else None
        for row in rows
    ]
    ratios = [row["ratio"] for row in rows]
    colors = [theme["blue"] if (value or 0) >= 0 else theme["red"] for value in surprise]
    custom = [
        [
            _row_label(row),
            row["confidence"],
            _fmt_num(row["actual"]),
            _fmt_num(row["expected"]),
            _fmt_num(row["expected_low"]),
            _fmt_num(row["expected_high"]),
            row["label"],
        ]
        for row in rows
    ]
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.13,
        row_heights=[0.55, 0.45],
        subplot_titles=("事件惊喜", "市场/sector 调整后的反应比率"),
    )
    fig.add_trace(
        go.Bar(
            x=dates,
            y=surprise,
            marker_color=colors,
            marker_line_width=0,
            width=18 * 24 * 3600 * 1000,
            customdata=custom,
            hovertemplate=(
                "<b>%{customdata[0]}</b><br>"
                "惊喜 %{y:+.1f}%<br>"
                "实际 %{customdata[2]} / 预期 %{customdata[3]}<br>"
                "区间 %{customdata[4]}–%{customdata[5]}<br>"
                "置信 %{customdata[1]}<br>"
                "评估 %{customdata[6]}<extra></extra>"
            ),
            name="惊喜",
        ),
        row=1,
        col=1,
    )
    fig.add_hline(y=0, line={"color": theme["zero"], "width": 1}, row=1, col=1)
    traded = [row for row in rows if row["trade"] and row["trade"].get("executed")]
    if traded:
        fig.add_trace(
            go.Scatter(
                x=[row["as_of"] for row in traded],
                y=[
                    (row["surprise"] * 100) if row["surprise"] is not None else None
                    for row in traded
                ],
                mode="markers+text",
                marker={
                    "symbol": "diamond",
                    "size": 13,
                    "color": theme["surface"],
                    "line": {"color": theme["text"], "width": 2},
                },
                text=["交易"],
                textposition="top center",
                textfont={"color": theme["text"], "size": 11},
                hovertemplate="<b>实际交易</b><br>%{x}<extra></extra>",
                name="交易",
            ),
            row=1,
            col=1,
        )

    lollipop_x: list[Any] = []
    lollipop_y: list[Any] = []
    for row in rows:
        lollipop_x.extend([row["as_of"], row["as_of"], None])
        lollipop_y.extend([0, row["ratio"], None])
    fig.add_trace(
        go.Scatter(
            x=lollipop_x,
            y=lollipop_y,
            mode="lines",
            line={"color": theme["grid"], "width": 1.5},
            hoverinfo="skip",
            showlegend=False,
        ),
        row=2,
        col=1,
    )
    dot_colors = [
        theme["blue"] if row["group"] == "actionable" else theme["gray"]
        for row in rows
    ]
    dot_custom = [
        [
            _row_label(row),
            _fmt_pct(row["abnormal_market"]),
            _fmt_ratio(row["ratio"]),
            row["label"],
            row["assessment_reason"],
        ]
        for row in rows
    ]
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=ratios,
            mode="markers",
            marker={
                "size": 10,
                "color": dot_colors,
                "line": {"color": theme["surface"], "width": 2},
            },
            customdata=dot_custom,
            hovertemplate=(
                "<b>%{customdata[0]}</b><br>"
                "反应比率 %{customdata[2]}<br>"
                "异常收益 %{customdata[1]}<br>"
                "评估 %{customdata[3]}<br>"
                "%{customdata[4]}<extra></extra>"
            ),
            name="反应比率",
        ),
        row=2,
        col=1,
    )
    fig.add_hline(
        y=0.70,
        line={"color": theme["grid"], "width": 1},
        row=2,
        col=1,
    )
    fig.add_hline(
        y=1.0,
        line={"color": theme["grid"], "width": 1},
        row=2,
        col=1,
    )
    ratio_limit = 5.0
    fig.update_yaxes(
        title_text="反应比率", range=[-ratio_limit, ratio_limit], row=2, col=1
    )
    clipped = [
        row
        for row in rows
        if row["ratio"] is not None and abs(row["ratio"]) > ratio_limit
    ]
    for row in clipped:
        fig.add_annotation(
            x=row["as_of"],
            y=ratio_limit * 0.92,
            text=f"{row['ratio']:.1f}x ↑",
            showarrow=False,
            font={"color": theme["muted"], "size": 10},
            row=2,
            col=1,
        )
    fig.update_yaxes(title_text="惊喜（%）", row=1, col=1)
    fig.update_xaxes(title_text="事件日", row=2, col=1)
    fig.update_layout(
        **_base_layout(theme, height=520, margin={"l": 62, "r": 34, "t": 44, "b": 46})
    )
    fig.update_annotations(font={"color": theme["muted"], "size": 11})
    _style_axes(fig, theme)
    fig.add_annotation(
        x=0.01,
        y=1.14,
        xref="paper",
        yref="paper",
        text="柱：正/负惊喜；点：调整后反应比率（蓝=可交易事件）",
        showarrow=False,
        font={"color": theme["muted"], "size": 11},
        xanchor="left",
    )
    return json.loads(fig.to_json())


def _fig_consensus(rows: list[dict[str, Any]], theme: dict[str, str]) -> dict[str, Any]:
    dates = [row["as_of"] for row in rows]
    roe = [
        (row["implied_roe"] * 100) if row["implied_roe"] is not None else None
        for row in rows
    ]
    pe = [row["pe_ttm"] for row in rows]
    custom = [
        [
            _row_label(row),
            _fmt_num(row["pre_market_cap_yi"]),
            _fmt_num(row["implied_np_2030"].get("12x")),
            _fmt_ratio(row["pe_ttm"]),
            _fmt_ratio(row["pb"]),
        ]
        for row in rows
    ]
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.13,
        row_heights=[0.55, 0.45],
        subplot_titles=("市场隐含 ROE（COE 10%, g 3%）", "P/E TTM"),
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=roe,
            mode="lines+markers",
            line={"color": theme["blue"], "width": 2},
            marker={
                "size": 8,
                "color": theme["blue"],
                "line": {"color": theme["surface"], "width": 2},
            },
            customdata=custom,
            hovertemplate=(
                "<b>%{customdata[0]}</b><br>"
                "隐含 ROE %{y:.1f}%<br>"
                "市值 %{customdata[1]} 亿<br>"
                "隐含 2030 净利（12x）%{customdata[2]} 亿<br>"
                "P/E %{customdata[3]} / P/B %{customdata[4]}<extra></extra>"
            ),
            name="隐含 ROE",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=dates,
            y=pe,
            mode="lines+markers",
            line={"color": theme["orange"], "width": 2},
            marker={
                "size": 8,
                "color": theme["orange"],
                "line": {"color": theme["surface"], "width": 2},
            },
            customdata=custom,
            hovertemplate=(
                "<b>%{customdata[0]}</b><br>P/E TTM %{y:.2f}x<extra></extra>"
            ),
            name="P/E",
        ),
        row=2,
        col=1,
    )
    last = rows[-1]
    if last["implied_roe"] is not None:
        fig.add_annotation(
            x=last["as_of"],
            y=last["implied_roe"] * 100,
            text=f"{last['implied_roe'] * 100:.1f}%",
            showarrow=False,
            xanchor="left",
            xshift=8,
            font={"color": theme["text"], "size": 11},
            row=1,
            col=1,
        )
    if last["pe_ttm"] is not None:
        fig.add_annotation(
            x=last["as_of"],
            y=last["pe_ttm"],
            text=f"{last['pe_ttm']:.1f}x",
            showarrow=False,
            xanchor="left",
            xshift=8,
            font={"color": theme["text"], "size": 11},
            row=2,
            col=1,
        )
    fig.update_yaxes(title_text="ROE（%）", row=1, col=1)
    fig.update_yaxes(title_text="P/E（x）", row=2, col=1)
    fig.update_xaxes(title_text="事件日", row=2, col=1)
    fig.update_layout(
        **_base_layout(theme, height=470, margin={"l": 62, "r": 48, "t": 44, "b": 46})
    )
    fig.update_annotations(font={"color": theme["muted"], "size": 11})
    _style_axes(fig, theme)
    return json.loads(fig.to_json())


def _fig_gap(rows: list[dict[str, Any]], theme: dict[str, str]) -> dict[str, Any]:
    usable = [
        row for row in rows if row["implied_return"] is not None and row["gap"] is not None
    ]
    x = [row["implied_return"] * 100 for row in usable]
    y = [row["abnormal_market"] * 100 for row in usable]
    colors = [theme["blue"] if value >= 0 else theme["red"] for value in x]
    custom = [
        [
            _row_label(row),
            _fmt_pct(row["implied_return"]),
            _fmt_pct(row["abnormal_market"]),
            f"{row['gap'] * 100:+.1f}pp",
            row["label"],
            _fmt_yi(row["delta_value_yi"]),
        ]
        for row in usable
    ]
    fig = go.Figure()
    limit = max([abs(value) for value in x + y] + [0.5]) * 1.25
    fig.add_trace(
        go.Scatter(
            x=[-limit, limit],
            y=[-limit, limit],
            mode="lines",
            line={"color": theme["zero"], "width": 1},
            hoverinfo="skip",
            name="充分反映线",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=x,
            y=y,
            mode="markers",
            marker={
                "size": 11,
                "color": colors,
                "line": {"color": theme["surface"], "width": 2},
            },
            customdata=custom,
            hovertemplate=(
                "<b>%{customdata[0]}</b><br>"
                "模型隐含收益 %{customdata[1]}<br>"
                "市场异常收益 %{customdata[2]}<br>"
                "套利空间 %{customdata[3]}<br>"
                "评估 %{customdata[4]}<br>"
                "隐含价值变化 %{customdata[5]}<extra></extra>"
            ),
            name="事件",
        )
    )
    traded = [
        row
        for row in usable
        if row["trade"] and row["trade"].get("executed")
    ]
    for row in traded:
        fig.add_annotation(
            x=row["implied_return"] * 100,
            y=row["abnormal_market"] * 100,
            text=f"{_row_label(row)} 交易",
            showarrow=True,
            arrowhead=2,
            arrowcolor=theme["muted"],
            ax=40,
            ay=-32,
            font={"color": theme["text"], "size": 11},
        )
    fig.add_annotation(
        x=limit * 0.98,
        y=limit * 0.98,
        text="线上：市场反应过度<br>线下：市场反应不足",
        showarrow=False,
        xanchor="right",
        yanchor="top",
        font={"color": theme["muted"], "size": 11},
        align="right",
    )
    fig.update_xaxes(title_text="模型隐含收益（%）", range=[-limit, limit])
    fig.update_yaxes(title_text="市场异常收益（%）", range=[-limit, limit])
    fig.update_layout(
        **_base_layout(theme, height=430, margin={"l": 62, "r": 34, "t": 30, "b": 48})
    )
    _style_axes(fig, theme)
    return json.loads(fig.to_json())


def _trade_window(row: dict[str, Any], prices: pd.Series) -> tuple[pd.Series, pd.Series]:
    trade = row["trade"]
    entry = pd.Timestamp(str(trade["entry_day"])[:10])
    exit_day = pd.Timestamp(str(trade["exit_day"])[:10])
    event_day = pd.Timestamp(row["as_of"])
    start_idx = max(0, prices.index.searchsorted(event_day, side="left") - 12)
    end_idx = min(len(prices) - 1, prices.index.searchsorted(exit_day, side="right") + 5)
    window = prices.iloc[start_idx : end_idx + 1]
    return window, pd.Series([event_day, entry, exit_day])


def _fig_trade(
    row: dict[str, Any],
    prices: pd.Series,
    theme: dict[str, str],
    assumptions: dict[str, Any],
) -> dict[str, Any] | None:
    trade = row["trade"]
    if not trade or not trade.get("executed"):
        return None
    window, _ = _trade_window(row, prices)
    if window.empty:
        return None
    entry_day = pd.Timestamp(str(trade["entry_day"])[:10])
    exit_day = pd.Timestamp(str(trade["exit_day"])[:10])
    entry_price = float(trade["entry_price"])
    exit_price = float(trade["exit_price"])
    stop_pct = float(assumptions.get("stop_pct", 0.08))
    target_pct = float(assumptions.get("target_pct", 0.12))
    stop_price = entry_price * (1.0 - stop_pct)
    target_price = entry_price * (1.0 + target_pct)
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=list(window.index),
            y=list(window.values),
            mode="lines",
            line={"color": theme["blue"], "width": 2},
            hovertemplate="%{x|%Y-%m-%d}<br>复权收盘 %{y:.2f}<extra></extra>",
            name="复权收盘价",
        )
    )
    fig.add_hline(
        y=stop_price,
        line={"color": theme["critical"], "width": 1},
        annotation_text=f"止损 {stop_price:.2f}",
        annotation_position="bottom right",
        annotation_font={"color": theme["muted"], "size": 11},
    )
    fig.add_hline(
        y=target_price,
        line={"color": theme["good"], "width": 1},
        annotation_text=f"目标 {target_price:.2f}",
        annotation_position="top right",
        annotation_font={"color": theme["muted"], "size": 11},
    )
    fig.add_trace(
        go.Scatter(
            x=[entry_day],
            y=[entry_price],
            mode="markers+text",
            marker={
                "size": 12,
                "symbol": "circle",
                "color": theme["blue"],
                "line": {"color": theme["surface"], "width": 2},
            },
            text=[f"入场 {entry_price:.2f}"],
            textposition="bottom right",
            textfont={"color": theme["text"], "size": 11},
            hovertemplate="入场 %{x|%Y-%m-%d}<br>%{y:.2f}<extra></extra>",
            name="入场",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=[exit_day],
            y=[exit_price],
            mode="markers+text",
            marker={
                "size": 12,
                "symbol": "square",
                "color": theme["orange"],
                "line": {"color": theme["surface"], "width": 2},
            },
            text=[f"出场 {exit_price:.2f}"],
            textposition="top left",
            textfont={"color": theme["text"], "size": 11},
            hovertemplate="出场 %{x|%Y-%m-%d}<br>%{y:.2f}<extra></extra>",
            name="出场",
        )
    )
    fig.add_vline(
        x=pd.Timestamp(row["as_of"]),
        line={"color": theme["grid"], "width": 1},
    )
    fig.add_annotation(
        x=pd.Timestamp(row["as_of"]),
        y=1.02,
        yref="paper",
        text="事件日",
        showarrow=False,
        font={"color": theme["muted"], "size": 10},
        xanchor="right",
    )
    fig.update_yaxes(title_text="复权收盘价（元）")
    fig.update_xaxes(title_text="交易日")
    fig.update_layout(
        **_base_layout(theme, height=380, margin={"l": 62, "r": 34, "t": 30, "b": 46})
    )
    _style_axes(fig, theme)
    return json.loads(fig.to_json())


def _flow_card(index: int, title: str, value: str, detail: str) -> str:
    return (
        '<div class="stage">'
        f'<span class="stage-no">{index:02d}</span>'
        f'<span class="stage-title">{_safe(title)}</span>'
        f'<strong>{_safe(value)}</strong>'
        f'<span class="stage-detail">{_safe(detail)}</span>'
        "</div>"
    )


def _chain_step(
    index: int, title: str, value: str, lines: list[str], *, accent: str = ""
) -> str:
    body = "".join(f"<span>{_safe(line)}</span>" for line in lines)
    return (
        f'<div class="chain-step {accent}">'
        f'<span class="chain-no">{index:02d}</span>'
        f"<h4>{_safe(title)}</h4>"
        f'<p class="chain-value">{_safe(value)}</p>'
        f'<div class="chain-lines">{body}</div>'
        "</div>"
    )


def _traded_chain(row: dict[str, Any], assumptions: dict[str, Any]) -> str:
    event = row
    trade = row["trade"]
    entry = float(trade["entry_price"])
    stop = entry * (1.0 - float(assumptions.get("stop_pct", 0.08)))
    target = entry * (1.0 + float(assumptions.get("target_pct", 0.12)))
    position_pct = float(assumptions.get("position_pct", 0.10))
    max_hold = int(assumptions.get("max_hold_days", 20))
    gap = row["gap"]
    position_value = trade.get("position_value")
    postmortem = row["postmortem"]
    steps = [
        _chain_step(
            1,
            "事件",
            _fmt_pct(row["surprise"]),
            [
                f"{row['period']} 实际 {_fmt_num(row['actual'])} / 预期 {_fmt_num(row['expected'])} {_unit(row['event_type'])}",
                f"区间 {_fmt_num(row['expected_low'])}–{_fmt_num(row['expected_high'])}；置信 {row['confidence']}",
                row["confidence_reason"],
            ],
        ),
        _chain_step(
            2,
            "共识边际变化（模型隐含）",
            _fmt_yi(row["delta_value_yi"]),
            [
                f"ΔNP {row['delta_np_yi']:+.1f} 亿元 × 退出 P/E {row['exit_pe']:.0f}x",
                f"事件前隐含 ROE {_fmt_pct(row['implied_roe'])}；P/E {_fmt_ratio(row['pe_ttm'])}",
                f"隐含 2030 净利（12x）{_fmt_num(row['implied_np_2030'].get('12x'))} 亿元",
            ],
        ),
        _chain_step(
            3,
            "市值变化",
            _fmt_pct(row["abnormal_market"]),
            [
                f"事件日股价 {_fmt_pct(row['stock_return'])}；市场 {_fmt_pct(row['market_return'])}",
                f"异常收益 {_fmt_pct(row['abnormal_market'])}；异常市值变化 {_fmt_yi(row['actual_abnormal_mc_yi'])}",
                f"原始市值变化 {_fmt_yi(row['actual_delta_mc_yi'])}",
            ],
        ),
        _chain_step(
            4,
            "套利空间",
            f"{gap * 100:+.1f}pp" if gap is not None else "n/a",
            [
                f"反应比率 {_fmt_ratio(row['ratio'])}（< 0.70 视为未充分反应）",
                "套利空间 = 模型隐含收益 − 市场异常收益",
                _reason_zh(row["assessment_reason"]),
            ],
        ),
        _chain_step(
            5,
            "交易计划",
            "做多" if trade.get("direction") == "long" else "不交易",
            [
                f"入场 {row['entry_day']} @ {entry:.2f}；10% 名义仓位",
                f"止损 {stop:.2f}（-{float(assumptions.get('stop_pct', 0.08)) * 100:.0f}%）；目标 {target:.2f}（+{float(assumptions.get('target_pct', 0.12)) * 100:.0f}%）",
                f"最长持有 {max_hold} 个交易日；仓位金额 {_fmt_num(position_value, 1)}",
            ],
            accent="accent",
        ),
        _chain_step(
            6,
            "交易结果",
            _fmt_pct(trade.get("trade_return")),
            [
                f"出场 {str(trade.get('exit_day'))[:10]} @ {float(trade.get('exit_price', 0)):.2f}；{EXIT_LABEL.get(str(trade.get('exit_reason')), trade.get('exit_reason'))}",
                f"P&L {_fmt_num(trade.get('pnl'), 2)}；权益 {_fmt_num(trade.get('equity_before'), 2)} → {_fmt_num(trade.get('equity_after'), 2)}",
                f"复盘 {ATTRIBUTION_LABEL.get(str(postmortem.get('attribution')), postmortem.get('attribution'))}：{postmortem.get('lessons', '')}",
            ],
            accent="loss" if (trade.get("trade_return") or 0) < 0 else "win",
        ),
    ]
    return (
        '<div class="chain-head">'
        f"<h3>{_safe(event['period'])} {_safe(event['event_type'])}：从事件到结果</h3>"
        f"<span class='pill'>{_safe(_reason_zh(row['assessment_reason']))}</span>"
        "</div>"
        '<div class="chain">' + "".join(steps) + "</div>"
    )


def _table(rows: list[dict[str, Any]]) -> str:
    body = []
    for row in rows:
        trade = row["trade"]
        trade_return = (
            _fmt_pct(trade.get("trade_return"))
            if trade and trade.get("executed")
            else "—"
        )
        decision = "交易" if row["decision_trade"] else "不交易"
        gap_text = (
            f"{row['gap'] * 100:+.1f}pp" if row["gap"] is not None else "n/a"
        )
        title = _safe(
            f"{row['title']}；{_reason_zh(row['assessment_reason'])}；"
            f"决策：{_reason_zh(row['decision_reason'])}"
        )
        body.append(
            f'<tr data-group="{row["group"]}" class="{row["group"]}">'
            f"<td class='nowrap'>{_safe(row['as_of'])}</td>"
            f"<td class='nowrap'>{_safe(row['period'])}</td>"
            f"<td class='num'>{_fmt_num(row['actual'])}</td>"
            f"<td class='num'>{_fmt_num(row['expected'])}</td>"
            f"<td class='num'>{_fmt_pct(row['surprise'])}</td>"
            f"<td class='num'>{_fmt_pct(row['abnormal_market'])}</td>"
            f"<td class='num'>{_fmt_yi(row['delta_value_yi'])}</td>"
            f"<td class='num'>{_fmt_yi(row['actual_abnormal_mc_yi'])}</td>"
            f"<td class='num'>{gap_text}</td>"
            f"<td class='num'>{_fmt_ratio(row['ratio'])}</td>"
            f"<td><span class='tag {row['group']}'>{_safe(row['label'])}</span></td>"
            f"<td title='{title}'>{decision}</td>"
            f"<td class='num'>{trade_return}</td>"
            "</tr>"
        )
    return (
        '<div class="table-wrap"><table id="event-table">'
        "<thead><tr>"
        "<th>事件日</th><th>期间</th><th>实际</th><th>预期</th><th>惊喜</th>"
        "<th>异常收益</th><th>隐含Δ市值</th><th>异常Δ市值</th>"
        "<th>套利空间</th><th>反应比率</th><th>评估</th><th>决策</th><th>交易收益</th>"
        "</tr></thead><tbody>"
        + "".join(body)
        + "</tbody></table></div>"
    )


def _kpi(label: str, value: str, detail: str = "") -> str:
    return (
        '<div class="kpi">'
        f'<span class="kpi-label">{_safe(label)}</span>'
        f'<strong>{_safe(value)}</strong>'
        f'<span class="kpi-detail">{_safe(detail)}</span>'
        "</div>"
    )


def _build_body(
    run_dir: Path,
    summary: dict[str, Any],
    rows: list[dict[str, Any]],
    prices: pd.Series,
) -> tuple[str, dict[str, Any]]:
    metrics = summary.get("metrics", {})
    assumptions = summary.get("assumptions", {})
    code = str(summary.get("company", "002594"))
    event_type = str(summary.get("event_type", "monthly"))
    window = f"{summary.get('start', '')} .. {summary.get('end', '')}"
    n = len(rows)
    actionable = sum(1 for row in rows if row["group"] == "actionable")
    traded = [row for row in rows if row["trade"] and row["trade"].get("executed")]
    median_delta_np = _median([row["delta_np_yi"] for row in rows])
    median_delta_value = _median([row["delta_value_yi"] for row in rows])
    median_abnormal = _median([row["abnormal_market"] for row in rows])
    total_abnormal_mc = sum(
        row["actual_abnormal_mc_yi"]
        for row in rows
        if row["actual_abnormal_mc_yi"] is not None
    )
    median_gap = _median([row["gap"] for row in rows])
    avg_surprise = metrics.get("avg_abs_surprise")

    flow = "".join(
        [
            _flow_card(
                1,
                "事件",
                f"{n} 个",
                f"{window}；平均绝对惊喜 {_fmt_pct(avg_surprise)}",
            ),
            _flow_card(
                2,
                "共识边际变化",
                _fmt_yi(median_delta_value),
                f"模型隐含 ΔNP 中位数 {_fmt_num(median_delta_np, 1)} 亿（非分析师一致预期）",
            ),
            _flow_card(
                3,
                "市值变化",
                _fmt_pct(median_abnormal),
                f"异常市值变化合计 {_fmt_yi(total_abnormal_mc)}",
            ),
            _flow_card(
                4,
                "套利空间",
                f"{actionable} 个候选",
                f"中位套利空间 {f'{median_gap * 100:+.1f}pp' if median_gap is not None else 'n/a'}",
            ),
            _flow_card(
                5,
                "交易计划",
                f"{metrics.get('signals', 0)} 信号 / {metrics.get('trades', 0)} 笔",
                "long-only；止损 -8%、目标 +12%、≤20 日、10% 名义",
            ),
            _flow_card(
                6,
                "交易结果",
                _fmt_pct(metrics.get("total_return")),
                f"基准 {_fmt_pct(metrics.get('benchmark_return'))}；命中率 {_fmt_rate(metrics.get('hit_rate'))}",
            ),
        ]
    )

    kpis = "".join(
        [
            _kpi("总收益", _fmt_pct(metrics.get("total_return")), "纸面账户"),
            _kpi("基准", _fmt_pct(metrics.get("benchmark_return")), "买入持有"),
            _kpi("超额", _fmt_pct(metrics.get("excess_return")), "总收益 − 基准"),
            _kpi("曝光", _fmt_rate(metrics.get("exposure")), "持仓时间占比"),
            _kpi("最大回撤", _fmt_rate(metrics.get("max_drawdown")), "纸面账户"),
            _kpi(
                "命中率",
                _fmt_rate(metrics.get("hit_rate")),
                f"{metrics.get('wins', 0)} 胜 / {metrics.get('losses', 0)} 负",
            ),
        ]
    )

    chain_html = ""
    if traded:
        chain_intro = "以实际触发交易的事件为例，展示六段如何串起来。"
        chain_html = "".join(_traded_chain(row, assumptions) for row in traded)
    else:
        chain_intro = "本次运行没有触发交易；下面保留空状态，逐事件表格仍展示完整判断链路。"
        chain_html = (
            '<p class="empty">本次运行没有触发交易。表格仍保留每个事件的'
            "共识边际变化、市值反应、套利空间与决策原因。</p>"
        )

    body = f"""
<header class="page-head">
  <div>
    <p class="eyebrow">Replay decision chain</p>
    <h1>比亚迪（002594）：事件 → 共识 → 市值 → 套利 → 计划 → 结果</h1>
    <p class="sub">运行 <code>{_safe(summary.get('run_id', run_dir.name))}</code>
      · 事件类型 <b>{_safe(event_type)}</b> · 窗口 {_safe(window)}
      · {n} 个事件</p>
  </div>
  <button class="theme-btn" id="theme-toggle" type="button" aria-label="切换深浅色">🌙 深色</button>
</header>

<section class="section">
  <div class="section-head">
    <h2>六段链路</h2>
    <p>每一段都来自 reasoning.jsonl；第 2 段是模型隐含的共识边际变化，不是分析师一致预期。</p>
  </div>
  <div class="flow">{flow}</div>
</section>

<section class="section">
  <div class="section-head"><h2>运行结果</h2></div>
  <div class="kpis">{kpis}</div>
</section>

<section class="section">
  <div class="section-head">
    <h2>交易事件全链路</h2>
    <p>{chain_intro}</p>
  </div>
  {chain_html}
</section>

<section class="section">
  <div class="section-head">
    <h2>事件与市场反应</h2>
    <p>上图：正/负惊喜；下图：市场/行业调整后的反应比率。蓝点表示可交易事件。</p>
  </div>
  <div class="chart" id="chart-events" role="img" aria-label="事件惊喜与反应比率"></div>
</section>

<section class="grid-2">
  <div class="section">
    <div class="section-head"><h2>市场共识轨迹</h2><p>事件前的隐含 ROE 与 P/E TTM。</p></div>
    <div class="chart" id="chart-consensus" role="img" aria-label="市场隐含 ROE 与 P/E"></div>
  </div>
  <div class="section">
    <div class="section-head"><h2>套利空间</h2><p>45° 线为“充分反映”；线下=市场反应不足，线上=反应过度。蓝/红点=模型隐含变化为正/负。</p></div>
    <div class="chart" id="chart-gap" role="img" aria-label="模型隐含收益与市场异常收益"></div>
  </div>
</section>

<section class="section">
  <div class="section-head">
    <h2>交易解剖</h2>
    <p>复权收盘价、入场/出场、止损与目标线；竖线为事件日。</p>
  </div>
  <div class="chart" id="chart-trade" role="img" aria-label="交易价格路径"></div>
</section>

<section class="section">
  <div class="section-head">
    <h2>逐事件明细</h2>
    <p>表格是图表的可访问版本；点击筛选查看不同评估组。</p>
  </div>
  <div class="filters" id="event-filters">
    <button class="chip active" data-group="all" aria-pressed="true">全部 {n}</button>
    <button class="chip" data-group="actionable" aria-pressed="false">可交易 {actionable}</button>
    <button class="chip" data-group="under" aria-pressed="false">反应不足 {sum(1 for r in rows if r['group'] == 'under')}</button>
    <button class="chip" data-group="conflict" aria-pressed="false">反向/过度 {sum(1 for r in rows if r['group'] == 'conflict')}</button>
    <button class="chip" data-group="neutral" aria-pressed="false">中性/低置信 {sum(1 for r in rows if r['group'] == 'neutral')}</button>
  </div>
  {_table(rows)}
</section>

<footer class="foot">
  <p>数据：官方公告提取的财务事实、复权收盘价与基准指数；页面由
  <code>mvp-visualize</code> 从 replay run 生成，离线可打开。</p>
  <p>套利空间 = 模型隐含收益 − 市场异常收益；正/负号分别对应正/负惊喜方向。
  交易计划为 long-only，仅正惊喜且反应比率 &lt; 0.70 触发。小样本描述性结果，不构成投资建议。</p>
</footer>
"""
    return body, {"rows": rows, "traded": traded}


def build_replay_visual(
    run_dir: str | Path,
    *,
    out: str | Path | None = None,
) -> dict[str, Any]:
    """Build a self-contained HTML visualization for one replay run."""
    source = Path(run_dir)
    summary_path = source / "summary.json"
    reasoning_path = source / "reasoning.jsonl"
    if not summary_path.exists() or not reasoning_path.exists():
        raise FileNotFoundError(
            f"replay run missing summary.json or reasoning.jsonl: {source}"
        )
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    rows = _load_rows(source, summary)
    code = str(summary.get("company", "002594"))
    event_type = str(summary.get("event_type", "monthly"))
    try:
        prices = load_adjusted_prices(code)
    except FileNotFoundError:
        prices = pd.Series(dtype=float)

    body, meta = _build_body(source, summary, rows, prices)
    charts_light: dict[str, Any] = {
        "chart-events": _fig_events(rows, LIGHT),
        "chart-consensus": _fig_consensus(rows, LIGHT),
        "chart-gap": _fig_gap(rows, LIGHT),
    }
    charts_dark: dict[str, Any] = {
        "chart-events": _fig_events(rows, DARK),
        "chart-consensus": _fig_consensus(rows, DARK),
        "chart-gap": _fig_gap(rows, DARK),
    }
    trade = next(
        (row for row in meta["traded"] if row["trade"].get("executed")), None
    )
    if trade is not None and not prices.empty:
        trade_light = _fig_trade(
            trade, prices, LIGHT, summary.get("assumptions", {})
        )
        trade_dark = _fig_trade(trade, prices, DARK, summary.get("assumptions", {}))
        if trade_light is not None:
            charts_light["chart-trade"] = trade_light
            charts_dark["chart-trade"] = trade_dark
        else:
            body = body.replace(
                '<div class="chart" id="chart-trade" role="img" aria-label="交易价格路径"></div>',
                '<p class="empty">没有可用的复权价格窗口。</p>',
            )
    else:
        body = body.replace(
            '<div class="chart" id="chart-trade" role="img" aria-label="交易价格路径"></div>',
            '<p class="empty">本次运行没有交易，或复权价格文件不可用。</p>',
        )

    title = f"BYD replay chain {summary.get('run_id', source.name)}"
    template = """<!doctype html>
<html lang="zh-CN" data-theme="light">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
__FONT_FACE__
:root{
  color-scheme: light;
  --page:#f9f9f9; --surface:#ffffff; --text:#191919; --muted:#666666;
  --grid:#e7e7e7; --zero:#c2c2c2; --border:rgba(11,11,11,.10);
  --blue:#257de0; --orange:#f47230; --aqua:#00b894; --red:#ec4647;
  --gray:#8a8a8a; --good:#0aac23; --warning:#fbb315; --critical:#dc3c3d;
  --wash:#f1f5fb;
}
html[data-theme="dark"]{
  color-scheme: dark;
  --page:#0b0b0b; --surface:#191919; --text:#efefef; --muted:#9c9c9c;
  --grid:#303030; --zero:#474747; --border:rgba(255,255,255,.10);
  --blue:#338ced; --orange:#e76624; --aqua:#00a888; --red:#eb6263;
  --gray:#9c9c9c; --good:#0aac23; --warning:#fbb315; --critical:#dc3c3d;
  --wash:#141d2b;
}
@media (prefers-color-scheme: dark){
  html:where(:not([data-theme="light"])){
    color-scheme: dark;
    --page:#0b0b0b; --surface:#191919; --text:#efefef; --muted:#9c9c9c;
    --grid:#303030; --zero:#474747; --border:rgba(255,255,255,.10);
    --blue:#338ced; --orange:#e76624; --aqua:#00a888; --red:#eb6263;
    --gray:#9c9c9c; --good:#0aac23; --warning:#fbb315; --critical:#dc3c3d;
    --wash:#141d2b;
  }
}
*{box-sizing:border-box}
body{
  margin:0; background:var(--page); color:var(--text);
  font-family:"Dashboard CJK",system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
  line-height:1.55; font-size:14px;
}
code{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:.92em}
.page-head{
  max-width:1320px; margin:0 auto; padding:36px 28px 18px;
  display:flex; align-items:flex-start; justify-content:space-between; gap:20px;
}
.eyebrow{text-transform:uppercase;letter-spacing:.14em;font-size:11px;color:var(--muted);margin:0 0 6px}
h1{font-size:26px;line-height:1.25;margin:0 0 8px;letter-spacing:-.01em}
.sub{margin:0;color:var(--muted)}
.theme-btn{
  border:1px solid var(--border); background:var(--surface); color:var(--text);
  border-radius:999px; padding:8px 14px; font:inherit; cursor:pointer; white-space:nowrap;
}
.theme-btn:hover{border-color:var(--muted)}
main{max-width:1320px;margin:0 auto;padding:0 28px 48px}
.section{
  background:var(--surface); border:1px solid var(--border); border-radius:14px;
  padding:20px 22px; margin:16px 0;
}
.section-head{margin-bottom:14px}
.section-head h2{font-size:17px;margin:0 0 4px}
.section-head p{margin:0;color:var(--muted);font-size:12.5px;max-width:90ch}
.flow{
  display:grid; grid-template-columns:repeat(6,minmax(0,1fr)); gap:10px;
}
.stage{
  position:relative; border:1px solid var(--border); border-radius:12px;
  padding:14px 14px 12px; background:var(--surface); min-height:132px;
  display:flex; flex-direction:column; gap:4px;
}
.stage:not(:last-child)::after{
  content:"→"; position:absolute; right:-9px; top:50%; transform:translateY(-50%);
  color:var(--muted); font-size:14px; background:var(--page); padding:2px;
}
.stage-no{font-size:11px;color:var(--muted);letter-spacing:.08em}
.stage-title{font-size:12px;color:var(--muted)}
.stage strong{font-size:22px;line-height:1.2;letter-spacing:-.01em}
.stage-detail{font-size:11.5px;color:var(--muted);margin-top:auto}
.kpis{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:10px}
.kpi{
  border:1px solid var(--border);border-radius:12px;padding:14px;
  display:flex;flex-direction:column;gap:2px;min-height:92px;
}
.kpi-label{font-size:11.5px;color:var(--muted)}
.kpi strong{font-size:24px;letter-spacing:-.01em}
.kpi-detail{font-size:11.5px;color:var(--muted);margin-top:auto}
.chart{min-height:360px}
.grid-2{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.grid-2 .section{margin:16px 0}
.chain-head{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px}
.chain-head h3{font-size:15px;margin:0}
.chain{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px}
.chain-step{
  border:1px solid var(--border); border-radius:12px; padding:12px;
  display:flex; flex-direction:column; gap:4px; background:var(--surface);
}
.chain-step.accent{border-color:var(--blue);background:var(--wash)}
.chain-step.loss{border-color:var(--critical)}
.chain-step.win{border-color:var(--good)}
.chain-no{font-size:10.5px;color:var(--muted);letter-spacing:.08em}
.chain-step h4{font-size:12px;margin:0;color:var(--muted);font-weight:600}
.chain-value{font-size:19px;font-weight:650;margin:0;letter-spacing:-.01em}
.chain-lines{display:flex;flex-direction:column;gap:3px;font-size:11.5px;color:var(--muted)}
.pill{
  border:1px solid var(--border);border-radius:999px;padding:4px 10px;
  font-size:11.5px;color:var(--muted)
}
.filters{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 12px}
.chip{
  border:1px solid var(--border);background:var(--surface);color:var(--text);
  border-radius:999px;padding:6px 12px;font:inherit;font-size:12px;cursor:pointer;
}
.chip:hover{border-color:var(--muted)}
.chip.active{background:var(--text);color:var(--surface);border-color:var(--text)}
.table-wrap{overflow:auto;border:1px solid var(--border);border-radius:12px}
table{border-collapse:collapse;width:100%;font-size:12px}
th,td{padding:8px 10px;border-bottom:1px solid var(--grid);text-align:left;white-space:nowrap}
th{position:sticky;top:0;background:var(--surface);color:var(--muted);font-weight:600;z-index:1}
tbody tr:hover{background:var(--wash)}
tbody tr:last-child td{border-bottom:0}
td.num{text-align:right;font-variant-numeric:tabular-nums}
td.nowrap{white-space:nowrap}
.tag{display:inline-block;border-radius:999px;padding:2px 8px;font-size:11px;border:1px solid var(--border)}
.tag.actionable{color:var(--blue);border-color:var(--blue)}
.tag.under{color:var(--orange);border-color:var(--orange)}
.tag.conflict{color:var(--red);border-color:var(--red)}
.tag.neutral{color:var(--muted)}
.empty{color:var(--muted);padding:12px 0}
.foot{max-width:1320px;margin:0 auto;padding:8px 28px 40px;color:var(--muted);font-size:11.5px}
.foot p{margin:6px 0}
@media (max-width:1100px){
  .flow,.chain{grid-template-columns:repeat(3,minmax(0,1fr))}
  .stage:not(:last-child)::after{display:none}
  .kpis{grid-template-columns:repeat(3,minmax(0,1fr))}
  .grid-2{grid-template-columns:1fr}
}
@media (max-width:640px){
  .page-head{padding:24px 16px 10px;flex-direction:column}
  main{padding:0 16px 32px}
  .section{padding:16px}
  .flow,.chain,.kpis{grid-template-columns:1fr 1fr}
  h1{font-size:21px}
}
</style>
</head>
<body>
<main>
__BODY__
</main>
<script>__PLOTLYJS__</script>
<script>
const CHARTS = {"light": __CHARTS_LIGHT__, "dark": __CHARTS_DARK__};
const CONFIG = {responsive: true, displayModeBar: false};
function renderCharts(mode){
  const charts = CHARTS[mode] || {};
  for (const [id, spec] of Object.entries(charts)){
    const el = document.getElementById(id);
    if (el) Plotly.react(el, spec.data, spec.layout, CONFIG);
  }
}
function setTheme(mode){
  document.documentElement.dataset.theme = mode;
  try { localStorage.setItem('replay-theme', mode); } catch (e) {}
  const btn = document.getElementById('theme-toggle');
  if (btn) btn.textContent = mode === 'dark' ? '☀️ 浅色' : '🌙 深色';
  renderCharts(mode);
}
document.getElementById('theme-toggle').addEventListener('click', () => {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  setTheme(next);
});
const saved = (() => { try { return localStorage.getItem('replay-theme'); } catch (e) { return null; } })();
const initial = saved || (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
setTheme(initial);
document.querySelectorAll('#event-filters .chip').forEach((chip) => {
  chip.addEventListener('click', () => {
    document.querySelectorAll('#event-filters .chip').forEach((other) => {
      other.classList.toggle('active', other === chip);
      other.setAttribute('aria-pressed', other === chip ? 'true' : 'false');
    });
    const group = chip.dataset.group;
    document.querySelectorAll('#event-table tbody tr').forEach((tr) => {
      tr.hidden = group !== 'all' && tr.dataset.group !== group;
    });
  });
});
</script>
</body>
</html>
"""
    page = template.replace("__TITLE__", _safe(title))
    page = page.replace("__BODY__", body)
    page = page.replace("__PLOTLYJS__", get_plotlyjs())
    page = page.replace(
        "__CHARTS_LIGHT__", json.dumps(charts_light, ensure_ascii=False).replace("</", "<\\/")
    )
    page = page.replace(
        "__CHARTS_DARK__", json.dumps(charts_dark, ensure_ascii=False).replace("</", "<\\/")
    )
    page = _embed_font_face(page)

    destination = (
        Path(out)
        if out
        else source / "replay_chain.html"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(page, encoding="utf-8")

    return {
        "path": str(destination),
        "company": code,
        "event_type": event_type,
        "events": len(rows),
        "trades": len(meta["traded"]),
        "generated_at": _now(),
        "bytes": destination.stat().st_size,
    }
