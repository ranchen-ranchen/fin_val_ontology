# PGlite ontology schema check

This directory runs `docs/ontology/schema.sql` in
[PGlite](https://github.com/electric-sql/pglite), a PostgreSQL-compatible
WASM build. It is a local verification harness, not the production database.

```bash
npm install
node load_and_check.mjs
# optional: isolated bundle and output path
node load_and_check.mjs /tmp/bundle /tmp/bundle/pglite_check.json
```

The script:

1. executes the full DDL, including triggers, JSONB, arrays and PL/pgSQL;
2. loads the JSONL bundle from `data/ontology/002594/`;
3. checks object/link/fact/metric counts and referential integrity;
4. exercises `ontology_objects_as_of`, `ontology_metric_lineage`,
   `ontology_ttm`, `ontology_event_impact` and `ontology_valuation`;
5. loads the action ledger from `data/ontology/002594/actions/` when present,
   including new Scenario versions, Assumptions and `UpdateAssumption` audit rows;
6. runs all five acceptance questions as SQL;
7. writes `pglite_check.json` (default: inside the bundle directory).

Run `python -m finval ontology-action --demo` before this script to generate
the demo action ledger. Without it, Q5 is reported as a known gap.
