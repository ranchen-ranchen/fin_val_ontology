# Replay Ontology Extension

The MVP replay writes its point-in-time research state into an ontology
extension. The goal is not another report: it is a **replayable object
network** that answers "what did the AI know, expect, decide and trade at
time T?"

## New object types

| Object type | ID prefix | What it stores |
|---|---|---|
| `FrameworkSnapshot` | `framework:` | Latest announced report, TTM revenue/NP, P/E, P/B, NP per vehicle, persistence assumption |
| `ConsensusSnapshot` | `consensus:` | Market cap, price/shares, implied ROE, implied 2030 NP at exit multiples |
| `EventAssessment` | `assessment:` | Event, impact, raw/adjusted reaction, assessment label, decision |
| `TradeRecord` | `trade:` | Paper entry/exit, return, P&L, exit reason, postmortem |

The four types extend the core 10-type vocabulary; the core bundle is
unchanged. `Event` objects are written by the archive. `Company`, `Security`,
`Filing` and `Fact` objects are **not copied**: the archive references the core
bundle and records the referenced IDs in `external_objects.jsonl`.

## New link types

| Link | From → To | Meaning |
|---|---|---|
| `FRAMEWORK_OF` | FrameworkSnapshot → Company | Framework belongs to the company |
| `CONSENSUS_OF` | ConsensusSnapshot → FrameworkSnapshot | Consensus is conditional on the framework |
| `ASSESSES` | EventAssessment → Event | Assessment evaluates the event |
| `USES_CONSENSUS` | EventAssessment → ConsensusSnapshot | Assessment uses the pre-event consensus |
| `EXECUTES` | TradeRecord → EventAssessment | Trade executes the assessment |
| `TRADES_SECURITY` | TradeRecord → Security | Trade instrument |
| `DERIVED_FROM` | FrameworkSnapshot / ConsensusSnapshot → Fact | Snapshot is computed from these core fact cells |
| `EVIDENCED_BY` | Event → Filing | Filing that evidences the event |
| `CONSENSUS_FOR` | ConsensusSnapshot → Security | Security whose market cap the consensus is for |

Existing `AFFECTS` links the event to the company.

## Core lineage

Every framework snapshot carries:

- `source_filing_id` — the latest announced periodic report;
- `source_filing_sha256` — the PDF hash recorded in the filing catalog;
- `ttm_np_components` / `ttm_revenue_components` — the exact core fact IDs
  used by TTM = prior FY + current YTD − prior YTD;
- `parent_equity_fact_id` — the balance-sheet cell behind P/B.

`DERIVED_FROM` links make the same lineage queryable. The third TTM component
is a `prior`-column fact and is **subtracted**; this is encoded in the fact ID's
column role and used by the cross-layer parity check.

Event evidence is recorded as `event.filing_id`, `event.pdf_page` and
`event.filing_sha256`, with an `EVIDENCED_BY` link. Guidance PDFs are outside
the filing catalog in this project, so guidance events deliberately carry no
core filing link rather than a fabricated one.

## SQL surface

The replay types have typed tables and triggers in
[`docs/ontology/schema.sql`](../ontology/schema.sql):

| Table | Key columns |
|---|---|
| `framework_snapshot` | company, event type, as-of, latest report, source filing, TTM NP/revenue, component fact arrays, parent-equity fact, P/E, P/B, NP per vehicle |
| `consensus_snapshot` | framework, market cap, price/shares, implied ROE, implied 2030 NP |
| `event_assessment` | event, framework, consensus, label, decision, reasoning ID |
| `trade_record` | assessment, security, entry/exit, return, P&L, exit reason |
| `replay_action_log` | action type (`RecordAssessment`, `ExecuteTrade`, `ApproveNarrative`), actor, input, output object, run |

Triggers reuse `ontology_enforce_typed_object_type()` to ensure each typed row
points at the right ontology object. Two SQL read models are provided:

- `v_replay_timeline` — all assessments with their trade fields and both
  `assessment_known_at` / `trade_known_at` dates.
- `ontology_replay_timeline(cutoff date)` — the same timeline filtered by
  `known_at`, so a trade outcome is null before its exit date.

`monthly` is added to the `event` table's event-type check; the core event types
are otherwise unchanged.

## IDs

```
framework:002594:2025-03-04:monthly:v1
consensus:002594:2025-03-04:monthly:v1
event:2025-03-04:monthly:2025-02
assessment:002594:2025-03-04:monthly:2025-02:v1
trade:002594:2025-03-04:monthly:2025-02:v1
reasoning:20261209T193509:2025-03-04:monthly:2025-02
```

IDs are deterministic and human-readable. The event type is part of the ID,
so monthly/earnings/guidance events on the same date cannot collide. A
re-archive increments the trailing `:vN` and sets `supersedes_id` to the
previous object ID; `as_of`/timeline queries collapse the chain to the latest
version.

## Bitemporal semantics

- `FrameworkSnapshot`, `ConsensusSnapshot`, `EventAssessment`, `Event`:
  `valid_from = known_at = event day`. These are decision-time objects.
- `TradeRecord`: `valid_from = entry_day`, `known_at = exit_day`. The outcome
  is not visible in an `as_of` query before the exit.
