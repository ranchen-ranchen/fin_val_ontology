"""Chart generation (matplotlib, Chinese fonts, print-friendly)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib import font_manager

from finval.analysis.historical import metrics_table
from finval.analysis.unit_economics import monthly_volume_table, unit_economics_table
from finval.model.forecast import forecast_tables, forecast_scenario
from finval.normalize.dataset import CompanyData

FONT_CANDIDATES = [
    "/mnt/c/Windows/Fonts/msyh.ttc",
    "/mnt/c/Windows/Fonts/simhei.ttf",
    "/mnt/c/Windows/Fonts/simsun.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
]
BLUE = "#257de0"
ORANGE = "#f47230"
GREEN = "#0aac23"
RED = "#ec4647"
GRAY = "#666666"
GRID = "#e7e7e7"
INK = "#191919"


def setup_fonts() -> None:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            try:
                font_manager.fontManager.addfont(path)
            except Exception:  # noqa: BLE001 - optional font
                pass
    plt.rcParams["font.sans-serif"] = [
        "Microsoft YaHei",
        "SimHei",
        "Noto Sans CJK SC",
        "DejaVu Sans",
    ]
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["figure.dpi"] = 150
    plt.rcParams["savefig.dpi"] = 150
    plt.rcParams["axes.spines.top"] = False
    plt.rcParams["axes.spines.right"] = False
    plt.rcParams["axes.grid"] = True
    plt.rcParams["grid.alpha"] = 0.25
    plt.rcParams["grid.linestyle"] = "-"


def _save(fig: plt.Figure, path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return str(path)


def _style_ax(ax: plt.Axes) -> None:
    ax.tick_params(axis="both", labelsize=8, colors="#374151")
    ax.yaxis.label.set_size(8)
    ax.xaxis.label.set_size(8)
    ax.title.set_size(10)


def chart_revenue_margin(ds: CompanyData, out_dir: Path) -> str:
    m = metrics_table(ds)
    periods = ["FY2022", "FY2023", "FY2024", "FY2025", "H1_2026", "9M_2026"]
    df = m[m["period"].isin(periods)].copy()
    fig, ax = plt.subplots(figsize=(7.2, 3.2))
    x = range(len(df))
    ax.bar(x, df["revenue"] / 1e5, color=BLUE, width=0.55, label="营业收入（亿元）")
    ax.set_xticks(list(x))
    ax.set_xticklabels(["FY22", "FY23", "FY24", "FY25", "26H1", "26Q1-3"])
    ax2 = ax.twinx()
    ax2.plot(x, df["gross_margin"] * 100, color=ORANGE, marker="o", lw=1.6, label="毛利率")
    ax2.plot(x, df["parent_net_margin"] * 100, color=GREEN, marker="s", lw=1.6, label="归母净利率")
    ax2.set_ylabel("%")
    ax.set_ylabel("亿元")
    ax.set_title("收入与利润率")
    lines1, labels1 = ax.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax.legend(lines1 + lines2, labels1 + labels2, fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.18), ncol=3, frameon=False)
    _style_ax(ax)
    _style_ax(ax2)
    return _save(fig, out_dir / "01_revenue_margin.png")


def chart_segment_mix(ds: CompanyData, out_dir: Path) -> str:
    periods = ["FY2022", "FY2023", "FY2024", "FY2025", "H1_2026"]
    rows = []
    for p in periods:
        comp = ds.revenue_composition(p)
        rows.append(
            {
                "period": p,
                "auto": (comp.get("auto") or {}).get("current", 0) / 1e5,
                "electronics": (comp.get("electronics") or {}).get("current", 0) / 1e5,
                "other": (comp.get("other_industry") or {}).get("current", 0) / 1e5,
            }
        )
    df = pd.DataFrame(rows)
    fig, ax = plt.subplots(figsize=(6.4, 3.0))
    x = range(len(df))
    ax.bar(x, df["auto"], color=BLUE, label="汽车及相关")
    ax.bar(x, df["electronics"], bottom=df["auto"], color=ORANGE, label="电子")
    ax.set_xticks(list(x))
    ax.set_xticklabels(["FY22", "FY23", "FY24", "FY25", "26H1"])
    ax.set_ylabel("亿元")
    ax.set_title("分部收入结构")
    ax.legend(fontsize=7, frameon=False)
    _style_ax(ax)
    return _save(fig, out_dir / "02_segment_mix.png")


def chart_monthly_sales(ds: CompanyData, out_dir: Path) -> str:
    df = monthly_volume_table(ds)
    df = df[df["period"] >= "2025-01"]
    fig, ax = plt.subplots(figsize=(7.6, 3.0))
    x = range(len(df))
    ax.bar(x, df["sales_month"] / 1e4, color=BLUE, width=0.7, label="月销量（万辆）")
    ax2 = ax.twinx()
    ax2.plot(x, df["yoy"] * 100, color=ORANGE, marker="o", ms=3, lw=1.4, label="同比")
    ax2.axhline(0, color=GRAY, lw=0.8)
    ax.set_xticks(list(x))
    ax.set_xticklabels(df["period"].tolist(), rotation=60, fontsize=6)
    ax.set_ylabel("万辆")
    ax2.set_ylabel("%")
    ax.set_title("月度销量与同比")
    lines1, labels1 = ax.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax.legend(lines1 + lines2, labels1 + labels2, fontsize=7, loc="upper left", frameon=False)
    _style_ax(ax)
    _style_ax(ax2)
    return _save(fig, out_dir / "03_monthly_sales.png")


def chart_unit_economics(ds: CompanyData, out_dir: Path) -> str:
    u = unit_economics_table(ds)
    periods = ["FY2022", "FY2023", "FY2024", "FY2025", "H1_2026"]
    df = u[u["period"].isin(periods)]
    fig, ax = plt.subplots(figsize=(6.8, 3.1))
    x = range(len(df))
    ax.bar([i - 0.2 for i in x], df["auto_revenue_per_vehicle"] / 1000, width=0.38, color=BLUE, label="分部收入/辆")
    ax.bar([i + 0.2 for i in x], df["auto_gp_per_vehicle"] / 1000, width=0.38, color=ORANGE, label="分部毛利/辆")
    ax2 = ax.twinx()
    ax2.plot(x, df["auto_pbt_per_vehicle"] / 1000, color=GREEN, marker="o", lw=1.5, label="分部利润总额/辆")
    ax.set_xticks(list(x))
    ax.set_xticklabels(["FY22", "FY23", "FY24", "FY25", "26H1"])
    ax.set_ylabel("千元/辆")
    ax2.set_ylabel("千元/辆")
    ax.set_title("单车经济（汽车分部口径）")
    lines1, labels1 = ax.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax.legend(lines1 + lines2, labels1 + labels2, fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.18), ncol=3, frameon=False)
    _style_ax(ax)
    _style_ax(ax2)
    return _save(fig, out_dir / "04_unit_economics.png")


def chart_working_capital(ds: CompanyData, out_dir: Path) -> str:
    m = metrics_table(ds)
    periods = ["FY2022", "FY2023", "FY2024", "FY2025", "H1_2026", "9M_2026"]
    df = m[m["period"].isin(periods)]
    fig, ax = plt.subplots(figsize=(6.8, 3.0))
    x = range(len(df))
    for key, color, label in [
        ("dio", BLUE, "存货天数"),
        ("dso", ORANGE, "应收天数"),
        ("dpo", GREEN, "应付天数"),
        ("ccc", RED, "现金转换周期"),
    ]:
        ax.plot(x, df[key], marker="o", lw=1.4, color=color, label=label)
    ax.set_xticks(list(x))
    ax.set_xticklabels(["FY22", "FY23", "FY24", "FY25", "26H1", "26Q1-3"])
    ax.set_ylabel("天")
    ax.set_title("营运资本天数")
    ax.legend(fontsize=7, ncol=2, frameon=False)
    _style_ax(ax)
    return _save(fig, out_dir / "05_working_capital.png")


def chart_cash_flow(ds: CompanyData, out_dir: Path) -> str:
    m = metrics_table(ds)
    periods = ["FY2022", "FY2023", "FY2024", "FY2025", "9M_2026"]
    df = m[m["period"].isin(periods)]
    fig, ax = plt.subplots(figsize=(6.6, 3.0))
    x = range(len(df))
    ax.bar([i - 0.22 for i in x], df["ocf"] / 1e5, width=0.4, color=BLUE, label="经营现金流")
    ax.bar([i + 0.22 for i in x], df["capex"] / 1e5, width=0.4, color=ORANGE, label="资本开支")
    ax.plot(x, df["fcf"] / 1e5, color=GREEN, marker="o", lw=1.5, label="自由现金流")
    ax.set_xticks(list(x))
    ax.set_xticklabels(["FY22", "FY23", "FY24", "FY25", "26Q1-3"])
    ax.set_ylabel("亿元")
    ax.set_title("经营现金流、资本开支与自由现金流")
    ax.legend(fontsize=7, frameon=False)
    _style_ax(ax)
    return _save(fig, out_dir / "06_cash_flow.png")


def chart_net_debt(ds: CompanyData, out_dir: Path) -> str:
    m = metrics_table(ds)
    periods = ["FY2022", "FY2023", "FY2024", "FY2025", "H1_2026", "9M_2026"]
    df = m[m["period"].isin(periods)]
    fig, ax = plt.subplots(figsize=(6.6, 3.0))
    x = range(len(df))
    values = df["net_debt"] / 1e5
    colors = [BLUE if v >= 0 else GREEN for v in values]
    ax.bar(x, values, color=colors, width=0.55)
    ax.axhline(0, color=GRAY, lw=0.8)
    ax.set_xticks(list(x))
    ax.set_xticklabels(["FY22", "FY23", "FY24", "FY25", "26H1", "26Q1-3"])
    ax.set_ylabel("亿元")
    ax.set_title("净有息负债（负值为净现金）")
    _style_ax(ax)
    return _save(fig, out_dir / "07_net_debt.png")


def chart_forecast(ds: CompanyData, out_dir: Path) -> str:
    scenario_results = {
        name: forecast_tables(forecast_scenario(ds, name), ds) for name in ("base", "bear", "bull")
    }
    labels = {"base": "基准", "bear": "悲观", "bull": "乐观"}
    colors = {"base": BLUE, "bear": RED, "bull": GREEN}
    fig, axes = plt.subplots(1, 3, figsize=(9.2, 2.9))
    for ax, key, title in zip(
        axes,
        ["revenue", "net_profit_parent", "free_cash_flow"],
        ["营业收入（亿元）", "归母净利（亿元）", "自由现金流（亿元）"],
    ):
        for name in ("base", "bear", "bull"):
            df = scenario_results[name]["is" if key != "free_cash_flow" else "cf"]
            y = df[key] / 1e5
            ax.plot(range(len(df)), y, marker="o", ms=3, lw=1.4, color=colors[name], label=labels[name])
        ax.set_xticks(range(5))
        ax.set_xticklabels(["26E", "27E", "28E", "29E", "30E"])
        ax.set_title(title, fontsize=9)
        ax.legend(fontsize=7, frameon=False)
        _style_ax(ax)
    fig.suptitle("三情景预测", fontsize=10)
    return _save(fig, out_dir / "08_forecast_scenarios.png")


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


def chart_event_market_cap(hist: dict[str, Any], out_dir: Path) -> str:
    """Four panels of event-day market-cap change (RMB 100m)."""
    import matplotlib.dates as mdates

    events = hist["events"].copy()
    events = events[~events["mechanical"].astype(bool)].copy()
    events["date"] = pd.to_datetime(events["date"])
    types = ["财报", "指引", "政策", "利率"]
    fig, axes = plt.subplots(4, 1, figsize=(7.4, 6.2), sharex=True, sharey=True)
    for ax, typ in zip(axes, types):
        g = events[events["type"] == typ].sort_values("date")
        colors = [BLUE if v >= 0 else RED for v in g["mc_change_yi"]]
        ax.bar(g["date"], g["mc_change_yi"], width=12, color=colors, linewidth=0)
        ax.axhline(0, color="#c2c2c2", lw=0.8)
        ax.set_title(f"{typ}（n={len(g)}）", loc="left", fontsize=9, color=INK, pad=2)
        ax.grid(axis="y", color=GRID, lw=0.7)
        ax.grid(axis="x", visible=False)
        ax.tick_params(colors=GRAY, labelsize=7.5)
        ax.spines["left"].set_color(GRID)
        ax.spines["bottom"].set_color(GRID)
        med = g["mc_change_yi"].median()
        ax.text(
            0.99, 0.90, f"中位 {med:+,.0f} 亿",
            transform=ax.transAxes, ha="right", va="top",
            fontsize=7, color=GRAY,
        )
        if len(g):
            row = g.loc[g["mc_change_yi"].abs().idxmax()]
            ax.annotate(
                f"{row['mc_change_yi']:+,.0f}",
                (row["date"], row["mc_change_yi"]),
                textcoords="offset points",
                xytext=(0, 8 if row["mc_change_yi"] >= 0 else -12),
                ha="center",
                fontsize=7,
                color=BLUE if row["mc_change_yi"] >= 0 else RED,
            )
    axes[-1].set_ylim(-760, 650)
    axes[-1].set_xlim(pd.Timestamp("2022-01-01"), pd.Timestamp("2026-12-31"))
    axes[-1].xaxis.set_major_locator(mdates.YearLocator())
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    axes[-1].set_xlabel("事件公告日", fontsize=8, color=GRAY)
    fig.suptitle("事件日市值变化（亿元）", fontsize=11, color=INK, x=0.02, ha="left")
    fig.text(
        0.02, 0.005,
        "市值=A股价×A股等价总股本；蓝=市值增加，红=市值减少。四个面板共用 y 轴。",
        fontsize=6.5, color=GRAY,
    )
    return _save(fig, out_dir / "11_event_market_cap.png")


def chart_eps_price_quadrant(hist: dict[str, Any], out_dir: Path) -> str:
    """EPS revision vs price reaction, bubble = |event-day market-cap change|."""
    events = hist["events"].copy()
    events = events[
        events["type"].isin(["财报", "指引"])
        & (~events["mechanical"].astype(bool))
    ].copy()
    events["date"] = pd.to_datetime(events["date"])
    max_abs = max(float(events["mc_change_yi"].abs().max()), 1.0)
    sizes = 40 + 260 * (events["mc_change_yi"].abs() / max_abs) ** 0.7
    colors = [BLUE if t == "财报" else ORANGE for t in events["type"]]
    fig, ax = plt.subplots(figsize=(7.0, 4.8))
    ax.axhline(0, color="#c2c2c2", lw=0.9)
    ax.axvline(0, color="#c2c2c2", lw=0.9)
    ax.scatter(
        events["eps_revision"] * 100,
        events["price_1d"] * 100,
        s=sizes,
        c=colors,
        alpha=0.75,
        edgecolors="white",
        linewidths=1.0,
        zorder=3,
    )
    # Selective labels: the six largest market-cap moves.
    label_rows = events.loc[events["mc_change_yi"].abs().nlargest(6).index]
    for _, row in label_rows.iterrows():
        ax.annotate(
            _period_label(str(row.get("period") or row["title"])),
            (row["eps_revision"] * 100, row["price_1d"] * 100),
            textcoords="offset points",
            xytext=(0, 11),
            ha="center",
            fontsize=7,
            color=INK,
        )
    ax.set_xlabel("EPS 修正（%，TTM 归母净利）", fontsize=8, color=GRAY)
    ax.set_ylabel("价格反应（1 日，%）", fontsize=8, color=GRAY)
    ax.set_title("EPS 修正 × 价格反应：市值变化来自盈利还是估值？", loc="left", fontsize=10, color=INK)
    ax.grid(color=GRID, lw=0.7)
    ax.tick_params(colors=GRAY, labelsize=8)
    ax.spines["left"].set_color(GRID)
    ax.spines["bottom"].set_color(GRID)
    xmin, xmax = ax.get_xlim()
    ymin, ymax = ax.get_ylim()
    ax.text(xmax * 0.96, ymax * 0.92, "上修 + 上涨", ha="right", va="top", fontsize=7, color=GRAY)
    ax.text(xmin * 0.96, ymax * 0.92, "上修 + 下跌\n（估值压缩）", ha="left", va="top", fontsize=7, color=GRAY)
    ax.text(xmax * 0.96, ymin * 0.92, "下修 + 上涨\n（估值扩张）", ha="right", va="bottom", fontsize=7, color=GRAY)
    ax.text(xmin * 0.96, ymin * 0.92, "下修 + 下跌\n（双杀）", ha="left", va="bottom", fontsize=7, color=GRAY)
    ax.scatter([], [], s=70, c=BLUE, label="财报", alpha=0.75)
    ax.scatter([], [], s=70, c=ORANGE, label="指引", alpha=0.75)
    ax.legend(fontsize=7, frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.18), ncol=3)
    fig.text(
        0.02, 0.005,
        "气泡大小=|事件日市值变化|；横轴为 TTM 归母净利修正，纵轴为 1 日价格反应。",
        fontsize=6.5, color=GRAY,
    )
    return _save(fig, out_dir / "12_eps_price_quadrant.png")


def chart_manufacturing_volume_inventory(man: dict[str, Any], out_dir: Path) -> str:
    """Production/sales, inventory and inventory days from official data."""
    vol = man["volumes"]
    inv = man["inventory"]
    volume_rows = vol[vol["period"].isin(["2022", "2023", "2024", "2025", "2026年1-10月"])]
    x = range(len(volume_rows))
    fig, axes = plt.subplots(3, 1, figsize=(7.4, 6.4))

    ax = axes[0]
    ax.bar([i - 0.19 for i in x], volume_rows["production_wan"], width=0.36, color=BLUE, label="产量")
    ax.bar([i + 0.19 for i in x], volume_rows["sales_wan"], width=0.36, color=ORANGE, label="销量")
    ax.set_xticks(list(x)); ax.set_xticklabels(volume_rows["period"], fontsize=8)
    ax.set_ylabel("万辆", fontsize=8, color=GRAY)
    ax.set_title("产量与销量", loc="left", fontsize=9, color=INK)
    ax.legend(fontsize=7, frameon=False, ncol=2)

    x2 = range(len(inv))
    ax = axes[1]
    ax.bar([i - 0.19 for i in x2], inv["inventory_yi"], width=0.36, color=BLUE, label="存货")
    ax.bar([i + 0.19 for i in x2], inv["finished_goods_yi"], width=0.36, color=ORANGE, label="库存商品")
    ax.set_xticks(list(x2)); ax.set_xticklabels(inv["period"], fontsize=8)
    ax.set_ylabel("亿元", fontsize=8, color=GRAY)
    ax.set_title("存货与库存商品", loc="left", fontsize=9, color=INK)
    ax.legend(fontsize=7, frameon=False, ncol=2)

    ax = axes[2]
    ax.plot(x2, inv["dio"], color=BLUE, marker="o", lw=1.8, label="存货天数")
    ax.plot(x2, inv["fg_days"], color=ORANGE, marker="s", lw=1.6, label="成品天数")
    ax.set_xticks(list(x2)); ax.set_xticklabels(inv["period"], fontsize=8)
    ax.set_ylabel("天", fontsize=8, color=GRAY)
    ax.set_title("存货周转天数", loc="left", fontsize=9, color=INK)
    ax.legend(fontsize=7, frameon=False, ncol=2)

    for ax in axes:
        ax.grid(axis="y", color=GRID, lw=0.7)
        ax.grid(axis="x", visible=False)
        ax.tick_params(colors=GRAY, labelsize=7.5)
        ax.spines["left"].set_color(GRID)
        ax.spines["bottom"].set_color(GRID)
    fig.suptitle("制造业运营：产量、销量与存货", fontsize=11, color=INK, x=0.02, ha="left")
    fig.text(
        0.02, 0.005,
        "数据来源：月度产销快报、年报/季报及存货附注。销量为批发口径；产能利用率因产能口径不可靠未计算。",
        fontsize=6.5, color=GRAY,
    )
    return _save(fig, out_dir / "13_manufacturing_volume_inventory.png")


def chart_manufacturing_margin_capex_roe(man: dict[str, Any], out_dir: Path) -> str:
    """Segment margin, capex/FCF and ROE/ROIC small multiples."""
    seg = man["segments"]
    capex = man["capex"]
    roe = man["roe"]
    seg_rows = seg[seg["period"].isin(["2022", "2023", "2024", "2025", "2026H1"])].copy()
    x = range(len(seg_rows))
    fig, axes = plt.subplots(3, 1, figsize=(7.4, 6.4))

    ax = axes[0]
    ax.plot(x, seg_rows["auto_gm"] * 100, color=BLUE, marker="o", lw=1.8, label="汽车分部")
    ax.plot(x, seg_rows["electronics_gm"] * 100, color=ORANGE, marker="s", lw=1.6, label="电子分部")
    ax.plot(x, seg_rows["consolidated_gm"] * 100, color=GRAY, marker="^", lw=1.4, label="合并")
    ax.set_xticks(list(x)); ax.set_xticklabels(seg_rows["period"], fontsize=8)
    ax.set_ylabel("%", fontsize=8, color=GRAY)
    ax.set_title("毛利率", loc="left", fontsize=9, color=INK)
    ax.legend(fontsize=7, frameon=False, ncol=3)

    x2 = range(len(capex))
    ax = axes[1]
    ax.bar([i - 0.19 for i in x2], capex["capex_yi"], width=0.36, color=BLUE, label="资本开支")
    ax.bar([i + 0.19 for i in x2], capex["fcf_yi"], width=0.36, color=ORANGE, label="自由现金流")
    ax.axhline(0, color="#c2c2c2", lw=0.8)
    ax.set_xticks(list(x2)); ax.set_xticklabels(capex["period"], fontsize=8)
    ax.set_ylabel("亿元", fontsize=8, color=GRAY)
    ax.set_title("资本开支与自由现金流", loc="left", fontsize=9, color=INK)
    ax.legend(fontsize=7, frameon=False, ncol=2)

    x3 = range(len(roe))
    ax = axes[2]
    ax.plot(x3, roe["roe"] * 100, color=BLUE, marker="o", lw=1.8, label="ROE")
    ax.plot(x3, roe["roic_ex_cash"] * 100, color=ORANGE, marker="s", lw=1.6, label="ROIC（不含净现金）")
    ax.set_xticks(list(x3)); ax.set_xticklabels(roe["period"], fontsize=8)
    ax.set_ylabel("%", fontsize=8, color=GRAY)
    ax.set_title("ROE 与 ROIC", loc="left", fontsize=9, color=INK)
    ax.legend(fontsize=7, frameon=False, ncol=2)

    for ax in axes:
        ax.grid(axis="y", color=GRID, lw=0.7)
        ax.grid(axis="x", visible=False)
        ax.tick_params(colors=GRAY, labelsize=7.5)
        ax.spines["left"].set_color(GRID)
        ax.spines["bottom"].set_color(GRID)
    fig.suptitle("制造业运营：分部毛利、资本开支与回报", fontsize=11, color=INK, x=0.02, ha="left")
    fig.text(
        0.02, 0.005,
        "数据来源：分部附注、现金流量表、历史指标。2026Q1-3 为 9 个月数据；ROE/ROIC 为年化口径。",
        fontsize=6.5, color=GRAY,
    )
    return _save(fig, out_dir / "14_manufacturing_margin_capex_roe.png")


def chart_valuation_history(hist: dict[str, Any], out_dir: Path) -> str:
    """Three aligned panels: market cap, P/E and P/B; never a dual-axis chart."""
    import matplotlib.dates as mdates

    semi = hist["semi"].copy()
    x = pd.to_datetime(semi["date"])
    fig, axes = plt.subplots(3, 1, figsize=(7.4, 6.4), sharex=True)
    panels = (
        ("market_cap_yi", "市值（亿元）", False),
        ("pe", "P/E（x）", True),
        ("pb", "P/B（x）", True),
    )
    for ax, (col, ylabel, is_multiple) in zip(axes, panels):
        y = semi[col].astype(float)
        ax.plot(x, y, color=BLUE, lw=2.0, marker="o", ms=4.5, zorder=3)
        ax.fill_between(x, y, y.min() * 0.94, color=BLUE, alpha=0.06, zorder=1)
        if is_multiple:
            ax.axhline(y.median(), color=GRAY, lw=0.8, ls=(0, (4, 3)), zorder=2)
            ax.text(
                0.01, 0.06, f"中位数 {y.median():.1f}x",
                transform=ax.transAxes, fontsize=7.5, color=GRAY, va="bottom",
            )
        ax.set_ylabel(ylabel, fontsize=8, color=GRAY)
        ax.set_ylim(y.min() * 0.90, y.max() * 1.14)
        ax.grid(axis="y", color=GRID, lw=0.7)
        ax.grid(axis="x", visible=False)
        ax.spines["left"].set_color(GRID)
        ax.spines["bottom"].set_color(GRID)
        ax.tick_params(colors=GRAY, labelsize=8)
        if is_multiple:
            points = [(x.iloc[0], y.iloc[0]), (x.iloc[-1], y.iloc[-1])]
            imin = int(y.idxmin())
            if imin not in (0, len(y) - 1):
                points.append((x.iloc[imin], y.iloc[imin]))
        else:
            points = [(x.iloc[0], y.iloc[0]), (x.iloc[-1], y.iloc[-1])]
            imax = int(y.idxmax())
            if imax not in (0, len(y) - 1):
                points.append((x.iloc[imax], y.iloc[imax]))
        for xi, yi in points:
            label = f"{yi:.1f}x" if is_multiple else f"{yi:,.0f}"
            ax.annotate(
                label, (xi, yi), textcoords="offset points", xytext=(0, 8),
                ha="center", fontsize=7.5, color=INK,
            )
    axes[-1].xaxis.set_major_locator(mdates.MonthLocator(bymonth=[6, 12]))
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
    axes[-1].set_xlabel("半年度期末（2026H2 为 2026-12-01）", fontsize=8, color=GRAY)
    fig.suptitle("比亚迪 A 股：半年度市值、P/E 与 P/B（期末财务口径）", fontsize=11, color=INK, x=0.02, ha="left")
    fig.text(
        0.02,
        -0.02,
        "市值=A股价×A股等价总股本；P/E=市值÷TTM归母净利；P/B=市值÷归母权益。",
        fontsize=6.5,
        color=GRAY,
    )
    return _save(fig, out_dir / "09_valuation_history.png")

def chart_event_jumps(hist: dict[str, Any], out_dir: Path) -> str:
    """Small multiples by event type; sign encoded by position and color."""
    import matplotlib.dates as mdates

    events = hist["events"].copy()
    events = events[~events["mechanical"].astype(bool)].copy()
    events["date"] = pd.to_datetime(events["date"])
    types = ["财报", "指引", "政策", "利率"]
    fig, axes = plt.subplots(4, 1, figsize=(7.4, 6.4), sharex=True, sharey=True)
    for ax, typ in zip(axes, types):
        g = events[events["type"] == typ].sort_values("date")
        colors = [BLUE if v >= 0 else RED for v in g["pe_jump_1d"]]
        ax.bar(g["date"], g["pe_jump_1d"] * 100, width=12, color=colors, linewidth=0)
        ax.axhline(0, color="#c2c2c2", lw=0.8)
        ax.set_title(f"{typ}（n={len(g)}）", loc="left", fontsize=9, color=INK, pad=2)
        ax.grid(axis="y", color=GRID, lw=0.7)
        ax.grid(axis="x", visible=False)
        ax.tick_params(colors=GRAY, labelsize=7.5)
        ax.spines["left"].set_color(GRID)
        ax.spines["bottom"].set_color(GRID)
        med = g["pe_jump_1d"].median() * 100
        ax.text(
            0.99,
            0.92,
            f"中位 {med:+.1f}%",
            transform=ax.transAxes,
            ha="right",
            va="top",
            fontsize=7,
            color=GRAY,
        )
        if typ == "财报":
            row = g.nsmallest(1, "pe_jump_1d").iloc[0]
            ax.annotate(
                f"{row['pe_jump_1d']*100:+.0f}%",
                (row["date"], row["pe_jump_1d"] * 100),
                textcoords="offset points",
                xytext=(0, -11),
                ha="center",
                fontsize=7,
                color=RED,
            )
    axes[-1].set_ylim(-55, 25)
    axes[-1].set_xlim(pd.Timestamp("2022-01-01"), pd.Timestamp("2026-12-31"))
    axes[-1].xaxis.set_major_locator(mdates.YearLocator())
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    axes[-1].set_xlabel("事件公告日", fontsize=8, color=GRAY)
    fig.suptitle("事件落地后 1 个交易日 P/E 跳变（%）", fontsize=11, color=INK, x=0.02, ha="left")
    fig.text(
        0.02,
        0.005,
        "蓝=倍数上修，红=倍数下修。财报/指引的 P/E 跳变同时包含 EPS 修正与价格反应；政策/利率只含价格反应。y 轴统一。",
        fontsize=6.5,
        color=GRAY,
    )
    return _save(fig, out_dir / "10_event_jumps.png")


def build_all_charts(ds: CompanyData, out_dir: Path) -> dict[str, str]:
    setup_fonts()
    return {
        "revenue_margin": chart_revenue_margin(ds, out_dir),
        "segment_mix": chart_segment_mix(ds, out_dir),
        "monthly_sales": chart_monthly_sales(ds, out_dir),
        "unit_economics": chart_unit_economics(ds, out_dir),
        "working_capital": chart_working_capital(ds, out_dir),
        "cash_flow": chart_cash_flow(ds, out_dir),
        "net_debt": chart_net_debt(ds, out_dir),
        "forecast": chart_forecast(ds, out_dir),
    }
