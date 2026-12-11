# Replay Decision-Chain Visualization

The replay produces a structured reasoning record per event. `mvp-visualize`
turns one run into a self-contained HTML page that makes the six-stage chain
explicit:

```
event -> model-implied consensus change -> market-cap reaction
      -> arbitrage gap -> trade plan -> trade result
```

The page is generated from `reasoning.jsonl` and `summary.json`; it does not
recompute the model or call an LLM. It is offline (`file://`) and has light/dark
themes.

## Command

```bash
python -m finval mvp-visualize \
  --run-dir output/002594/mvp/<run_id>
# optional: --out path/to/chain.html
```

Default output: `<run_dir>/replay_chain.html`.

## What each stage maps to

| Stage | Source fields | Meaning |
|---|---|---|
| Event | `event.actual/expected/expected_low/expected_high/surprise/confidence` | What happened vs the point-in-time expectation range |
| Consensus marginal change | `impact.delta_np_yi`, `impact.delta_value_yi`, `consensus.implied_roe`, `consensus.implied_np_2030_yi` | Model-implied change in expected profit/value, not analyst consensus |
| Market-cap change | `reaction.stock_return`, `reaction.abnormal_market`, `reaction.actual_abnormal_mc_yi` | Raw and market/sector-adjusted market reaction |
| Arbitrage gap | `impact.delta_value_yi / consensus.market_cap_yi − reaction.abnormal_market` | Positive = market reaction fell short of the model-implied move; negative = over-reaction |
| Trade plan | `decision.*`, `summary.assumptions` | Long-only rule: positive surprise and reaction ratio < 0.70; stop -8%, target +12%, max 20 days, 10% notional |
| Trade result | `trade.*`, `postmortem.*` | Paper entry/exit, return, P&L, exit reason, attribution |

The consensus stage is deliberately labeled **model-implied**: the project has
no analyst-consensus feed. It translates the event surprise into
`ΔNP = surprise units × persistence × NP per vehicle` and values it at the
summary's exit P/E.

## Charts

1. **Event and reaction** — top: signed surprise bars (blue positive, red
   negative; diamond = actual trade); bottom: market/sector-adjusted reaction
   ratio with the 0.70 and 1.0 thresholds. Ratios outside ±5x are clipped and
   annotated; the table keeps the exact value.
2. **Consensus trajectory** — implied ROE and P/E TTM through the event
   sequence.
3. **Arbitrage gap** — model-implied return vs abnormal market return, with a
   45° “fully priced” line. Points below the line are under-reaction; above the
   line are over-reaction.
4. **Trade anatomy** — split/dividend-adjusted close around the traded event,
   with entry/exit markers, stop/target lines, and the event-day marker.
5. **Per-event table** — the accessible twin of every chart; filter chips by
   assessment group. Every value in the charts is reachable here without hover.

## Reading the page

- The six cards at the top are the run-level aggregation of each stage.
- The “交易事件全链路” section is the concrete walk-through for the traded
  event: event → ΔNP/Δvalue → abnormal market cap → gap → entry/stop/target →
  exit/P&L/postmortem.
- The KPI row uses `summary.metrics`; note that the excess return is mostly low
  exposure when the strategy trades once.
- The table’s `套利空间` is in percentage points: `implied return − abnormal
  return`. A positive value means the market under-reacted in the direction of
  the event; the long-only rule only acts on positive surprises.

## Limitations

- The visualization is descriptive and single-run; it is not a backtest UI.
- The model-implied consensus change is a first-order mapping, not an analyst
  consensus estimate.
- Event windows are short; the page does not model transaction costs beyond the
  recorded 0.2% round-trip cost.
- Charts are Plotly; the page embeds the Plotly runtime and a subset CJK font,
  so the file is several MB but opens offline.
