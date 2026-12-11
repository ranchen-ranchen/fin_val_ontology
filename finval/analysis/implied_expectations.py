"""Conditional market-implied expectations from the current market cap.

The market cap is one equation with many unknowns.  This module does not try
to recover a unique consensus; it reports the conditional expectations that
are consistent with the current A/H prices under explicit assumptions:

- implied 2030 net profit and EPS at an exit P/E grid;
- implied sustainable ROE / cost-of-equity combinations;
- two-scenario bear/base/bull weights;
- reverse-DCF implied FCF scale, WACC and terminal growth;
- one-driver volume / gross-margin equivalents.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import pandas as pd

from finval.analysis.historical import metrics_table
from finval.analysis.valuation import build_valuation
from finval.model.forecast import forecast_scenario, forecast_tables, sensitivity_grid
from finval.normalize.dataset import load_dataset

DEFAULT_EXIT_MULTIPLES = (10.0, 12.0, 15.0, 18.0)
DEFAULT_COES = (0.09, 0.10, 0.11)
DEFAULT_G = 0.03
DEFAULT_WACC = 0.10
DEFAULT_TERMINAL_G = 0.03
BASE_PERIOD = "9M_2026"
FCF_PERIODS = ("FY2027E", "FY2028E", "FY2029E", "FY2030E")
SCENARIO_LABELS = {"bear": "悲观", "base": "基准", "bull": "乐观"}


def _yi(value_kyuan: float) -> float:
    """Convert RMB thousand to RMB 100 million."""
    return float(value_kyuan) / 1e5


def _discount_fcf(fcf: Sequence[float], wacc: float, terminal_g: float) -> float:
    """Enterprise value from an explicit FCF path plus a Gordon terminal value."""
    if wacc <= terminal_g:
        raise ValueError("wacc must exceed terminal growth")
    if not fcf:
        raise ValueError("fcf path must not be empty")
    pv = sum(cf / (1.0 + wacc) ** (i + 1) for i, cf in enumerate(fcf))
    terminal = fcf[-1] * (1.0 + terminal_g) / (wacc - terminal_g)
    return pv + terminal / (1.0 + wacc) ** len(fcf)


def _solve(
    fn: Callable[[float], float],
    target: float,
    lo: float,
    hi: float,
    *,
    increasing: bool,
    iterations: int = 100,
) -> float:
    """Bisection solver for monotone functions (no scipy dependency)."""
    for _ in range(iterations):
        mid = (lo + hi) / 2.0
        value = fn(mid)
        if (value < target) == increasing:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def _scenario_weights(
    price: float, bear: float, base: float, bull: float
) -> dict[str, Any]:
    """Two-scenario weights bracketing ``price``; the third scenario is zero."""
    if base <= price <= bull and bull > base:
        weight = (price - base) / (bull - base)
        return {"bear": 0.0, "base": 1.0 - weight, "bull": weight, "outside_range": False}
    if bear <= price < base and base > bear:
        weight = (base - price) / (base - bear)
        return {"bear": weight, "base": 1.0 - weight, "bull": 0.0, "outside_range": False}
    if price > bull:
        return {"bear": 0.0, "base": 0.0, "bull": 1.0, "outside_range": True}
    return {"bear": 1.0, "base": 0.0, "bull": 0.0, "outside_range": True}


def build_implied_expectations(
    code: str = "002594",
    *,
    exit_multiples: Sequence[float] = DEFAULT_EXIT_MULTIPLES,
    coes: Sequence[float] = DEFAULT_COES,
    perpetual_growth: float = DEFAULT_G,
    wacc: float = DEFAULT_WACC,
    terminal_growth: float = DEFAULT_TERMINAL_G,
) -> dict[str, Any]:
    """Return the conditional expectations embedded in current A/H prices.

    All monetary values are RMB 100 million (亿元); per-share values are RMB.
    The result is deliberately a set of *conditional* bundles, not a single
    consensus: each exit multiple / cost of equity produces a different
    implied expectation.
    """
    valuation = build_valuation(code)
    multiples = valuation["multiples"].set_index("口径")
    scenarios = valuation["scenarios"]
    terminal = scenarios[scenarios["期间"] == "FY2030E"].set_index("情景")
    missing = set(SCENARIO_LABELS.values()) - set(terminal.index)
    if missing:
        raise ValueError(f"valuation scenarios missing: {sorted(missing)}")

    scenario_numbers = {
        key: {
            "np_yi": float(terminal.loc[label, "归母净利（亿元）"]),
            "eps": float(terminal.loc[label, "EPS（元）"]),
        }
        for key, label in SCENARIO_LABELS.items()
    }
    base_np = scenario_numbers["base"]["np_yi"]
    base_eps = scenario_numbers["base"]["eps"]
    bear_eps = scenario_numbers["bear"]["eps"]
    bull_eps = scenario_numbers["bull"]["eps"]

    ds = load_dataset(code)
    tables = forecast_tables(forecast_scenario(ds, "base"), ds)
    balance = tables["bs"].set_index("period")
    parent_equity_2030 = _yi(balance.loc["FY2030E", "parent_equity"])
    base_roe = base_np / parent_equity_2030 if parent_equity_2030 else None
    scenario_numbers["base"]["roe"] = base_roe

    metrics = metrics_table(ds).set_index("period")
    net_debt = _yi(metrics.loc[BASE_PERIOD, "net_debt"])
    parent_equity_now = _yi(ds.value_or_zero(BASE_PERIOD, "bs", "parent_equity_total"))
    total_equity_now = _yi(ds.value_or_zero(BASE_PERIOD, "bs", "total_equity"))
    minority = total_equity_now - parent_equity_now

    cf = tables["cf"].set_index("period")
    fcf_rows = [
        {"period": period, "fcf_yi": _yi(cf.loc[period, "free_cash_flow"])}
        for period in FCF_PERIODS
    ]
    fcf_path = [row["fcf_yi"] for row in fcf_rows]
    base_ev = _discount_fcf(fcf_path, wacc, terminal_growth)

    sensitivity = sensitivity_grid(ds).set_index(["volume_delta", "gm_delta"])
    base_sens_np = _yi(sensitivity.loc[(0.0, 0.0), "net_profit_parent_2030"])
    vol_np = _yi(sensitivity.loc[(0.04, 0.0), "net_profit_parent_2030"])
    gm_np = _yi(sensitivity.loc[(0.0, 0.02), "net_profit_parent_2030"])
    np_per_volume = (vol_np - base_sens_np) / 0.04
    np_per_gm = (gm_np - base_sens_np) / 0.02

    markets: dict[str, Any] = {}
    for label, row in multiples.iterrows():
        price = float(row["价格（元/股）"])
        market_cap = float(row["市值（亿元）"])
        pb = float(row["P/B（2026Q3）"])
        ev = market_cap + net_debt + minority

        implied_profit = []
        scenario_mix = []
        driver_equivalents = []
        for multiple in exit_multiples:
            implied_np = market_cap / multiple
            implied_eps = price / multiple
            implied_profit.append(
                {
                    "exit_pe": multiple,
                    "implied_np_yi": implied_np,
                    "implied_eps": implied_eps,
                    "vs_base_np": implied_np / base_np - 1.0,
                    "vs_bear_np": implied_np / scenario_numbers["bear"]["np_yi"] - 1.0,
                    "vs_bull_np": implied_np / scenario_numbers["bull"]["np_yi"] - 1.0,
                }
            )
            mix = _scenario_weights(
                price,
                bear_eps * multiple,
                base_eps * multiple,
                bull_eps * multiple,
            )
            mix["exit_pe"] = multiple
            scenario_mix.append(mix)
            driver_equivalents.append(
                {
                    "exit_pe": multiple,
                    "implied_np_yi": implied_np,
                    "volume_delta": (
                        (implied_np - base_sens_np) / np_per_volume
                        if np_per_volume
                        else None
                    ),
                    "gm_delta_pp": (
                        (implied_np - base_sens_np) / np_per_gm * 100.0
                        if np_per_gm
                        else None
                    ),
                }
            )

        implied_roe = {
            f"coe_{int(round(coe * 100))}": perpetual_growth
            + pb * (coe - perpetual_growth)
            for coe in coes
        }
        coe_at_base_roe = (
            perpetual_growth + (base_roe - perpetual_growth) / pb
            if base_roe is not None
            else None
        )

        fcf_scale = _solve(
            lambda scale: _discount_fcf(
                [cash * scale for cash in fcf_path], wacc, terminal_growth
            ),
            ev,
            0.01,
            20.0,
            increasing=True,
        )
        implied_wacc = _solve(
            lambda rate: _discount_fcf(fcf_path, rate, terminal_growth),
            ev,
            terminal_growth + 1e-4,
            0.50,
            increasing=False,
        )
        implied_terminal_growth = _solve(
            lambda growth: _discount_fcf(fcf_path, wacc, growth),
            ev,
            0.0,
            min(0.095, wacc - 0.005),
            increasing=True,
        )

        markets[label] = {
            "price": price,
            "market_cap_yi": market_cap,
            "pe_ttm": float(row["P/E TTM"]) if pd.notna(row["P/E TTM"]) else None,
            "pb": pb,
            "ev_yi": ev,
            "implied_profit": implied_profit,
            "scenario_mix": scenario_mix,
            "implied_roe": implied_roe,
            "implied_coe_at_base_roe": coe_at_base_roe,
            "reverse_dcf": {
                "base_ev_yi": base_ev,
                "fcf_scale": fcf_scale,
                "implied_2030_fcf_yi": fcf_path[-1] * fcf_scale,
                "implied_wacc": implied_wacc,
                "implied_terminal_growth": implied_terminal_growth,
            },
            "driver_equivalents": driver_equivalents,
        }

    return {
        "company": code,
        "base_period": BASE_PERIOD,
        "assumptions": {
            "exit_multiples": list(exit_multiples),
            "coes": list(coes),
            "perpetual_growth": perpetual_growth,
            "wacc": wacc,
            "terminal_growth": terminal_growth,
        },
        "scenarios": scenario_numbers,
        "fcf_path": fcf_rows,
        "markets": markets,
    }


def format_implied_expectations(result: dict[str, Any]) -> str:
    """Human-readable rendering of :func:`build_implied_expectations`."""
    scenario = result["scenarios"]
    lines = [
        f"{result['company']}: conditional market-implied expectations",
        (
            f"2030E scenarios (NP yi / EPS): "
            f"bear {scenario['bear']['np_yi']:.1f} / {scenario['bear']['eps']:.2f}; "
            f"base {scenario['base']['np_yi']:.1f} / {scenario['base']['eps']:.2f}; "
            f"bull {scenario['bull']['np_yi']:.1f} / {scenario['bull']['eps']:.2f}"
        ),
    ]
    for label, market in result["markets"].items():
        pe_ttm = f"{market['pe_ttm']:.1f}x" if market["pe_ttm"] is not None else "n/a"
        lines.append(
            f"\n[{label}] price {market['price']:.2f}  mcap {market['market_cap_yi']:.1f}yi  "
            f"P/E TTM {pe_ttm}  P/B {market['pb']:.2f}x  EV {market['ev_yi']:.1f}yi"
        )
        lines.append("  implied 2030 NP at exit P/E:")
        for row in market["implied_profit"]:
            lines.append(
                f"    {row['exit_pe']:.0f}x -> {row['implied_np_yi']:.1f}yi  "
                f"({row['vs_base_np']:+.1%} vs base)"
            )
        lines.append("  two-scenario mix:")
        for row in market["scenario_mix"]:
            flag = " [outside range]" if row["outside_range"] else ""
            lines.append(
                f"    {row['exit_pe']:.0f}x -> bear {row['bear']:.0%}, "
                f"base {row['base']:.0%}, bull {row['bull']:.0%}{flag}"
            )
        lines.append("  implied ROE at COE (g = "
                     f"{result['assumptions']['perpetual_growth']:.0%}):")
        for key, value in market["implied_roe"].items():
            lines.append(f"    {key}: {value:.1%}")
        if market["implied_coe_at_base_roe"] is not None:
            lines.append(
                f"  implied COE at base 2030 ROE: "
                f"{market['implied_coe_at_base_roe']:.1%}"
            )
        dcf = market["reverse_dcf"]
        lines.append(
            "  reverse DCF: "
            f"FCF scale {dcf['fcf_scale']:.2f}x, "
            f"2030 FCF {dcf['implied_2030_fcf_yi']:.1f}yi, "
            f"WACC {dcf['implied_wacc']:.1%}, "
            f"g {dcf['implied_terminal_growth']:.1%}"
        )
        lines.append("  volume / gross-margin equivalents:")
        for row in market["driver_equivalents"]:
            volume = row["volume_delta"]
            gm = row["gm_delta_pp"]
            if volume is None or gm is None:
                continue
            lines.append(
                f"    {row['exit_pe']:.0f}x -> volume {volume:+.1%} or "
                f"gross margin {gm:+.1f}pp"
            )
    return "\n".join(lines)
