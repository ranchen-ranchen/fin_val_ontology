"""Compare monthly-sales, earnings and guidance event replays."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from finval.paths import OUTPUT_DIR
from finval.replay.fundamental_runner import run_fundamental_replay
from finval.replay.runner import run_mvp_replay
from finval.serialization import to_jsonable


def _fmt_pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:+.1%}"


def _fmt_num(value: float | None, digits: int = 2) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def run_mvp_comparison(
    code: str = "002594",
    *,
    monthly_start: str = "2025-02",
    monthly_end: str = "2026-10",
    fundamental_start: str = "2022-01",
    fundamental_end: str = "2026-10",
    out: str | Path | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Run the three event types and write a comparison report."""
    root = Path(out) if out else OUTPUT_DIR / code / "mvp"
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    run_dir = root / f"{stamp}_comparison"
    run_dir.mkdir(parents=True, exist_ok=True)

    monthly = run_mvp_replay(
        code,
        start=monthly_start,
        end=monthly_end,
        out=run_dir,
        **kwargs,
    )
    earnings = run_fundamental_replay(
        code,
        "earnings",
        start=fundamental_start,
        end=fundamental_end,
        out=run_dir,
        **kwargs,
    )
    guidance = run_fundamental_replay(
        code,
        "guidance",
        start=fundamental_start,
        end=fundamental_end,
        out=run_dir,
        **kwargs,
    )

    rows = [
        {
            "event type": "monthly sales",
            "window": f"{monthly_start}..{monthly_end}",
            "summary": monthly["summary"],
        },
        {
            "event type": "earnings",
            "window": f"{fundamental_start}..{fundamental_end}",
            "summary": earnings["summary"],
        },
        {
            "event type": "guidance",
            "window": f"{fundamental_start}..{fundamental_end}",
            "summary": guidance["summary"],
        },
    ]

    lines = [
        "# BYD Event-Type Comparison",
        "",
        f"- Run: `{run_dir.name}`",
        "- Monthly sales: high-frequency, naive seasonal expectation.",
        "- Earnings: quarterly report; expectation anchored to management guidance when available, otherwise a trend range.",
        "- Guidance: 业绩预告; the guidance midpoint is compared with the trend range.",
        "- Windows differ because monthly bulletins start in 2024-11 while earnings/guidance cover 2022-2026.",
        "",
        "## Metrics",
        "",
        "| Event type | Window | Events | Signals | Trades | Hit rate | Avg trade | Total return | Benchmark | Exposure | Avg abs surprise | Avg abs abnormal | Sign match |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        metrics = row["summary"]["metrics"]
        lines.append(
            f"| {row['event type']} | {row['window']} | {metrics['events']} | "
            f"{metrics['signals']} | {metrics['trades']} | "
            f"{_fmt_pct(metrics['hit_rate'])} | "
            f"{_fmt_pct(metrics['avg_trade_return'])} | "
            f"{_fmt_pct(metrics['total_return'])} | "
            f"{_fmt_pct(metrics['benchmark_return'])} | "
            f"{_fmt_pct(metrics['exposure'])} | "
            f"{_fmt_pct(metrics['avg_abs_surprise'])} | "
            f"{_fmt_pct(metrics['avg_abs_abnormal'])} | "
            f"{_fmt_pct(metrics['sign_match_rate'])} |"
        )
    lines.extend(["", "## Assessment mixes", ""])
    for row in rows:
        counts = row["summary"]["assessment_counts"]
        mix = ", ".join(f"{key} {value}" for key, value in sorted(counts.items()))
        lines.append(f"- **{row['event type']}**: {mix}.")
    lines.extend(["", "## Key findings", ""])
    monthly_metrics = monthly["summary"]["metrics"]
    earnings_metrics = earnings["summary"]["metrics"]
    guidance_metrics = guidance["summary"]["metrics"]
    lines.append(
        f"- Monthly sales produce {monthly_metrics['events']} events and "
        f"{monthly_metrics['signals']} signals; earnings produce "
        f"{earnings_metrics['events']} events and {earnings_metrics['signals']} "
        f"signals; guidance produces {guidance_metrics['events']} events and "
        f"{guidance_metrics['signals']} signals."
    )
    lines.append(
        "- Monthly events are high-frequency but noisy; earnings/guidance are "
        "sparse and often lack a consensus anchor, so many are classified as "
        "ambiguous or low-confidence."
    )
    lines.append(
        "- The comparison is descriptive: the windows differ, and the paper "
        "trades are not a validated strategy."
    )
    if earnings_metrics["trades"] == 0:
        lines.append(
            "- No earnings trade was triggered: either the surprise was small "
            "relative to guidance, or the trend range was too wide to trust."
        )
    if guidance_metrics["trades"] == 0:
        lines.append(
            "- No guidance trade was triggered: the guidance midpoint mostly "
            "fell inside the trend range or the trend anchor was missing."
        )
    lines.extend(
        [
            "",
            "## Outputs",
            "",
            f"- Monthly: `{Path(monthly['run_dir']).name}`",
            f"- Earnings: `{Path(earnings['run_dir']).name}`",
            f"- Guidance: `{Path(guidance['run_dir']).name}`",
            "",
            f"Root: `{run_dir}`",
        ]
    )
    (run_dir / "COMPARISON.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    payload = {
        "run_dir": str(run_dir),
        "rows": [
            {
                "event_type": row["event type"],
                "window": row["window"],
                "summary": row["summary"],
                "run_dir": (
                    monthly["run_dir"]
                    if row["event type"] == "monthly sales"
                    else earnings["run_dir"]
                    if row["event type"] == "earnings"
                    else guidance["run_dir"]
                ),
            }
            for row in rows
        ],
    }
    (run_dir / "comparison.json").write_text(
        json.dumps(to_jsonable(payload), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return payload
