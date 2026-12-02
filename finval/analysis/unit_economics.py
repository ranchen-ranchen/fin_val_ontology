"""Unit-economics model: per-vehicle, per-segment and consolidated lenses."""
from __future__ import annotations

from typing import Any

import pandas as pd

from finval.normalize.dataset import CompanyData

UNIT_PERIODS = [
    "FY2022",
    "FY2023",
    "FY2024",
    "FY2025",
    "H1_2025",
    "H1_2026",
    "Q3_2025",
    "Q3_2026",
]


def _f(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) else None


def _period_segment(ds: CompanyData, period: str) -> dict[str, Any]:
    if period in {"Q3_2025", "Q3_2026"}:
        # Q3 segment data is not disclosed.  Use the H1 segment margin as a
        # labelled estimate and scale revenue by Q3 total revenue.
        h1 = "H1_2025" if period == "Q3_2025" else "H1_2026"
        seg = ds.segment(h1)
        sm = ds.segment_margins(h1)
        total_rev = _q3_total(ds, period)
        h1_total = ds.value_or_zero(h1, "is", "revenue")
        auto_share = (
            (seg.get("auto") or {}).get("revenue", 0) / h1_total if h1_total else 0.0
        )
        auto_rev = total_rev * auto_share if total_rev else None
        auto_gm = (sm.get("auto") or {}).get("gross_margin")
        auto_cost = auto_rev * (1 - auto_gm) if (auto_rev is not None and auto_gm is not None) else None
        auto_gp = auto_rev - auto_cost if (auto_rev is not None and auto_cost is not None) else None
        return {
            "auto_revenue": auto_rev,
            "auto_cost": auto_cost,
            "auto_gp": auto_gp,
            "auto_gm": auto_gm,
            "auto_pbt": None,
            "auto_tax": None,
            "auto_da": None,
            "auto_capex": None,
            "auto_assets": None,
            "auto_liabilities": None,
            "estimated": True,
        }
    seg = ds.segment(period)
    sm = ds.segment_margins(period)
    auto = seg.get("auto", {})
    auto_rev = _f(auto.get("revenue"))
    auto_cost = _f((sm.get("auto") or {}).get("cost"))
    auto_gm = _f((sm.get("auto") or {}).get("gross_margin"))
    if auto_cost is None and auto_rev is not None and auto_gm is not None:
        auto_cost = auto_rev * (1 - auto_gm)
    return {
        "auto_revenue": auto_rev,
        "auto_cost": auto_cost,
        "auto_gp": (auto_rev - auto_cost) if (auto_rev is not None and auto_cost is not None) else None,
        "auto_gm": auto_gm,
        "auto_pbt": _f(auto.get("pbt")),
        "auto_tax": _f(auto.get("tax")),
        "auto_da": _f(auto.get("da")),
        "auto_capex": _f(auto.get("capex")),
        "auto_assets": _f(auto.get("assets")),
        "auto_liabilities": _f(auto.get("liabilities")),
        "estimated": period in {"H1_2025"},
    }


def _q3_total(ds: CompanyData, period: str) -> float | None:
    if period == "Q3_2026":
        return ds.value_or_zero("9M_2026", "is", "revenue") - ds.value_or_zero(
            "H1_2026", "is", "revenue"
        )
    if period == "Q3_2025":
        return ds.value_or_zero("9M_2025", "is", "revenue") - ds.value_or_zero(
            "H1_2025", "is", "revenue"
        )
    return None


def _q3_net_profit_parent(ds: CompanyData, period: str) -> float | None:
    if period == "Q3_2026":
        return ds.value_or_zero("9M_2026", "is", "net_profit_parent") - ds.value_or_zero(
            "H1_2026", "is", "net_profit_parent"
        )
    if period == "Q3_2025":
        return ds.value_or_zero("9M_2025", "is", "net_profit_parent") - ds.value_or_zero(
            "H1_2025", "is", "net_profit_parent"
        )
    return None


