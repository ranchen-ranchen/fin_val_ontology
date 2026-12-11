"""Review engine: conditional event reactions and logic-chain knowledge cards.

The review layer is descriptive.  It extracts, for a condition such as
``earnings/negative``, the observed price and volume reaction, and writes a
candidate logic chain from the event to that reaction.  It does **not** run
significance tests, assign p/q values, or claim causal identification.
"""
from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from finval.ontology.ids import slug
from finval.review.data import load_events, load_review_frame
from finval.research.memory import SovereignMemory

HORIZONS = (0, 1, 5, 20)
PRIMARY_MODEL = "ar_sector"
PRIMARY_HORIZON = "5"
VOLUME_EXPANDED = 1.2
VOLUME_CONTRACTED = 0.8

MODEL_SPEC = {
    "model_id": "review-market-industry-v2",
    "target": "market and industry adjusted event-window price return",
    "price_proxy": (
        "ar_sector: cumulative stock return minus the return predicted by an "
        "OLS model on 000300 and 399417"
    ),
    "estimation_window": 120,
    "gap_days": 10,
    "market_index": "000300",
    "sector_index": "399417",
    "volume_proxy": (
        "event-window average daily volume divided by the trailing 20-day "
        "average daily volume; the baseline excludes the reaction day"
    ),
    "volume_note": (
        "Volume is an own-history abnormal-volume proxy, not market/industry "
        "adjusted.  Index rebalancing, passive flows, block trades and splits "
        "can distort it."
    ),
    "notes": (
        "Price reaction strips market and industry.  This is a descriptive "
        "conditional association with a candidate mechanism chain, not a "
        "causal effect, not a significance test, and not a trading signal."
    ),
}

EVENT_LABELS = {
    "earnings": "盈利披露",
    "guidance": "业绩指引",
    "policy": "政策",
    "rate": "利率",
    "corporate": "公司行动",
}

DIRECTION_LABELS = {
    "positive": "正向",
    "negative": "负向",
    "neutral": "中性",
}

PRICE_LABELS = {
    "positive": "正向",
    "negative": "负向",
    "flat": "接近零",
    "unknown": "未知",
}

VOLUME_LABELS = {
    "expanded": "放大",
    "contracted": "收缩",
    "normal": "接近常态",
    "unknown": "未知",
}

STEP_LABELS = {
    "price_repricing": "价格重估",
    "volume_attention": "成交量/关注度",
}

