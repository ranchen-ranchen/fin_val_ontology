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

const readJsonlFrom = (dir, name) => {
  const file = path.join(dir, name);
  if (!fs.existsSync(file)) return [];
  const text = fs.readFileSync(file, 'utf8').trim();
  return text ? text.split('\n').map((line) => JSON.parse(line)) : [];
};

const readJsonl = (name) => readJsonlFrom(bundleDir, name);

const dedupeById = (rows) => {
  const map = new Map();
  for (const row of rows) {
    const existing = map.get(row.object_id);
    if (!existing || (row.version ?? 1) >= (existing.version ?? 1)) {
      map.set(row.object_id, row);
    }
  }
  return [...map.values()];
};

const dedupeLinks = (rows) => {
  const map = new Map();
  for (const row of rows) {
    const key = [row.from_object_id, row.link_type, row.to_object_id].join('|');
    map.set(key, row);
  }
  return [...map.values()];
};

const replayRoot = path.join(bundleDir, 'replay');
const replayDirs = fs.existsSync(replayRoot)
  ? fs
      .readdirSync(replayRoot, { withFileTypes: true })
      .filter((entry) => entry.isDirectory())
      .map((entry) => path.join(replayRoot, entry.name))
      .filter((dir) => fs.existsSync(path.join(dir, 'objects.jsonl')))
  : [];