def _vehicle_revenue(ds: CompanyData, period: str, auto_revenue: float | None) -> tuple[float | None, bool]:
    """Actual annual vehicle-table revenue; estimated for interim periods."""
    if period.startswith("FY"):
        vr = ds.vehicle_revenue(period)
        if vr:
            total = sum((row.get("revenue") or 0) for row in vr.values())
            if total:
                return total, False
        # FY2022: no vehicle table; use the FY2023 vehicle/segment ratio.
        if period == "FY2022":
            ref = ds.vehicle_revenue("FY2023")
            ref_auto = (ds.segment("FY2023").get("auto") or {}).get("revenue")
            if ref and ref_auto:
                ratio = sum((r.get("revenue") or 0) for r in ref.values()) / ref_auto
                return (auto_revenue * ratio if auto_revenue is not None else None), True
    # Interim: use the FY2025 vehicle / auto-segment revenue ratio.
    ref = ds.vehicle_revenue("FY2025")
    ref_auto = (ds.segment("FY2025").get("auto") or {}).get("revenue")
    if ref and ref_auto and auto_revenue is not None:
        ratio = sum((r.get("revenue") or 0) for r in ref.values()) / ref_auto
        return auto_revenue * ratio, True
    return None, True


def unit_economics_table(ds: CompanyData) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for period in UNIT_PERIODS:
        if period in {"Q3_2025", "Q3_2026"}:
            volume = ds.volume_quarter(period)
        else:
            volume = ds.volume_for_period(period)
        seg = _period_segment(ds, period)
        auto_rev = seg["auto_revenue"]
        auto_gp = seg["auto_gp"]
        auto_pbt = seg["auto_pbt"]
        auto_tax = seg["auto_tax"]
        vehicle_rev, vehicle_est = _vehicle_revenue(ds, period, auto_rev)
        vehicle_gp = (
            vehicle_rev * seg["auto_gm"]
            if (vehicle_rev is not None and seg["auto_gm"] is not None)
            else None
        )
        auto_np = (
            auto_pbt - auto_tax
            if (auto_pbt is not None and auto_tax is not None)
            else None
        )
        if period in {"Q3_2025", "Q3_2026"}:
            total_rev = _q3_total(ds, period)
            net_parent = _q3_net_profit_parent(ds, period)
            cogs = None
            op = None
        else:
            total_rev = ds.value_or_zero(period, "is", "revenue")
            net_parent = ds.value_or_zero(period, "is", "net_profit_parent")
            cogs = ds.value_or_zero(period, "is", "cost_of_sales")
            op = ds.value_or_zero(period, "is", "operating_profit")

        def per(value: float | None, denom: float | None = volume) -> float | None:
            return value / denom if (value is not None and denom) else None

        rows.append(
            {
                "period": period,
                "volume": volume,
                "vehicle_revenue": vehicle_rev,
                "vehicle_revenue_estimated": vehicle_est,
                "auto_revenue": auto_rev,
                "auto_cost": seg["auto_cost"],
                "auto_gp": auto_gp,
                "auto_gm": seg["auto_gm"],
                "auto_pbt": auto_pbt,
                "auto_np": auto_np,
                "auto_capex": seg["auto_capex"],
                "auto_da": seg["auto_da"],
                "auto_assets": seg["auto_assets"],
                "auto_liabilities": seg["auto_liabilities"],
                "consolidated_revenue": total_rev,
                "consolidated_cogs": cogs,
                "consolidated_op": op,
                "consolidated_net_parent": net_parent,
                "estimated": seg["estimated"] or vehicle_est,
                "vehicle_asp": per(vehicle_rev),
                "vehicle_gp_per_vehicle": per(vehicle_gp),
                "auto_revenue_per_vehicle": per(auto_rev),
                "auto_cost_per_vehicle": per(seg["auto_cost"]),
                "auto_gp_per_vehicle": per(auto_gp),
                "auto_pbt_per_vehicle": per(auto_pbt),
                "auto_np_per_vehicle": per(auto_np),
                "auto_capex_per_vehicle": per(seg["auto_capex"]),
                "auto_da_per_vehicle": per(seg["auto_da"]),
                "auto_net_assets_per_vehicle": per(
                    (seg["auto_assets"] - seg["auto_liabilities"])
                    if (seg["auto_assets"] is not None and seg["auto_liabilities"] is not None)
                    else None
                ),
                "consolidated_revenue_per_vehicle": per(total_rev),
                "consolidated_gross_profit_per_vehicle": per(
                    (total_rev - cogs) if (total_rev is not None and cogs is not None) else None
                ),
                "consolidated_op_per_vehicle": per(op),
                "consolidated_net_profit_per_vehicle": per(net_parent),
            }
        )
    return pd.DataFrame(rows)