CHAIN_TEMPLATES: dict[str, dict[str, Any]] = {
    "earnings": {
        "information": (
            "盈利结果向市场传递收入、利润率、现金流和未来盈利路径的新信息。"
        ),
        "primary": "盈利/现金流信号 → 盈利预测修正 → 估值重估 → 价格反应",
        "specific": {
            "assumption_id": "A_EARNINGS_SIGNAL",
            "statement": (
                "盈利结果包含未被事件前价格充分预期的增量信息，并可外推到"
                "未来现金流。"
            ),
            "why_needed": (
                "若盈利只是已知信息的重复，或变化不可持续，价格重估就缺少"
                "基本面依据。"
            ),
            "falsifier": (
                "事件前价格已充分反映该结果，或盈利变化被证明不可持续，"
                "则假设失效。"
            ),
        },
        "competing": [
            {
                "mechanism_id": "M_EARNINGS_EXPECTATION",
                "statement": (
                    "预期兑现/卖新闻：事件前已计入乐观或悲观预期，事件日"
                    "出现反向修正。"
                ),
                "why_competing": "同样的盈利结果，在预期差不同时可以产生相反反应。",
            },
            {
                "mechanism_id": "M_EARNINGS_CONFOUND",
                "statement": (
                    "同期行业价格战、政策、公司行动或流动性冲击与盈利信息"
                    "混杂。"
                ),
                "why_competing": "5 日窗口可能同时吸收其他信息。",
            },
        ],
    },
    "guidance": {
        "information": (
            "管理层指引改变市场对未来收入、利润率、资本开支或销量的路径"
            "预期。"
        ),
        "primary": "指引变化 → 未来盈利路径重估 → 估值重估 → 价格反应",
        "specific": {
            "assumption_id": "A_GUIDANCE_SIGNAL",
            "statement": "指引可信，且能映射到未来收入、利润率或现金流。",
            "why_needed": (
                "若指引口径变化、不可信或已被更权威信息覆盖，未来盈利路径"
                "不会按指引调整。"
            ),
            "falsifier": (
                "指引不可信、口径变化无法比较，或已被更权威信息覆盖，则"
                "假设失效。"
            ),
        },
        "competing": [
            {
                "mechanism_id": "M_GUIDANCE_REITERATION",
                "statement": "指引只是重申已知信息，市场没有获得增量信息。",
                "why_competing": "重复指引可能已被价格提前吸收。",
            },
            {
                "mechanism_id": "M_GUIDANCE_CYCLE",
                "statement": "行业景气或政策变化改变了指引的可信度。",
                "why_competing": "同一指引在不同行业周期下的含义不同。",
            },
        ],
    },
    "policy": {
        "information": (
            "政策改变需求、补贴、准入、关税或竞争秩序，进而改变行业销量、"
            "价格和利润率预期。"
        ),
        "primary": (
            "政策变化 → 行业需求/价格/竞争预期变化 → 公司盈利与风险溢价"
            "重估 → 价格反应"
        ),
        "specific": {
            "assumption_id": "A_POLICY_SIGNAL",
            "statement": (
                "政策工具会实质改变公司需求、补贴、成本或竞争格局，且方向"
                "可识别。"
            ),
            "why_needed": (
                "若政策不执行、力度低于预期，或公司暴露很小，行业和公司"
                "现金流不会按政策方向变化。"
            ),
            "falsifier": (
                "政策不执行、力度低于预期，或公司暴露很小，则假设失效。"
            ),
        },
        "competing": [
            {
                "mechanism_id": "M_POLICY_PRICED",
                "statement": "政策已被市场提前预期，事件日只是确认。",
                "why_competing": "政策信号可能早已反映在价格中。",
            },
            {
                "mechanism_id": "M_POLICY_SECTOR",
                "statement": "行业共同反应而非公司特有反应，残差仍可能包含行业信息。",
                "why_competing": "行业指数不能完全代表公司的政策暴露。",
            },
        ],
    },
    "rate": {
        "information": "无风险利率或折现率变化改变估值倍数和融资成本。",
        "primary": (
            "利率变化 → 折现率/估值倍数变化 → 长久期资产重估 → 价格反应"
        ),
        "specific": {
            "assumption_id": "A_RATE_SIGNAL",
            "statement": (
                "利率变化能传导到折现率和风险溢价，且公司现金流久期足够长。"
            ),
            "why_needed": (
                "若利率变化已被定价、风险溢价反向抵消，或公司融资结构不受"
                "影响，估值倍数不会按利率方向变化。"
            ),
            "falsifier": (
                "利率变化已被定价、风险溢价反向抵消，或公司融资结构不受"
                "影响，则假设失效。"
            ),
        },
        "competing": [
            {
                "mechanism_id": "M_RATE_RISK",
                "statement": "增长预期或风险偏好同时变化，抵消利率影响。",
                "why_competing": "利率事件窗口常伴随宏观风险偏好变化。",
            },
            {
                "mechanism_id": "M_RATE_ROTATION",
                "statement": "行业轮动或流动性冲击主导了短期价格。",
                "why_competing": "利率事件可能触发风格和行业配置变化。",
            },
        ],
    },
    "corporate": {
        "information": (
            "股本、治理、分红、分拆或地缘事件改变稀释、控制权、风险溢价"
            "或股东回报预期。"
        ),
        "primary": (
            "公司行动 → 稀释/治理/风险溢价/股东回报变化 → 估值重估 → "
            "价格反应"
        ),
        "specific": {
            "assumption_id": "A_CORPORATE_SIGNAL",
            "statement": (
                "公司行动按公告改变稀释、治理或风险溢价，且市场按该渠道"
                "定价。"
            ),
            "why_needed": (
                "若公司行动没有实质经济影响、已被预期，或被同期基本面"
                "信息覆盖，价格不会按该渠道变化。"
            ),
            "falsifier": (
                "公司行动没有实质经济影响、已被预期，或被同期基本面信息"
                "覆盖，则假设失效。"
            ),
        },
        "competing": [
            {
                "mechanism_id": "M_CORPORATE_LIQUIDITY",
                "statement": "短期交易、指数纳入或流动性变化主导价格。",
                "why_competing": "公司行动的短期交易效应可能压过基本面效应。",
            },
            {
                "mechanism_id": "M_CORPORATE_FUNDAMENTAL",
                "statement": "同期基本面信息与公司行动混杂。",
                "why_competing": "事件窗口可能同时包含经营数据或行业消息。",
            },
        ],
    },
}

DEFAULT_TEMPLATE = {
    "information": "事件改变市场对公司未来现金流或风险溢价的预期。",
    "primary": "事件 → 预期/风险溢价变化 → 估值重估 → 价格反应",
    "specific": {
        "assumption_id": "A_EVENT_SIGNAL",
        "statement": "事件包含增量信息，并能映射到未来现金流或风险溢价。",
        "why_needed": "若事件没有增量信息，价格重估缺少依据。",
        "falsifier": "事件没有增量信息，或被同期更强信息覆盖，则假设失效。",
    },
    "competing": [
        {
            "mechanism_id": "M_EVENT_CONFOUND",
            "statement": "同期其他事件或流动性冲击混杂。",
            "why_competing": "事件窗口内的价格变化可能来自其他信息。",
        }
    ],
}

EXPECTATION_MECHANISM = {
    "mechanism_id": "M_EXPECTATION_GAP",
    "statement": (
        "预期差/卖新闻：事件前价格已计入更强预期，事件日出现反向修正。"
    ),
    "why_competing": "事件标签方向不等于预期差方向，标签与反应可能相反。",
}

