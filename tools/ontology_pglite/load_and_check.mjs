import { PGlite } from '@electric-sql/pglite';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '../..');
const cliArgs = process.argv.slice(2);
const bundleDir = cliArgs[0]
  ? path.resolve(cliArgs[0])
  : path.join(root, 'data', 'ontology', '002594');
const schemaPath = path.join(root, 'docs', 'ontology', 'schema.sql');
const outPath = cliArgs[1]
  ? path.resolve(cliArgs[1])
  : path.join(bundleDir, 'pglite_check.json');
fs.mkdirSync(path.dirname(outPath), { recursive: true });

const readJsonl = (name) => {
  const text = fs.readFileSync(path.join(bundleDir, name), 'utf8').trim();
  return text ? text.split('\n').map((line) => JSON.parse(line)) : [];
};

const objects = readJsonl('objects.jsonl');
const links = readJsonl('links.jsonl');
const companies = readJsonl('companies.jsonl');
const securities = readJsonl('securities.jsonl');
const segments = readJsonl('segments.jsonl');
const filings = readJsonl('filings.jsonl');
const facts = readJsonl('facts.jsonl');
const metricDefinitions = readJsonl('metric_definitions.jsonl');
const metricValues = readJsonl('metric_values.jsonl');
const events = readJsonl('events.jsonl');
const scenarios = readJsonl('scenarios.jsonl');
const valuations = readJsonl('valuations.jsonl');
const assumptions = readJsonl('assumptions.jsonl');

const actionsDir = path.join(bundleDir, 'actions');
const hasActions = fs.existsSync(actionsDir);
const readActionJsonl = (name) => {
  const file = path.join(actionsDir, name);
  if (!fs.existsSync(file)) return [];
  const text = fs.readFileSync(file, 'utf8').trim();
  return text ? text.split('\n').map((line) => JSON.parse(line)) : [];
};
const actionObjects = readActionJsonl('objects.jsonl');
const actionLinks = readActionJsonl('links.jsonl');
const actionScenarios = readActionJsonl('scenarios.jsonl');
const actionAssumptions = readActionJsonl('assumptions.jsonl');
const actionValuations = readActionJsonl('valuations.jsonl');
const actionLog = readActionJsonl('action_log.jsonl');
const actionStatusFile = path.join(actionsDir, 'status.json');
const actionStatus = fs.existsSync(actionStatusFile)
  ? JSON.parse(fs.readFileSync(actionStatusFile, 'utf8'))
  : { scenarios: {}, valuations: {} };
const allObjects = [...objects, ...actionObjects];
const allLinks = [...links, ...actionLinks];
const allScenarios = [...scenarios, ...actionScenarios];
const allAssumptions = [...assumptions, ...actionAssumptions];
const allValuations = [...valuations, ...actionValuations];

