# fin_val_ontology

Auditable fundamentals, scenarios, and valuation for A-share companies, built from official filings.

Reference case: **BYD (002594.SZ / 01211.HK)**, FY2022–2026 Q3. The project separates three things:

- **Facts** come from official filings and keep their PDF page, raw label, original unit, and SHA-256.
- **Assumptions** are versioned, auditable objects; LLM-proposed assumptions also carry citations and falsifiers.
- **Arithmetic** is deterministic Python. LLMs may propose assumptions; they never calculate or write back.

## What it does

1. **Filing → fact pipeline.** Downloads annual, interim, and quarterly reports plus monthly sales bulletins from cninfo, then parses the consolidated balance sheet, income statement, and cash-flow statement with coordinate-aware extraction.
2. **Unit economics.** Per-vehicle revenue, cost, gross profit, capex, D&A, and working capital across vehicle, auto-segment, and consolidated views; volume/price bridge; segment profit bridge; representative plant payback.
3. **Three-statement model.** Historical normalization for FY2022–FY2025 and linked FY2026E–FY2030E base/bear/bull scenarios. FY2026E = 9M actual + Q4E; debt is the financing plug; every period checks balance and cash reconciliation.
4. **Lagged pipeline.** Separates “started but not yet in the P&L” items by physical and contractual timing: CIP, inventory, prepayments, development costs, receivables, contract assets, contract liabilities, deferred income, payables, warranty, leases, and current debt.
5. **Multiples and market-implied views.** A/H prices, market cap, P/E, P/B, EV/EBITDA, EV/EBIT, EV/Sales, P/OCF, dividend yield, PEG; reverse-implied ROE from P/B; expected return from exit P/E; A/H premium.
6. **Historical valuation and event study.** Semi-annual P/E/P/B since 2022H1; price and multiple jumps around earnings, guidance, policy, rate, and corporate events; separation of EPS revisions from re-rating.
7. **Event-driven market-cap bridge.** Market cap = price × shares = TTM earnings × P/E. Decomposes event-day changes into price/share effects and earnings/re-rating effects, and flags mechanical moves such as splits and capital raises.
8. **Manufacturing operations.** Production/sales/exports, inventory and turnover days, segment gross margins, capex/FCF/ROIC, and DuPont ROE. Only official totals, segments, monthly data, and categories are used; no fabricated capacity utilization or factory-level data.
9. **Ontology and audit.** Stable IDs, dual time axes (`valid_from` / `known_at`), versioned Scenario/Assumption objects, an append-only action ledger, lineage from Metric → Fact → Filing, and SQL checks in PGlite.
10. **Agent and LLM layer.** Strict JSON CLI/tool gateway, optional DeepSeek assumption compiler with schema and PDF citation verification, batch `UpdateAssumptions`, and a read-only monitor that proposes threshold-driven updates.

## Current status

| Item | Value |
|---|---:|
| Cataloged filings | 43 |
| Extracted facts | 4,513 |
| Events | 51 |
| Demo ontology objects / links | 6,413 / 7,741 |
| Tests | 213 passed |
| Real DeepSeek smoke test | 16/16 proposals schema-valid, 26/26 citations verified |

The real-call smoke test used H1 2026 pages 25–26 and `deepseek-chat`. It confirms the pipeline works end to end; it does **not** validate whether the assumptions are economically right. Human review is still required.

## Quick start

Run from the repository root. Dependencies are listed in [pyproject.toml](pyproject.toml).

```bash
# Core data pipeline
python -m finval fetch --company 002594       # download/catalog official PDFs
python -m finval extract --company 002594     # parse statements, notes, monthly sales
python -m finval validate --company 002594    # accounting identities
python -m finval analyze --company 002594     # historical metrics and diagnostics
python -m finval forecast --company 002594 --scenario base
python -m finval report --company 002594      # Chinese report, Excel, CSVs, audit trail

# Valuation and operations (optional; report also generates these)
python -m finval fetch-prices --company 002594 --start 2021-12-01
python -m finval lagged --company 002594
python -m finval valuation --company 002594
python -m finval valuation-history --company 002594
python -m finval dashboard --company 002594   # offline single-file Plotly dashboard

# Ontology bundle, audit demo, and local read-only API
python -m finval ontology-migrate --company 002594
python -m finval ontology-action --demo
python -m finval ontology-query --question all
python -m finval ontology-dashboard --company 002594
python -m finval ontology-serve --port 8001
cd tools/ontology_pglite && npm install && node load_and_check.mjs && cd ../..
```