COMMON_ASSUMPTIONS = [
    {
        "assumption_id": "A_EVENT_DATE",
        "statement": "事件日期与反应日期匹配，信息在反应窗口内可观察。",
        "why_needed": "日期错位会把其他信息误归因给该事件。",
        "falsifier": (
            "公告在反应日之后，或反应日之前信息已广泛传播，则假设失效。"
        ),
        "applies_to_step": 1,
    },
    {
        "assumption_id": "A_EVENT_CONTENT",
        "statement": "事件类型和方向标签准确描述了事件内容。",
        "why_needed": "标签错误会让逻辑链从错误的前提出发。",
        "falsifier": "事件摘要与标签不一致，或同一事件包含相反方向的信息，则假设失效。",
        "applies_to_step": 1,
    },
    {
        "assumption_id": "A_BENCHMARK",
        "statement": (
            "000300 与 399417 的线性暴露能吸收市场与行业共同影响。"
        ),
        "why_needed": "价格反应必须剥离市场和行业，才能把残差解释为事件相关反应。",
        "falsifier": (
            "公司对行业指数的暴露不稳定，或市场/行业冲击未被模型吸收，"
            "则假设失效。"
        ),
        "applies_to_step": 4,
    },
    {
        "assumption_id": "A_WINDOW",
        "statement": "5 日反应窗口内没有同等或更强的混杂事件。",
        "why_needed": "窗口越长，其他信息进入越多，归因越弱。",
        "falsifier": (
            "窗口内出现并购、政策、融资等更强事件，则假设失效。"
        ),
        "applies_to_step": 3,
    },
    {
        "assumption_id": "A_VOLUME",
        "statement": (
            "成交量相对自身 20 日基线的放大代表信息交易或关注度上升，"
            "而非机械流动性。"
        ),
        "why_needed": "成交量是关注度和信息交易的代理变量。",
        "falsifier": (
            "放量来自指数调仓、被动资金、拆股或大宗交易，则假设失效。"
        ),
        "applies_to_step": 4,
    },
]


def _now() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _finite(values: list[Any]) -> list[float]:
    out = []
    for value in values:
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            out.append(number)
    return out


def _sign(value: float | None) -> str:
    if value is None:
        return "unknown"
    if value > 0:
        return "positive"
    if value < 0:
        return "negative"
    return "flat"


def _volume_state(ratio: float | None) -> str:
    if ratio is None or not math.isfinite(float(ratio)):
        return "unknown"
    if ratio >= VOLUME_EXPANDED:
        return "expanded"
    if ratio <= VOLUME_CONTRACTED:
        return "contracted"
    return "normal"


def _ols(y: np.ndarray, x: np.ndarray) -> tuple[np.ndarray, float, int]:
    mask = np.isfinite(y) & np.all(np.isfinite(x), axis=1)
    y = y[mask]
    x = x[mask]
    if len(y) < 5:
        return np.zeros(x.shape[1]), 0.0, len(y)
    coef, *_ = np.linalg.lstsq(x, y, rcond=None)
    residual = y - x @ coef
    ss_res = float(np.sum(residual**2))
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    return coef, r2, len(y)


def _fit_models(
    frame: pd.DataFrame,
    event_idx: int,
    *,
    lookback: int = 120,
    gap: int = 10,
) -> dict[str, Any]:
    train_end = max(0, event_idx - gap)
    train_start = max(0, train_end - lookback)
    train = frame.iloc[train_start:train_end]
    stock = train["stock_ret"].to_numpy(dtype=float)
    market = train["market_ret"].to_numpy(dtype=float)
    sector = train["sector_ret"].to_numpy(dtype=float)

    market_var = float(np.nanvar(market)) if len(market) else 0.0
    market_beta = (
        float(
            np.nanmean((stock - np.nanmean(stock)) * (market - np.nanmean(market)))
            / market_var
        )
        if market_var > 0
        else 1.0
    )

    x_ms = np.column_stack([np.ones(len(train)), market, sector])
    coef_ms, r2_ms, n_ms = _ols(stock, x_ms)

    return {
        "market_beta": market_beta,
        "market_sector_coef": coef_ms.tolist(),
        "market_sector_r2": r2_ms,
        "market_sector_n": n_ms,
        "train_start": str(train.index[0].date()) if len(train) else None,
        "train_end": str(train.index[-1].date()) if len(train) else None,
    }


