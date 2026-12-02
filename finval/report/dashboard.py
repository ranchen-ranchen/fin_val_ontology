"""Static, offline HTML dashboard for the historical valuation study.

The page is generated with Python + Plotly and contains the Plotly runtime
inline, so it opens locally without a server or CDN.  Charts use one y-axis per
panel (small multiples), sign-by-color bars, and hover tooltips.
"""
from __future__ import annotations

import base64
import html
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.graph_objects as go
from plotly.offline import get_plotlyjs
from plotly.subplots import make_subplots

from finval.analysis.valuation_history import build_valuation_history
from finval.analysis.event_market_cap import build_event_market_cap
from finval.analysis.manufacturing import build_manufacturing_analysis
from finval.paths import OUTPUT_DIR

# Reference palette (validated for light and dark surfaces).
BLUE = "#257de0"
ORANGE = "#f47230"
RED = "#ec4647"
GRAY = "#8a8a8a"
LIGHT = {
    "paper": "#ffffff",
    "plot": "#ffffff",
    "text": "#191919",
    "muted": "#666666",
    "grid": "#e7e7e7",
    "zero": "#c2c2c2",
}
DARK = {
    "paper": "#191919",
    "plot": "#191919",
    "text": "#efefef",
    "muted": "#9c9c9c",
    "grid": "#303030",
    "zero": "#474747",
}
TYPE_KEY = {"财报": "earnings", "指引": "guidance", "政策": "policy", "利率": "rate", "公告": "corporate"}
TYPE_LABEL = {"earnings": "财报", "guidance": "指引", "policy": "政策", "rate": "利率", "corporate": "公告"}
FONT_CANDIDATES = [
    "/mnt/c/Windows/Fonts/msyh.ttc",
    "/mnt/c/Windows/Fonts/simhei.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
]
FONT_FAMILY = "'Dashboard CJK', system-ui, -apple-system, BlinkMacSystemFont, 'Microsoft YaHei', 'Noto Sans CJK SC', sans-serif"


def _embed_font_face(page: str) -> str:
    """Subset a local CJK font and inline it, so file:// pages render Chinese.

    Browsers in WSL often have no CJK font configured even though the Windows
    font files are present.  Subsetting keeps the page self-contained and small.
    """
    try:
        import logging

        from fontTools.subset import Options, Subsetter
        from fontTools.ttLib import TTFont

        logging.getLogger("fontTools.subset").setLevel(logging.ERROR)
    except Exception:  # noqa: BLE001 - optional dependency
        return page.replace("__FONT_FACE__", "")
    font_path = next((p for p in FONT_CANDIDATES if Path(p).exists()), None)
    if font_path is None:
        return page.replace("__FONT_FACE__", "")
    chars = "".join(sorted(set(page)))
    try:
        font = TTFont(font_path, fontNumber=0)
    except TypeError:
        font = TTFont(font_path)
    except Exception:  # noqa: BLE001 - optional font
        return page.replace("__FONT_FACE__", "")
    try:
        subsetter = Subsetter(options=Options())
        subsetter.populate(text=chars)
        subsetter.subset(font)
        font.flavor = "woff2"
        buf = BytesIO()
        font.save(buf)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        face = (
            "@font-face{font-family:'Dashboard CJK';"
            f"src:url(data:font/woff2;base64,{b64}) format('woff2');"
            "font-weight:400;font-style:normal;font-display:swap;}"
        )
    except Exception:  # noqa: BLE001 - keep the page usable without embedding
        face = ""
    return page.replace("__FONT_FACE__", face)


def _now_run_id() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y%m%dT%H%M%S")


def _base_layout(theme: dict[str, str], height: int, margin: dict[str, int] | None = None) -> dict[str, Any]:
    return {
        "height": height,
        "paper_bgcolor": theme["paper"],
        "plot_bgcolor": theme["plot"],
        "font": {"family": FONT_FAMILY, "color": theme["text"], "size": 12},
        "margin": margin or {"l": 58, "r": 28, "t": 54, "b": 42},
        "hoverlabel": {"bgcolor": theme["paper"], "font": {"color": theme["text"], "size": 12}, "bordercolor": theme["grid"]},
        "showlegend": False,
    }


def _fig_pe_pb(hist: dict[str, Any], theme: dict[str, str]) -> str:
    semi = hist["semi"].copy()
    dates = pd.to_datetime(semi["date"])
    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.065,
        subplot_titles=("市值（亿元）", "P/E TTM（x）", "P/B（x）"),
    )
    panels = (
        ("market_cap_yi", "市值", False),
        ("pe", "P/E", True),
        ("pb", "P/B", True),
    )
    for i, (col, label, is_multiple) in enumerate(panels, start=1):
        y = semi[col].astype(float)
        hover = (
            f"%{{x|%Y-%m-%d}}<br>{label} %{{y:.2f}}x<extra></extra>"
            if is_multiple
            else f"%{{x|%Y-%m-%d}}<br>市值 %{{y:,.0f}} 亿元<extra></extra>"
        )
        fig.add_trace(
            go.Scatter(
                x=dates,
                y=y,
                mode="lines+markers",
                name=label,
                line={"color": BLUE, "width": 2.4},
                marker={"size": 7, "color": BLUE, "line": {"width": 1, "color": theme["paper"]}},
                hovertemplate=hover,
            ),
            row=i,
            col=1,
        )
        if is_multiple:
            median = float(y.median())
            fig.add_hline(
                y=median,
                line={"color": GRAY, "width": 1, "dash": "dot"},
                row=i,
                col=1,
            )
            fig.add_annotation(
                x=dates.iloc[2],
                y=median,
                text=f"中位 {median:.1f}x",
                showarrow=False,
                xanchor="left",
                yanchor="bottom",
                yshift=12,
                font={"size": 10, "color": GRAY},
                row=i,
                col=1,
            )
        fmt = (lambda v: f"{v:.1f}x") if is_multiple else (lambda v: f"{v:,.0f}")
        fig.add_annotation(
            x=dates.iloc[-1],
            y=y.iloc[-1],
            text=fmt(float(y.iloc[-1])),
            showarrow=True,
            arrowhead=0,
            arrowwidth=1,
            arrowcolor=GRAY,
            ax=18,
            ay=-18,
            font={"size": 11, "color": theme["text"]},
            row=i,
            col=1,
        )
        fig.add_annotation(
            x=dates.iloc[0],
            y=y.iloc[0],
            text=fmt(float(y.iloc[0])),
            showarrow=False,
            xanchor="left",
            yanchor="bottom",
            font={"size": 10, "color": GRAY},
            row=i,
            col=1,
        )
        if not is_multiple:
            imax = int(y.idxmax())
            fig.add_annotation(
                x=dates.iloc[imax],
                y=y.iloc[imax],
                text=fmt(float(y.iloc[imax])),
                showarrow=False,
                yshift=10,
                font={"size": 9, "color": GRAY},
                row=i,
                col=1,
            )
        ymax = float(y.max())
        ymin = 0 if is_multiple else float(y.min()) * 0.88
        fig.update_yaxes(
            range=[ymin, ymax * 1.16],
            gridcolor=theme["grid"],
            zeroline=False,
            tickfont={"color": theme["muted"]},
            ticksuffix="亿" if not is_multiple else "",
            tickformat=",.0f" if not is_multiple else None,
            title_font={"color": theme["muted"], "size": 11},
            row=i,
            col=1,
        )
    fig.update_xaxes(
        showgrid=False,
        tickformat="%Y-%m",
        dtick="M6",
        tickfont={"color": theme["muted"]},
        linecolor=theme["grid"],
        row=3,
        col=1,
    )
    fig.update_annotations(font={"size": 10, "color": GRAY})
    fig.update_layout(**_base_layout(theme, 760, {"l": 66, "r": 36, "t": 52, "b": 44}))
    return fig.to_html(
        full_html=False,
        include_plotlyjs=False,
        config={"displayModeBar": False, "responsive": True},
    )