def revenue_bridge(
    ds: CompanyData, current: str, prior: str
) -> dict[str, Any]:
    """Volume vs price/mix decomposition of auto-segment revenue."""
    cur = unit_economics_table(ds)
    pri = unit_economics_table(ds)
    c = cur[cur["period"] == current].iloc[0]
    p = pri[pri["period"] == prior].iloc[0]
    if not all(
        x is not None
        for x in [
            c["volume"],
            p["volume"],
            c["auto_revenue"],
            p["auto_revenue"],
        ]
    ):
        return {}
    v1, v0 = c["volume"], p["volume"]
    r1, r0 = c["auto_revenue"], p["auto_revenue"]
    p1, p0 = r1 / v1, r0 / v0
    volume_effect = (v1 - v0) * p0
    price_mix_effect = v1 * (p1 - p0)
    gp1 = c["auto_gp"] / v1 if c["auto_gp"] is not None else None
    gp0 = p["auto_gp"] / v0 if p["auto_gp"] is not None else None
    gp_volume = (v1 - v0) * gp0 if gp0 is not None else None
    gp_margin = v1 * (gp1 - gp0) if (gp1 is not None and gp0 is not None) else None
    return {
        "current": current,
        "prior": prior,
        "volume_current": v1,
        "volume_prior": v0,
        "volume_change": v1 - v0,
        "volume_growth": v1 / v0 - 1,
        "revenue_per_vehicle_current": p1,
        "revenue_per_vehicle_prior": p0,
        "revenue_change": r1 - r0,
        "volume_effect": volume_effect,
        "price_mix_effect": price_mix_effect,
        "gp_per_vehicle_current": gp1,
        "gp_per_vehicle_prior": gp0,
        "gp_change": (r1 - r0) * 0,  # placeholder, replaced below
        "gp_volume_effect": gp_volume,
        "gp_margin_effect": gp_margin,
    }


def segment_bridge(ds: CompanyData, period: str) -> dict[str, Any]:
    seg = ds.segment(period)
    if not seg:
        return {}
    auto = seg.get("auto", {})
    elec = seg.get("electronics", {})
    unalloc = seg.get("unallocated", {})
    total = seg.get("total", {})
    return {
        "period": period,
        "auto_pbt": auto.get("pbt"),
        "electronics_pbt": elec.get("pbt"),
        "unallocated_pbt": unalloc.get("pbt"),
        "reported_total_pbt": total.get("pbt"),
        "consolidated_pbt": ds.value_or_zero(period, "is", "profit_before_tax"),
        "auto_revenue": auto.get("revenue"),
        "electronics_revenue": elec.get("revenue"),
        "auto_margin": (
            auto.get("pbt") / auto.get("revenue")
            if (auto.get("pbt") is not None and auto.get("revenue"))
            else None
        ),
        "electronics_margin": (
            elec.get("pbt") / elec.get("revenue")
            if (elec.get("pbt") is not None and elec.get("revenue"))
            else None
        ),
    }