const columns = {
  object: ['object_id', 'object_type', 'created_at', 'created_by'],
  object_version: ['object_id', 'version', 'display_name', 'properties', 'valid_from', 'valid_to', 'known_at', 'recorded_at', 'recorded_by', 'supersedes_version', 'change_reason'],
  company: ['object_id', 'version', 'legal_name', 'industry', 'reporting_currency', 'fiscal_year_end', 'status'],
  security: ['object_id', 'version', 'company_id', 'ticker', 'exchange', 'currency', 'share_class', 'listed_date', 'status'],
  segment: ['object_id', 'version', 'company_id', 'segment_key', 'name', 'segment_type'],
  filing: ['object_id', 'version', 'company_id', 'doc_id', 'doc_type', 'period', 'announce_date', 'title', 'source_url', 'sha256', 'file_path', 'unit', 'page_count', 'supersedes_id'],
  fact: ['object_id', 'version', 'filing_id', 'statement', 'account_key', 'account_label', 'period', 'column_role', 'value', 'unit', 'unit_multiplier', 'source_page', 'source_label', 'assertion_type', 'supersedes_id', 'properties'],
  metric_definition: ['metric_key', 'definition_version', 'label', 'unit', 'grain', 'assertion_type', 'formula', 'depends_on_metrics', 'inputs', 'source', 'description', 'status', 'effective_from'],
  metric_value: ['object_id', 'version', 'metric_key', 'definition_version', 'as_of', 'period', 'scope', 'value', 'unit', 'assertion_type', 'inputs', 'formula_hash', 'computed_at', 'supersedes_id'],
  event: ['object_id', 'version', 'company_id', 'event_key', 'event_type', 'announce_date', 'effective_date', 'market_reaction_date', 'title', 'source_url', 'source_filing_id', 'status', 'mechanical', 'direction', 'summary', 'properties'],
  scenario: ['object_id', 'version', 'company_id', 'name', 'scenario_version', 'status', 'as_of', 'owner', 'currency', 'drivers', 'approved_by', 'approved_at', 'supersedes_id'],
  valuation: ['object_id', 'version', 'security_id', 'scenario_id', 'as_of', 'price', 'shares', 'market_cap', 'pe', 'pb', 'implied_roe', 'expected_return', 'status', 'published_at', 'inputs', 'supersedes_id'],
  link: ['from_object_id', 'link_type', 'to_object_id', 'properties', 'source_id', 'confidence', 'valid_from', 'valid_to', 'known_at', 'recorded_at', 'recorded_by', 'version'],
  assumption: ['object_id', 'version', 'scenario_id', 'target_object_id', 'metric_key', 'metric_definition_version', 'period', 'value', 'unit', 'method', 'confidence', 'owner', 'rationale', 'supersedes_id'],
  action_log: ['action_type', 'actor', 'actor_role', 'input', 'output_object_id', 'status', 'reason', 'created_at'],
};

async function insertRows(tx, table, rows, cols, options = {}) {
  const jsonbCols = options.jsonbCols ?? new Set();
  const arrayCols = options.arrayCols ?? new Set();
  for (const row of rows) {
    const placeholders = cols.map((col, i) => {
      if (jsonbCols.has(col)) return `$${i + 1}::jsonb`;
      if (arrayCols.has(col)) return `ARRAY(SELECT jsonb_array_elements_text($${i + 1}::jsonb))`;
      return `$${i + 1}`;
    });
    const params = cols.map((col) => {
      const value = row[col];
      if (jsonbCols.has(col) || arrayCols.has(col)) {
        if (value == null) return arrayCols.has(col) ? '[]' : null;
        return JSON.stringify(value);
      }
      return value ?? null;
    });
    await tx.query(`insert into ${table} (${cols.join(',')}) values (${placeholders})`, params);
  }
}

const db = new PGlite();
const checks = [];
const addCheck = (name, passed, expected = null, actual = null, detail = null, knownGap = false) => {
  checks.push({ name, passed: Boolean(passed), expected, actual, detail, known_gap: Boolean(knownGap) });
};

const scalar = async (sql, params = []) => {
  const result = await db.query(sql, params);
  return result.rows[0] ? Object.values(result.rows[0])[0] : null;
};