def _fig_events(hist: dict[str, Any], theme: dict[str, str]) -> str:
    events = hist["events"].copy()
    events = events[~events["mechanical"].astype(bool)].copy()
    events["date"] = pd.to_datetime(events["date"])
    types = ["财报", "指引", "政策", "利率"]
    titles = [f"{t}（n={(events['type']==t).sum()}）" for t in types]
    fig = make_subplots(
        rows=4,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.065,
        subplot_titles=titles,
    )
    for i, typ in enumerate(types, start=1):
        g = events[events["type"] == typ].sort_values("date")
        colors = [BLUE if v >= 0 else RED for v in g["pe_jump_1d"]]
        custom = list(
            zip(
                g["title"].astype(str),
                g["price_1d"].astype(float),
                g["eps_revision"].astype(float),
                g["pe_pre"].astype(float),
                g["pe_post"].astype(float),
                g["direction"].astype(str),
            )
        )
        fig.add_trace(
            go.Bar(
                x=g["date"],
                y=g["pe_jump_1d"] * 100,
                width=12 * 24 * 3600 * 1000,
                marker={"color": colors, "line": {"width": 0}},
                customdata=custom,
                hovertemplate=(
                    "%{customdata[0]}<br>"
                    "P/E %{customdata[3]:.1f}x → %{customdata[4]:.1f}x<br>"
                    "P/E跳变 %{y:+.1f}%<br>"
                    "价格1日 %{customdata[1]:+.1%}<br>"
                    "EPS修正 %{customdata[2]:+.1%}<br>"
                    "方向 %{customdata[5]}<extra></extra>"
                ),
                name=typ,
            ),
            row=i,
            col=1,
        )
        fig.add_hline(
            y=0,
            line={"color": theme["zero"], "width": 1},
            row=i,
            col=1,
        )
        median = float(g["pe_jump_1d"].median() * 100)
        fig.add_annotation(
            x=g["date"].max(),
            y=22,
            text=f"中位 {median:+.1f}%",
            showarrow=False,
            xanchor="right",
            yanchor="middle",
            font={"size": 10, "color": GRAY},
            row=i,
            col=1,
        )
        fig.update_yaxes(
            range=[-55, 25],
            gridcolor=theme["grid"],
            zeroline=False,
            tickfont={"color": theme["muted"]},
            ticksuffix="%",
            row=i,
            col=1,
        )
    fig.update_xaxes(
        showgrid=False,
        tickformat="%Y",
        dtick="M12",
        range=[pd.Timestamp("2022-01-01"), pd.Timestamp("2026-12-31")],
        tickfont={"color": theme["muted"]},
        linecolor=theme["grid"],
        row=4,
        col=1,
    )
    fig.update_annotations(font={"size": 10, "color": GRAY})
    fig.update_layout(
        **_base_layout(theme, 760, {"l": 58, "r": 36, "t": 44, "b": 44}),
        bargap=0.12,
    )
    return fig.to_html(
        full_html=False,
        include_plotlyjs=False,
        config={"displayModeBar": False, "responsive": True},
    )


def _period_label(period: str) -> str:
    if period.startswith("FY"):
        return f"FY{period[2:]}"
    if period.startswith("H1_"):
        return f"{period[3:]}H1"
    if period.startswith("Q1_"):
        return f"{period[3:]}Q1"
    if period.startswith("9M_"):
        return f"{period[3:]}Q3"
    return period


def _fig_event_market_cap(hist: dict[str, Any], theme: dict[str, str]) -> str:
    events = hist["events"].copy()
    events = events[~events["mechanical"].astype(bool)].copy()
    events["date"] = pd.to_datetime(events["date"])
    types = ["财报", "指引", "政策", "利率"]
    titles = [f"{t}（n={(events['type']==t).sum()}）" for t in types]
    fig = make_subplots(
        rows=4,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.065,
        subplot_titles=titles,
    )
    for i, typ in enumerate(types, start=1):
        g = events[events["type"] == typ].sort_values("date")
        colors = [BLUE if v >= 0 else RED for v in g["mc_change_yi"]]
        custom = list(
            zip(
                g["title"].astype(str),
                g["mc_pre_yi"].astype(float),
                g["mc_post_yi"].astype(float),
                g["price_effect_yi"].astype(float),
                g["share_effect_yi"].astype(float),
                g["pe_jump_1d"].astype(float),
                g["np_revision"].astype(float),
            )
        )
        fig.add_trace(
            go.Bar(
                x=g["date"],
                y=g["mc_change_yi"],
                width=12 * 24 * 3600 * 1000,
                marker={"color": colors, "line": {"width": 0}},
                customdata=custom,
                hovertemplate=(
                    "%{customdata[0]}<br>"
                    "市值 %{customdata[1]:,.0f} → %{customdata[2]:,.0f} 亿元<br>"
                    "ΔMC %{y:+,.0f} 亿元<br>"
                    "价格效应 %{customdata[3]:+,.0f} 亿元<br>"
                    "股本效应 %{customdata[4]:+,.0f} 亿元<br>"
                    "EPS修正 %{customdata[6]:+.1%} · P/E %{customdata[5]:+.1%}<extra></extra>"
                ),
                name=typ,
            ),
            row=i,
            col=1,
        )
        fig.add_hline(y=0, line={"color": theme["zero"], "width": 1}, row=i, col=1)
        median = float(g["mc_change_yi"].median())
        fig.add_annotation(
            x=g["date"].max(),
            y=560,
            text=f"中位 {median:+,.0f} 亿",
            showarrow=False,
            xanchor="right",
            yanchor="middle",
            font={"size": 10, "color": GRAY},
            row=i,
            col=1,
        )
        fig.update_yaxes(
            range=[-760, 650],
            gridcolor=theme["grid"],
            zeroline=False,
            tickfont={"color": theme["muted"]},
            ticksuffix="亿",
            row=i,
            col=1,
        )
    fig.update_xaxes(
        showgrid=False,
        tickformat="%Y",
        dtick="M12",
        range=[pd.Timestamp("2022-01-01"), pd.Timestamp("2026-12-31")],
        tickfont={"color": theme["muted"]},
        linecolor=theme["grid"],
        row=4,
        col=1,
    )
    fig.update_annotations(font={"size": 10, "color": GRAY})
    fig.update_layout(**_base_layout(theme, 700, {"l": 66, "r": 36, "t": 44, "b": 44}), bargap=0.12)
    return fig.to_html(
        full_html=False,
        include_plotlyjs=False,
        config={"displayModeBar": False, "responsive": True},
    )


def _fig_eps_price_quadrant(hist: dict[str, Any], theme: dict[str, str]) -> str:
    events = hist["events"].copy()
    events = events[
        events["type"].isin(["财报", "指引"])
        & (~events["mechanical"].astype(bool))
    ].copy()
    events["date"] = pd.to_datetime(events["date"])
    max_abs = max(float(events["mc_change_yi"].abs().max()), 1.0)
    sizes = 12 + 42 * (events["mc_change_yi"].abs() / max_abs) ** 0.7
    colors = [BLUE if t == "财报" else ORANGE for t in events["type"]]
    custom = list(
        zip(
            events["title"].astype(str),
            events["mc_change_yi"].astype(float),
            events["pe_jump_1d"].astype(float),
            events["type"].astype(str),
        )
    )
    fig = go.Figure()
    fig.add_hline(y=0, line={"color": theme["zero"], "width": 1})
    fig.add_vline(x=0, line={"color": theme["zero"], "width": 1})
    for typ, color in (("财报", BLUE), ("指引", ORANGE)):
        g = events[events["type"] == typ]
        fig.add_trace(
            go.Scatter(
                x=g["eps_revision"] * 100,
                y=g["price_1d"] * 100,
                mode="markers",
                name=typ,
                marker={
                    "size": sizes.loc[g.index],
                    "color": color,
                    "opacity": 0.78,
                    "line": {"width": 1.2, "color": theme["paper"]},
                },
                customdata=[
                    (t, m, p) for t, m, p in zip(g["title"], g["mc_change_yi"], g["pe_jump_1d"])
                ],
                hovertemplate=(
                    "%{customdata[0]}<br>"
                    "EPS修正 %{x:+.1f}%<br>价格1日 %{y:+.1f}%<br>"
                    "ΔMC %{customdata[1]:+,.0f} 亿元<br>P/E %{customdata[2]:+.1%}<extra></extra>"
                ),
            )
        )
    # Selective labels: the five largest market-cap events.
    for _, row in events.loc[events["mc_change_yi"].abs().nlargest(5).index].iterrows():
        fig.add_annotation(
            x=row["eps_revision"] * 100,
            y=row["price_1d"] * 100,
            text=_period_label(str(row.get("period") or row["title"])),
            showarrow=False,
            yshift=20,
            font={"size": 9, "color": theme["muted"]},
        )
    # Quadrant labels at the data-range corners.
    xmin, xmax = float((events["eps_revision"] * 100).min()), float((events["eps_revision"] * 100).max())
    ymin, ymax = float((events["price_1d"] * 100).min()), float((events["price_1d"] * 100).max())
    pad_x = max((xmax - xmin) * 0.08, 3.0)
    pad_y = max((ymax - ymin) * 0.12, 1.0)
    fig.add_annotation(x=xmax + pad_x, y=ymax + pad_y, text="上修 + 上涨", showarrow=False, xanchor="right", yanchor="top", font={"size": 9, "color": GRAY})
    fig.add_annotation(x=xmin - pad_x, y=ymax + pad_y, text="上修 + 下跌<br>（估值压缩）", showarrow=False, xanchor="left", yanchor="top", font={"size": 9, "color": GRAY})
    fig.add_annotation(x=xmax + pad_x, y=ymin - pad_y, text="下修 + 上涨<br>（估值扩张）", showarrow=False, xanchor="right", yanchor="bottom", font={"size": 9, "color": GRAY})
    fig.add_annotation(x=xmin - pad_x, y=ymin - pad_y, text="下修 + 下跌<br>（双杀）", showarrow=False, xanchor="left", yanchor="bottom", font={"size": 9, "color": GRAY})
    fig.update_xaxes(
        title={"text": "EPS 修正（%，TTM 归母净利）", "font": {"color": theme["muted"], "size": 11}},
        range=[xmin - pad_x, xmax + pad_x],
        gridcolor=theme["grid"],
        zeroline=False,
        tickfont={"color": theme["muted"]},
    )
    fig.update_yaxes(
        title={"text": "价格反应（1 日，%）", "font": {"color": theme["muted"], "size": 11}},
        range=[ymin - pad_y, ymax + pad_y],
        gridcolor=theme["grid"],
        zeroline=False,
        tickfont={"color": theme["muted"]},
    )
    layout = _base_layout(theme, 470, {"l": 58, "r": 26, "t": 34, "b": 54})
    layout.update(
        showlegend=True,
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0, "font": {"size": 10, "color": theme["muted"]}},
    )
    fig.update_layout(**layout)
    return fig.to_html(
        full_html=False,
        include_plotlyjs=False,
        config={"displayModeBar": False, "responsive": True},
    )


