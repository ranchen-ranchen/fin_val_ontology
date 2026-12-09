# fin_val_ontology

[![tests](https://github.com/ranchen-ranchen/fin_val_ontology/actions/workflows/tests.yml/badge.svg)](https://github.com/ranchen-ranchen/fin_val_ontology/actions/workflows/tests.yml)
[![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue.svg)](LICENSE)

Auditable fundamentals, scenarios, and valuation for A-share companies, built from official filings. Reference case: **BYD (002594.SZ / 01211.HK)**, FY2022–2026 Q3.

The project separates three things:

- **Facts** come from official filings and keep their PDF page, raw label, original unit, and SHA-256.
- **Assumptions** are versioned, auditable objects; LLM-proposed assumptions carry citations and falsifiers.
- **Arithmetic** is deterministic Python. LLMs may propose assumptions; they never calculate or write back.

## Features

- **Filing pipeline** — download annual, interim, and quarterly reports plus monthly sales bulletins from cninfo; coordinate-aware extraction of the three statements and notes.
- **Unit economics** — per-vehicle revenue, cost, gross profit, capex, D&A, and working capital; volume/price and segment-profit bridges; plant payback.
- **Three-statement model** — FY2022–FY2025 normalization plus linked FY2026E–FY2030E base/bear/bull scenarios, with balance and cash checks.
- **Lagged pipeline** — items started but not yet in the P&L, such as CIP, inventory, prepayments, receivables, contract liabilities, and leases.
- **Valuation and events** — A/H prices, market cap, multiples, reverse-implied ROE, exit-P/E returns, historical multiples, event studies, and a market-cap bridge.
- **Operations** — production, sales, exports, turnover days, segment margins, capex/FCF/ROIC, and DuPont ROE; no fabricated capacity utilization.
- **Ontology and audit** — stable IDs, `valid_from` / `known_at`, versioned scenarios and assumptions, an append-only action ledger, metric → fact → filing lineage, and PGlite SQL checks.
- **Agent layer** — strict JSON CLI/tool gateway and an optional DeepSeek assumption compiler with schema and PDF citation verification.

Status: 43 cataloged filings, 4,513 extracted facts, 51 events, 6,413 ontology objects / 7,741 links, 213 tests. A real DeepSeek smoke test produced 16/16 schema-valid proposals and 26/26 verified citations; that validates the pipeline, not the economic assumptions.

## Quick start

Python 3.11+.

```bash
pip install -e ".[dev]"

# Core pipeline
python -m finval fetch --company 002594
python -m finval extract --company 002594
python -m finval validate --company 002594
python -m finval analyze --company 002594
python -m finval forecast --company 002594 --scenario base
python -m finval report --company 002594

# Optional: prices, valuation, operations, ontology, dashboards
python -m finval fetch-prices --company 002594 --start 2021-12-01
python -m finval lagged --company 002594
python -m finval valuation --company 002594
python -m finval valuation-history --company 002594
python -m finval ontology-migrate --company 002594
python -m finval ontology-dashboard --company 002594
python -m finval ontology-serve --port 8001   # local, read-only, no auth
```

The local API binds to `127.0.0.1` only. Do not expose it to a LAN or the public internet.

### JSON and agent workflows

```bash
python -m finval analyze --company 002594 --json
python -m finval forecast --company 002594 --scenario base --json
python -m finval.agent.tools list
python -m finval.agent.tools call rollforward --args '{"scenario_id":"scenario:base:v1"}'
```

Flat `%` overrides use percentage points (`-1` = -1.0pp). Scenario overrides can be a nested config fragment or a flat driver list.

The LLM compiler is disabled by default. Live calls require `ENABLE_LLM=1`, `DEEPSEEK_API_KEY`, and `--allow-data-egress`; the model only proposes JSON assumptions, and writes require explicit human approval. Workflow: `propose → validate → evaluate → apply --approve`. Every proposal needs driver/period/unit/range validation and at least one citation that appears on the cited PDF page. See [docs/security/LLM_SECURITY.md](docs/security/LLM_SECURITY.md) and [docs/ontology/DEMO.md](docs/ontology/DEMO.md).

## Data sources

- Financial statements and monthly sales: cninfo official disclosures.
- A-share prices: Eastmoney daily data; H-share quotes: Tencent; FX: Frankfurter.
- Events: guidance, corporate actions, policy, and rate events with official source URLs in `config/events/002594_events.yaml`.
- Filing metadata and extracted facts: `data/catalog/002594_filings.json` and `data/extracted/002594/facts.csv`.

### Third-party data terms

`data/market/*.csv` are point-in-time snapshots retrieved from Eastmoney and Tencent quote endpoints; filing-derived tables are extracted from cninfo public disclosures. They are included solely to make the demo reproducible. This repository does not grant any rights to that data, and use or redistribution remains subject to the original providers' terms. Filing PDFs are **not** redistributed; run `finval fetch` to download them from the official source.

## Conventions and limitations

- **Units:** normalized to RMB thousand internally, displayed in RMB 100 million. Consolidated statements only.
- **Segments:** auto-segment revenue includes vehicles, batteries, components, and after-sales; it is not vehicle ASP. Adjusted segment profit is not EBIT.
- **Capacity:** FY2025 "capacity" is reported-period output; the system does not publish a capacity-utilization metric.
- **Restatements:** FY2024 reclassified FY2023 warranty costs; FY2025 restated 2024 comparatives; EPS is not comparable across the 3-for-1 split. 2026 H1 and Q3 are unaudited.
- **Scope:** multiples, exit P/E, and market-implied views only; no DCF, consensus data, or real-time feed. Scenarios are assumptions, not forecasts. Not investment advice.
- **Single-company reference case:** page maps and several analytics paths are still BYD-specific.

## Architecture and outputs

`finval/` contains `filings/` (cninfo lookup and catalog), `extract/` (PDF → facts), `normalize/`, `analysis/` (unit economics, valuation, events), `model/` (three-statement scenarios), `market/`, `ontology/`, `agent/`, `report/`, and `llm/`. Configuration lives in `config/`.

`python -m finval report` writes a Chinese report (`report_zh.html` / `.md`), `model.xlsx`, scenario/valuation/operations CSVs, an offline Plotly dashboard, and an audit trail to `output/002594/<run_id>/`. Ontology bundles and the static browser live in `data/ontology/002594/`.

## Tests

The full suite has **213 tests**. Tests that need generated inputs are marked and skip with a clear reason when those inputs are absent.

```bash
# Full suite: requires `finval fetch` and `finval extract` first
pytest -q

# Unit-only suite: no downloaded filings or extracted data required
pytest -q -m "not requires_extracted and not requires_raw"
```

## Extending to other companies

1. Add `config/companies/<code>.yaml` with the cninfo org ID, filing URLs, and page maps.
2. Add company-specific account aliases to `config/chart_of_accounts.yaml`.
3. Run `fetch`, `extract`, `validate`, `analyze`, and `report`, then review page maps and unmapped accounts in the audit output.

The parser fails loudly on unmapped accounts; PDF layouts change by company and year.

## License

The source code and documentation in this repository are licensed under the [GNU Affero General Public License v3.0](LICENSE) (`AGPL-3.0-only`). This is required in part because the project depends on [PyMuPDF](https://pymupdf.readthedocs.io/), which is dual-licensed under AGPL-3.0 or a commercial Artifex license.

Third-party market data and filing content are **not** covered by this license; see [Third-party data terms](#third-party-data-terms).