The local API binds to `127.0.0.1` only, has no authentication, and is read-only. Do not expose it to a LAN or the public internet.

## Machine-readable and agent workflows

```bash
# Strict JSON (NaN/Inf become null)
python -m finval analyze --company 002594 --json
python -m finval forecast --company 002594 --scenario base --json
python -m finval valuation --company 002594 --json
python -m finval valuation-history --company 002594 --json

# Scenario overrides: nested config fragment or flat driver list
python -m finval forecast --company 002594 --scenario base \
  --overrides overrides.json --json

# Agent tool gateway (read + run; no write actions)
python -m finval.agent.tools list
python -m finval.agent.tools call rollforward \
  --args '{"scenario_id":"scenario:base:v1","overrides":[{"metric":"volume_growth","period":"FY2027E","value":-1}]}'
```

Flat `%` overrides use **percentage points** (`-1` = -1.0pp, stored as `-0.01` in the scenario config). Days, RMB 100m, and RMB thousand/vehicle are used as-is.

### Optional LLM assumption compiler

Disabled by default. Live calls require **all** of: `ENABLE_LLM=1`, `DEEPSEEK_API_KEY`, and an explicit `--allow-data-egress` flag. The base URL is allowlisted to DeepSeek; the key is never logged. The LLM only proposes JSON assumptions; the deterministic engine remains the sole calculator.

```bash
cp .env.example .env              # fill DEEPSEEK_API_KEY
set -a; source .env; set +a
export ENABLE_LLM=1

# propose -> validate -> evaluate -> human-approved batch write
python -m finval.agent.assumptions propose --company 002594 \
  --filing h1_2026 --pages 10-30 --scenario base \
  --out output/002594/proposals/h1_2026.json --allow-data-egress

python -m finval.agent.assumptions validate \
  --file output/002594/proposals/h1_2026.json

python -m finval.agent.assumptions evaluate \
  --file output/002594/proposals/h1_2026.json --scenario scenario:base:v1

python -m finval.agent.assumptions apply \
  --file output/002594/proposals/h1_2026.json \
  --scenario scenario:base:v1 --actor analyst:you --approve
```

Safety properties:

- Every proposal needs driver/period/unit/range validation and at least one citation.
- Citations must appear on the cited PDF page; otherwise the proposal is rejected.
- `apply` requires explicit human `--approve`; rejected proposals block the batch unless `--allow-partial` is given.
- Batch writes create **one** new Scenario version and one `UpdateAssumptions` action with `batch_id`, proposal IDs, citations, and agent metadata.
- Approval chain: `UpdateAssumptions` → `ApproveScenario` → `PublishValuation`, sharing the same `batch_id`.

Monitoring is read-only:

```bash
python -m finval.agent.monitor check --company 002594 \
  --scenario scenario:base:v1 \
  --out output/002594/monitor.json \
  --proposals-out output/002594/monitor_proposals.json
```

It compares latest sales/inventory/receivables/contract-liability/capex/R&D/margin/FCF data with the current assumptions, flags threshold breaches, and emits low-confidence candidate proposals that must still pass validation and human approval.

See [docs/security/LLM_SECURITY.md](docs/security/LLM_SECURITY.md) for the security model and [docs/ontology/DEMO.md](docs/ontology/DEMO.md) for the ontology demo script.

## Data sources

- Financial statements and monthly sales: cninfo official disclosures.
- Historical A-share prices: Eastmoney daily data (unadjusted for market cap; adjusted for returns).
- Events: guidance, corporate actions, policy, and rate events with official source URLs in `config/events/002594_events.yaml`.
- Filing metadata (URL, announcement date, SHA-256, bytes, period, local path): `data/catalog/002594_filings.json`.
- Extracted long-form facts: `data/extracted/002594/facts.csv`, about 4,513 rows with page, raw label, original unit, and normalized value.

## Key conventions