def _fig_manufacturing_volume_inventory(man: dict[str, Any], theme: dict[str, str]) -> str:
    vol = man["volumes"]
    inv = man["inventory"]
    v = vol[vol["period"].isin(["2022", "2023", "2024", "2025", "2026年1-10月"])]
    fig = make_subplots(
        rows=3,
        cols=1,
        vertical_spacing=0.07,
        subplot_titles=("产量与销量（万辆）", "存货与库存商品（亿元）", "存货天数"),
    )
    fig.add_trace(
        go.Bar(x=v["period"], y=v["production_wan"], name="产量", marker_color=BLUE,
               hovertemplate="%{x}<br>产量 %{y:,.1f} 万辆<extra></extra>"),
        row=1, col=1,
    )
    fig.add_trace(
        go.Bar(x=v["period"], y=v["sales_wan"], name="销量", marker_color=ORANGE,
               hovertemplate="%{x}<br>销量 %{y:,.1f} 万辆<extra></extra>"),
        row=1, col=1,
    )
    fig.add_trace(
        go.Bar(x=inv["period"], y=inv["inventory_yi"], name="存货", marker_color=BLUE,
               hovertemplate="%{x}<br>存货 %{y:,.0f} 亿元<extra></extra>"),
        row=2, col=1,
    )
    fig.add_trace(
        go.Bar(x=inv["period"], y=inv["finished_goods_yi"], name="库存商品", marker_color=ORANGE,
               hovertemplate="%{x}<br>库存商品 %{y:,.0f} 亿元<extra></extra>"),
        row=2, col=1,
    )
    fig.add_trace(
        go.Scatter(x=inv["period"], y=inv["dio"], mode="lines+markers", name="存货天数",
                   line={"color": BLUE, "width": 2}, marker={"size": 7},
                   hovertemplate="%{x}<br>存货天数 %{y:.0f} 天<extra></extra>"),
        row=3, col=1,
    )
    fig.add_trace(
        go.Scatter(x=inv["period"], y=inv["fg_days"], mode="lines+markers", name="成品天数",
                   line={"color": ORANGE, "width": 2}, marker={"size": 7},
                   hovertemplate="%{x}<br>成品天数 %{y:.0f} 天<extra></extra>"),
        row=3, col=1,
    )
    fig.update_layout(
        **_base_layout(theme, 760, {"l": 58, "r": 30, "t": 44, "b": 44}),
        barmode="group",
    )
    for row, note in (
        (1, "蓝=产量，橙=销量"),
        (2, "蓝=存货，橙=库存商品"),
        (3, "蓝=存货天数，橙=成品天数"),
    ):
        fig.add_annotation(
            x=0.01, y=0.98,
            xref=("x domain" if row == 1 else f"x{row} domain"),
            yref=("y domain" if row == 1 else f"y{row} domain"),
            text=note, showarrow=False, xanchor="left", yanchor="top",
            font={"size": 9, "color": GRAY},
        )
    fig.update_xaxes(type="category", tickfont={"color": theme["muted"]}, showgrid=False)
    fig.update_yaxes(gridcolor=theme["grid"], zeroline=False, tickfont={"color": theme["muted"]})
    fig.update_annotations(font={"size": 10, "color": GRAY})
    return fig.to_html(full_html=False, include_plotlyjs=False, config={"displayModeBar": False, "responsive": True})


def _fig_manufacturing_margin_capex_roe(man: dict[str, Any], theme: dict[str, str]) -> str:
    seg = man["segments"]
    capex = man["capex"]
    roe = man["roe"]
    s = seg[seg["period"].isin(["2022", "2023", "2024", "2025", "2026H1"])]
    fig = make_subplots(
        rows=3,
        cols=1,
        vertical_spacing=0.075,
        subplot_titles=("毛利率", "资本开支与自由现金流（亿元）", "ROE 与 ROIC"),
    )
    for col, label, color in (
        ("auto_gm", "汽车分部", BLUE),
        ("electronics_gm", "电子分部", ORANGE),
        ("consolidated_gm", "合并", GRAY),
    ):
        fig.add_trace(
            go.Scatter(
                x=s["period"], y=s[col] * 100, mode="lines+markers", name=label,
                line={"color": color, "width": 2}, marker={"size": 6},
                hovertemplate="%{x}<br>" + label + " %{y:.1f}%<extra></extra>",
            ),
            row=1, col=1,
        )
    fig.add_trace(
        go.Bar(x=capex["period"], y=capex["capex_yi"], name="资本开支", marker_color=BLUE,
               hovertemplate="%{x}<br>资本开支 %{y:,.0f} 亿元<extra></extra>"),
        row=2, col=1,
    )
    fig.add_trace(
        go.Bar(x=capex["period"], y=capex["fcf_yi"], name="自由现金流", marker_color=ORANGE,
               hovertemplate="%{x}<br>FCF %{y:+,.0f} 亿元<extra></extra>"),
        row=2, col=1,
    )
    fig.add_trace(
        go.Scatter(x=roe["period"], y=roe["roe"] * 100, mode="lines+markers", name="ROE",
                   line={"color": BLUE, "width": 2}, marker={"size": 6},
                   hovertemplate="%{x}<br>ROE %{y:.1f}%<extra></extra>"),
        row=3, col=1,
    )
    fig.add_trace(
        go.Scatter(x=roe["period"], y=roe["roic_ex_cash"] * 100, mode="lines+markers", name="ROIC",
                   line={"color": ORANGE, "width": 2}, marker={"size": 6},
                   hovertemplate="%{x}<br>ROIC %{y:.1f}%<extra></extra>"),
        row=3, col=1,
    )
    fig.update_layout(
        **_base_layout(theme, 760, {"l": 58, "r": 30, "t": 44, "b": 44}),
        barmode="group",
    )
    for row, note in (
        (1, "蓝=汽车，橙=电子，灰=合并"),
        (2, "蓝=资本开支，橙=FCF；2026Q1-3 为 9 个月"),
        (3, "蓝=ROE，橙=ROIC（不含净现金）；2026Q1-3 为年化"),
    ):
        fig.add_annotation(
            x=0.01, y=0.98,
            xref=("x domain" if row == 1 else f"x{row} domain"),
            yref=("y domain" if row == 1 else f"y{row} domain"),
            text=note, showarrow=False, xanchor="left", yanchor="top",
            font={"size": 9, "color": GRAY},
        )
    fig.update_xaxes(type="category", tickfont={"color": theme["muted"]}, showgrid=False)
    fig.update_yaxes(gridcolor=theme["grid"], zeroline=False, tickfont={"color": theme["muted"]})
    fig.update_annotations(font={"size": 10, "color": GRAY})
    return fig.to_html(full_html=False, include_plotlyjs=False, config={"displayModeBar": False, "responsive": True})


