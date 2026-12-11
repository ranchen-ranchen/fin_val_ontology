# Monthly Sales MVP Replay

This is the first end-to-end slice of the AI research workflow:

> framework snapshot → market-implied consensus → event assessment →
> paper trade → P&L / attribution → reasoning record

It is deliberately narrow: one company (BYD, 002594), one event type (monthly
NEV sales bulletins), one paper account, and a long-only rule. The goal is to
prove the loop and expose its weaknesses, not to claim alpha.

The replay state is also archived as an ontology extension; framework and
consensus snapshots point back to the exact core fact cells and source filing
(including PDF page/hash), events point at their evidence filing, and
re-archives form an explicit version chain. See [ONTOLOGY.md](ONTOLOGY.md).
A self-contained visualization of the six-stage decision chain is described in
[VISUAL.md](VISUAL.md).

## Scope

- Company: 002594 (BYD).
- Event: monthly 产销快报 NEV sales (`新能源汽车`).
- Replay window: 2025-02 .. 2026-10 (21 events; the first three 2024-11 ..
  2025-01 bulletins are warm-up for the expectation proxy).
- Paper capital: 100 units; 10% notional per trade; 0.2% round-trip cost.
- Long-only: the MVP only trades positive volume surprises that are not fully
  priced. Negative surprises are recorded but not shorted.

## What each workflow step becomes

| Workflow step | MVP implementation |
|---|---|
| 1. Build the framework from T-before information | Freeze the latest announced periodic report as of the bulletin date; use TTM revenue/NP, parent equity, P/E, P/B and latest annual NP per vehicle |
| 2. Reverse-engineer market consensus | Market cap at the event date; implied ROE at a 10% COE / 3% growth; implied 2030 NP at 10x/12x/15x/18x exit P/E |
| 3. Event → consensus break → reaction | Expectation range (median-YoY + seasonal block); volume surprise; first-order NP/value delta; compare raw and market/sector-adjusted market-cap moves with the implied delta (`reaction_ratio`) |
| 4. Arbitrage / trade plan | Trade only `under_reaction_positive`; stop -8%, target +12%, max 20 trading days, exit before the next bulletin |
| 5. Execute / P&L / attribution | Paper execution on split/dividend-adjusted closes; P&L, benchmark, exposure, rule-based attribution |
| 6. Reasoning archive | One JSONL record per event with framework, consensus, impact, reaction, decision, trade and postmortem |

## Event expectation

The MVP uses a **range** of two transparent, point-in-time proxies instead of a
single point estimate:

1. **Median-YoY proxy**: prior-year same-month sales x (1 + median YoY of the
   previous 3 bulletins).
2. **Seasonal-block proxy**: expected 3-month block = prior-year same 3-month
   block x (1 + the same trend); expected month = expected block minus the
   prior two months' actual sales.

The low/high of the two proxies defines an expectation range; the midpoint is
used for the impact mapping:

```
surprise = actual / midpoint - 1
impact   = (actual - midpoint) x persistence_months x latest annual NP per vehicle
value    = impact x exit P/E
```

- Actual **inside** the range → `ambiguous`; no trade.
- Range width **> 20%** → `low_confidence`; no trade.
- Otherwise the event is classified normally.

`persistence_months` defaults to 3. This is a first-order nowcast, not a
consensus estimate. A CNY-timed month can still create a wide range; the
confidence flag makes that explicit.

## Reaction ratio

```
reaction_ratio = actual market-cap change / model-implied value change
```

The ratio is computed twice:

- **Raw**: stock return vs the prior close.
- **Market/sector-adjusted**: `abnormal_return = stock_return - beta x benchmark_return`,
  using a trailing 120-day beta vs CSI 300 (`000300`) and the Guozheng New
  Energy Vehicle index (`399417`). Classification uses the CSI 300-adjusted
  ratio; the sector-adjusted ratio is recorded for cross-check. Paper P&L
  remains the raw stock return.

- `0 < ratio < 0.70` and a positive surprise → `under_reaction_positive`.
- `ratio <= 0` → `sign_mismatch` (market moved against the surprise).
- `ratio >= 1` → `over_reaction`.
- `|surprise| < 1%` → `noise`.

Returns use split/dividend-adjusted closes; market cap uses the unadjusted
close x shares on the day. Index files are fetched with:

```bash
python -m finval fetch-index --name 000300 --secid 1.000300
python -m finval fetch-index --name 399417 --secid 0.399417
```

## Run

```bash
python -m finval mvp-replay --company 002594 --start 2025-02 --end 2026-10
```

Optional flags: `--out`, `--persistence-months`, `--exit-pe`,
`--min-surprise`, `--max-ratio`, `--position-pct`.

## Event types and comparison