const replayObjects = dedupeById(
  replayDirs.flatMap((dir) => readJsonlFrom(dir, 'objects.jsonl'))
);
const replayLinks = dedupeLinks(
  replayDirs.flatMap((dir) => readJsonlFrom(dir, 'links.jsonl'))
);
const replayExternal = dedupeById(
  replayDirs.flatMap((dir) => readJsonlFrom(dir, 'external_objects.jsonl'))
);
const replayActions = (() => {
  const map = new Map();
  for (const dir of replayDirs) {
    for (const row of readJsonlFrom(dir, 'action_log.jsonl')) {
      const key = [row.action_type, row.output_object_id, row.created_at, row.run_id].join('|');
      map.set(key, row);
    }
  }
  return [...map.values()];
})();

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
const documents = readJsonl('documents.jsonl');
const researchRoles = readJsonl('research_roles.jsonl');
const researchSessions = readJsonl('research_sessions.jsonl');
const cognitiveBlocks = readJsonl('cognitive_blocks.jsonl');
const researchViews = readJsonl('research_views.jsonl');
const conflicts = readJsonl('conflicts.jsonl');
const consumptionRecords = readJsonl('consumption_records.jsonl');
const researchActions = readJsonl('research_action_log.jsonl');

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
  framework_snapshot: ['object_id', 'version', 'company_id', 'event_type', 'as_of', 'latest_report', 'source_filing_id', 'ttm_revenue_yi', 'ttm_np_yi', 'parent_equity_yi', 'pe_ttm', 'pb', 'np_per_vehicle_kyuan', 'persistence_months', 'ttm_np_components', 'ttm_revenue_components', 'parent_equity_fact_id', 'run_id', 'properties'],
  consensus_snapshot: ['object_id', 'version', 'framework_id', 'event_type', 'as_of', 'price', 'shares', 'market_cap_yi', 'pe_ttm', 'pb', 'implied_roe', 'implied_np_2030', 'assumptions', 'run_id', 'properties'],
  event_assessment: ['object_id', 'version', 'event_id', 'framework_id', 'consensus_id', 'event_type', 'as_of', 'assessment_label', 'assessment_reason', 'decision_trade', 'decision_reason', 'reasoning_id', 'run_id', 'properties'],
  trade_record: ['object_id', 'version', 'assessment_id', 'security_id', 'event_type', 'as_of', 'direction', 'entry_day', 'entry_price', 'exit_day', 'exit_price', 'exit_reason', 'holding_days', 'position_value', 'trade_return', 'pnl', 'equity_after', 'reasoning_id', 'run_id', 'properties'],
  replay_action_log: ['action_type', 'actor', 'actor_role', 'input', 'output_object_id', 'status', 'reason', 'run_id', 'created_at'],
  document: ['object_id', 'version', 'company_id', 'doc_id', 'source_type', 'publisher', 'published_at', 'retrieved_at', 'url', 'canonical_url', 'local_path', 'sha256', 'content_hash', 'parent_doc_id', 'root_source_id', 'author', 'access_method', 'ocr_quality', 'snapshot_at', 'text_path', 'language', 'independence_class', 'quality_tier', 'license_flag', 'status', 'supersedes_id'],
  research_role: ['object_id', 'version', 'slug', 'name', 'mandate', 'perspective', 'source_preferences', 'priors', 'status', 'supersedes_id'],
  research_session: ['object_id', 'version', 'company_id', 'role_id', 'topic', 'questions', 'plan', 'sources', 'evidence', 'alternatives', 'counter_evidence', 'conclusion', 'open_questions', 'model', 'prompt_version', 'transcript_path', 'status', 'known_at', 'supersedes_id'],
  cognitive_block: ['object_id', 'version', 'company_id', 'scope', 'topic', 'claim_type', 'claim', 'evidence_sources', 'confidence', 'confidence_basis', 'counterfactual_conditions', 'valid_from', 'valid_to', 'regime_conditions', 'producer_role_id', 'lineage', 'status', 'promotion_tier', 'importance_score', 'known_at', 'schema_version', 'source_contract_version', 'supersedes_id'],
  research_view: ['object_id', 'version', 'company_id', 'view_type', 'view_key', 'as_of', 'known_at', 'method_version', 'inputs', 'sample_size', 'low_sample', 'uncertainty', 'payload', 'status', 'supersedes_id'],
  conflict: ['object_id', 'version', 'company_id', 'topic', 'dimension', 'materiality', 'status', 'resolution_policy', 'scenario_mapping', 'rationale', 'known_at', 'reviewer', 'supersedes_id'],
  consumption_record: ['object_id', 'version', 'consumer_role', 'cmb_id', 'view_id', 'field_decisions', 'resulting_assumption_id', 'conditions', 'rationale', 'as_of', 'known_at', 'status', 'supersedes_id'],
  research_action_log: ['action_type', 'actor', 'actor_role', 'input', 'output_object_id', 'status', 'reason', 'run_id', 'created_at'],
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
    // Research memory layer (optional; empty bundles are valid).
    await insertRows(tx, 'document', documents, columns.document);
    await insertRows(tx, 'research_role', researchRoles, columns.research_role, { jsonbCols: new Set(['source_preferences', 'priors']) });
    await insertRows(tx, 'research_session', researchSessions, columns.research_session, { jsonbCols: new Set(['questions', 'plan', 'sources', 'evidence', 'alternatives', 'counter_evidence', 'conclusion', 'open_questions']) });
    await insertRows(tx, 'cognitive_block', cognitiveBlocks, columns.cognitive_block, { jsonbCols: new Set(['claim', 'evidence_sources', 'counterfactual_conditions', 'regime_conditions', 'lineage']) });
    await insertRows(tx, 'research_view', researchViews, columns.research_view, { jsonbCols: new Set(['inputs', 'uncertainty', 'payload']) });
    await insertRows(tx, 'conflict', conflicts, columns.conflict, { jsonbCols: new Set(['scenario_mapping']) });
    await insertRows(tx, 'consumption_record', consumptionRecords, columns.consumption_record, { jsonbCols: new Set(['field_decisions', 'conditions']) });
    await insertRows(tx, 'research_action_log', researchActions, columns.research_action_log, { jsonbCols: new Set(['input']) });
  });

  for (const [objectId, change] of Object.entries(actionStatus.scenarios || {})) {
    await db.query(
      `update scenario set status = $1, approved_by = $2, approved_at = $3 where object_id = $4`,
      [change.status, change.approved_by, change.approved_at, objectId]
    );
  }
  for (const [objectId, change] of Object.entries(actionStatus.valuations || {})) {
    await db.query(
      `update valuation set status = $1, published_at = coalesce($2, published_at) where object_id = $3`,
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

  async function runReplayChecks() {
    if (replayObjects.length === 0) {
      return { present: false, passed: true, checks: [], counts: {} };
    }
    const replayDb = new PGlite();
    const replayChecks = [];
    const addReplay = (name, passed, expected = null, actual = null) => {
      replayChecks.push({ name, passed: Boolean(passed), expected, actual, known_gap: false });
    };
    const replayScalar = async (sql, params = []) => {
      const result = await replayDb.query(sql, params);
      return result.rows[0] ? Object.values(result.rows[0])[0] : null;
    };
    const byType = (type) => replayObjects.filter((row) => row.object_type === type);
    const events = byType('Event');
    const frameworks = byType('FrameworkSnapshot');
    const consensuses = byType('ConsensusSnapshot');
    const assessments = byType('EventAssessment');
    const trades = byType('TradeRecord');

    const externalIds = new Set(replayExternal.map((row) => row.object_id));
    const addExternal = (objectId) => {
      if (objectId) externalIds.add(objectId);
    };
    for (const row of frameworks) {
      const p = row.properties ?? {};
      addExternal(p.source_filing_id);
      addExternal(p.parent_equity_fact_id);
      for (const factId of p.ttm_np_components ?? []) addExternal(factId);
      for (const factId of p.ttm_revenue_components ?? []) addExternal(factId);
    }
    for (const row of events) addExternal(row.properties?.filing_id);
    for (const row of replayLinks) {
      for (const objectId of [row.from_object_id, row.to_object_id]) {
        if (/^(company|security|filing|fact):/.test(objectId)) addExternal(objectId);
      }
    }
    const coreObjectRows = objects.filter((row) => externalIds.has(row.object_id));
    const coreCompanyRows = companies.filter((row) => externalIds.has(row.object_id));
    const coreSecurityRows = securities.filter((row) => externalIds.has(row.object_id));
    const coreFilingRows = filings.filter((row) => externalIds.has(row.object_id));
    const coreFactRows = facts.filter((row) => externalIds.has(row.object_id));

    const eventRows = events.map((row) => {
      const p = row.properties ?? {};
      return {
        object_id: row.object_id,
        version: row.version,
        company_id: p.company_id ?? 'company:BYD',
        event_key: `${p.run_id}:${p.period}`,
        event_type: p.event_type,
        announce_date: p.announce_date,
        effective_date: p.announce_date,
        market_reaction_date: p.announce_date,
        title: p.title ?? '',
        source_url: p.source_url,
        source_filing_id: p.filing_id ?? null,
        status: 'confirmed',
        mechanical: false,
        direction: (p.surprise ?? 0) > 0 ? 'positive' : (p.surprise ?? 0) < 0 ? 'negative' : 'neutral',
        summary: p.title ?? '',
        properties: p,
      };
    });
    const frameworkRows = frameworks.map((row) => {
      const p = row.properties ?? {};
      return {
        object_id: row.object_id,
        version: row.version,
        company_id: p.company_id ?? 'company:BYD',
        event_type: p.event_type,
        as_of: p.as_of,
        latest_report: p.latest_report,
        source_filing_id: p.source_filing_id ?? null,
        ttm_revenue_yi: p.ttm_revenue_yi,
        ttm_np_yi: p.ttm_np_yi,
        parent_equity_yi: p.parent_equity_yi,
        pe_ttm: p.pe_ttm,
        pb: p.pb,
        np_per_vehicle_kyuan: p.np_per_vehicle_kyuan,
        persistence_months: p.persistence_months,
        ttm_np_components: p.ttm_np_components ?? [],
        ttm_revenue_components: p.ttm_revenue_components ?? [],
        parent_equity_fact_id: p.parent_equity_fact_id ?? null,
        run_id: p.run_id,
        properties: p,
      };
    });
    const consensusRows = consensuses.map((row) => {
      const p = row.properties ?? {};
      return {
        object_id: row.object_id,
        version: row.version,
        framework_id: p.framework_id,
        event_type: p.event_type,
        as_of: p.as_of,
        price: p.price,
        shares: p.shares,
        market_cap_yi: p.market_cap_yi,
        pe_ttm: p.pe_ttm,
        pb: p.pb,
        implied_roe: p.implied_roe,
        implied_np_2030: p.implied_np_2030_yi ?? {},
        assumptions: p.assumptions ?? {},
        run_id: p.run_id,
        properties: p,
      };
    });
    const assessmentRows = assessments.map((row) => {
      const p = row.properties ?? {};
      return {
        object_id: row.object_id,
        version: row.version,
        event_id: p.event_id,
        framework_id: p.framework_id,
        consensus_id: p.consensus_id,
        event_type: p.event_type,
        as_of: p.as_of,
        assessment_label: p.assessment?.label ?? 'unknown',
        assessment_reason: p.assessment?.reason ?? '',
        decision_trade: Boolean(p.decision?.trade),
        decision_reason: p.decision?.reason ?? '',
        reasoning_id: p.reasoning_id,
        run_id: p.run_id,
        properties: p,
      };
    });
    const tradeRows = trades.map((row) => {
      const p = row.properties ?? {};
      return {
        object_id: row.object_id,
        version: row.version,
        assessment_id: p.assessment_id,
        security_id: p.security_id,
        event_type: p.event_type,
        as_of: p.as_of,
        direction: p.direction ?? 'long',
        entry_day: p.entry_day,
        entry_price: p.entry_price,
        exit_day: p.exit_day,
        exit_price: p.exit_price,
        exit_reason: p.exit_reason,
        holding_days: p.holding_days,
        position_value: p.position_value,
        trade_return: p.trade_return,
        pnl: p.pnl,
        equity_after: p.equity_after,
        reasoning_id: p.reasoning_id,
        run_id: p.run_id,
        properties: p,
      };
    });

    const coreObjects = dedupeById(coreObjectRows);
    const coreCompanies = dedupeById(coreCompanyRows);
    const coreSecurities = dedupeById(coreSecurityRows);
    const coreFilings = dedupeById(coreFilingRows);
    const coreFacts = dedupeById(coreFactRows);
    // Older archives may still contain Company/Security stubs; the core bundle
    // is authoritative for those IDs.
    const objectMap = new Map();
    for (const row of coreObjects) objectMap.set(row.object_id, row);
    for (const row of replayObjects) {
      if (!objectMap.has(row.object_id)) objectMap.set(row.object_id, row);
    }
    const allReplayObjects = [...objectMap.values()];
    await replayDb.exec(fs.readFileSync(schemaPath, 'utf8'));
    await replayDb.transaction(async (tx) => {
      await insertRows(tx, 'ontology_object', allReplayObjects, columns.object);
      await insertRows(tx, 'ontology_object_version', allReplayObjects, columns.object_version, { jsonbCols: new Set(['properties']) });
      await insertRows(tx, 'company', coreCompanies, columns.company);
      await insertRows(tx, 'security', coreSecurities, columns.security);
      await insertRows(tx, 'filing', coreFilings, columns.filing);
      await insertRows(tx, 'fact', coreFacts, columns.fact, { jsonbCols: new Set(['properties']) });
      await insertRows(tx, 'event', eventRows, columns.event, { jsonbCols: new Set(['properties']) });
      await insertRows(tx, 'framework_snapshot', frameworkRows, columns.framework_snapshot, { jsonbCols: new Set(['ttm_np_components', 'ttm_revenue_components', 'properties']) });
      await insertRows(tx, 'consensus_snapshot', consensusRows, columns.consensus_snapshot, { jsonbCols: new Set(['implied_np_2030', 'assumptions', 'properties']) });
      await insertRows(tx, 'event_assessment', assessmentRows, columns.event_assessment, { jsonbCols: new Set(['properties']) });
      await insertRows(tx, 'trade_record', tradeRows, columns.trade_record, { jsonbCols: new Set(['properties']) });
      await insertRows(tx, 'replay_action_log', replayActions, columns.replay_action_log, { jsonbCols: new Set(['input']) });
      await insertRows(tx, 'ontology_link', replayLinks, columns.link, { jsonbCols: new Set(['properties']) });
    });

    const replayCounts = {
      objects: await replayScalar('select count(*)::int from ontology_object'),
      core_objects: await replayScalar(
        `select count(*)::int from ontology_object
         where object_id in (select jsonb_array_elements_text($1::jsonb))`,
        [JSON.stringify(coreObjects.map((row) => row.object_id))]
      ),
      links: await replayScalar('select count(*)::int from ontology_link'),
      events: await replayScalar('select count(*)::int from event'),
      frameworks: await replayScalar('select count(*)::int from framework_snapshot'),
      consensuses: await replayScalar('select count(*)::int from consensus_snapshot'),
      assessments: await replayScalar('select count(*)::int from event_assessment'),
      trades: await replayScalar('select count(*)::int from trade_record'),
      actions: await replayScalar('select count(*)::int from replay_action_log'),
      facts: await replayScalar('select count(*)::int from fact'),
      filings: await replayScalar('select count(*)::int from filing'),
    };
    const replayExpected = {
      objects: allReplayObjects.length,
      core_objects: coreObjects.length,
      links: replayLinks.length,
      events: events.length,
      frameworks: frameworks.length,
      consensuses: consensuses.length,
      assessments: assessments.length,
      trades: trades.length,
      actions: replayActions.length,
      facts: coreFacts.length,
      filings: coreFilings.length,
    };
    for (const key of Object.keys(replayExpected)) {
      addReplay(`replay:${key}_loaded`, replayCounts[key] === replayExpected[key], replayExpected[key], replayCounts[key]);
    }
    addReplay(
      'replay:external_core_references_resolved',
      coreObjects.length === externalIds.size,
      0,
      externalIds.size - coreObjects.length
    );

    const typedReplay = {
      company: 'Company',
      security: 'Security',
      filing: 'Filing',
      fact: 'Fact',
      event: 'Event',
      framework_snapshot: 'FrameworkSnapshot',
      consensus_snapshot: 'ConsensusSnapshot',
      event_assessment: 'EventAssessment',
      trade_record: 'TradeRecord',
    };
    let replayTypedMismatch = 0;
    for (const [table, type] of Object.entries(typedReplay)) {
      replayTypedMismatch += await replayScalar(`
        select count(*)::int
        from ${table} x
        join ontology_object o on o.object_id = x.object_id
        where o.object_type <> $1
      `, [type]);
    }
    addReplay('replay:typed_object_type_mismatch', replayTypedMismatch === 0, 0, replayTypedMismatch);

    const badReplayLinks = await replayScalar(`
      select count(*)::int
      from ontology_link l
      left join ontology_link_type lt on lt.link_type = l.link_type
      left join ontology_object f on f.object_id = l.from_object_id
      left join ontology_object t on t.object_id = l.to_object_id
      where lt.link_type is null or f.object_id is null or t.object_id is null
    `);
    addReplay('replay:link_integrity', badReplayLinks === 0, 0, badReplayLinks);

    const visibleBefore = await replayScalar(`
      select count(*)::int from ontology_replay_timeline('2026-09-04')
    `);
    const hiddenTradeBefore = await replayScalar(`
      select count(*)::int from ontology_replay_timeline('2026-09-04')
      where event_type = 'monthly' and period = '2026-08' and trade_id is not null
    `);
    addReplay('replay:assessment_visible_before_exit', visibleBefore > 0, '>0', visibleBefore);
    addReplay('replay:trade_hidden_before_exit', hiddenTradeBefore === 0, 0, hiddenTradeBefore);

    const visibleTradeAfter = await replayScalar(`
      select count(*)::int from ontology_replay_timeline('2026-10-09')
      where event_type = 'monthly' and period = '2026-08' and trade_id is not null
    `);
    const tradeReturn = await replayScalar(`
      select trade_return from ontology_replay_timeline('2026-10-09')
      where event_type = 'monthly' and period = '2026-08' and trade_id is not null
      limit 1
    `);
    addReplay('replay:trade_visible_after_exit', visibleTradeAfter >= 1, '>=1', visibleTradeAfter);
    addReplay('replay:trade_return_available', tradeReturn !== null, 'not null', tradeReturn);

    // Cross-layer parity: replay snapshots must reconcile with the core facts
    // and filings they claim to derive from.  Only the latest version of each
    // logical snapshot is checked; older versions are kept for the chain.
    const currentFramework = `
      with current_framework as (
        select distinct on (company_id, event_type, as_of) *
        from framework_snapshot
        order by company_id, event_type, as_of, version desc
      )`;
    const npParity = await replayScalar(`
      ${currentFramework}
      select count(*)::int from current_framework f
      where jsonb_array_length(f.ttm_np_components) > 0
        and f.ttm_np_yi is not null
        and abs(f.ttm_np_yi - (
          select coalesce(sum(
            case when split_part(x.object_id, ':', 6) = 'prior'
                 then -x.value else x.value end * x.unit_multiplier
          ), 0) / 1e5
          from fact x
          where x.object_id in (select jsonb_array_elements_text(f.ttm_np_components))
        )) > 0.01
    `);
    addReplay('replay:ttm_np_matches_core_facts', npParity === 0, 0, npParity);

    const revenueParity = await replayScalar(`
      ${currentFramework}
      select count(*)::int from current_framework f
      where jsonb_array_length(f.ttm_revenue_components) > 0
        and f.ttm_revenue_yi is not null
        and abs(f.ttm_revenue_yi - (
          select coalesce(sum(
            case when split_part(x.object_id, ':', 6) = 'prior'
                 then -x.value else x.value end * x.unit_multiplier
          ), 0) / 1e5
          from fact x
          where x.object_id in (select jsonb_array_elements_text(f.ttm_revenue_components))
        )) > 0.01
    `);
    addReplay('replay:ttm_revenue_matches_core_facts', revenueParity === 0, 0, revenueParity);

    const equityParity = await replayScalar(`
      ${currentFramework}
      select count(*)::int from current_framework f
      left join fact x on x.object_id = f.parent_equity_fact_id
      where f.parent_equity_fact_id is not null
        and (x.object_id is null
             or abs(f.parent_equity_yi - x.value * x.unit_multiplier / 1e5) > 0.01)
    `);
    addReplay('replay:parent_equity_matches_core_fact', equityParity === 0, 0, equityParity);

    const missingSource = await replayScalar(`
      ${currentFramework}
      select count(*)::int from current_framework f
      left join filing x on x.object_id = f.source_filing_id
      where f.source_filing_id is not null and x.object_id is null
    `);
    addReplay('replay:source_filing_resolves', missingSource === 0, 0, missingSource);

    const sourceCoverage = await replayScalar(`
      ${currentFramework}
      select count(*)::int from current_framework
      where source_filing_id is not null
    `);
    addReplay('replay:source_filing_coverage', sourceCoverage > 0, '>0', sourceCoverage);

    const shaMismatch = await replayScalar(`
      ${currentFramework}
      select count(*)::int
      from current_framework f
      join filing x on x.object_id = f.source_filing_id
      where f.properties->>'source_filing_sha256' is not null
        and f.properties->>'source_filing_sha256' <> x.sha256
    `);
    addReplay('replay:source_filing_sha256_matches', shaMismatch === 0, 0, shaMismatch);

    const eventShaMismatch = await replayScalar(`
      select count(*)::int
      from event e
      join filing x on x.object_id = e.properties->>'filing_id'
      where e.properties->>'filing_sha256' is not null
        and e.properties->>'filing_sha256' <> x.sha256
    `);
    addReplay('replay:event_filing_sha256_matches', eventShaMismatch === 0, 0, eventShaMismatch);

    const linageLinkCoverage = await replayScalar(`
      ${currentFramework}
      select count(*)::int from current_framework f
      where (jsonb_array_length(f.ttm_np_components) > 0
             or jsonb_array_length(f.ttm_revenue_components) > 0)
        and not exists (
          select 1 from ontology_link l
          where l.from_object_id = f.object_id and l.link_type = 'DERIVED_FROM'
        )
    `);
    addReplay('replay:derived_from_links_present', linageLinkCoverage === 0, 0, linageLinkCoverage);

    const peParity = await replayScalar(`
      with current_framework as (
        select distinct on (company_id, event_type, as_of) *
        from framework_snapshot
        order by company_id, event_type, as_of, version desc
      ),
      current_consensus as (
        select distinct on (f.company_id, f.event_type, f.as_of) c.*
        from consensus_snapshot c
        join framework_snapshot f on f.object_id = c.framework_id
        order by f.company_id, f.event_type, f.as_of, c.version desc
      )
      select count(*)::int
      from current_consensus c
      join current_framework f on f.object_id = c.framework_id
      where f.ttm_np_yi > 0 and c.market_cap_yi is not null and c.pe_ttm is not null
        and abs(c.pe_ttm - c.market_cap_yi / f.ttm_np_yi) > 0.01
    `);
    addReplay('replay:consensus_pe_matches_market_cap', peParity === 0, 0, peParity);

    const consensusForCoverage = await replayScalar(`
      with current_consensus as (
        select distinct on (f.company_id, f.event_type, f.as_of) c.*
        from consensus_snapshot c
        join framework_snapshot f on f.object_id = c.framework_id
        order by f.company_id, f.event_type, f.as_of, c.version desc
      )
      select count(*)::int from current_consensus c
      where not exists (
        select 1 from ontology_link l
        where l.from_object_id = c.object_id and l.link_type = 'CONSENSUS_FOR'
      )
    `);
    addReplay('replay:consensus_for_links_present', consensusForCoverage === 0, 0, consensusForCoverage);

    const evidenceCoverage = await replayScalar(`
      select count(*)::int from event e
      where e.properties->>'filing_id' is not null
        and not exists (
          select 1 from ontology_link l
          where l.from_object_id = e.object_id and l.link_type = 'EVIDENCED_BY'
        )
    `);
    addReplay('replay:evidenced_by_links_present', evidenceCoverage === 0, 0, evidenceCoverage);

    const actionTypeMismatch = await replayScalar(`
      select count(*)::int from replay_action_log
      where action_type not in ('RecordAssessment', 'ExecuteTrade', 'ApproveNarrative')
    `);
    addReplay('replay:action_types_known', actionTypeMismatch === 0, 0, actionTypeMismatch);

    const assessmentActionCoverage = await replayScalar(`
      with current_assessment as (
        select distinct on (event_id) *
        from event_assessment
        order by event_id, version desc
      )
      select count(*)::int from current_assessment a
      where not exists (
        select 1 from replay_action_log r
        where r.action_type = 'RecordAssessment' and r.output_object_id = a.object_id
      )
    `);
    addReplay('replay:assessment_actions_present', assessmentActionCoverage === 0, 0, assessmentActionCoverage);

    return {
      present: true,
      passed: replayChecks.every((check) => check.passed),
      counts: replayCounts,
      checks: replayChecks,
    };
  }

  async function runResearchChecks() {
    const present =
      documents.length +
        researchRoles.length +
        researchSessions.length +
        cognitiveBlocks.length +
        researchViews.length +
        conflicts.length +
        consumptionRecords.length >
      0;
    if (!present) {
      return { present: false, passed: true, counts: {}, checks: [] };
    }
    const researchChecks = [];
    const addResearch = (name, passed, expected = null, actual = null) =>
      researchChecks.push({ name, passed: Boolean(passed), expected, actual, known_gap: false });
    const researchScalar = async (sql, params = []) => {
      const result = await db.query(sql, params);
      return result.rows[0] ? Object.values(result.rows[0])[0] : null;
    };

    const counts = {
      documents: await researchScalar('select count(*)::int from document'),
      roles: await researchScalar('select count(*)::int from research_role'),
      sessions: await researchScalar('select count(*)::int from research_session'),
      cmbs: await researchScalar('select count(*)::int from cognitive_block'),
      views: await researchScalar('select count(*)::int from research_view'),
      conflicts: await researchScalar('select count(*)::int from conflict'),
      consumptions: await researchScalar('select count(*)::int from consumption_record'),
      actions: await researchScalar('select count(*)::int from research_action_log'),
    };

    const typedResearch = {
      document: 'Document',
      research_role: 'ResearchRole',
      research_session: 'ResearchSession',
      cognitive_block: 'CognitiveBlock',
      research_view: 'ResearchView',
      conflict: 'Conflict',
      consumption_record: 'ConsumptionRecord',
    };
    let typedMismatch = 0;
    for (const [table, type] of Object.entries(typedResearch)) {
      typedMismatch += await researchScalar(`
        select count(*)::int
        from ${table} x
        join ontology_object o on o.object_id = x.object_id
        where o.object_type <> $1
      `, [type]);
    }
    addResearch('research:typed_object_type_mismatch', typedMismatch === 0, 0, typedMismatch);

    const researchLinkTypes = [
      'CITES', 'ABOUT', 'PRODUCED_BY', 'CONFLICT_PARTY', 'CONFLICT_OVER',
      'BASIS_OF', 'INFORMED_BY', 'VIEW_USES', 'INVALIDATES',
    ];
    const linkList = researchLinkTypes.map((t) => `'${t}'`).join(',');
    const badLinks = await researchScalar(`
      select count(*)::int
      from ontology_link l
      left join ontology_link_type lt on lt.link_type = l.link_type
      left join ontology_object f on f.object_id = l.from_object_id
      left join ontology_object t on t.object_id = l.to_object_id
      where l.link_type in (${linkList})
        and (lt.link_type is null or f.object_id is null or t.object_id is null)
    `);
    addResearch('research:link_integrity', badLinks === 0, 0, badLinks);

    const noEvidence = await researchScalar(`
      select count(*)::int
      from cognitive_block c
      where not exists (
        select 1 from ontology_link l
        where l.from_object_id = c.object_id and l.link_type = 'CITES'
      )
    `);
    addResearch('research:cmb_evidence_coverage', noEvidence === 0, 0, noEvidence);

    const weakShared = await researchScalar(`
      select count(*)::int
      from cognitive_block c
      where c.status in ('shared', 'approved')
        and not exists (
          select 1
          from ontology_link l
          left join document d on d.object_id = l.to_object_id
          where l.from_object_id = c.object_id
            and l.link_type = 'CITES'
            and (l.to_object_id like 'filing:%'
                 or (d.object_id is not null
                     and d.independence_class in ('company_primary', 'regulator_primary')))
        )
    `);
    addResearch('research:shared_cmb_primary_source', weakShared === 0, 0, weakShared);

    const weakConflicts = await researchScalar(`
      select count(*)::int
      from conflict c
      where (
        select count(*) from ontology_link l
        where l.from_object_id = c.object_id and l.link_type = 'CONFLICT_PARTY'
      ) < 2
    `);
    addResearch('research:conflict_parties', weakConflicts === 0, 0, weakConflicts);

    const badScenarioSplit = await researchScalar(`
      select count(*)::int
      from conflict
      where status = 'scenario-split'
        and (scenario_mapping is null or scenario_mapping = '{}'::jsonb)
    `);
    addResearch('research:scenario_split_mapping', badScenarioSplit === 0, 0, badScenarioSplit);

    const badConsumption = await researchScalar(`
      select count(*)::int
      from consumption_record cr
      where cr.status = 'accepted'
        and (cr.resulting_assumption_id is null
             or (cr.cmb_id is null and cr.view_id is null))
    `);
    addResearch('research:consumption_chain', badConsumption === 0, 0, badConsumption);

    const badViewInputs = await researchScalar(`
      select count(*)::int
      from research_view
      where view_type in ('driver_conditional', 'event_response', 'assumption_prior')
        and jsonb_array_length(inputs) = 0
    `);
    addResearch('research:view_inputs', badViewInputs === 0, 0, badViewInputs);

    const badActions = await researchScalar(`
      select count(*)::int
      from research_action_log
      where action_type not in (
        'RecordCMB', 'VerifyEvidence', 'RegisterConflict', 'PromoteCMB',
        'DemoteCMB', 'ConsumeCMB', 'DeriveAssumption', 'ApproveAssumption'
      )
    `);
    addResearch('research:action_types_known', badActions === 0, 0, badActions);

    const lineageMissing = await researchScalar(`
      select count(*)::int
      from cognitive_block c
      where exists (
        select 1 from ontology_link l
        where l.from_object_id = c.object_id and l.link_type = 'CITES'
      )
      and not exists (
        select 1 from ontology_cmb_lineage(c.object_id, 5)
      )
    `);
    addResearch('research:cmb_lineage_function', lineageMissing === 0, 0, lineageMissing);

    const verifiedLinks = await researchScalar(`
      select count(*)::int
      from ontology_link
      where link_type = 'CITES' and properties ? 'verification'
    `);
    const badL1 = await researchScalar(`
      select count(*)::int
      from ontology_link
      where link_type = 'CITES'
        and properties ? 'verification'
        and properties->'verification'->>'l1_status' <> 'pass'
    `);
    addResearch('research:verification_l1_pass', badL1 === 0, 0, badL1);
    const badL2 = await researchScalar(`
      select count(*)::int
      from cognitive_block c
      where exists (
        select 1 from ontology_link l
        where l.from_object_id = c.object_id
          and l.link_type = 'CITES'
          and l.properties ? 'verification'
      )
      and (
        not exists (
          select 1 from ontology_link l
          where l.from_object_id = c.object_id
            and l.link_type = 'CITES'
            and l.properties ? 'verification'
            and l.properties->'verification'->>'l2_verdict' in ('supports', 'partially_supports')
        )
        or exists (
          select 1 from ontology_link l
          where l.from_object_id = c.object_id
            and l.link_type = 'CITES'
            and l.properties ? 'verification'
            and l.properties->'verification'->>'l2_verdict' = 'contradicts'
        )
      )
    `);
    addResearch('research:verification_l2_support', badL2 === 0, 0, badL2);
    const badL3 = await researchScalar(`
      select count(*)::int
      from ontology_link
      where link_type = 'CITES'
        and properties ? 'verification'
        and coalesce(properties->'verification'->>'l3_class', 'unknown')
            not in ('independent', 'same_source', 'syndicated', 'derived', 'common_origin', 'unknown')
    `);
    addResearch('research:verification_l3_known', badL3 === 0, 0, badL3);

    return {
      present: true,
      passed: researchChecks.every((check) => check.passed),
      counts,
      checks: researchChecks,
    };
  }

  const replay = await runReplayChecks();
  const research = await runResearchChecks();
  const knownGaps = checks.filter((c) => c.known_gap && !c.passed).map((c) => c.name);
  const report = {
    engine: 'PGlite (PostgreSQL-compatible WASM)',
    generated_at: new Date().toISOString(),
    counts,
    checks,
    replay,
    research,
    known_gaps: knownGaps,
    passed: checks.every((c) => c.passed || c.known_gap) && replay.passed && research.passed,
  };
  fs.writeFileSync(outPath, JSON.stringify(report, null, 2) + '\n');
  console.log(JSON.stringify({
    passed: report.passed,
    counts,
    core_failed: checks.filter((c) => !c.passed && !c.known_gap).map((c) => c.name),
    replay: {
      present: replay.present,
      passed: replay.passed,
      counts: replay.counts,
      failed: (replay.checks || []).filter((c) => !c.passed).map((c) => c.name),
    },
    research: {
      present: research.present,
      passed: research.passed,
      counts: research.counts,
      failed: (research.checks || []).filter((c) => !c.passed).map((c) => c.name),
    },
    known_gaps: knownGaps,
  }, null, 2));
  if (!report.passed) process.exit(1);
} catch (error) {
  console.error('PGLITE CHECK ERROR:', error);
  process.exit(1);
}