def _fig_pb_roe(hist: dict[str, Any], theme: dict[str, str]) -> str:
    semi = hist["semi"].copy()
    semi["roe"] = semi["ttm_np_yi"] / semi["parent_equity_yi"] * 100
    current = semi.iloc[-1]
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=[0, 25],
            y=[0, 22 * 25 / 100],
            mode="lines",
            name="P/E = 22x",
            line={"color": GRAY, "width": 1, "dash": "dot"},
            hoverinfo="skip",
        )
    )
    selected = {"2022H1", "2023H2", "2025H2"}
    labels = [label if label in selected else "" for label in semi["label"]]
    fig.add_trace(
        go.Scatter(
            x=semi["roe"],
            y=semi["pb"],
            mode="markers+text",
            text=labels,
            textposition="top center",
            textfont={"size": 10, "color": GRAY},
            name="半年度",
            marker={"size": 10, "color": BLUE, "line": {"width": 1, "color": theme["paper"]}},
            customdata=list(zip(semi["label"], semi["pe"], semi["ttm_np_yi"], semi["parent_equity_yi"])),
            hovertemplate=(
                "%{customdata[0]}<br>ROE %{x:.1f}%<br>P/B %{y:.2f}x<br>"
                "P/E %{customdata[1]:.1f}x<br>TTM归母 %{customdata[2]:.1f}亿元<extra></extra>"
            ),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=[current["roe"]],
            y=[current["pb"]],
            mode="markers+text",
            text=["当前"],
            textposition="top center",
            textfont={"size": 11, "color": RED},
            name="当前",
            marker={"size": 14, "color": RED, "line": {"width": 2, "color": theme["paper"]}},
            hovertemplate=(
                "当前<br>ROE %{x:.1f}%<br>P/B %{y:.2f}x<br>"
                f"P/E {current['pe']:.1f}x<extra></extra>"
            ),
        )
    )
    fig.add_annotation(
        x=23.5,
        y=22 * 23.5 / 100,
        text="P/E = 22x",
        showarrow=False,
        xanchor="right",
        yanchor="bottom",
        font={"size": 10, "color": GRAY},
    )
    fig.update_xaxes(
        title={"text": "TTM ROE（%）", "font": {"color": theme["muted"], "size": 11}},
        range=[0, 25],
        gridcolor=theme["grid"],
        zeroline=False,
        tickfont={"color": theme["muted"]},
    )
    fig.update_yaxes(
        title={"text": "P/B（x）", "font": {"color": theme["muted"], "size": 11}},
        range=[0, 11],
        gridcolor=theme["grid"],
        zeroline=False,
        tickfont={"color": theme["muted"]},
    )
    layout = _base_layout(theme, 430, {"l": 58, "r": 26, "t": 30, "b": 50})
    layout.update(
        showlegend=True,
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0, "font": {"size": 10, "color": theme["muted"]}},
    )
    fig.update_layout(**layout)
    return fig.to_html(
        full_html=False,
        include_plotlyjs=False,
        config={"displayModeBar": False, "responsive": True},
    )


def _pct(value: Any, signed: bool = True) -> str:
    if value is None or pd.isna(value):
        return "n/a"
    return f"{float(value)*100:+.1f}%" if signed else f"{float(value)*100:.1f}%"


def _x(value: Any) -> str:
    if value is None or pd.isna(value):
        return "n/a"
    return f"{float(value):.1f}x"