- **Monthly sales** (`mvp-replay`): 2025-02 .. 2026-10, 21 events.
- **Earnings** (`mvp-fundamental --type earnings`): 2022-01 .. 2026-10,
  18 events. Expectation is anchored to management guidance when a 业绩预告
  exists; otherwise a two-proxy trend range.
- **Guidance** (`mvp-fundamental --type guidance`): 2022-01 .. 2026-10,
  7 events. Q1 2022 guidance is skipped because no pre-event report snapshot is
  available. The guidance midpoint is compared with the trend range.

```bash
python -m finval mvp-fundamental --company 002594 --type earnings --start 2022-01 --end 2026-10
python -m finval mvp-fundamental --company 002594 --type guidance --start 2022-01 --end 2026-10
python -m finval mvp-compare --company 002594
```

Comparison snapshot (windows differ):

| Event type | Window | Events | Signals | Trades | Total | Benchmark | Sign match | Avg abs surprise | Avg abs abnormal |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| monthly sales | 2025-02..2026-10 | 21 | 1 | 1 | -0.7% | -25.0% | 57.1% | 17.9% | 1.6% |
| earnings | 2022-01..2026-10 | 18 | 0 | 0 | 0.0% | +8.1% | 50.0% | 41.0% | 2.8% |
| guidance | 2022-01..2026-10 | 7 | 0 | 0 | 0.0% | +20.9% | 71.4% | 140.8% | 3.7% |

Findings:

- Monthly sales provide the only tradeable signal in this sample, but the
  trade lost; earnings and guidance produced no trade because their
  expectations were mostly guidance-anchored with small surprises, or
  ambiguous/low-confidence.
- Guidance has the highest sign-match rate and the largest surprises, but most
  guidance events lack a prior-year growth anchor and are not traded.
- Earnings surprises are larger than monthly surprises but the sign-match rate
  is lower; quarterly reports mix many fundamental dimensions.
- The comparison is descriptive: the windows differ, and the paper trades are
  not a validated strategy.

## Outputs

`output/002594/mvp/<run_id>/`:

- `events.csv` — event, expectation, surprise, reaction, assessment, decision.
- `trades.csv` — paper entry/exit, return, P&L, exit reason.
- `equity_curve.csv` — paper equity at event/exit dates.
- `reasoning.jsonl` — one structured reasoning record per event.
- `summary.json` — metrics and attribution counts.
- `REPORT.md` — human-readable report with findings and limitations.

## Current snapshot (2026-12-09)

- 21 events, 1 `under_reaction_positive` signal, 1 paper trade.
- Assessment mix (market-adjusted): 9 sign mismatches, 3 ambiguous,
  4 under-reaction-negative, 1 over-reaction, 2 fully priced, 1 low-confidence,
  1 under-reaction-positive.
- Raw vs adjusted: over-reaction falls from 3 to 1, but sign mismatches stay at
  9. The direction disagreement is company-specific, not market/sector beta.
- The one trade (2026-08 sales, entry 2026-09-04, exit 2026-10-08) returned
  -6.7%; the next month's surprise faded from +20.3% to +0.7%, so the postmortem
  attributes it to `surprise_not_persistent`.
- Strategy -0.7%, buy-and-hold -25.0%, exposure 4.4%. Most of the excess is
  low exposure, not alpha.

## Known limitations

1. The expectation is a range of two naive proxies; no analyst consensus, no
   proper seasonal decomposition, no channel checks. An actual inside the range
   is ambiguous; a wide range is not traded.
2. Monthly bulletins only cover 2024-11 .. 2026-10; the sample is small.
   Earnings/guidance expectations are guidance-anchored when possible,
   otherwise a two-proxy trend range; Q1 2022 guidance is skipped because no
   pre-event report snapshot exists.
3. Event reactions are market/sector-adjusted with a trailing 120-day beta;
   paper P&L remains the raw stock return and is not market-neutral. Beta can
   be unstable around regime changes.
4. The framework uses the latest announced report and a fixed NP-per-vehicle
   persistence; it is not a full point-in-time rebuild of the three-statement
   model.
5. Paper execution uses close prices and a fixed cost; no market impact,
   borrow, or shorting.
6. Reasoning records are deterministic templates, not LLM narratives; the LLM
   layer is a later phase.

## Next steps

1. Improve the expectation range with a proper seasonal decomposition and a
   consensus-proxy calibration.
2. Extend to a paper portfolio with risk budget, multiple positions and
   drawdown control.
3. Add more companies and peer baskets to test whether the workflow generalizes.
4. Add consensus data (when available) to replace the guidance/trend proxies.
5. Run the replay schema against a real Postgres/Docker instance and add SQL
   dashboards on top of `v_replay_timeline`.
6. Add a review UI for the narrative approval workflow.
