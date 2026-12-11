# Changelog

## 2026-12-11 — Research memory, replay and review cards v2

### Added

- **Research memory layer** — sovereign per-role CMB stores, L1/L2/L3 evidence verification, promotion ledger, shared memory, conflicts, governance views and conditional consumption records.
- **Independent personas** — financial-conservative, strategic-expansionist, governance-skeptic and macro-cycle analysts, plus an evidence auditor; 19 curated real-quote CMBs, 7 corroborated across independent roots.
- **Document ingestion** — local/HTTP source registration, charset-aware text extraction, source plans, batch ingestion and evidence backfill.
- **Replay layer** — monthly-sales, earnings and guidance replays; market/sector-adjusted consensus checks; paper trades; reasoning records; replay ontology, timeline queries, narrative drafting/approval and a six-stage HTML visualization.
- **Review knowledge cards** — conditional event → price/volume reaction cards with a four-step candidate logic chain, explicit assumptions and falsifiers, primary/competing mechanisms, and logic-chain failure counterexamples.
- **Unified cockpits** — research/agent/valuation cockpit and review cockpit; both self-contained offline HTML with embedded CJK fonts.

### Changed

- Review cards moved from statistical hypothesis testing to **descriptive conditional evidence**:
  - removed `p`/`q` values, exact sign tests, BH correction, hypothesis-test fields and walk-forward backtest from the card pipeline;
  - price reaction now uses `ar_sector` (market + industry OLS residual) only, with raw/market values retained for audit;
  - added event-window **volume reaction** (event-window average volume / trailing 20-day baseline);
  - cards record `claim`, `direction_reconciliation`, `logic_chain`, `assumptions`, `mechanisms`, `counterexamples`, `counterexample_search`, `decision_guidance` and `lineage`;
  - card status is `draft`/`documented`/`approved`; promotion requires structural completeness and explicit human approval, not a significance threshold.
- Review coverage remains **2022-04 to 2026-11**; earlier listing-history nodes are held in the CMB research memory, not in event-study cards.

### Verified

- 19 shared CMBs; 28 evidence rows; L1 28/28, L2 17 supports + 11 partial, 0 contradictions; 19 promotions; PGlite check PASS.
- 51 events; 7 review cards, all `documented`; 3 low-sample cards; 25 counterexamples; 17 fragile events; **0 cards approved**.
- 3 governance views; 3 conditional consumption proposals; 0 accepted.
- 352 tests pass.

### Known limits

- Event-study price residuals are conditional associations, not causal estimates.
- Review coverage starts in 2022 because the local event/market window starts there; it is not a full post-2011 listing history.
- Volume is own-baseline abnormal volume, not market/industry adjusted; splits, index flows and block trades can distort it.
- No consensus/expectations, intraday timing, short-interest, positioning or options data.
- Governance views and consumption remain low-sample and exploratory.

## Earlier milestones

See [docs/research/README.md](docs/research/README.md) and [docs/research/ACCEPTANCE.md](docs/research/ACCEPTANCE.md) for the P0–P6 research-memory milestones and acceptance scenarios.