def _semi_table(hist: dict[str, Any]) -> str:
    semi = hist["semi"]
    rows = []
    for _, r in semi.iterrows():
        rows.append(
            "<tr>"
            f"<td class='strong'>{html.escape(str(r['label']))}</td>"
            f"<td>{html.escape(str(r['date']))}</td>"
            f"<td>{float(r['price']):.2f}</td>"
            f"<td>{float(r['ttm_np_yi']):,.1f}</td>"
            f"<td>{float(r['pe']):.2f}x</td>"
            f"<td>{float(r['pb']):.2f}x</td>"
            f"<td class='{_delta_class(r['pe_change'])}'>{_pct(r['pe_change'])}</td>"
            f"<td class='{_delta_class(r['pb_change'])}'>{_pct(r['pb_change'])}</td>"
            "</tr>"
        )
    return (
        "<div class='table-wrap'><table class='data-table'>"
        "<thead><tr><th>半年度</th><th>期末日</th><th>A股价（元）</th><th>TTM归母（亿元）</th>"
        "<th>P/E</th><th>P/B</th><th>P/E变化</th><th>P/B变化</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _delta_class(value: Any) -> str:
    if value is None or pd.isna(value):
        return "muted"
    return "up" if float(value) >= 0 else "down"


def _event_table(hist: dict[str, Any]) -> str:
    events = hist["events"].copy()
    events["date"] = pd.to_datetime(events["date"])
    rows = []
    for _, r in events.sort_values("date").iterrows():
        typ = TYPE_KEY.get(str(r["type"]), "other")
        title = html.escape(str(r["title"]))
        source = str(r.get("source") or "")
        source_link = (
            f"<a class='source' href='{html.escape(source)}' target='_blank' rel='noopener noreferrer' title='打开原始公告'>↗</a>"
            if source
            else ""
        )
        desc = html.escape(str(r.get("description") or ""))
        mech = bool(r.get("mechanical"))
        direction = "机械" if mech else str(r.get("direction") or "")
        direction_class = "mech" if mech else ("up" if direction == "正向" else "down" if direction == "负向" else "muted")
        pb_jump = "—" if mech else _pct(r.get("pb_jump_1d"))
        rows.append(
            f"<tr data-type='{typ}' title='{desc}'>"
            f"<td>{pd.Timestamp(r['date']).date()}</td>"
            f"<td><span class='pill {typ}'>{TYPE_LABEL.get(typ, str(r['type']))}</span></td>"
            f"<td class='event-title'>{title} {source_link}</td>"
            f"<td class='{_delta_class(r.get('price_1d'))}'>{_pct(r.get('price_1d'))}</td>"
            f"<td class='{_delta_class(r.get('eps_revision'))}'>{_pct(r.get('eps_revision'))}</td>"
            f"<td class='nowrap'>{_x(r.get('pe_pre'))} → {_x(r.get('pe_post'))}</td>"
            f"<td class='{_delta_class(r.get('pe_jump_1d'))}'>{_pct(r.get('pe_jump_1d'))}</td>"
            f"<td class='{_delta_class(r.get('pb_jump_1d'))}'>{pb_jump}</td>"
            f"<td><span class='dir {direction_class}'>{html.escape(direction)}</span></td>"
            "</tr>"
        )
    return (
        "<div class='table-wrap event-wrap'><table class='data-table' id='event-table'>"
        "<thead><tr><th>日期</th><th>类型</th><th>事件</th><th>价格1日</th><th>EPS修正</th>"
        "<th>P/E前→后</th><th>P/E跳变</th><th>P/B跳变</th><th>方向</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _kpis(hist: dict[str, Any]) -> str:
    semi = hist["semi"]
    cur = semi.iloc[-1]
    stats = hist["stats"]
    earn = hist["events"][(hist["events"]["type"] == "财报") & (~hist["events"]["mechanical"].astype(bool))]
    guide = hist["events"][(hist["events"]["type"] == "指引") & (~hist["events"]["mechanical"].astype(bool))]
    neg = int((earn["pe_jump_1d"] < -0.02).sum())
    pos = int((earn["pe_jump_1d"] > 0.02).sum())
    cards = [
        ("P/E TTM", f"{cur['pe']:.1f}<span>x</span>", f"{stats['pe_percentile']*100:.0f}% 分位 · 中位 {stats['pe_median']:.1f}x", "blue"),
        ("P/B", f"{cur['pb']:.2f}<span>x</span>", f"样本最低 · 中位 {stats['pb_median']:.2f}x", "ink"),
        ("TTM 归母净利", f"{cur['ttm_np_yi']:.1f}<span>亿</span>", f"同比 {cur['ttm_np_yoy']*100:+.1f}%", "ink"),
        ("财报 1 日 P/E 跳变", f"{earn['pe_jump_1d'].median()*100:+.1f}<span>%</span>", f"中位 · {neg} 次负向 / {pos} 次正向", "red"),
    ]
    out = []
    for label, value, sub, tone in cards:
        out.append(
            f"<div class='kpi {tone}'><div class='kpi-label'>{label}</div>"
            f"<div class='kpi-value'>{value}</div><div class='kpi-sub'>{sub}</div></div>"
        )
    return "".join(out)


def _signed_yi(value: Any) -> str:
    if value is None or pd.isna(value):
        return "n/a"
    if abs(float(value)) < 0.5:
        return "0"
    return f"{float(value):+,.0f}"


def _mc_kpis(mc: dict[str, Any]) -> str:
    events = mc["events"]
    earn = events[events["type"] == "财报"]
    drop = events.loc[events["mc_change_yi"].idxmin()]
    place = events[events["title"].astype(str).str.contains("配售完成")].iloc[0]
    split = events[events["title"].astype(str).str.contains("拆股")].iloc[0]
    cards = [
        ("财报 |ΔMC| 中位", f"{earn['mc_change_yi'].abs().median():,.0f}<span>亿</span>", "事件日市值变化绝对值", "blue"),
        ("最大单日跌幅", f"{drop['mc_change_yi']:+,.0f}<span>亿</span>", f"{drop['date'].date()} · {drop['title']}", "red"),
        ("H股配售完成", f"{place['mc_change_yi']:+,.0f}<span>亿</span>", f"其中股本效应 {place['share_effect_yi']:+,.0f} 亿", "ink"),
        ("拆股日市值", f"{split['mc_change_yi']:+,.0f}<span>亿</span>", f"价格 {split['price_1d']*100:+.1f}%，市值仅 {split['mc_change_pct']*100:+.1f}%", "ink"),
    ]
    out = []
    for label, value, sub, tone in cards:
        out.append(
            f"<div class='kpi {tone}'><div class='kpi-label'>{label}</div>"
            f"<div class='kpi-value'>{value}</div><div class='kpi-sub'>{html.escape(sub)}</div></div>"
        )
    return "".join(out)


def _mc_table(mc: dict[str, Any], limit: int = 12) -> str:
    rows = []
    for _, r in mc["largest"].head(limit).iterrows():
        typ = TYPE_KEY.get(str(r["type"]), "other")
        rows.append(
            "<tr>"
            f"<td>{pd.Timestamp(r['date']).date()}</td>"
            f"<td><span class='pill {typ}'>{TYPE_LABEL.get(typ, str(r['type']))}</span></td>"
            f"<td class='event-title'>{html.escape(str(r['title']))}</td>"
            f"<td class='nowrap'>{r['mc_pre_yi']:,.0f} → {r['mc_post_yi']:,.0f}</td>"
            f"<td class='{_delta_class(r['mc_change_yi'])}'>{_signed_yi(r['mc_change_yi'])}</td>"
            f"<td class='{_delta_class(r['mc_change_pct'])}'>{_pct(r['mc_change_pct'])}</td>"
            f"<td>{_signed_yi(r['price_effect_yi'])}</td>"
            f"<td>{_signed_yi(r['share_effect_yi'])}</td>"
            f"<td class='{_delta_class(r['pe_jump_1d'])}'>{_pct(r['pe_jump_1d'])}</td>"
            "</tr>"
        )
    return (
        "<div class='table-wrap event-wrap'><table class='data-table'>"
        "<thead><tr><th>日期</th><th>类型</th><th>事件</th><th>市值前→后（亿元）</th><th>ΔMC</th>"
        "<th>ΔMC%</th><th>价格效应</th><th>股本效应</th><th>P/E跳变</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _special_mc_table(mc: dict[str, Any]) -> str:
    events = mc["events"]
    special = events[
        events["title"].astype(str).str.contains("配售|拆股", regex=True)
    ].sort_values("date")
    rows = []
    for _, r in special.iterrows():
        rows.append(
            "<tr>"
            f"<td>{pd.Timestamp(r['date']).date()}</td>"
            f"<td class='event-title'>{html.escape(str(r['title']))}</td>"
            f"<td class='{_delta_class(r['mc_change_yi'])}'>{_signed_yi(r['mc_change_yi'])}</td>"
            f"<td>{_signed_yi(r['price_effect_yi'])}</td>"
            f"<td>{_signed_yi(r['share_effect_yi'])}</td>"
            f"<td class='{_delta_class(r['pe_jump_1d'])}'>{_pct(r['pe_jump_1d'])}</td>"
            "</tr>"
        )
    return (
        "<div class='table-wrap'><table class='data-table'>"
        "<thead><tr><th>日期</th><th>事件</th><th>ΔMC（亿元）</th><th>价格效应</th><th>股本效应</th><th>P/E跳变</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _mc_findings(mc: dict[str, Any]) -> str:
    return "<br><br>".join("• " + html.escape(str(x)) for x in mc["findings"][:3])


def _manufacturing_kpis(man: dict[str, Any]) -> str:
    vol = man["volumes"]
    inv = man["inventory"]
    seg = man["segments"]
    roe = man["roe"]
    v26 = vol[vol["period"] == "2026年1-10月"].iloc[0]
    i26 = inv[inv["period"] == "2026Q3"].iloc[0]
    s26 = seg[seg["period"] == "2026H1"].iloc[0]
    r26 = roe[roe["period"] == "2026Q1-3年化"].iloc[0]
    cards = [
        ("2026 1-10 销量", f"{v26['sales_wan']:,.1f}<span>万辆</span>", f"同比 {v26['sales_yoy']*100:+.1f}% · 出口占 {v26['export_share']*100:.0f}%", "blue"),
        ("2026Q3 存货", f"{i26['inventory_yi']:,.0f}<span>亿元</span>", f"DIO {i26['dio']:.0f} 天 · 较 2025 年末 +60.1%", "red"),
        ("2026H1 汽车毛利率", f"{s26['auto_gm']*100:.1f}<span>%</span>", f"电子 {s26['electronics_gm']*100:.1f}% · 合并 {s26['consolidated_gm']*100:.1f}%", "ink"),
        ("2026Q1-3 年化 ROE", f"{r26['roe']*100:.1f}<span>%</span>", f"ROIC {r26['roic_ex_cash']*100:.1f}% · 2024 年 ROE 24.8%", "ink"),
    ]
    out = []
    for label, value, sub, tone in cards:
        out.append(
            f"<div class='kpi {tone}'><div class='kpi-label'>{label}</div>"
            f"<div class='kpi-value'>{value}</div><div class='kpi-sub'>{html.escape(sub)}</div></div>"
        )
    return "".join(out)


def _dupont_table(man: dict[str, Any]) -> str:
    rows = []
    for _, r in man["roe"].iterrows():
        rows.append(
            "<tr>"
            f"<td class='strong'>{html.escape(str(r['period']))}</td>"
            f"<td>{r['net_margin']*100:.1f}%</td>"
            f"<td>{r['asset_turnover']:.2f}</td>"
            f"<td>{r['equity_multiplier']:.2f}</td>"
            f"<td class='{_delta_class(r['roe'])}'>{r['roe']*100:.1f}%</td>"
            f"<td>{r['roic_ex_cash']*100:.1f}%</td>"
            "</tr>"
        )
    return (
        "<div class='table-wrap'><table class='data-table'>"
        "<thead><tr><th>期间</th><th>净利率</th><th>资产周转率</th><th>权益乘数</th><th>ROE</th><th>ROIC（不含净现金）</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


def _manufacturing_findings(man: dict[str, Any]) -> str:
    return "<br><br>".join("• " + html.escape(str(x)) for x in man["findings"])


def _scenario_cards(hist: dict[str, Any]) -> str:
    cur = hist["semi"].iloc[-1]
    out = []
    for np_yi, label, note in (
        (400, "盈利恢复到 400 亿", "若给 24x，市值约 +38%"),
        (316, "盈利维持 316 亿", "P/E 接近历史中位"),
        (250, "盈利降到 250 亿", "若回到 20x，市值约 -28%"),
    ):
        pe = cur["market_cap_yi"] / np_yi
        out.append(
            f"<div class='scenario'><div class='scenario-label'>{label}</div>"
            f"<div class='scenario-value'>{pe:.1f}x</div>"
            f"<div class='scenario-note'>当前市值下 P/E · {note}</div></div>"
        )
    return "".join(out)


def _build_html(
    hist: dict[str, Any],
    mc: dict[str, Any],
    fig1: str,
    fig2: str,
    fig3: str,
    fig4: str,
    fig5: str,
    man: dict[str, Any],
    fig6: str,
    fig7: str,
    theme: dict[str, str],
) -> str:
    plotly_js = get_plotlyjs()
    cur = hist["semi"].iloc[-1]
    first = hist["semi"].iloc[0]
    stats = hist["stats"]
    earn = hist["events"][(hist["events"]["type"] == "财报") & (~hist["events"]["mechanical"].astype(bool))]
    guide = hist["events"][(hist["events"]["type"] == "指引") & (~hist["events"]["mechanical"].astype(bool))]
    rate = hist["events"][hist["events"]["type"] == "利率"]
    policy = hist["events"][hist["events"]["type"] == "政策"]
    event_count = len(hist["events"])
    semi_count = len(hist["semi"])
    return f"""<!doctype html>
<html lang="zh-CN" data-theme="light">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>比亚迪历史估值仪表盘 · 2022H1–2026H2</title>
<style>
__FONT_FACE__
:root {{
  color-scheme: light;
  --bg: #f5f7fa;
  --surface: #ffffff;
  --surface-2: #f9fafb;
  --text: #191919;
  --muted: #666666;
  --faint: #8a8a8a;
  --line: #e7e7e7;
  --blue: #257de0;
  --blue-soft: #e9f2fd;
  --red: #ec4647;
  --red-soft: #fdecec;
  --green: #0aac23;
  --shadow: 0 1px 2px rgba(11,11,11,.04), 0 12px 28px rgba(11,11,11,.05);
}}
html[data-theme="dark"] {{
  color-scheme: dark;
  --bg: #0b0b0b;
  --surface: #191919;
  --surface-2: #202020;
  --text: #efefef;
  --muted: #9c9c9c;
  --faint: #8a8a8a;
  --line: #303030;
  --blue: #338ced;
  --blue-soft: #14283f;
  --red: #eb6263;
  --red-soft: #351a1b;
  --green: #53c556;
  --shadow: 0 1px 2px rgba(0,0,0,.3), 0 12px 28px rgba(0,0,0,.28);
}}
* {{ box-sizing: border-box; }}
html {{ scroll-behavior: smooth; }}
body {{
  margin: 0; background: var(--bg); color: var(--text);
  font-family: 'Dashboard CJK', system-ui, -apple-system, BlinkMacSystemFont, "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
  line-height: 1.6; -webkit-font-smoothing: antialiased;
}}
button, input, select {{ font-family: inherit; }}
a {{ color: var(--blue); text-decoration: none; }}
a:hover {{ text-decoration: underline; }}
.wrap {{ max-width: 1180px; margin: 0 auto; padding: 0 22px 56px; }}
.topbar {{
  display: flex; align-items: center; justify-content: space-between; gap: 16px;
  padding: 18px 0 8px; position: sticky; top: 0; z-index: 20;
  background: color-mix(in srgb, var(--bg) 88%, transparent); backdrop-filter: blur(10px);
}}
.brand {{ font-size: 12px; letter-spacing: .12em; text-transform: uppercase; color: var(--muted); font-weight: 700; }}
.topnav {{ display: flex; gap: 18px; font-size: 12px; color: var(--muted); }}
.topnav a {{ color: var(--muted); }}
.topnav a:hover {{ color: var(--text); }}
.theme-btn {{
  border: 1px solid var(--line); background: var(--surface); color: var(--text);
  border-radius: 999px; padding: 7px 12px; font-size: 12px; cursor: pointer;
}}
.theme-btn:hover {{ border-color: var(--blue); }}
.hero {{ padding: 44px 0 26px; }}
.hero .eyebrow {{ color: var(--blue); font-size: 12px; font-weight: 700; letter-spacing: .12em; text-transform: uppercase; }}
h1 {{ font-size: clamp(30px, 4.4vw, 52px); line-height: 1.08; letter-spacing: -.03em; margin: 10px 0 14px; font-weight: 760; }}
.hero p {{ max-width: 760px; color: var(--muted); font-size: 15px; margin: 0; }}
.meta {{ display: flex; flex-wrap: wrap; gap: 8px 16px; margin-top: 18px; color: var(--faint); font-size: 12px; }}
.meta b {{ color: var(--text); font-weight: 650; }}
.kpi-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin: 18px 0 34px; }}
.kpi {{ background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 17px 18px; box-shadow: var(--shadow); }}
.kpi-label {{ font-size: 11px; color: var(--muted); font-weight: 650; letter-spacing: .04em; }}
.kpi-value {{ font-size: 31px; line-height: 1.1; font-weight: 760; letter-spacing: -.03em; margin-top: 7px; font-variant-numeric: tabular-nums; }}
.kpi-value span {{ font-size: 14px; font-weight: 600; color: var(--muted); margin-left: 2px; }}
.kpi-sub {{ font-size: 11px; color: var(--faint); margin-top: 7px; }}
.kpi.blue .kpi-value {{ color: var(--blue); }}
.kpi.red .kpi-value {{ color: var(--red); }}
.section {{ margin-top: 34px; }}
.section-head {{ display: grid; grid-template-columns: 52px 1fr; gap: 12px; align-items: start; margin-bottom: 14px; }}
.section-no {{ font-size: 12px; font-weight: 750; color: var(--blue); letter-spacing: .08em; padding-top: 3px; }}
h2 {{ font-size: 23px; line-height: 1.2; margin: 0; letter-spacing: -.02em; }}
.section-head p {{ grid-column: 2; margin: 3px 0 0; color: var(--muted); font-size: 13px; max-width: 780px; }}
.card {{ background: var(--surface); border: 1px solid var(--line); border-radius: 16px; box-shadow: var(--shadow); }}
.chart-card {{ padding: 16px 16px 10px; margin: 12px 0; }}
.chart-card .caption {{ color: var(--faint); font-size: 11px; padding: 0 4px 6px; }}
.chart-card .js-plotly-plot {{ width: 100% !important; }}
.table-card {{ padding: 14px 16px 16px; margin: 12px 0; }}
.table-head {{ display: flex; justify-content: space-between; align-items: baseline; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; }}
.table-head h3 {{ margin: 0; font-size: 14px; }}
.table-head .hint {{ color: var(--faint); font-size: 11px; }}
.table-wrap {{ overflow-x: auto; border: 1px solid var(--line); border-radius: 10px; }}
.event-wrap {{ max-height: 560px; overflow-y: auto; }}
table {{ width: 100%; border-collapse: collapse; font-size: 12px; min-width: 760px; }}
th, td {{ padding: 8px 9px; border-bottom: 1px solid var(--line); vertical-align: top; text-align: right; white-space: nowrap; }}
th {{ position: sticky; top: 0; z-index: 2; background: var(--surface-2); color: var(--muted); font-weight: 650; text-align: right; font-size: 11px; }}
th:nth-child(1), th:nth-child(2), th:nth-child(3), td:nth-child(1), td:nth-child(2), td:nth-child(3) {{ text-align: left; }}
tbody tr:hover {{ background: var(--surface-2); }}
td.strong {{ font-weight: 650; color: var(--text); }}
td.muted, .muted {{ color: var(--faint); }}
td.up, .up {{ color: var(--blue); }}
td.down, .down {{ color: var(--red); }}
td.event-title {{ max-width: 340px; white-space: normal; line-height: 1.45; }}
.nowrap {{ white-space: nowrap; }}
.source {{ font-size: 11px; color: var(--faint); margin-left: 3px; }}
.pill {{ display: inline-block; font-size: 10px; line-height: 1.5; padding: 2px 7px; border-radius: 999px; font-weight: 650; white-space: nowrap; }}
.pill.earnings {{ background: var(--blue-soft); color: var(--blue); }}
.pill.guidance {{ background: var(--red-soft); color: var(--red); }}
.pill.policy {{ background: var(--surface-2); color: var(--muted); border: 1px solid var(--line); }}
.pill.rate {{ background: #eef8f2; color: var(--green); }}
html[data-theme="dark"] .pill.rate {{ background: #13281a; }}
.dir {{ font-size: 10px; font-weight: 650; }}
.dir.up {{ color: var(--blue); }}
.dir.down {{ color: var(--red); }}
.dir.mech {{ color: var(--faint); }}
.filters {{ display: flex; flex-wrap: wrap; gap: 7px; margin: 4px 0 12px; }}
.chip {{
  border: 1px solid var(--line); background: var(--surface); color: var(--muted);
  border-radius: 999px; padding: 5px 10px; font-size: 11px; cursor: pointer;
}}
.chip:hover {{ border-color: var(--blue); color: var(--text); }}
.chip.active {{ background: var(--blue); border-color: var(--blue); color: #fff; }}
.grid-2 {{ display: grid; grid-template-columns: 1.35fr .9fr; gap: 12px; align-items: stretch; }}
.scenario-grid {{ display: grid; gap: 10px; }}
.scenario {{ background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 16px 18px; box-shadow: var(--shadow); }}
.scenario-label {{ font-size: 11px; color: var(--muted); font-weight: 650; }}
.scenario-value {{ font-size: 28px; font-weight: 760; letter-spacing: -.03em; margin-top: 3px; font-variant-numeric: tabular-nums; }}
.scenario-note {{ font-size: 11px; color: var(--faint); margin-top: 4px; }}
.takeaways {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }}
.takeaway {{ background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 17px 18px; box-shadow: var(--shadow); }}
.takeaway .tag {{ font-size: 10px; font-weight: 700; letter-spacing: .08em; color: var(--blue); text-transform: uppercase; }}
.takeaway h3 {{ font-size: 15px; margin: 7px 0 5px; }}
.takeaway p {{ font-size: 12px; color: var(--muted); margin: 0; }}
.callout {{ border-left: 3px solid var(--blue); background: var(--surface); border-radius: 0 12px 12px 0; padding: 12px 16px; color: var(--muted); font-size: 12px; margin: 12px 0; }}
details {{ background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 14px 18px; margin-top: 12px; }}
summary {{ cursor: pointer; font-size: 13px; font-weight: 650; }}
details ul {{ margin: 10px 0 0 18px; padding: 0; color: var(--muted); font-size: 12px; }}
details li {{ margin: 5px 0; }}
.downloads {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }}
.downloads a {{ border: 1px solid var(--line); background: var(--surface); border-radius: 8px; padding: 7px 10px; font-size: 11px; color: var(--muted); }}
.downloads a:hover {{ color: var(--blue); border-color: var(--blue); text-decoration: none; }}
.footer {{ border-top: 1px solid var(--line); margin-top: 36px; padding-top: 16px; color: var(--faint); font-size: 11px; }}
@media (max-width: 900px) {{
  .kpi-grid {{ grid-template-columns: repeat(2, 1fr); }}
  .grid-2, .takeaways {{ grid-template-columns: 1fr; }}
  .topnav {{ display: none; }}
}}
@media (max-width: 520px) {{
  .wrap {{ padding: 0 14px 40px; }}
  .kpi-grid {{ grid-template-columns: 1fr 1fr; gap: 8px; }}
  .kpi {{ padding: 13px 14px; }}
  .kpi-value {{ font-size: 25px; }}
  .hero {{ padding-top: 28px; }}
}}
@media print {{
  body {{ background: #fff; }}
  .topbar, .theme-btn, .filters, .downloads {{ display: none; }}
  .card, .kpi, .scenario, .takeaway {{ box-shadow: none; break-inside: avoid; }}
}}
</style>
<script>{plotly_js}</script>
</head>
<body>
<div class="wrap">
  <div class="topbar">
    <div class="brand">BYD · 002594.SZ · Valuation</div>
    <div class="topnav">
      <a href="#semi">半年度估值</a><a href="#events">事件冲击</a><a href="#market-cap">市值事件</a><a href="#pb-roe">P/B × ROE</a><a href="#takeaways">结论</a>
    </div>
    <button class="theme-btn" id="theme-toggle" type="button" aria-label="切换深浅色">🌙 深色</button>
  </div>

  <header class="hero">
    <div class="eyebrow">Historical valuation · event study</div>
    <h1>倍数、事件与市场预期</h1>
    <p>比亚迪 A 股 2022H1–2026H2 的每半年估值序列，以及财报、业绩预告、政策、利率与公司公告落地后的价格和倍数跳变。重点不是“P/E 是多少”，而是“倍数为什么变、朝哪个方向变”。</p>
    <div class="meta">
      <span>数据截止 <b>{hist['as_of']}</b></span>
      <span><b>{semi_count}</b> 个半年度点</span>
      <span><b>{event_count}</b> 个事件</span>
      <span>财报 <b>19</b> · 预告 <b>8</b> · 政策 <b>12</b> · 利率 <b>8</b> · 公告 <b>4</b></span>
      <span>价格 <b>{cur['price']:.2f}</b> 元</span>
    </div>
  </header>

  <section class="kpi-grid">{_kpis(hist)}</section>

  <section class="section" id="semi">
    <div class="section-head">
      <div class="section-no">01</div>
      <h2>半年度市值与估值：P/E 压缩，P/B 下杀</h2>
      <p>市值从 2022H1 的 {first['market_cap_yi']:,.0f} 亿元到当前的 {cur['market_cap_yi']:,.0f} 亿元；P/E 从 {first['pe']:.1f}x 降到 {cur['pe']:.1f}x，P/B 从 {first['pb']:.2f}x 降到 {cur['pb']:.2f}x。P/E 的压缩主要靠盈利增长，P/B 的下杀才是市场对长期 ROE/增长假设的重新定价。</p>
    </div>
    <div class="card chart-card">
      {fig1}
      <div class="caption">上：市值；中：P/E；下：P/B。市值=A股价×A股等价总股本；半年度表为期末财务口径，含前视偏差。</div>
    </div>
    <div class="card table-card">
      <div class="table-head"><h3>半年度倍数表</h3><span class="hint">P/E、P/B 为期末财务口径；EPS/BVPS 受 2025-07 拆股影响，未单列。</span></div>
      {_semi_table(hist)}
    </div>
    <div class="callout"><b>怎么读：</b>2022H1 的 177.6x 不是“贵得离谱”，而是 TTM 盈利只有 54.7 亿元、市场在定价未来；到 FY2023 盈利升到 300.4 亿元，P/E 自然压缩到 19.2x。2025 年后盈利下修，P/B 从 3.62x 继续降到 2.62x，市场下调的是可持续 ROE，而不是当期 P/E。</div>
  </section>

  <section class="section" id="events">
    <div class="section-head">
      <div class="section-no">02</div>
      <h2>事件冲击：财报/指引 >> 政策/利率</h2>
      <p>事件后 1 个交易日的 P/E 跳变。财报/指引同时包含 EPS 修正和价格反应；政策/利率/公司公告的 TTM 不变，跳变等于价格反应。</p>
    </div>
    <div class="card chart-card">
      {fig2}
      <div class="caption">蓝=倍数上修，红=倍数下修。四个面板共用 y 轴（-55% 到 +25%），所以政策/利率的条幅看起来很小——这正是结论：宏观事件不是 BYD 倍数的主要驱动。</div>
    </div>
    <div class="card table-card">
      <div class="table-head"><h3>事件明细</h3><span class="hint">点击类型筛选；表格可滚动；悬停行可看事件描述，↗ 打开原始公告。2025-07-29 拆股单列为“机械”，不纳入图表。</span></div>
      <div class="filters" id="event-filters">
        <button class="chip active" data-filter="all" type="button">全部</button>
        <button class="chip" data-filter="earnings" type="button">财报</button>
        <button class="chip" data-filter="guidance" type="button">指引</button>
        <button class="chip" data-filter="policy" type="button">政策</button>
        <button class="chip" data-filter="rate" type="button">利率</button>
        <button class="chip" data-filter="corporate" type="button">公告</button>
      </div>
      {_event_table(hist)}
    </div>
    <div class="callout"><b>最重要的数字：</b>财报 1 日 P/E 跳变中位数 {earn['pe_jump_1d'].median()*100:+.1f}%，业绩预告 {guide['pe_jump_1d'].median()*100:+.1f}%，利率 {rate['pe_jump_1d'].median()*100:+.1f}%，政策 {policy['pe_jump_1d'].median()*100:+.1f}%。业绩预告 8 次全部为负向 P/E 跳变、价格中位数 {guide['price_1d'].median()*100:+.1f}%——好消息被提前定价。</div>
  </section>

  <section class="section" id="market-cap">
    <div class="section-head">
      <div class="section-no">03</div>
      <h2>市值事件：价格、股本与盈利，谁在动？</h2>
      <p>市值 = 价格 × 股本 = TTM 盈利 × P/E。事件日同时看市值变了多少、价格/股本各贡献多少、EPS 修正与 P/E 跳变谁主导。市值变化大，不等于估值变化大。</p>
    </div>
    <section class="kpi-grid">{_mc_kpis(mc)}</section>
    <div class="card chart-card">
      {fig4}
      <div class="caption">蓝=市值增加，红=市值减少；四个面板共用 y 轴。财报的市值冲击最大，政策/利率的条幅明显更小。</div>
    </div>
    <div class="card chart-card">
      {fig5}
      <div class="caption">财报/指引事件：横轴为 TTM 盈利修正，纵轴为 1 日价格反应；气泡大小=|事件日市值变化|。右上=盈利上修且上涨，左上=上修但估值压缩，右下=下修但估值扩张，左下=双杀。</div>
    </div>
    <div class="card table-card">
      <div class="table-head"><h3>前 12 大市值事件</h3><span class="hint">按事件日 |ΔMC| 排序；表格可滚动。</span></div>
      {_mc_table(mc)}
    </div>
    <div class="card table-card">
      <div class="table-head"><h3>融资/拆股：市值变化的“假动作”</h3><span class="hint">配售完成是募资带来的市值增加；拆股是价格与股本的机械对冲。</span></div>
      {_special_mc_table(mc)}
    </div>
    <div class="callout">{_mc_findings(mc)}</div>
  </section>

  <section class="section" id="pb-roe">
    <div class="section-head">
      <div class="section-no">04</div>
      <h2>P/B × ROE：2.6x 仍隐含约 21% ROE</h2>
      <p>P/B = ROE × P/E。把 10 个半年度点放在同一张图上，可以看到当前 P/B 虽然最低，但对应的 ROE 也只有约 11.9%；2.62x 并不自动等于便宜。</p>
    </div>
    <div class="grid-2">
      <div class="card chart-card">
        {fig3}
        <div class="caption">虚线为 P/E=22x 的等倍数线（P/B = ROE × 22）。点越靠上，市场给的 P/E 越高；当前点接近虚线。</div>
      </div>
      <div class="scenario-grid">
        {_scenario_cards(hist)}
      </div>
    </div>
  </section>

  <section class="section" id="manufacturing">
    <div class="section-head">
      <div class="section-no">05</div>
      <h2>制造业运营：量、存货、毛利、资本开支与 ROE</h2>
      <p>只使用官方“总量、分部、月度、类别”数据：销量是批发口径，汽车分部收入含电池/零部件/售后，产能利用率因产能口径不可靠不计算。</p>
    </div>
    <section class="kpi-grid">{_manufacturing_kpis(man)}</section>
    <div class="card chart-card">
      {fig6}
      <div class="caption">上：产量/销量；中：存货/库存商品；下：存货天数/成品天数。2026Q3 存货 2,216 亿元、DIO 131 天，同期产量仅比销量多 0.5 万辆。</div>
    </div>
    <div class="card chart-card">
      {fig7}
      <div class="caption">上：汽车/电子/合并毛利率；中：资本开支/FCF；下：ROE/ROIC。2026Q1-3 为 9 个月数据，ROE/ROIC 为年化口径。</div>
    </div>
    <div class="card table-card">
      <div class="table-head"><h3>ROE 杜邦分解</h3><span class="hint">净利率、资产周转率、权益乘数三者同时下移。</span></div>
      {_dupont_table(man)}
    </div>
    <div class="callout">{_manufacturing_findings(man)}</div>
  </section>

  <section class="section" id="takeaways">
    <div class="section-head">
      <div class="section-no">06</div>
      <h2>结论与跟踪</h2>
      <p>历史估值给出的不是“买/卖”信号，而是一个分歧位置：P/B 已经出清，P/E 还没有便宜到忽略盈利风险。</p>
    </div>
    <div class="takeaways">
      <div class="takeaway"><div class="tag">01 · P/E</div><h3>压缩靠盈利，不靠下跌</h3><p>2022–2023 年 EPS 大幅上修，P/E 被动压缩 12%–43%；2025 年至 2026Q1 EPS 下修，P/E 被动扩张 2%–18%。</p></div>
      <div class="takeaway"><div class="tag">02 · P/B</div><h3>主要杀的是账面倍数</h3><p>P/B 从 10.05x 降到 2.62x；2024 年以来 P/E 稳定在 20–27x，P/B 从 5.10x 降到 2.62x。</p></div>
      <div class="takeaway"><div class="tag">03 · 当前</div><h3>分歧在盈利，不在倍数</h3><p>P/E 22.0x 接近中位 24.3x；P/B 2.62x 为样本最低，但隐含 ROE 约 21%，需要盈利/ROE 回升来支撑。</p></div>
    </div>
    <div class="callout"><b>跟踪指标：</b>TTM 归母净利（当前 {cur['ttm_np_yi']:.1f} 亿元）、汽车分部毛利率（2026H1 22.3%）、月度销量/出口、存货天数（2026Q3 131 天）、P/B（2.62x）、P/E（22.0x）、A/H 溢价（约 51%）。</div>
  </section>

  <section class="section">
    <details>
      <summary>方法与数据（点击展开）</summary>
      <ul>
        <li><b>半年度表：</b>期末/截至日 A 股价 × A 股等价总股本 ÷ TTM 归母净利或归母权益。期末财务口径，财报在期末后公告，存在前视偏差；用于描述市场在不同经营阶段愿意支付的倍数，不是实时交易信号。</li>
        <li><b>事件表：</b>“前”倍数用事件日前一交易日收盘价和事件前最新已披露 TTM；“后”倍数用事件日收盘价和事件后新 TTM。财报/指引的跳变同时包含价格反应和 EPS 修正；政策/利率/公司公告的 TTM 不变，跳变等于价格反应。</li>
        <li><b>业绩预告：</b>比亚迪没有正式收入/利润指引，本文用业绩预告作为指引类事件；用区间中值构造“指引隐含 TTM”，FY 直接用中值，Q1/H1/9M = 上年 FY + 本期中值 − 上年同期实际。</li>
        <li><b>方向：</b>按 1 日 P/E 跳变 ±2% 判定；拆股为机械跳变，单列，不纳入方向统计。</li>
        <li><b>数据：</b>19 份定期报告（FY2022–FY2025、2022–2026 H1/Q1/Q3）、4,513 条报表事实、64 组跨报告勾稽零差异；东方财富 A 股日线；政策/利率来自 gov.cn、pbc.gov.cn、mofcom.gov.cn、ndrc.gov.cn、EUR-Lex 等。</li>
        <li><b>限制：</b>样本仅 4.5 年；事件窗口可能重叠；公告时点按收盘后处理；只覆盖 A 股，H 股拆股时点不同步；未做同业倍数。</li>
      </ul>
      <div class="downloads">
        <a href="valuation_history_zh.html">完整历史估值报告</a>
        <a href="valuation_history_semi.csv">半年度数据 CSV</a>
        <a href="valuation_history_events.csv">事件数据 CSV</a>
        <a href="valuation_history_event_summary.csv">事件汇总 CSV</a>
        <a href="event_market_cap.csv">市值事件 CSV</a>
        <a href="manufacturing_volumes.csv">产量销量 CSV</a>
        <a href="manufacturing_inventory.csv">存货 CSV</a>
        <a href="manufacturing_capex.csv">资本开支 CSV</a>
      </div>
    </details>
  </section>

  <footer class="footer">
    数据截止 {hist['as_of']}；价格 {cur['price']:.2f} 元。倍数是市场观点，不是公司披露；本页不构成投资建议。
  </footer>
</div>

<script>
(function() {{
  const root = document.documentElement;
  const btn = document.getElementById('theme-toggle');
  function readTheme() {{
    try {{ return localStorage.getItem('byd-valuation-theme'); }} catch (e) {{ return null; }}
  }}
  function saveTheme(theme) {{
    try {{ localStorage.setItem('byd-valuation-theme', theme); }} catch (e) {{}}
  }}
  const saved = readTheme();
  const initial = saved || (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
  const colors = {{
    light: {{ paper: '#ffffff', plot: '#ffffff', text: '#191919', muted: '#666666', grid: '#e7e7e7', zero: '#c2c2c2' }},
    dark: {{ paper: '#191919', plot: '#191919', text: '#efefef', muted: '#9c9c9c', grid: '#303030', zero: '#474747' }}
  }};
  function apply(theme) {{
    root.dataset.theme = theme;
    saveTheme(theme);
    btn.textContent = theme === 'dark' ? '☀️ 浅色' : '🌙 深色';
    const c = colors[theme];
    document.querySelectorAll('.js-plotly-plot').forEach(el => {{
      const layout = el.layout || {{}};
      const update = {{
        paper_bgcolor: c.paper,
        plot_bgcolor: c.paper,
        'font.color': c.text,
        'hoverlabel.bgcolor': c.paper,
        'hoverlabel.font.color': c.text,
        'hoverlabel.bordercolor': c.grid
      }};
      Object.keys(layout).forEach(k => {{
        if (/^[xy]axis\\d*$/.test(k)) {{
          update[k + '.gridcolor'] = c.grid;
          update[k + '.linecolor'] = c.grid;
          update[k + '.zerolinecolor'] = c.zero;
          update[k + '.tickfont.color'] = c.muted;
          update[k + '.title.font.color'] = c.muted;
        }}
      }});
      if (window.Plotly) Plotly.relayout(el, update);
    }});
  }}
  apply(initial);
  btn.addEventListener('click', () => apply(root.dataset.theme === 'dark' ? 'light' : 'dark'));

  document.querySelectorAll('#event-filters .chip').forEach(chip => {{
    chip.addEventListener('click', () => {{
      const filter = chip.dataset.filter;
      document.querySelectorAll('#event-filters .chip').forEach(c => c.classList.toggle('active', c === chip));
      document.querySelectorAll('#event-table tbody tr').forEach(tr => {{
        tr.style.display = (filter === 'all' || tr.dataset.type === filter) ? '' : 'none';
      }});
    }});
  }});
}})();
</script>
</body>
</html>"""


def build_dashboard(code: str = "002594", *, out_dir: Path | None = None) -> dict[str, Any]:
    hist = build_valuation_history(code)
    if out_dir is None:
        out_dir = OUTPUT_DIR / code / _now_run_id()
    out_dir.mkdir(parents=True, exist_ok=True)
    mc = build_event_market_cap(hist)
    man = build_manufacturing_analysis(code)
    theme = LIGHT
    fig1 = _fig_pe_pb(hist, theme)
    fig2 = _fig_events(hist, theme)
    fig3 = _fig_pb_roe(hist, theme)
    fig4 = _fig_event_market_cap(hist, theme)
    fig5 = _fig_eps_price_quadrant(hist, theme)
    fig6 = _fig_manufacturing_volume_inventory(man, theme)
    fig7 = _fig_manufacturing_margin_capex_roe(man, theme)
    page = _build_html(hist, mc, fig1, fig2, fig3, fig4, fig5, man, fig6, fig7, theme)
    page = _embed_font_face(page)
    path = out_dir / "valuation_dashboard.html"
    path.write_text(page, encoding="utf-8")
    hist["semi"].to_csv(out_dir / "valuation_history_semi.csv", index=False)
    hist["quarterly"].to_csv(out_dir / "valuation_history_quarterly.csv", index=False)
    hist["events"].to_csv(out_dir / "valuation_history_events.csv", index=False)
    hist["event_summary"].to_csv(out_dir / "valuation_history_event_summary.csv", index=False)
    mc["events"].to_csv(out_dir / "event_market_cap.csv", index=False)
    mc["summary"].to_csv(out_dir / "event_market_cap_summary.csv", index=False)
    man["volumes"].to_csv(out_dir / "manufacturing_volumes.csv", index=False)
    man["inventory"].to_csv(out_dir / "manufacturing_inventory.csv", index=False)
    man["segments"].to_csv(out_dir / "manufacturing_segments.csv", index=False)
    man["capex"].to_csv(out_dir / "manufacturing_capex.csv", index=False)
    man["roe"].to_csv(out_dir / "manufacturing_roe.csv", index=False)
    # Keep the detailed Markdown/HTML report next to the dashboard so the
    # "完整历史估值报告" link is never broken.
    from finval.report.build import build_valuation_history_report

    build_valuation_history_report(code, run_id=out_dir.name, out_dir=out_dir)
    return {
        "run_id": out_dir.name,
        "out_dir": str(out_dir),
        "html": str(path),
        "events": len(hist["events"]),
        "semi": len(hist["semi"]),
    }