def event_reaction(
    frame: pd.DataFrame,
    event: dict[str, Any],
) -> dict[str, Any] | None:
    """Compute price and volume reactions for one event.

    The primary price reaction is ``ar_sector``: market and industry are
    stripped with an OLS residual.  The volume reaction is the event-window
    average volume divided by the trailing 20-day average volume.
    """
    reaction = pd.Timestamp(event["reaction_date"])
    idx = int(frame.index.searchsorted(reaction, side="left"))
    if idx >= len(frame):
        return None
    reaction = frame.index[idx]
    models = _fit_models(frame, idx)
    volume_baseline = (
        float(frame["volume_20"].iloc[idx])
        if "volume_20" in frame.columns and pd.notna(frame["volume_20"].iloc[idx])
        else None
    )
    horizons: dict[str, Any] = {}
    for horizon in HORIZONS:
        end = min(idx + horizon, len(frame) - 1)
        rows = frame.iloc[idx : end + 1]
        raw = float(np.prod(1.0 + rows["stock_ret"].fillna(0.0)) - 1.0)
        ar_market = float(
            np.sum(rows["stock_ret"] - models["market_beta"] * rows["market_ret"])
        )
        coef_ms = models["market_sector_coef"]
        ar_sector = float(
            np.sum(
                rows["stock_ret"]
                - (
                    coef_ms[0]
                    + coef_ms[1] * rows["market_ret"]
                    + coef_ms[2] * rows["sector_ret"]
                )
            )
        )
        volume_average = (
            float(rows["volume"].mean())
            if "volume" in rows.columns and pd.notna(rows["volume"].mean())
            else None
        )
        volume_ratio = (
            volume_average / volume_baseline
            if volume_average is not None
            and volume_baseline is not None
            and volume_baseline > 0
            else None
        )
        horizons[str(horizon)] = {
            "raw": raw,
            "ar_market": ar_market,
            "ar_sector": ar_sector,
            "volume_average": volume_average,
            "volume_baseline": volume_baseline,
            "volume_ratio": volume_ratio,
            "truncated": bool(idx + horizon >= len(frame)),
            "start": reaction.strftime("%Y-%m-%d"),
            "end": frame.index[end].strftime("%Y-%m-%d"),
        }

    h5 = horizons[PRIMARY_HORIZON]
    benchmark_signs = {
        "raw": _sign(h5["raw"]),
        "ar_market": _sign(h5["ar_market"]),
        "ar_sector": _sign(h5["ar_sector"]),
    }
    fragile = any(value == "positive" for value in benchmark_signs.values()) and any(
        value == "negative" for value in benchmark_signs.values()
    )
    return {
        **event,
        "reaction_date": reaction.strftime("%Y-%m-%d"),
        "horizons": horizons,
        "model": models,
        "benchmark_signs": benchmark_signs,
        "fragile": fragile,
        "factor_model": MODEL_SPEC["model_id"],
    }


def summarize(values: list[float]) -> dict[str, Any]:
    """Descriptive distribution only; no p-values, q-values or confidence intervals."""
    clean = sorted(_finite(values))
    n = len(clean)
    if not clean:
        return {
            "n": 0,
            "low_sample": True,
            "mean": None,
            "median": None,
            "std": None,
            "min": None,
            "max": None,
            "p10": None,
            "p25": None,
            "p50": None,
            "p75": None,
            "p90": None,
            "positive_share": None,
        }
    array = np.asarray(clean, dtype=float)
    return {
        "n": n,
        "low_sample": n < 5,
        "mean": float(np.mean(array)),
        "median": float(np.median(array)),
        "std": float(np.std(array, ddof=1)) if n > 1 else 0.0,
        "min": float(np.min(array)),
        "max": float(np.max(array)),
        "p10": float(np.quantile(array, 0.10)),
        "p25": float(np.quantile(array, 0.25)),
        "p50": float(np.quantile(array, 0.50)),
        "p75": float(np.quantile(array, 0.75)),
        "p90": float(np.quantile(array, 0.90)),
        "positive_share": float(np.mean(array > 0)),
    }


def _volume_summary(values: list[float]) -> dict[str, Any]:
    clean = _finite(values)
    stats = summarize(clean)
    stats["positive_share"] = None
    if clean:
        array = np.asarray(clean, dtype=float)
        stats["above_baseline_share"] = float(np.mean(array > 1.0))
        stats["expanded_share"] = float(np.mean(array >= VOLUME_EXPANDED))
    else:
        stats["above_baseline_share"] = None
        stats["expanded_share"] = None
    return stats


def _reaction_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "price": {
            str(horizon): summarize(
                [
                    row["horizons"][str(horizon)][PRIMARY_MODEL]
                    for row in rows
                    if row.get("horizons", {})
                    .get(str(horizon), {})
                    .get(PRIMARY_MODEL)
                    is not None
                ]
            )
            for horizon in HORIZONS
        },
        "volume": {
            str(horizon): _volume_summary(
                [
                    row["horizons"][str(horizon)]["volume_ratio"]
                    for row in rows
                    if row.get("horizons", {})
                    .get(str(horizon), {})
                    .get("volume_ratio")
                    is not None
                ]
            )
            for horizon in HORIZONS
        },
    }


def _observed_pattern(stats: dict[str, Any]) -> dict[str, Any]:
    price_stats = (stats.get("price") or {}).get(PRIMARY_HORIZON) or {}
    volume_stats = (stats.get("volume") or {}).get(PRIMARY_HORIZON) or {}
    price_median = price_stats.get("median")
    volume_median = volume_stats.get("median")
    price_direction = _sign(price_median) if price_median is not None else "unknown"
    volume_state = _volume_state(volume_median)
    parts = []
    if price_median is not None:
        parts.append(
            f"价格{PRICE_LABELS.get(price_direction, price_direction)}"
            f"（中位 {price_median * 100:.2f}%）"
        )
    if volume_median is not None:
        parts.append(
            f"成交量{VOLUME_LABELS.get(volume_state, volume_state)}"
            f"（中位 {volume_median:.2f}x 基线）"
        )
    return {
        "horizon": PRIMARY_HORIZON,
        "price_direction": price_direction,
        "price_median": price_median,
        "volume_state": volume_state,
        "volume_median_ratio": volume_median,
        "summary": "；".join(parts) if parts else "样本不足，无法概括反应模式",
    }