- **Units:** reports are in RMB thousand or RMB; internally normalized to RMB thousand; displayed in RMB 100 million.
- **Statements:** consolidated statements only; parent-company statements and equity changes are not parsed.
- **Segments:** auto-segment revenue includes vehicles, batteries, components, and after-sales. Do not use segment revenue / volume as vehicle ASP; vehicle ASP is disclosed only in the annual “NEV vehicles and parts” table.
- **Segment profit:** adjusted segment profit is not EBIT; it must bridge through auto + electronics + eliminations to consolidated profit before tax.
- **Capacity:** FY2025 “capacity” is defined as reported-period output, not actual capacity. The system does not publish a capacity-utilization metric; it uses an explicit representative-plant model.
- **Cost detail:** the company does not disclose material/labor/depreciation splits, battery cost per kWh, or per-vehicle BOM. Unit cost stops at segment/per-vehicle level; fixed/variable splits are marked as estimates.
- **Cash:** statement “cash and cash equivalents” differs from balance-sheet “monetary funds” due to restricted cash and accrued interest; the audit trail keeps the reconciliation.
- **Restatements and splits:** FY2024 annual report reclassified FY2023 warranty costs; FY2025 annual report restated 2024 comparatives; EPS is not comparable across the 3-for-1 split.
- **Quarterly data:** 2026 H1 and Q3 reports are unaudited.
- **Event windows:** 1/5/20-day event metrics use the window end as `known_at`; short windows are marked `truncated_5d` / `truncated_20d`.

## Architecture

```
finval/
├── filings/      # cninfo lookup, PDF download, catalog
├── extract/      # coordinate-aware statements, notes, monthly sales, validation
├── normalize/    # unified dataset, period/scope mapping
├── analysis/     # historical metrics, unit economics, diagnostics, valuation, events
├── model/        # scenario drivers, three-statement forecast, balance checks
├── market/       # historical price download
├── ontology/     # objects, links, metrics, assumptions, actions, SQL API, dashboards
├── agent/        # JSON tool gateway, assumption compiler CLI, monitor
├── report/       # Chinese Markdown/HTML, charts, Excel
└── llm/          # optional proposal client, schema validation, PDF citation checks
```

Configuration lives in `config/`: company page maps (`companies/002594.yaml`), account aliases (`chart_of_accounts.yaml`), scenarios (`scenarios/{base,bear,bull}.yaml`), events (`events/002594_events.yaml`), and ontology registries (`ontology/`).

## Outputs

`python -m finval report` writes to `output/002594/<run_id>/`:

- `report_zh.html` / `report_zh.md` — self-contained Chinese report
- `model.xlsx` — historical statements, unit economics, monthly sales, scenarios, valuation, events, manufacturing, diagnostics, audit
- `forecast_{base,bear,bull}_{is,bs,cf,checks}.csv`
- `valuation_*.csv`, `valuation_history_*.csv`, `event_market_cap*.csv`, `manufacturing_*.csv`, `lagged_*.csv`
- `valuation_dashboard.html` — offline interactive dashboard with embedded Plotly and CJK fonts
- `audit.json` and `charts/`

Ontology outputs live in `data/ontology/002594/`: JSONL objects/links/typed tables, `manifest.json`, `parity.json`, `MIGRATION.md`, the action ledger, and the static ontology browser.

## Tests

```bash
pytest -q
```

Current suite: **213 passed**. Coverage includes golden values and accounting identities for 19 periodic reports, monthly-sales cross-checks, unit-economics and segment bridges, scenario balance/cash checks, valuation TTM and event windows, unit/restatement handling, JSON/overrides, proposal schema and PDF citation verification, batch actions, and monitor candidates.

## Extending to other companies

1. Add `config/companies/<code>.yaml` with the cninfo org ID, filing URLs, PDF page maps, and note page maps.
2. Add company-specific account aliases to `config/chart_of_accounts.yaml`.
3. Run `fetch`, `extract`, `validate`, `analyze`, and `report`.
4. Review page maps and unmapped accounts in the audit output. PDF layouts change by company and year; the parser fails loudly rather than dropping unmapped accounts.

The current analytics and ontology layers still contain BYD-specific assumptions and paths; broad multi-company support needs a further de-hardcoding pass.

## Limitations and disclaimer

- **No DCF.** Valuation uses multiples, exit P/E, and market-implied expectations.
- **No real-time or consensus data.** Prices are historical/point-in-time snapshots; scenarios are assumptions, not forecasts.
- **Single-company reference case.** Page maps and several analytics paths are configured for BYD.
- **Public data only.** No factory-level, vehicle-level, channel-inventory, or supplier data is fabricated.
- **Not investment advice.** Actual results may differ materially due to price competition, trade policy, FX, raw materials, utilization, and accounting estimates.