def monthly_volume_table(ds: CompanyData, labels: tuple[str, ...] = ("新能源汽车",)) -> pd.DataFrame:
    df = ds.monthly[ds.monthly["label"].isin(labels)].copy()
    df = df.sort_values("period")
    df["export_share"] = df["export_units"] / df["sales_month"]
    df["yoy"] = df["sales_month"] / df["sales_prior_year_month"] - 1
    return df[
        [
            "period",
            "label",
            "sales_month",
            "sales_prior_year_month",
            "yoy",
            "sales_ytd",
            "sales_prior_year_ytd",
            "sales_ytd_yoy",
            "export_units",
            "export_share",
        ]
    ]


def plant_payback(
    ds: CompanyData,
    *,
    capacity: float = 200_000,
    utilization: float = 0.80,
    capex_per_unit: float | None = None,
    tax_rate: float = 0.15,
) -> dict[str, Any]:
    """Illustrative representative plant; disclosed capacity/utilization is absent."""
    period = "FY2025"
    seg = ds.segment(period)
    auto = seg.get("auto", {})
    if capex_per_unit is None:
        production = (ds.volume(period).get("合计") or {}).get("production")
        capex_per_unit = (
            auto.get("capex") / production
            if (auto.get("capex") and production)
            else None
        )
    if not capex_per_unit:
        return {}
    capex = capacity * capex_per_unit
    volume = capacity * utilization
    auto_gp = None
    sm = ds.segment_margins(period).get("auto") or {}
    if sm.get("revenue") is not None and sm.get("cost") is not None:
        auto_gp = sm["revenue"] - sm["cost"]
    auto_pbt = auto.get("pbt")
    auto_da = auto.get("da")
    total_volume = (ds.volume(period).get("合计") or {}).get("sales")
    gp_per_vehicle = auto_gp / total_volume if (auto_gp and total_volume) else None
    pbt_per_vehicle = auto_pbt / total_volume if (auto_pbt and total_volume) else None
    da_per_vehicle = auto_da / total_volume if (auto_da and total_volume) else None
    cash_profit_per_vehicle = (
        pbt_per_vehicle + da_per_vehicle
        if (pbt_per_vehicle is not None and da_per_vehicle is not None)
        else None
    )

    def payback(unit_profit: float | None) -> float | None:
        if not unit_profit or unit_profit <= 0:
            return None
        annual_after_tax = volume * unit_profit * (1 - tax_rate)
        return capex / annual_after_tax if annual_after_tax else None

    return {
        "capacity": capacity,
        "utilization": utilization,
        "capex_per_unit_capacity": capex_per_unit,
        "capex": capex,
        "volume": volume,
        "gp_per_vehicle": gp_per_vehicle,
        "pbt_per_vehicle": pbt_per_vehicle,
        "da_per_vehicle": da_per_vehicle,
        "cash_profit_per_vehicle": cash_profit_per_vehicle,
        "payback_gross_profit": payback(gp_per_vehicle),
        "payback_pbt": payback(pbt_per_vehicle),
        "payback_cash_profit": payback(cash_profit_per_vehicle),
    }


def payback_sensitivity(ds: CompanyData) -> pd.DataFrame:
    rows = []
    for util in (0.60, 0.80, 1.00):
        for scale in (0.8, 1.0, 1.2):
            base = plant_payback(ds, utilization=util)
            if not base:
                continue
            capex = base["capex"] * scale
            row = dict(base)
            row["capex_scale"] = scale
            row["capex"] = capex
            for key in ("payback_gross_profit", "payback_pbt", "payback_cash_profit"):
                unit_key = {
                    "payback_gross_profit": "gp_per_vehicle",
                    "payback_pbt": "pbt_per_vehicle",
                    "payback_cash_profit": "cash_profit_per_vehicle",
                }[key]
                unit_profit = base[unit_key]
                annual = base["volume"] * unit_profit * 0.85 if unit_profit else None
                row[key] = capex / annual if annual else None
            rows.append(row)
    return pd.DataFrame(rows)