def build_distributions(reactions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in reactions:
        groups[(row["event_type"], row["direction"])].append(row)

    distributions: list[dict[str, Any]] = []
    for (event_type, direction), rows in sorted(groups.items()):
        stats = _reaction_stats(rows)
        n = len(rows)
        fallback = None
        if n < 5:
            type_rows = [
                row for row in reactions if row["event_type"] == event_type
            ]
            if len(type_rows) > n:
                fallback = {
                    "level": "event_type",
                    "n": len(type_rows),
                    "stats": _reaction_stats(type_rows),
                }
            elif reactions:
                fallback = {
                    "level": "all_events",
                    "n": len(reactions),
                    "stats": _reaction_stats(reactions),
                }
        regime_split = {}
        if n >= 8:
            for regime in ("risk_on", "risk_off"):
                subset = [row for row in rows if row["market_regime"] == regime]
                if len(subset) >= 3:
                    regime_split[regime] = {
                        "n": len(subset),
                        "stats": _reaction_stats(subset),
                    }
        liquidity_split = {}
        if n >= 8:
            for bucket in ("high_turnover", "low_turnover"):
                subset = [row for row in rows if row["liquidity_bucket"] == bucket]
                if len(subset) >= 3:
                    liquidity_split[bucket] = {
                        "n": len(subset),
                        "stats": _reaction_stats(subset),
                    }
        distributions.append(
            {
                "distribution_id": "dist:"
                + slug(f"{event_type}:{direction}:{MODEL_SPEC['model_id']}"),
                "event_type": event_type,
                "direction": direction,
                "condition": {
                    "event_type": event_type,
                    "direction": direction,
                    "model": MODEL_SPEC["model_id"],
                    "market_regime": "all",
                    "liquidity_bucket": "all",
                },
                "n": n,
                "low_sample": n < 5,
                "stats": stats,
                "observed_pattern": _observed_pattern(stats),
                "event_ids": [row["event_id"] for row in rows],
                "fragile_count": sum(1 for row in rows if row.get("fragile")),
                "fallback": fallback,
                "regime_split": regime_split,
                "liquidity_split": liquidity_split,
                "factor_model": MODEL_SPEC["model_id"],
            }
        )
    return distributions


def _load_cmbs(research_root: str | Path | None, company: str) -> list[dict[str, Any]]:
    if research_root is None:
        return []
    try:
        memory = SovereignMemory(company, root=research_root)
        return memory.current_cmbs()
    except Exception:  # noqa: BLE001 - review can run without research memory
        return []


def _link_cmbs(event_type: str, cmbs: list[dict[str, Any]]) -> list[str]:
    keywords = {
        "earnings": (
            "margin",
            "inventory",
            "capex",
            "r&d",
            "vertical integration",
            "price war",
        ),
        "guidance": ("margin", "volume", "r&d", "price war", "overseas"),
        "policy": ("macro", "policy", "industry", "price war", "overseas"),
        "rate": ("macro", "policy", "cycle"),
        "corporate": ("share", "dilution", "split", "dividend", "governance"),
    }.get(event_type, ())
    linked = []
    for cmb in cmbs:
        text = (
            f"{cmb.get('topic', '')} "
            f"{json.dumps(cmb.get('claim') or {}, ensure_ascii=False)}"
        ).lower()
        if any(keyword.lower() in text for keyword in keywords):
            linked.append(cmb["object_id"])
    return linked


def _template(event_type: str) -> dict[str, Any]:
    return CHAIN_TEMPLATES.get(event_type, DEFAULT_TEMPLATE)


def _assumptions(template: dict[str, Any]) -> list[dict[str, Any]]:
    specific = {
        **template["specific"],
        "applies_to_step": 2,
    }
    assumptions = [
        COMMON_ASSUMPTIONS[0],
        COMMON_ASSUMPTIONS[1],
        specific,
        COMMON_ASSUMPTIONS[2],
        COMMON_ASSUMPTIONS[3],
        COMMON_ASSUMPTIONS[4],
    ]
    return [
        {
            **assumption,
            "status": "open",
            "counterexample_ids": [],
        }
        for assumption in assumptions
    ]


def _mechanisms(
    template: dict[str, Any],
    event_type: str,
    specific_assumption_id: str,
) -> list[dict[str, Any]]:
    primary = {
        "mechanism_id": f"mech:{event_type}:primary",
        "role": "primary",
        "statement": template["primary"],
        "supports_steps": [2, 3],
        "depends_on": [
            specific_assumption_id,
            "A_BENCHMARK",
            "A_WINDOW",
        ],
    }
    competing = [
        {
            **item,
            "role": "competing",
            "depends_on": ["A_WINDOW"],
            "supports_steps": [3],
        }
        for item in template["competing"]
    ]
    if not any(
        item["mechanism_id"] == EXPECTATION_MECHANISM["mechanism_id"]
        for item in competing
    ):
        competing.append(
            {
                **EXPECTATION_MECHANISM,
                "role": "competing",
                "depends_on": ["A_WINDOW"],
                "supports_steps": [3],
            }
        )
    return [primary, *competing]


def _direction_reconciliation(
    direction: str,
    pattern: dict[str, Any],
) -> dict[str, Any]:
    observed = pattern.get("price_direction")
    if observed in {"flat", "unknown"}:
        return {
            "event_direction": direction,
            "observed_price_direction": observed,
            "aligned": None,
            "candidate_mechanism_id": None,
            "note": "价格反应接近零或无法估计，价格重估环节较弱。",
        }
    if direction in {"positive", "negative"}:
        aligned = direction == observed
        if aligned:
            note = "事件标签方向与观察到的价格方向一致；仍需用反例检验该解释。"
            mechanism_id = None
        else:
            note = (
                "事件标签方向与观察到的价格方向相反；需要预期差、事件前"
                "定价或同期信息来解释，不能只按标签方向叙述。"
            )
            mechanism_id = EXPECTATION_MECHANISM["mechanism_id"]
        return {
            "event_direction": direction,
            "observed_price_direction": observed,
            "aligned": aligned,
            "candidate_mechanism_id": mechanism_id,
            "note": note,
        }
    return {
        "event_direction": direction,
        "observed_price_direction": observed,
        "aligned": None,
        "candidate_mechanism_id": EXPECTATION_MECHANISM["mechanism_id"],
        "note": (
            "事件标签为中性，但观察到的价格有方向；反应可能来自事件细节、"
            "政策力度或同期信息。"
        ),
    }


def _logic_chain(
    event_type: str,
    direction: str,
    pattern: dict[str, Any],
    event_ids: list[str],
    n: int,
    specific_assumption_id: str,
    template: dict[str, Any],
    reconciliation: dict[str, Any],
) -> list[dict[str, Any]]:
    return [
        {
            "step": 1,
            "node": "event",
            "statement": (
                f"{EVENT_LABELS.get(event_type, event_type)}事件，"
                f"方向={DIRECTION_LABELS.get(direction, direction)}；样本 n={n}。"
            ),
            "event_ids": event_ids,
            "depends_on": ["A_EVENT_DATE", "A_EVENT_CONTENT"],
        },
        {
            "step": 2,
            "node": "information",
            "statement": template["information"],
            "depends_on": ["A_EVENT_CONTENT", specific_assumption_id],
        },
        {
            "step": 3,
            "node": "mechanism",
            "statement": (
                f"{template['primary']}。{reconciliation['note']}"
            ),
            "depends_on": [specific_assumption_id, "A_WINDOW"],
        },
        {
            "step": 4,
            "node": "market_reaction",
            "statement": (
                f"{PRIMARY_HORIZON} 日窗口的观察：{pattern['summary']}。"
            ),
            "event_ids": event_ids,
            "depends_on": ["A_BENCHMARK", "A_VOLUME", "A_WINDOW"],
        },
    ]


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _counterexamples(
    rows: list[dict[str, Any]],
    pattern: dict[str, Any],
    specific_assumption_id: str,
) -> list[dict[str, Any]]:
    card_price = pattern["price_direction"]
    card_volume = pattern["volume_state"]
    counterexamples = []
    for row in rows:
        horizon = row["horizons"][PRIMARY_HORIZON]
        price = horizon.get(PRIMARY_MODEL)
        volume_ratio = horizon.get("volume_ratio")
        if price is None:
            continue
        price_sign = _sign(price)
        event_volume = _volume_state(volume_ratio)
        reasons = []
        reason_labels = []
        failed_steps = []
        failed_assumptions = []
        if card_price not in {"flat", "unknown"} and price_sign != card_price:
            reasons.append("price_sign_flip")
            reason_labels.append("价格方向与卡片中位反应相反")
            failed_steps.append("price_repricing")
            failed_assumptions.extend([specific_assumption_id, "A_WINDOW"])
        if abs(price) < 0.01:
            reasons.append("price_near_zero")
            reason_labels.append("价格反应绝对值 < 1%")
            failed_steps.append("price_repricing")
            failed_assumptions.extend([specific_assumption_id, "A_WINDOW"])
        if card_volume == "expanded" and event_volume == "contracted":
            reasons.append("volume_contracted")
            reason_labels.append("成交量未放大，信息交易/关注度机制未出现")
            failed_steps.append("volume_attention")
            failed_assumptions.append("A_VOLUME")
        elif card_volume == "contracted" and event_volume == "expanded":
            reasons.append("volume_expanded")
            reason_labels.append("成交量放大与卡片中位状态相反")
            failed_steps.append("volume_attention")
            failed_assumptions.append("A_VOLUME")
        if not reasons:
            continue
        failed_steps = _unique(failed_steps)
        failed_assumptions = _unique(failed_assumptions)
        counterexamples.append(
            {
                "counterexample_id": "ce:" + slug(str(row["event_id"])),
                "event_id": row["event_id"],
                "reaction_date": row["reaction_date"],
                "title": row["title"],
                "price_car5": price,
                "volume_ratio": volume_ratio,
                "observed": {
                    "price_direction": price_sign,
                    "volume_state": event_volume,
                },
                "regime": row.get("market_regime"),
                "liquidity_bucket": row.get("liquidity_bucket"),
                "reasons": reasons,
                "reason": "；".join(reason_labels),
                "failed_steps": failed_steps,
                "failed_step": STEP_LABELS.get(failed_steps[0], failed_steps[0]),
                "failed_assumptions": failed_assumptions,
            }
        )
    return counterexamples


def _promotion_gate(card: dict[str, Any]) -> dict[str, Any]:
    reaction = card.get("market_reaction") or {}
    price_stats = (reaction.get("price") or {}).get("stats") or {}
    volume_stats = (reaction.get("volume") or {}).get("stats") or {}
    checklist = {
        "price_reaction": int(price_stats.get("n") or 0) > 0,
        "volume_reaction": int(volume_stats.get("n") or 0) > 0,
        "logic_chain": len(card.get("logic_chain") or []) >= 3,
        "assumptions": bool(card.get("assumptions")),
        "mechanisms": bool(card.get("mechanisms")),
        "counterexample_search": bool(
            (card.get("counterexample_search") or {}).get("scope")
        ),
    }
    labels = {
        "price_reaction": "price reaction missing",
        "volume_reaction": "volume reaction missing",
        "logic_chain": "logic chain incomplete",
        "assumptions": "assumptions missing",
        "mechanisms": "mechanisms missing",
        "counterexample_search": "counterexample search not documented",
    }
    blockers = [labels[key] for key, ok in checklist.items() if not ok]
    warnings = []
    sample = (card.get("condition") or {}).get("sample") or {}
    if sample.get("low_sample"):
        warnings.append("n<5；低样本，条件分布不稳定，需人工谨慎判断")
    if not card.get("counterexamples"):
        warnings.append("样本内未找到反例；仍需按搜索协议继续找")
    return {
        "eligible_for_human_approval": not blockers,
        "blocking_reasons": blockers,
        "warnings": warnings,
        "checklist": checklist,
        "human_approval_required": True,
        "auto_approved": False,
    }


def build_cards(
    company: str,
    reactions: list[dict[str, Any]],
    distributions: list[dict[str, Any]],
    cmbs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    for dist in distributions:
        n = dist["n"]
        if n < 3:
            continue
        event_type = dist["event_type"]
        direction = dist["direction"]
        rows = [
            row
            for row in reactions
            if row["event_type"] == event_type and row["direction"] == direction
        ]
        template = _template(event_type)
        specific_assumption_id = template["specific"]["assumption_id"]
        pattern = dist["observed_pattern"]
        reconciliation = _direction_reconciliation(direction, pattern)
        assumptions = _assumptions(template)
        mechanisms = _mechanisms(template, event_type, specific_assumption_id)
        counterexamples = _counterexamples(
            rows, pattern, specific_assumption_id
        )
        challenged: dict[str, list[str]] = defaultdict(list)
        for item in counterexamples:
            for assumption_id in item["failed_assumptions"]:
                challenged[assumption_id].append(item["event_id"])
        for assumption in assumptions:
            ids = challenged.get(assumption["assumption_id"], [])
            assumption["counterexample_ids"] = ids
            assumption["status"] = "challenged" if ids else "open"

        cmb_ids = _link_cmbs(event_type, cmbs)
        logic_chain = _logic_chain(
            event_type,
            direction,
            pattern,
            dist["event_ids"],
            n,
            specific_assumption_id,
            template,
            reconciliation,
        )
        counterexample_search = {
            "scope": "同 event_type/direction 的全部事件",
            "criteria": (
                "价格方向与卡片中位反应相反；|CAR[0,+5]| < 1%；"
                "或成交量状态与卡片中位状态明显相反"
                "（卡片放大而事件收缩，或反之）。"
            ),
            "found": len(counterexamples),
            "none_found": len(counterexamples) == 0,
            "events_checked": n,
        }
        claim_statement = (
            f"在 {EVENT_LABELS.get(event_type, event_type)} / "
            f"{DIRECTION_LABELS.get(direction, direction)} 条件下，"
            f"事件后出现{pattern['summary']}。"
        )
        date_range = {
            "start": min(
                (row["reaction_date"] for row in rows), default=None
            ),
            "end": max(
                (row["reaction_date"] for row in rows), default=None
            ),
        }
        card = {
            "card_id": "card:" + slug(f"{company}:{event_type}:{direction}:v1"),
            "schema_version": "review-card-v2",
            "version": 1,
            "status": "draft",
            "company": company,
            "event_type": event_type,
            "direction": direction,
            "claim": {
                "statement": claim_statement,
                "causal_status": "candidate",
                "identification": (
                    "market/industry-adjusted conditional association with a "
                    "candidate mechanism chain; not a causal estimate"
                ),
            },
            "direction_reconciliation": reconciliation,
            "condition": {
                "event_type": event_type,
                "direction": direction,
                "market_regime": "all",
                "liquidity_bucket": "all",
                "factor_model": MODEL_SPEC["model_id"],
                "sample": {
                    "event_ids": dist["event_ids"],
                    "n": n,
                    "low_sample": dist["low_sample"],
                    "date_range": date_range,
                    "regime_counts": dict(
                        Counter(row.get("market_regime") for row in rows)
                    ),
                    "liquidity_counts": dict(
                        Counter(row.get("liquidity_bucket") for row in rows)
                    ),
                },
            },
            "market_reaction": {
                "horizon": PRIMARY_HORIZON,
                "price_proxy": MODEL_SPEC["price_proxy"],
                "volume_proxy": MODEL_SPEC["volume_proxy"],
                "price": {
                    "stats": dist["stats"]["price"][PRIMARY_HORIZON],
                    "notes": (
                        "market + industry OLS residual; not a causal alpha"
                    ),
                },
                "volume": {
                    "stats": dist["stats"]["volume"][PRIMARY_HORIZON],
                    "notes": MODEL_SPEC["volume_note"],
                },
                "regime_split": dist["regime_split"],
                "liquidity_split": dist["liquidity_split"],
                "observed_pattern": pattern,
                "fallback": dist["fallback"],
            },
            "logic_chain": logic_chain,
            "logic_chain_note": (
                "候选机制链，不是因果识别；每一环依赖的假设列在 assumptions，"
                "失效案例列在 counterexamples。"
            ),
            "assumptions": assumptions,
            "mechanisms": mechanisms,
            "counterexamples": counterexamples,
            "counterexample_search": counterexample_search,
            "evidence": {
                "distribution_id": dist["distribution_id"],
                "factor_model": MODEL_SPEC,
                "cmb_ids": cmb_ids,
                "fragile_count": dist["fragile_count"],
            },
            "decision_guidance": {
                "usage": "条件化事件—反应案例，不是因果证明，不是自动交易信号",
                "human_review": (
                    "检查逻辑链假设、反例、成交量解释、同期事件与 regime"
                ),
                "invalidation": (
                    "关键假设被反例击穿、市场结构/制度变化、或成交量基线失真"
                ),
            },
            "known_at": _now(),
            "valid_from": date_range["start"],
            "lineage": {
                "event_ids": dist["event_ids"],
                "cmb_ids": cmb_ids,
                "factor_model": MODEL_SPEC["model_id"],
                "volume_proxy": MODEL_SPEC["volume_proxy"],
            },
        }
        card["promotion"] = _promotion_gate(card)
        card["status"] = (
            "documented"
            if all(card["promotion"]["checklist"].values())
            else "draft"
        )
        cards.append(card)
    return cards


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )


def run_review(
    company: str = "002594",
    *,
    events_path: str | Path | None = None,
    research_root: str | Path | None = None,
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    frame = load_review_frame(company)
    events = load_events(events_path, frame=frame)
    reactions = [
        reaction
        for event in events
        if (reaction := event_reaction(frame, event)) is not None
    ]
    distributions = build_distributions(reactions)
    cmbs = _load_cmbs(research_root, company)
    cards = build_cards(company, reactions, distributions, cmbs)
    destination = (
        Path(out_dir)
        if out_dir
        else Path(research_root or Path("data") / "research" / company) / "review"
    )
    destination.mkdir(parents=True, exist_ok=True)
    _write_jsonl(destination / "events.jsonl", reactions)
    _write_jsonl(destination / "distributions.jsonl", distributions)
    _write_jsonl(destination / "cards.jsonl", cards)
    summary = {
        "company": company,
        "schema_version": "review-card-v2",
        "generated_at": _now(),
        "events": len(reactions),
        "event_types": dict(
            sorted(Counter(row["event_type"] for row in reactions).items())
        ),
        "directions": dict(
            sorted(Counter(row["direction"] for row in reactions).items())
        ),
        "cards": len(cards),
        "documented_cards": sum(
            1 for card in cards if card.get("status") == "documented"
        ),
        "draft_cards": sum(
            1 for card in cards if card.get("status") == "draft"
        ),
        "low_sample_cards": sum(
            1
            for card in cards
            if (card.get("condition", {}).get("sample") or {}).get(
                "low_sample"
            )
        ),
        "counterexamples": sum(
            len(card.get("counterexamples") or []) for card in cards
        ),
        "cards_with_counterexamples": sum(
            1 for card in cards if card.get("counterexamples")
        ),
        "promotion_eligible_cards": sum(
            1
            for card in cards
            if (card.get("promotion") or {}).get(
                "eligible_for_human_approval"
            )
        ),
        "fragile_events": sum(1 for row in reactions if row.get("fragile")),
        "factor_model": MODEL_SPEC,
        "notes": [
            "Price reaction strips market and industry only; no style/liquidity adjustment.",
            "Volume reaction is own-baseline abnormal volume, not market-adjusted.",
            "Logic chains are candidate mechanisms, not causal identification.",
            "No significance tests, p-values, q-values, or predictive backtest are attached to cards.",
        ],
    }
    _write_json(destination / "run.json", summary)
    return {
        "out_dir": str(destination),
        "summary": summary,
        "paths": {
            "events": str(destination / "events.jsonl"),
            "distributions": str(destination / "distributions.jsonl"),
            "cards": str(destination / "cards.jsonl"),
            "run": str(destination / "run.json"),
        },
    }