- `ReasoningRecord` (JSONL): `decision_known_at = event day`,
  `outcome_known_at = exit day` (or null for no-trade events).

This is why an `as_of` query can separate "what was decided" from "what
happened".

## Version chain

Archive runs are append-only. Before writing, `archive_replay` scans existing
archives for the highest version of each logical snapshot and:

- embeds the next version in the object ID
  (`framework:002594:2025-03-04:monthly:v2`);
- stores `version = 2` and `supersedes_id = ...:v1`;
- writes to a unique directory (`<run_id>_r2`) instead of overwriting.

`supersedes_version` is left null because the ID-versioned object has no
`(object_id, version=1)` row; this mirrors the core Scenario/Metric convention,
where `supersedes_id` points at the previous object ID. Timeline queries use
the highest version per logical key, so a re-archive does not duplicate rows.

## Replay action ledger

`action_log.jsonl` records the actions the archive performs:

- `RecordAssessment` for every event assessment;
- `ExecuteTrade` for every executed paper trade;
- `ApproveNarrative` for every approved narrative (with reviewer/reason).

The ledger is loaded into `replay_action_log` and checked so every current
assessment has a `RecordAssessment` entry.

## Commands

```bash
# Archive one replay run (monthly, earnings or guidance)
python -m finval mvp-archive --run-dir output/002594/mvp/<run_id>

# Query the combined archive at a date
python -m finval mvp-timeline --company 002594 --as-of 2026-09-04
python -m finval mvp-timeline --company 002594 --event-type monthly --json
```

Default archive root: `data/ontology/002594/replay/<run_id>/`.

## Archive layout

```
data/ontology/002594/replay/<run_id>/
  objects.jsonl
  links.jsonl
  events.jsonl
  frameworks.jsonl
  consensuses.jsonl
  assessments.jsonl
  trades.jsonl
  external_objects.jsonl  # core company/security/filing/fact references
  action_log.jsonl        # replay action ledger
  reasoning.jsonl
  narratives.jsonl        # approved narratives only
  manifest.json
```

`manifest.json` records counts, parity checks, `as_of_min/max`, source run and
schema versions.

## Current archive

The default store contains:

- 21 monthly-sales events (2025-02 .. 2026-10);
- 18 earnings events (2022 .. 2026);
- 7 guidance events (2022 .. 2026);
- current view: 185 logical objects (555 stored versions), 1,555 unique links,
  117 external core objects, 46 reasoning records, 94 actions, 1 paper trade.
- the v1/v2 archives remain for audit; the current snapshots are v3 with
  `supersedes_id` pointing at v2 (and v2 at v1).
- Approved narratives are archived only after human review; the default archive
  starts with none. See [NARRATIVE.md](NARRATIVE.md).

Example: at `as_of=2026-09-04`, the 2026-08 monthly assessment is visible but
the trade is hidden; at `as_of=2026-10-09`, the trade outcome becomes visible.

## Validation

`mvp-archive` runs `validate_replay_archive` before writing:

- object types are in the ontology vocabulary;
- object IDs start with the declared prefix;
- link types are declared;
- link endpoints match `LINK_ENDPOINTS`, including typed external core objects;
- every referenced object is either in the archive or declared in
  `external_objects.jsonl`;
- external core objects are not duplicated in the archive.

The replay tables/triggers are exercised in a separate PGlite database that
loads the referenced core objects, filings and facts alongside the replay
objects. The core 32-check run is unchanged; the replay block adds typed-row,
link-integrity, trade-visibility and cross-layer checks:

- TTM NP and revenue equal the signed sum of their component core facts;
- parent equity equals its core fact;
- consensus P/E equals market cap / TTM NP;
- source filing and event filing resolve, and their SHA-256 hashes match;
- `DERIVED_FROM`, `EVIDENCED_BY`, `CONSENSUS_FOR` links cover current
  snapshots/events;
- current assessments have `RecordAssessment` actions.

Current replay result: 580 loaded objects (117 core + 463 replay rows including
superseded versions), 1,555 links, 46 events, 138 frameworks, 138 consensuses,
138 assessments, 3 trade rows, 94 actions; all checks passing.

## Limitations

- The replay SQL phase uses a separate PGlite database; the core 32-check DB
  stays at the core bundle counts. Load the replay directory when you want to
  query the replay tables.
- The archive is stored under `data/ontology/002594/replay/` and kept separate
  from the core 6,413-object bundle to avoid ID collisions.
- `Company`, `Security`, `Filing` and `Fact` are external references, not
  copies. Older v1 archives still contain Company/Security stubs; the store
  ignores them when the core reference exists.
- The version chain uses ID-embedded versions plus `supersedes_id`; it does not
  use the generic `supersedes_version` FK because the versioned object IDs are
  distinct. Superseded rows remain queryable in the replay DB.
- Guidance events have no core filing link because guidance PDFs are not in the
  filing catalog.
- Reasoning is stored as JSONL, not as a fifth object type. An assessment or
  trade references it via `reasoning_id`.
- `as_of` filtering uses `known_at`; it does not model "valid time" separately
  for every property. Objects are versioned as a whole.