try {
  await db.exec(fs.readFileSync(schemaPath, 'utf8'));

  await db.transaction(async (tx) => {
    await insertRows(tx, 'ontology_object', allObjects, columns.object);
    await insertRows(tx, 'ontology_object_version', allObjects, columns.object_version, { jsonbCols: new Set(['properties']) });
    await insertRows(tx, 'company', companies, columns.company);
    await insertRows(tx, 'security', securities, columns.security);
    await insertRows(tx, 'segment', segments, columns.segment);
    await insertRows(tx, 'filing', filings, columns.filing);
    await insertRows(tx, 'fact', facts, columns.fact, { jsonbCols: new Set(['properties']) });
    await insertRows(tx, 'metric_definition', metricDefinitions, columns.metric_definition, { arrayCols: new Set(['depends_on_metrics', 'inputs']) });
    await insertRows(tx, 'metric_value', metricValues, columns.metric_value, { jsonbCols: new Set(['inputs']) });
    await insertRows(tx, 'event', events, columns.event, { jsonbCols: new Set(['properties']) });
    await insertRows(tx, 'scenario', allScenarios, columns.scenario, { jsonbCols: new Set(['drivers']) });
    await insertRows(tx, 'valuation', allValuations, columns.valuation, { jsonbCols: new Set(['inputs']) });
    await insertRows(tx, 'ontology_link', allLinks, columns.link, { jsonbCols: new Set(['properties']) });
    await insertRows(tx, 'assumption', allAssumptions, columns.assumption);
    await insertRows(tx, 'ontology_action_log', actionLog, columns.action_log, { jsonbCols: new Set(['input']) });
  });

  for (const [objectId, change] of Object.entries(actionStatus.scenarios || {})) {
    await db.query(
      `update scenario set status = $1, approved_by = $2, approved_at = $3 where object_id = $4`,
      [change.status, change.approved_by, change.approved_at, objectId]
    );
  }
  for (const [objectId, change] of Object.entries(actionStatus.valuations || {})) {
    await db.query(
      `update valuation set status = $1, published_at = $2 where object_id = $3`,
      [change.status, change.published_at, objectId]
    );
  }

  const counts = {
    objects: await scalar('select count(*)::int from ontology_object'),
    object_versions: await scalar('select count(*)::int from ontology_object_version'),
    links: await scalar('select count(*)::int from ontology_link'),
    facts: await scalar('select count(*)::int from fact'),
    filings: await scalar('select count(*)::int from filing'),
    events: await scalar('select count(*)::int from event'),
    metric_definitions: await scalar('select count(*)::int from metric_definition'),
    metric_values: await scalar('select count(*)::int from metric_value'),
    scenarios: await scalar('select count(*)::int from scenario'),
    valuations: await scalar('select count(*)::int from valuation'),
    action_log: await scalar('select count(*)::int from ontology_action_log'),
  };
  const expectedCounts = {
    objects: allObjects.length,
    object_versions: allObjects.length,
    links: allLinks.length,
    facts: facts.length,
    filings: filings.length,
    events: events.length,
    metric_definitions: metricDefinitions.length,
    metric_values: metricValues.length,
    scenarios: allScenarios.length,
    valuations: allValuations.length,
    action_log: actionLog.length,
  };
  for (const key of Object.keys(expectedCounts)) {
    addCheck(`count:${key}`, counts[key] === expectedCounts[key], expectedCounts[key], counts[key]);
  }

  const factDiff = await scalar(`
    select coalesce(max(abs(value * unit_multiplier - (properties->>'value_kyuan')::numeric)), 0)::float
    from fact
  `);
  addCheck('fact_value_parity_kyuan', factDiff <= 1e-6, 0, factDiff);

  const badEndpoints = await scalar(`
    select count(*)::int
    from ontology_link l
    left join ontology_object f on f.object_id = l.from_object_id
    left join ontology_object t on t.object_id = l.to_object_id
    where f.object_id is null or t.object_id is null
  `);
  addCheck('link_endpoints_exist', badEndpoints === 0, 0, badEndpoints);

  const badLinkTypes = await scalar(`
    select count(*)::int
    from ontology_link l
    left join ontology_link_type lt on lt.link_type = l.link_type
    where lt.link_type is null
  `);
  addCheck('link_types_known', badLinkTypes === 0, 0, badLinkTypes);

  const typedTables = {
    company: 'Company', security: 'Security', segment: 'Segment', filing: 'Filing',
    fact: 'Fact', metric_value: 'Metric', event: 'Event', scenario: 'Scenario',
    valuation: 'Valuation',
  };
  let typedMismatch = 0;
  for (const [table, type] of Object.entries(typedTables)) {
    typedMismatch += await scalar(`
      select count(*)::int
      from ${table} x
      join ontology_object o on o.object_id = x.object_id
      where o.object_type <> $1
    `, [type]);
  }
  addCheck('typed_object_type_mismatch', typedMismatch === 0, 0, typedMismatch);

  const duplicateMetricKeys = await scalar(`
    select count(*)::int from (
      select metric_key, as_of, coalesce(scope, ''), count(*) c
      from metric_value
      group by metric_key, as_of, coalesce(scope, '')
      having count(*) > 1
    ) d
  `);
  addCheck('metric_business_keys_unique', duplicateMetricKeys === 0, 0, duplicateMetricKeys);

  const missingDefinitions = await scalar(`
    select count(*)::int
    from metric_value mv
    left join metric_definition md
      on md.metric_key = mv.metric_key and md.definition_version = mv.definition_version
    where md.metric_key is null
  `);
  addCheck('metric_values_have_definitions', missingDefinitions === 0, 0, missingDefinitions);

  const asOfCount = await scalar(`select count(*)::int from ontology_objects_as_of('2026-07-01T00:00:00Z')`);
  addCheck('as_of_function_returns_objects', asOfCount > 0, '>0', asOfCount);

  const lineageRows = await db.query(`
    select dependency_id, depth
    from ontology_metric_lineage('metric:pe_ttm_a:2026-06-30:v1', 5)
    order by depth, dependency_id
  `);
  addCheck('lineage_function_returns_dependencies', lineageRows.rows.length > 0, '>0', lineageRows.rows.length);

  const ttmH1 = await scalar(`select ontology_ttm('H1_2026', 'net_profit_parent')::float`);
  addCheck('ttm_function_h1_2026', Math.abs(ttmH1 - 29433897) < 1, 29433897, ttmH1);
  const ttmFY = await scalar(`select ontology_ttm('FY2025', 'net_profit_parent')::float`);
  addCheck('ttm_function_fy2025', Math.abs(ttmFY - 32619022) < 1, 32619022, ttmFY);
  const ttmAsOf = await scalar(`select ontology_ttm('H1_2026', 'net_profit_parent', 'is', '2026-07-01T00:00:00Z')`);
  addCheck('ttm_function_no_lookahead', ttmAsOf === null, null, ttmAsOf);

  const eventImpact = await scalar(`
    select count(*)::int
    from event e
    cross join lateral ontology_event_impact(e.object_id) x
    where e.announce_date = '2026-08-29' and e.event_type = 'earnings'
  `);
  addCheck('event_impact_function_rows', eventImpact === 14, 14, eventImpact);

  const valuationRows = await scalar(`
    select count(*)::int
    from ontology_valuation('security:002594.SZ', 'scenario:base:v1', '2026-12-01')
  `);
  addCheck('valuation_function_rows', valuationRows === 1, 1, valuationRows);

  const q1 = await db.query(`
    select mv.metric_key, mv.value, mv.unit
    from event e
    join ontology_link l on l.from_object_id = e.object_id and l.link_type = 'HAS_IMPACT'
    join metric_value mv on mv.object_id = l.to_object_id
    where e.announce_date = '2026-08-29' and e.event_type = 'earnings'
      and mv.metric_key in (
        'event_price_1d','event_price_5d','event_price_20d',
        'event_pe_jump_1d','event_pe_jump_5d','event_pe_jump_20d'
      )
    order by mv.metric_key
  `);
  addCheck('acceptance_q1_h1_2026_windows', q1.rows.length === 6, 6, q1.rows.length, q1.rows);

  const q2 = await db.query(`
    select mv.metric_key, mv.value
    from event e
    join ontology_link l on l.from_object_id = e.object_id and l.link_type = 'HAS_IMPACT'
    join metric_value mv on mv.object_id = l.to_object_id
    where e.announce_date = '2026-08-29' and e.event_type = 'earnings'
      and mv.metric_key in (
        'event_mc_change_yi','event_mc_change_5d_yi','event_mc_change_20d_yi',
        'event_price_effect_yi','event_share_effect_yi',
        'event_fundamental_effect_yi','event_rerating_effect_yi'
      )
    order by mv.metric_key
  `);
  addCheck('acceptance_q2_h1_2026_market_cap_bridge', q2.rows.length === 7, 7, q2.rows.length, q2.rows);

  const q3 = await db.query(`
    select vd.scenario_name, vd.pe, vd.pb, vd.implied_roe, vd.expected_return,
           v.inputs->'periods'->'FY2027E' as fy2027e,
           v.inputs->'periods'->'FY2030E' as fy2030e
    from v_valuation_detail vd
    join valuation v on v.object_id = vd.valuation_id
    where vd.scenario_name = 'base'
      and vd.scenario_version = (
        select max(sc2.scenario_version) from scenario sc2 where sc2.name = 'base'
      )
  `);
  addCheck('acceptance_q3_base_scenario_valuation', q3.rows.length === 1, 1, q3.rows.length, q3.rows);

  const q4 = await db.query(`
    select mv.metric_key, mv.value
    from event e
    join ontology_link l on l.from_object_id = e.object_id and l.link_type = 'HAS_IMPACT'
    join metric_value mv on mv.object_id = l.to_object_id
    where e.announce_date = '2025-07-29' and e.mechanical = true
      and mv.metric_key in ('event_price_1d','event_price_effect_yi','event_share_effect_yi','event_pe_jump_1d')
    order by mv.metric_key
  `);
  addCheck('acceptance_q4_split_is_mechanical', q4.rows.length === 4, 4, q4.rows.length, q4.rows);

  const q5 = await db.query(`
    select count(*)::int as action_count from ontology_action_log
    where action_type in ('UpdateAssumption', 'UpdateAssumptions')
  `);
  addCheck(
    'acceptance_q5_assumption_audit_available',
    q5.rows[0].action_count > 0,
    '>0',
    q5.rows[0].action_count,
    hasActions
      ? 'demo action ledger loaded; Q5 should return the UpdateAssumption(s) record'
      : 'known gap: no action ledger found',
    !hasActions
  );

  const peCheck = await scalar(`
    select value from metric_value where metric_key='pe_ttm_a' and as_of='2026-12-01'
  `);
  addCheck('db_pe_ttm_a_current', Math.abs(peCheck - 21.946420) < 1e-5, 21.946420, peCheck);
  const eventCheck = await scalar(`
    select value from metric_value where metric_key='event_price_20d' and as_of='2026-08-29'
  `);
  addCheck('db_event_price_20d_h1_2026', Math.abs(eventCheck - (-11.1568)) < 1e-3, -11.1568, eventCheck);
  const valuationCheck = await scalar(`
    select pe from valuation where scenario_id='scenario:base:v1'
  `);
  addCheck('db_base_valuation_pe', Math.abs(valuationCheck - 18.583199) < 1e-5, 18.583199, valuationCheck);

  const knownGaps = checks.filter((c) => c.known_gap && !c.passed).map((c) => c.name);
  const report = {
    engine: 'PGlite (PostgreSQL-compatible WASM)',
    generated_at: new Date().toISOString(),
    counts,
    checks,
    known_gaps: knownGaps,
    passed: checks.every((c) => c.passed || c.known_gap),
  };
  fs.writeFileSync(outPath, JSON.stringify(report, null, 2) + '\n');
  console.log(JSON.stringify({
    passed: report.passed,
    counts,
    failed: checks.filter((c) => !c.passed && !c.known_gap).map((c) => c.name),
    known_gaps: knownGaps,
  }, null, 2));
  if (!report.passed) process.exit(1);
} catch (error) {
  console.error('PGLITE CHECK ERROR:', error);
  process.exit(1);
}
