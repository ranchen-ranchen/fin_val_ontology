-- BYD valuation + event ontology + research memory layer — PostgreSQL 15+ schema
-- Version: 0.5.0 (documents + evidence verification)
-- Source of truth for design: docs/ontology/BYD_valuation_event_mvp.md
--                              docs/research/ (research memory layer)
--
-- Design notes
-- ------------
-- 1. Every object has a stable business ID in ontology_object.  Object state is
--    append-only in ontology_object_version; the current view selects the
--    highest version.  This is the generic object store used by Company,
--    Security, Segment and by any object that does not need a typed projection.
-- 2. Filing / Fact / Metric / Event / Scenario / Assumption / Valuation also
--    have typed tables.  Typed columns are authoritative for integrity and
--    query performance; ontology_object_version.properties is reserved for
--    annotations that do not deserve a column.
-- 3. ontology_link is the graph edge store.  Typed foreign keys remain the
--    integrity source for Filing -> Fact and similar structural edges; the
--    migration writes both and a parity check compares counts.
-- 4. Facts are immutable.  A restatement arrives as a new Filing, therefore a
--    new Fact ID.  Event corrections use a new version with supersedes_id.
-- 5. AS_OF is a temporal property of Valuation (valuation.as_of), not a row in
--    ontology_link; it is recorded in ontology_link_type with materialized=false
--    so the frozen ten-link vocabulary stays visible without inventing a Date
--    object type.

begin;

-- ---------------------------------------------------------------------------
-- 0. Schema metadata and frozen vocabulary
-- ---------------------------------------------------------------------------

create table if not exists ontology_schema_meta (
    key         text primary key,
    value       text not null,
    updated_at  timestamptz not null default now()
);

insert into ontology_schema_meta (key, value)
values ('schema_version', '0.5.0')
on conflict (key) do update set value = excluded.value, updated_at = now();

create table ontology_object_type (
    object_type  text primary key,
    id_prefix    text not null unique,
    description  text not null
);

insert into ontology_object_type (object_type, id_prefix, description) values
    ('Company',    'company',    '集团或上市主体'),
    ('Security',   'security',   'A/H 上市证券'),
    ('Segment',    'segment',    '报告分部'),
    ('Filing',     'filing',     '公告/定期报告'),
    ('Fact',       'fact',       '带引证的最小事实'),
    ('Metric',     'metric',     '估值/事件指标'),
    ('Event',      'event',      '财报/指引/政策/利率/公司事件'),
    ('Scenario',   'scenario',   '估值情景'),
    ('Assumption', 'assumption', '情景假设'),
    ('Valuation',  'valuation',  '估值快照'),
    ('FrameworkSnapshot', 'framework',  '某时点的估值框架快照'),
    ('ConsensusSnapshot', 'consensus',  '某时点市值隐含共识快照'),
    ('EventAssessment',   'assessment', '事件冲击与共识反应判断'),
    ('TradeRecord',       'trade',      '纸面交易记录'),
    ('Document',          'doc',        '研究来源文档（非公告语料）'),
    ('CognitiveBlock',    'cmb',        '认知记忆块'),
    ('ResearchRole',      'role',       '研究角色/persona 定义'),
    ('ResearchSession',   'research',   '一次独立研究的结构化过程记录'),
    ('Conflict',          'conflict',   '研究结论冲突节点'),
    ('ConsumptionRecord', 'consume',    '估值消费研究结论的字段级采信记录'),
    ('ResearchView',      'view',       '治理层预计算研究视图');

create table ontology_link_type (
    link_type     text primary key,
    from_types    text[] not null,
    to_types      text[] not null,
    cardinality   text not null check (cardinality in ('1:1', '1:N', 'N:1', 'N:M')),
    materialized  boolean not null default true,
    description   text not null
);

insert into ontology_link_type
    (link_type, from_types, to_types, cardinality, materialized, description) values
    ('HAS_SECURITY', '{Company}',              '{Security}',              '1:N', true,  '公司拥有上市证券'),
    ('HAS_SEGMENT',  '{Company}',              '{Segment}',               '1:N', true,  '公司拥有报告分部'),
    ('SOURCED_FROM', '{Fact}',                 '{Filing}',                'N:1', true,  '事实来源文件'),
    ('DERIVED_FROM', '{Metric,FrameworkSnapshot,ConsensusSnapshot}', '{Fact,Metric}', 'N:M', true, '指标/快照依赖事实或指标'),
    ('AFFECTS',      '{Event}',                '{Company,Segment,Security}', 'N:M', true, '事件影响对象'),
    ('HAS_IMPACT',   '{Event}',                '{Metric}',                '1:N', true,  '事件对指标的影响'),
    ('ASSUMES',      '{Scenario}',             '{Assumption}',            '1:N', true,  '情景由假设组成'),
    ('TARGETS',      '{Assumption}',           '{Metric,Segment}',        'N:1', true,  '假设作用于指标或分部'),
    ('USES',         '{Valuation}',            '{Scenario,Metric,Security}', 'N:M', true, '估值使用情景/指标/证券'),
    ('AS_OF',        '{Valuation}',            '{Date}',                  'N:1', false, '估值时点，落为 valuation.as_of 属性'),
    ('FRAMEWORK_OF', '{FrameworkSnapshot}',    '{Company}',               'N:1', true,  '框架快照对应公司'),
    ('CONSENSUS_OF', '{ConsensusSnapshot}',    '{FrameworkSnapshot}',     'N:1', true,  '共识快照基于框架快照'),
    ('ASSESSES',     '{EventAssessment}',      '{Event}',                 'N:1', true,  '事件评估针对事件'),
    ('USES_CONSENSUS', '{EventAssessment}',    '{ConsensusSnapshot}',     'N:1', true,  '事件评估使用共识快照'),
    ('EXECUTES',     '{TradeRecord}',          '{EventAssessment}',       'N:1', true,  '交易记录执行评估'),
    ('TRADES_SECURITY', '{TradeRecord}',       '{Security}',              'N:1', true,  '交易记录对应证券'),
    ('EVIDENCED_BY', '{Event}',                '{Filing}',                'N:1', true,  '事件证据文件'),
    ('CONSENSUS_FOR', '{ConsensusSnapshot}',   '{Security}',              'N:1', true,  '共识快照对应证券'),
    ('CITES',        '{CognitiveBlock}',       '{Filing,Document}',       'N:1', true,  '认知块引用证据文档'),
    ('ABOUT',        '{CognitiveBlock}',       '{Company,Segment,Event,Metric}', 'N:M', true, '认知块主题'),
    ('PRODUCED_BY',  '{CognitiveBlock}',       '{ResearchSession}',       'N:1', true,  '认知块由研究过程产生'),
    ('CONFLICT_PARTY', '{Conflict}',           '{CognitiveBlock}',        '1:N', true,  '冲突参与方'),
    ('CONFLICT_OVER',  '{Conflict}',           '{Company,Segment,Event,Metric}', 'N:M', true, '冲突主题'),
    ('BASIS_OF',     '{ConsumptionRecord}',    '{Assumption,CognitiveBlock,ResearchView}', 'N:1', true, '消费记录作为假设依据'),
    ('INFORMED_BY',  '{Assumption}',           '{ConsumptionRecord,CognitiveBlock}', 'N:1', true, '假设受研究结论影响'),
    ('VIEW_USES',    '{ResearchView}',         '{CognitiveBlock,Fact,Metric,Event}', 'N:M', true, '视图输入'),
    ('INVALIDATES',  '{Document,CognitiveBlock}', '{CognitiveBlock,ResearchView}', 'N:M', true, '来源或结论失效传播');

-- ---------------------------------------------------------------------------
-- 1. Generic object identity, versions, links
-- ---------------------------------------------------------------------------

create table ontology_object (
    object_id    text primary key,
    object_type  text not null references ontology_object_type(object_type),
    created_at   timestamptz not null default now(),
    created_by   text not null default 'system'
);

create index ix_ontology_object_type on ontology_object (object_type);

create or replace function ontology_enforce_object_id_prefix()
returns trigger
language plpgsql
as $$
declare
    v_prefix text;
begin
    select id_prefix into v_prefix
    from ontology_object_type
    where object_type = new.object_type;
    if v_prefix is null then
        raise exception 'unknown object_type %', new.object_type;
    end if;
    if left(new.object_id, length(v_prefix) + 1) <> v_prefix || ':' then
        raise exception 'object_id % does not match prefix % for type %',
            new.object_id, v_prefix, new.object_type;
    end if;
    return new;
end;
$$;

create trigger trg_ontology_object_id_prefix
before insert or update on ontology_object
for each row execute function ontology_enforce_object_id_prefix();

create table ontology_object_version (
    object_id          text not null references ontology_object(object_id) on delete cascade,
    version            integer not null check (version > 0),
    display_name       text not null,
    properties         jsonb not null default '{}'::jsonb,
    valid_from         date,
    valid_to           date,
    known_at           timestamptz not null default now(),
    recorded_at        timestamptz not null default now(),
    recorded_by        text not null default 'system',
    supersedes_version integer,
    change_reason      text,
    primary key (object_id, version),
    foreign key (object_id, supersedes_version)
        references ontology_object_version (object_id, version),
    check (supersedes_version is null or supersedes_version < version),
    check (valid_to is null or valid_from is null or valid_to >= valid_from)
);

create index ix_ontology_object_version_known
    on ontology_object_version (object_id, known_at desc);
create index ix_ontology_object_version_valid
    on ontology_object_version (object_id, valid_from, valid_to);
create index ix_ontology_object_version_properties
    on ontology_object_version using gin (properties);

create view v_object_current as
select distinct on (v.object_id)
    v.object_id,
    o.object_type,
    v.version,
    v.display_name,
    v.properties,
    v.valid_from,
    v.valid_to,
    v.known_at,
    v.recorded_at,
    v.change_reason
from ontology_object_version v
join ontology_object o using (object_id)
order by v.object_id, v.version desc;

-- Bitemporal read: what the system knew at p_known_at.
create or replace function ontology_objects_as_of(p_known_at timestamptz)
returns table (
    object_id    text,
    object_type  text,
    version      integer,
    display_name text,
    properties   jsonb,
    valid_from   date,
    valid_to     date,
    known_at     timestamptz
)
language sql
stable
as $$
    select distinct on (v.object_id)
        v.object_id, o.object_type, v.version, v.display_name, v.properties,
        v.valid_from, v.valid_to, v.known_at
    from ontology_object_version v
    join ontology_object o using (object_id)
    where v.known_at <= p_known_at
    order by v.object_id, v.version desc;
$$;

create table ontology_link (
    link_id         bigserial primary key,
    from_object_id  text not null references ontology_object(object_id) on delete cascade,
    link_type       text not null references ontology_link_type(link_type),
    to_object_id    text not null references ontology_object(object_id) on delete cascade,
    properties      jsonb not null default '{}'::jsonb,
    source_id       text,
    confidence      numeric(5, 4) check (confidence is null or confidence between 0 and 1),
    valid_from      date,
    valid_to        date,
    known_at        timestamptz not null default now(),
    recorded_at     timestamptz not null default now(),
    recorded_by     text not null default 'system',
    version         integer not null default 1 check (version > 0),
    unique (from_object_id, link_type, to_object_id, version),
    check (from_object_id <> to_object_id),
    check (valid_to is null or valid_from is null or valid_to >= valid_from)
);

create index ix_ontology_link_from on ontology_link (from_object_id, link_type);
create index ix_ontology_link_to on ontology_link (to_object_id, link_type);
create index ix_ontology_link_type_known on ontology_link (link_type, known_at desc);
create index ix_ontology_link_known on ontology_link (known_at desc);

create or replace function ontology_validate_link_endpoints()
returns trigger
language plpgsql
as $$
declare
    v_from_types   text[];
    v_to_types     text[];
    v_materialized boolean;
    v_from_type    text;
    v_to_type      text;
begin
    select from_types, to_types, materialized
      into v_from_types, v_to_types, v_materialized
      from ontology_link_type
     where link_type = new.link_type;

    if not found then
        raise exception 'unknown link_type %', new.link_type;
    end if;
    if not v_materialized then
        raise exception 'link_type % is represented as a property, not a link row', new.link_type;
    end if;

    select object_type into v_from_type from ontology_object where object_id = new.from_object_id;
    select object_type into v_to_type from ontology_object where object_id = new.to_object_id;

    if v_from_type is null or not (v_from_type = any (v_from_types)) then
        raise exception 'link % cannot start at object % of type %',
            new.link_type, new.from_object_id, v_from_type;
    end if;
    if v_to_type is null or not (v_to_type = any (v_to_types)) then
        raise exception 'link % cannot end at object % of type %',
            new.link_type, new.to_object_id, v_to_type;
    end if;
    return new;
end;
$$;

create trigger trg_ontology_link_endpoints
before insert or update on ontology_link
for each row execute function ontology_validate_link_endpoints();

-- ---------------------------------------------------------------------------
-- 2. Typed object tables
-- ---------------------------------------------------------------------------

create table company (
    object_id          text primary key references ontology_object(object_id) on delete cascade,
    version            integer not null default 1,
    legal_name         text not null,
    industry           text,
    reporting_currency char(3) not null default 'CNY',
    fiscal_year_end    text not null default '12-31',
    status             text not null default 'active' check (status in ('active', 'inactive')),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);

create table security (
    object_id      text primary key references ontology_object(object_id) on delete cascade,
    version        integer not null default 1,
    company_id     text not null references company(object_id),
    ticker         text not null,
    exchange       text not null,
    currency       char(3) not null,
    share_class    text not null check (share_class in ('A', 'H')),
    listed_date    date,
    status         text not null default 'active' check (status in ('active', 'suspended', 'delisted')),
    unique (ticker, exchange),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);

create table segment (
    object_id     text primary key references ontology_object(object_id) on delete cascade,
    version       integer not null default 1,
    company_id    text not null references company(object_id),
    segment_key   text not null,
    name          text not null,
    segment_type  text not null,
    unique (company_id, segment_key),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);

create table filing (
    object_id       text primary key references ontology_object(object_id) on delete cascade,
    version         integer not null default 1,
    company_id      text not null references company(object_id),
    doc_id          text not null unique,
    doc_type        text not null check (doc_type in ('annual', 'semi_annual', 'q1', 'q3', 'monthly', 'announcement')),
    period          text not null,
    announce_date   date not null,
    title           text not null,
    source_url      text,
    sha256          char(64) check (sha256 is null or sha256 ~ '^[0-9a-f]{64}$'),
    file_path       text,
    unit            text,
    page_count      integer check (page_count is null or page_count > 0),
    supersedes_id   text references filing(object_id),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);

create index ix_filing_company_period on filing (company_id, period);
create index ix_filing_announce_date on filing (announce_date);

create table fact (
    object_id        text primary key references ontology_object(object_id) on delete cascade,
    version          integer not null default 1,
    filing_id        text not null references filing(object_id),
    statement        text not null,
    account_key      text not null,
    account_label    text,
    period           text not null,
    column_role      text not null check (column_role in ('current', 'prior', 'restated', 'comparative')),
    value            numeric,
    unit             text not null,
    unit_multiplier  numeric not null default 1,
    source_page      integer check (source_page is null or source_page > 0),
    source_label     text,
    assertion_type   text not null check (assertion_type in ('observed', 'derived', 'estimated', 'not_disclosed')),
    supersedes_id    text references fact(object_id),
    properties       jsonb not null default '{}'::jsonb,
    check ((assertion_type = 'not_disclosed' and value is null)
        or (assertion_type <> 'not_disclosed' and value is not null)),
    unique (filing_id, statement, account_key, period, column_role),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);

create index ix_fact_account_period on fact (account_key, period);
create index ix_fact_statement_period on fact (statement, period);
create index ix_fact_assertion on fact (assertion_type);

create table metric_definition (
    metric_key          text not null,
    definition_version  integer not null default 1 check (definition_version > 0),
    label               text not null,
    unit                text not null,
    grain               text not null,
    assertion_type      text not null check (assertion_type in ('observed', 'derived', 'estimated', 'not_disclosed')),
    formula             text not null,
    depends_on_metrics  text[] not null default '{}',
    inputs              text[] not null default '{}',
    source              text not null,
    description         text,
    status              text not null default 'draft' check (status in ('draft', 'active', 'retired')),
    effective_from      date,
    primary key (metric_key, definition_version),
    check (not (metric_key = any (depends_on_metrics)))
);

create table metric_value (
    object_id               text primary key references ontology_object(object_id) on delete cascade,
    version                 integer not null default 1,
    metric_key              text not null,
    definition_version      integer not null,
    as_of                   date not null,
    period                  text,
    scope                   text,
    value                   numeric,
    unit                    text not null,
    assertion_type          text not null check (assertion_type in ('observed', 'derived', 'estimated', 'not_disclosed')),
    inputs                  jsonb not null default '{}'::jsonb,
    formula_hash            text,
    computed_at             timestamptz not null default now(),
    supersedes_id           text references metric_value(object_id),
    check ((assertion_type = 'not_disclosed' and value is null)
        or (assertion_type <> 'not_disclosed' and value is not null)),
    foreign key (metric_key, definition_version)
        references metric_definition (metric_key, definition_version),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);

create unique index uq_metric_value_key
    on metric_value (
        metric_key,
        definition_version,
        as_of,
        coalesce(scope, ''),
        coalesce(period, '')
    );
create index ix_metric_value_as_of on metric_value (metric_key, as_of desc);

create table event (
    object_id             text primary key references ontology_object(object_id) on delete cascade,
    version               integer not null default 1,
    company_id            text not null references company(object_id),
    event_key             text not null,
    event_type            text not null check (event_type in (
                              'earnings', 'guidance', 'monthly', 'policy', 'rate',
                              'corporate', 'product', 'capacity', 'financing',
                              'governance', 'partnership', 'crisis', 'market_entry')),
    announce_date         date not null,
    effective_date        date,
    market_reaction_date  date,
    title                 text not null,
    source_url            text,
    source_filing_id      text references filing(object_id),
    status                text not null default 'draft' check (status in ('draft', 'confirmed', 'archived')),
    mechanical            boolean not null default false,
    direction             text not null default 'unknown' check (direction in ('positive', 'negative', 'neutral', 'unknown')),
    summary               text,
    properties            jsonb not null default '{}'::jsonb,
    check (source_url is not null or source_filing_id is not null),
    unique (company_id, event_type, announce_date, event_key),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);

create index ix_event_announce_date on event (announce_date desc);
create index ix_event_type_date on event (event_type, announce_date desc);

create table scenario (
    object_id         text primary key references ontology_object(object_id) on delete cascade,
    version           integer not null default 1,
    company_id        text not null references company(object_id),
    name              text not null,
    scenario_version  integer not null check (scenario_version > 0),
    status            text not null default 'draft'
                      check (status in ('draft', 'submitted', 'approved', 'published', 'superseded')),
    as_of             date not null,
    owner             text not null,
    currency          char(3) not null default 'CNY',
    drivers           jsonb not null default '{}'::jsonb,
    approved_by       text,
    approved_at       timestamptz,
    supersedes_id     text references scenario(object_id),
    unique (company_id, name, scenario_version),
    foreign key (object_id, version) references ontology_object_version(object_id, version),
    check ((status in ('draft', 'submitted') and approved_by is null)
        or (status in ('approved', 'published') and approved_by is not null)
        or status = 'superseded')
);

create table assumption (
    object_id                  text primary key references ontology_object(object_id) on delete cascade,
    version                    integer not null default 1,
    scenario_id                text not null references scenario(object_id),
    target_object_id           text not null references ontology_object(object_id),
    metric_key                 text,
    metric_definition_version  integer,
    period                     text not null,
    value                      numeric,
    unit                       text not null,
    method                     text not null default 'manual'
                               check (method in ('manual', 'historical', 'model', 'consensus', 'llm_extracted')),
    confidence                 numeric(5, 4) check (confidence is null or confidence between 0 and 1),
    owner                      text not null,
    rationale                  text,
    supersedes_id              text references assumption(object_id),
    check ((metric_key is null) = (metric_definition_version is null)),
    foreign key (metric_key, metric_definition_version)
        references metric_definition (metric_key, definition_version),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);

create unique index uq_assumption_key
    on assumption (scenario_id, target_object_id, coalesce(metric_key, ''), period);
create index ix_assumption_scenario on assumption (scenario_id);
create index ix_assumption_target on assumption (target_object_id);

create table valuation (
    object_id         text primary key references ontology_object(object_id) on delete cascade,
    version           integer not null default 1,
    security_id       text not null references security(object_id),
    scenario_id       text not null references scenario(object_id),
    as_of             date not null,
    price             numeric,
    shares            numeric,
    market_cap        numeric,
    pe                numeric,
    pb                numeric,
    implied_roe       numeric,
    expected_return   numeric,
    status            text not null default 'draft' check (status in ('draft', 'published', 'superseded')),
    published_at      timestamptz,
    inputs            jsonb not null default '{}'::jsonb,
    supersedes_id     text references valuation(object_id),
    unique (security_id, scenario_id, as_of),
    foreign key (object_id, version) references ontology_object_version(object_id, version),
    check ((status = 'draft' and published_at is null)
        or (status in ('published', 'superseded') and published_at is not null))
);

create index ix_valuation_security_asof on valuation (security_id, as_of desc);
create index ix_valuation_scenario_asof on valuation (scenario_id, as_of desc);

-- ---------------------------------------------------------------------------
-- 2b. Replay extension (point-in-time research and paper trading)
-- ---------------------------------------------------------------------------

create table framework_snapshot (
    object_id             text primary key references ontology_object(object_id) on delete cascade,
    version               integer not null default 1,
    company_id            text not null references company(object_id),
    event_type            text not null,
    as_of                 date not null,
    latest_report         text,
    source_filing_id      text references filing(object_id),
    ttm_revenue_yi        numeric,
    ttm_np_yi             numeric,
    parent_equity_yi      numeric,
    pe_ttm                numeric,
    pb                    numeric,
    np_per_vehicle_kyuan  numeric,
    persistence_months    integer,
    ttm_np_components     jsonb not null default '[]'::jsonb,
    ttm_revenue_components jsonb not null default '[]'::jsonb,
    parent_equity_fact_id text references fact(object_id),
    run_id                text,
    properties            jsonb not null default '{}'::jsonb,
    unique (company_id, event_type, as_of, version),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);

create table consensus_snapshot (
    object_id         text primary key references ontology_object(object_id) on delete cascade,
    version           integer not null default 1,
    framework_id      text not null references framework_snapshot(object_id),
    event_type        text not null,
    as_of             date not null,
    price             numeric,
    shares            numeric,
    market_cap_yi     numeric,
    pe_ttm            numeric,
    pb                numeric,
    implied_roe       numeric,
    implied_np_2030   jsonb not null default '{}'::jsonb,
    assumptions       jsonb not null default '{}'::jsonb,
    run_id            text,
    properties        jsonb not null default '{}'::jsonb,
    unique (framework_id),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);

create table event_assessment (
    object_id           text primary key references ontology_object(object_id) on delete cascade,
    version             integer not null default 1,
    event_id            text not null references event(object_id),
    framework_id        text not null references framework_snapshot(object_id),
    consensus_id        text not null references consensus_snapshot(object_id),
    event_type          text not null,
    as_of               date not null,
    assessment_label    text not null,
    assessment_reason   text,
    decision_trade      boolean not null,
    decision_reason     text,
    reasoning_id        text not null,
    run_id              text,
    properties          jsonb not null default '{}'::jsonb,
    unique (event_id, version),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);

create table trade_record (
    object_id         text primary key references ontology_object(object_id) on delete cascade,
    version           integer not null default 1,
    assessment_id     text not null references event_assessment(object_id),
    security_id       text not null references security(object_id),
    event_type        text not null,
    as_of             date not null,
    direction         text not null check (direction in ('long', 'short')),
    entry_day         date not null,
    entry_price       numeric not null,
    exit_day          date not null,
    exit_price        numeric not null,
    exit_reason       text,
    holding_days      integer,
    position_value    numeric,
    trade_return      numeric,
    pnl               numeric,
    equity_after      numeric,
    reasoning_id      text,
    run_id            text,
    properties        jsonb not null default '{}'::jsonb,
    unique (assessment_id),
    check (exit_day >= entry_day),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);

create table replay_action_log (
    action_id        bigserial primary key,
    action_type      text not null
                     check (action_type in ('RecordAssessment', 'ExecuteTrade', 'ApproveNarrative')),
    actor            text not null,
    actor_role       text not null default 'system',
    input            jsonb not null default '{}'::jsonb,
    output_object_id text,
    status           text not null default 'recorded',
    reason           text,
    run_id           text,
    created_at       timestamptz not null default now()
);

create index ix_framework_snapshot_asof on framework_snapshot (as_of desc);
create index ix_consensus_snapshot_asof on consensus_snapshot (as_of desc);
create index ix_event_assessment_asof on event_assessment (as_of desc);
create index ix_trade_record_exit on trade_record (exit_day desc);
create index ix_replay_action_log_output on replay_action_log (output_object_id);
create index ix_replay_action_log_type on replay_action_log (action_type, created_at desc);

-- ---------------------------------------------------------------------------
-- 2c. Research memory extension
--     Sovereign CMBs, research sessions, conflicts, field-level consumption
--     records and governance views.  Design: docs/research/ADR-001..008.
-- ---------------------------------------------------------------------------

create table document (
    object_id           text primary key references ontology_object(object_id) on delete cascade,
    version             integer not null default 1,
    company_id          text references company(object_id),
    doc_id              text not null unique,
    source_type         text not null check (source_type in (
                            'annual_report', 'prospectus', 'announcement', 'website',
                            'interview', 'media', 'industry_report', 'book',
                            'patent', 'market_data')),
    publisher           text,
    published_at        date,
    retrieved_at        timestamptz,
    url                 text,
    canonical_url       text,
    local_path          text,
    sha256              char(64) check (sha256 is null or sha256 ~ '^[0-9a-f]{64}$'),
    content_hash        char(64) check (content_hash is null or content_hash ~ '^[0-9a-f]{64}$'),
    parent_doc_id       text,
    root_source_id      text,
    author              text,
    access_method       text not null default 'manual'
                        check (access_method in ('pdf_text', 'html', 'ocr', 'manual')),
    ocr_quality         text not null default 'unknown'
                        check (ocr_quality in ('unknown', 'low', 'medium', 'high')),
    snapshot_at         timestamptz,
    text_path           text,
    language            text not null default 'zh',
    independence_class  text not null default 'company_primary'
                        check (independence_class in (
                            'company_primary', 'regulator_primary',
                            'independent_media', 'sell_side', 'derivative')),
    quality_tier        text not null default 'B' check (quality_tier in ('A', 'B', 'C')),
    license_flag        text not null default 'local_only'
                        check (license_flag in ('local_only', 'redistributable', 'unknown')),
    status              text not null default 'active' check (status in ('active', 'retracted')),
    supersedes_id       text references document(object_id),
    check (url is not null or local_path is not null),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);
create index ix_document_company_type on document (company_id, source_type);
create index ix_document_published on document (published_at desc);
create index ix_document_content_hash on document (content_hash);
create index ix_document_root_source on document (root_source_id);

create table research_role (
    object_id          text primary key references ontology_object(object_id) on delete cascade,
    version            integer not null default 1,
    slug               text not null,
    name               text not null,
    mandate            text not null,
    perspective        text,
    source_preferences jsonb not null default '[]'::jsonb,
    priors             jsonb not null default '{}'::jsonb,
    status             text not null default 'active' check (status in ('draft', 'active', 'retired')),
    supersedes_id      text references research_role(object_id),
    unique (slug, version),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);

create table research_session (
    object_id         text primary key references ontology_object(object_id) on delete cascade,
    version           integer not null default 1,
    company_id        text not null references company(object_id),
    role_id           text not null references research_role(object_id),
    topic             text not null,
    questions         jsonb not null default '[]'::jsonb,
    plan              jsonb not null default '{}'::jsonb,
    sources           jsonb not null default '[]'::jsonb,
    evidence          jsonb not null default '[]'::jsonb,
    alternatives      jsonb not null default '[]'::jsonb,
    counter_evidence  jsonb not null default '[]'::jsonb,
    conclusion        jsonb not null default '{}'::jsonb,
    open_questions    jsonb not null default '[]'::jsonb,
    model             text,
    prompt_version    text,
    transcript_path   text,
    status            text not null default 'draft' check (status in ('draft', 'completed', 'reviewed')),
    known_at          timestamptz,
    supersedes_id     text references research_session(object_id),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);
create index ix_research_session_company_topic on research_session (company_id, topic);

create table cognitive_block (
    object_id                 text primary key references ontology_object(object_id) on delete cascade,
    version                   integer not null default 1,
    company_id                text not null references company(object_id),
    scope                     text not null default 'company',
    topic                     text not null,
    claim_type                text not null check (claim_type in (
                                 'observation', 'causal', 'strategic', 'risk', 'constraint')),
    claim                     jsonb not null,
    evidence_sources          jsonb not null default '[]'::jsonb,
    confidence                text not null check (confidence in ('low', 'medium', 'high')),
    confidence_basis          text,
    counterfactual_conditions jsonb not null default '[]'::jsonb,
    valid_from                date,
    valid_to                  date,
    regime_conditions         jsonb not null default '[]'::jsonb,
    producer_role_id          text not null references research_role(object_id),
    lineage                   jsonb not null default '{}'::jsonb,
    status                    text not null default 'private' check (status in (
                                 'private', 'candidate', 'shared', 'approved',
                                 'disputed', 'superseded', 'retracted')),
    promotion_tier            text not null default 'private' check (promotion_tier in (
                                 'private', 'candidate', 'shared', 'approved')),
    importance_score          numeric(5,4) check (
                                 importance_score is null
                                 or importance_score between 0 and 1),
    known_at                  timestamptz not null,
    schema_version            text not null default '1',
    source_contract_version   text not null default '1',
    supersedes_id             text references cognitive_block(object_id),
    check (valid_to is null or valid_from is null or valid_to >= valid_from),
    check (status <> 'disputed' or promotion_tier <> 'approved'),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);
create index ix_cmb_status on cognitive_block (status);
create index ix_cmb_role on cognitive_block (producer_role_id);
create index ix_cmb_known on cognitive_block (known_at desc);
create index ix_cmb_valid on cognitive_block (valid_from, valid_to);
create index ix_cmb_claim on cognitive_block using gin (claim);

create table research_view (
    object_id       text primary key references ontology_object(object_id) on delete cascade,
    version         integer not null default 1,
    company_id      text not null references company(object_id),
    view_type       text not null check (view_type in (
                        'driver_conditional', 'event_response', 'conflict_index',
                        'coverage', 'assumption_prior')),
    view_key        text not null,
    as_of           date not null,
    known_at        timestamptz not null,
    method_version  text not null default '1',
    inputs          jsonb not null default '[]'::jsonb,
    sample_size     integer check (sample_size is null or sample_size >= 0),
    low_sample      boolean not null default false,
    uncertainty     jsonb not null default '{}'::jsonb,
    payload         jsonb not null default '{}'::jsonb,
    status          text not null default 'fresh' check (status in ('fresh', 'stale', 'invalidated')),
    supersedes_id   text references research_view(object_id),
    unique (company_id, view_type, view_key, as_of, version),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);
create index ix_research_view_key on research_view (company_id, view_type, view_key, as_of desc);

create table conflict (
    object_id         text primary key references ontology_object(object_id) on delete cascade,
    version           integer not null default 1,
    company_id        text not null references company(object_id),
    topic             text not null,
    dimension         text not null check (dimension in (
                          'factual', 'causal', 'magnitude', 'timing',
                          'confidence', 'scope')),
    materiality       text not null default 'medium' check (materiality in ('high', 'medium', 'low')),
    status            text not null default 'open' check (status in (
                          'open', 'evidence-needed', 'scenario-split',
                          'resolved', 'unresolvable')),
    resolution_policy text,
    scenario_mapping  jsonb not null default '{}'::jsonb,
    rationale         text,
    known_at          timestamptz not null,
    reviewer          text,
    supersedes_id     text references conflict(object_id),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);
create index ix_conflict_status on conflict (status);
create index ix_conflict_topic on conflict (company_id, topic);

create table consumption_record (
    object_id               text primary key references ontology_object(object_id) on delete cascade,
    version                 integer not null default 1,
    consumer_role           text not null,
    cmb_id                  text references cognitive_block(object_id),
    view_id                 text references research_view(object_id),
    field_decisions         jsonb not null default '{}'::jsonb,
    resulting_assumption_id text references assumption(object_id),
    conditions              jsonb not null default '[]'::jsonb,
    rationale               text,
    as_of                   date not null,
    known_at                timestamptz not null,
    status                  text not null default 'draft' check (status in (
                                'draft', 'accepted', 'overridden', 'rejected')),
    supersedes_id           text references consumption_record(object_id),
    check (cmb_id is not null or view_id is not null),
    foreign key (object_id, version) references ontology_object_version(object_id, version)
);
create index ix_consumption_cmb on consumption_record (cmb_id);
create index ix_consumption_view on consumption_record (view_id);
create index ix_consumption_assumption on consumption_record (resulting_assumption_id);

create table research_action_log (
    action_id        bigserial primary key,
    action_type      text not null check (action_type in (
                         'RecordCMB', 'VerifyEvidence', 'RegisterConflict',
                         'PromoteCMB', 'DemoteCMB', 'ConsumeCMB',
                         'DeriveAssumption', 'ApproveAssumption')),
    actor            text not null,
    actor_role       text not null default 'system',
    input            jsonb not null default '{}'::jsonb,
    output_object_id text,
    status           text not null default 'succeeded' check (status in (
                         'succeeded', 'failed', 'rejected')),
    reason           text,
    run_id           text,
    created_at       timestamptz not null default now()
);
create index ix_research_action_log_output on research_action_log (output_object_id);
create index ix_research_action_log_type on research_action_log (action_type, created_at desc);

-- ---------------------------------------------------------------------------
-- 3. Enforce that a typed row points at the right object type
-- ---------------------------------------------------------------------------

create or replace function ontology_enforce_typed_object_type()
returns trigger
language plpgsql
as $$
declare
    v_actual text;
begin
    select object_type into v_actual
      from ontology_object
     where object_id = new.object_id;
    if v_actual is null then
        raise exception 'object % does not exist', new.object_id;
    end if;
    if v_actual <> tg_argv[0] then
        raise exception 'object % has type %, expected %',
            new.object_id, v_actual, tg_argv[0];
    end if;
    return new;
end;
$$;

create trigger trg_company_type before insert or update on company
for each row execute function ontology_enforce_typed_object_type('Company');
create trigger trg_security_type before insert or update on security
for each row execute function ontology_enforce_typed_object_type('Security');
create trigger trg_segment_type before insert or update on segment
for each row execute function ontology_enforce_typed_object_type('Segment');
create trigger trg_filing_type before insert or update on filing
for each row execute function ontology_enforce_typed_object_type('Filing');
create trigger trg_fact_type before insert or update on fact
for each row execute function ontology_enforce_typed_object_type('Fact');
create trigger trg_metric_value_type before insert or update on metric_value
for each row execute function ontology_enforce_typed_object_type('Metric');
create trigger trg_event_type before insert or update on event
for each row execute function ontology_enforce_typed_object_type('Event');
create trigger trg_scenario_type before insert or update on scenario
for each row execute function ontology_enforce_typed_object_type('Scenario');
create trigger trg_assumption_type before insert or update on assumption
for each row execute function ontology_enforce_typed_object_type('Assumption');
create trigger trg_valuation_type before insert or update on valuation
for each row execute function ontology_enforce_typed_object_type('Valuation');
create trigger trg_framework_snapshot_type before insert or update on framework_snapshot
for each row execute function ontology_enforce_typed_object_type('FrameworkSnapshot');
create trigger trg_consensus_snapshot_type before insert or update on consensus_snapshot
for each row execute function ontology_enforce_typed_object_type('ConsensusSnapshot');
create trigger trg_event_assessment_type before insert or update on event_assessment
for each row execute function ontology_enforce_typed_object_type('EventAssessment');
create trigger trg_trade_record_type before insert or update on trade_record
for each row execute function ontology_enforce_typed_object_type('TradeRecord');
create trigger trg_document_type before insert or update on document
for each row execute function ontology_enforce_typed_object_type('Document');
create trigger trg_research_role_type before insert or update on research_role
for each row execute function ontology_enforce_typed_object_type('ResearchRole');
create trigger trg_research_session_type before insert or update on research_session
for each row execute function ontology_enforce_typed_object_type('ResearchSession');
create trigger trg_cognitive_block_type before insert or update on cognitive_block
for each row execute function ontology_enforce_typed_object_type('CognitiveBlock');
create trigger trg_research_view_type before insert or update on research_view
for each row execute function ontology_enforce_typed_object_type('ResearchView');
create trigger trg_conflict_type before insert or update on conflict
for each row execute function ontology_enforce_typed_object_type('Conflict');
create trigger trg_consumption_record_type before insert or update on consumption_record
for each row execute function ontology_enforce_typed_object_type('ConsumptionRecord');

-- An assumption may target a Segment (e.g. auto gross margin) or a Metric
-- value.  When metric_key is present the target must be a Metric object.
create or replace function ontology_validate_assumption_target()
returns trigger
language plpgsql
as $$
declare
    v_target_type text;
begin
    select object_type into v_target_type
      from ontology_object
     where object_id = new.target_object_id;
    if v_target_type is null then
        raise exception 'assumption target % does not exist', new.target_object_id;
    end if;
    if v_target_type not in ('Metric', 'Segment') then
        raise exception 'assumption target % has type %, expected Metric or Segment',
            new.target_object_id, v_target_type;
    end if;
    if new.metric_key is not null and v_target_type <> 'Metric' then
        raise exception 'assumption with metric_key % must target a Metric, not %',
            new.metric_key, v_target_type;
    end if;
    return new;
end;
$$;

create trigger trg_assumption_target_type
before insert or update on assumption
for each row execute function ontology_validate_assumption_target();

-- ---------------------------------------------------------------------------
-- 4. Action audit log (4 action types: single/batch update + approve + publish)
-- ---------------------------------------------------------------------------

create table ontology_action_log (
    action_id         bigserial primary key,
    action_type       text not null
                      check (action_type in ('UpdateAssumption', 'UpdateAssumptions', 'ApproveScenario', 'PublishValuation')),
    actor             text not null,
    actor_role        text not null check (actor_role in ('analyst', 'approver', 'viewer')),
    input             jsonb not null,
    output_object_id  text references ontology_object(object_id),
    status            text not null check (status in ('succeeded', 'failed', 'rejected')),
    reason            text,
    created_at        timestamptz not null default now()
);

create index ix_action_log_object on ontology_action_log (output_object_id, created_at desc);
create index ix_action_log_actor on ontology_action_log (actor, created_at desc);

-- ---------------------------------------------------------------------------
-- 5. Read models
-- ---------------------------------------------------------------------------

create view v_fact_detail as
select
    f.object_id        as fact_id,
    f.filing_id,
    fl.doc_type,
    fl.period           as filing_period,
    fl.announce_date,
    f.statement,
    f.account_key,
    f.account_label,
    f.period,
    f.column_role,
    f.value,
    f.unit,
    f.unit_multiplier,
    f.source_page,
    f.source_label,
    f.assertion_type
from fact f
join filing fl on fl.object_id = f.filing_id;

create view v_metric_latest as
select distinct on (metric_key, coalesce(scope, ''))
    object_id,
    metric_key,
    definition_version,
    as_of,
    period,
    scope,
    value,
    unit,
    assertion_type,
    computed_at
from metric_value
order by metric_key, coalesce(scope, ''), as_of desc, definition_version desc;

create view v_event_impact as
select
    e.object_id        as event_id,
    e.event_type,
    e.announce_date,
    e.mechanical,
    l.to_object_id     as metric_id,
    mv.metric_key,
    mv.as_of,
    mv.value,
    mv.unit,
    l.properties       as impact_properties,
    l.confidence
from event e
join ontology_link l
  on l.from_object_id = e.object_id
 and l.link_type = 'HAS_IMPACT'
join metric_value mv on mv.object_id = l.to_object_id;

create view v_valuation_detail as
select
    v.object_id        as valuation_id,
    v.as_of,
    v.status,
    s.ticker,
    s.share_class,
    sc.name            as scenario_name,
    sc.scenario_version,
    v.price,
    v.shares,
    v.market_cap,
    v.pe,
    v.pb,
    v.implied_roe,
    v.expected_return,
    v.published_at
from valuation v
join security s on s.object_id = v.security_id
join scenario sc on sc.object_id = v.scenario_id;

create view v_replay_timeline as
select
    a.object_id              as assessment_id,
    a.event_type,
    a.as_of,
    coalesce(e.properties->>'period', '') as period,
    (e.properties->>'surprise')::numeric  as surprise,
    a.assessment_label,
    a.decision_trade,
    e.object_id              as event_id,
    e.title,
    t.object_id              as trade_id,
    t.entry_day,
    t.exit_day,
    t.trade_return,
    t.pnl,
    (aov.known_at)::date     as assessment_known_at,
    (tov.known_at)::date     as trade_known_at
from event_assessment a
join ontology_object_version aov
  on aov.object_id = a.object_id and aov.version = a.version
join event e on e.object_id = a.event_id
left join trade_record t on t.assessment_id = a.object_id
left join ontology_object_version tov
  on tov.object_id = t.object_id and tov.version = t.version;

-- Replay timeline as of a cutoff date.  An assessment is visible on its
-- known_at date; a trade outcome is visible only on/after its exit known_at.
create or replace function ontology_replay_timeline(p_cutoff date)
returns table (
    assessment_id text,
    event_type text,
    period text,
    surprise numeric,
    assessment_label text,
    decision_trade boolean,
    trade_id text,
    trade_return numeric,
    pnl numeric,
    exit_day date
)
language sql
stable
as $$
    select
        a.object_id,
        a.event_type,
        coalesce(e.properties->>'period', ''),
        (e.properties->>'surprise')::numeric,
        a.assessment_label,
        a.decision_trade,
        t.object_id,
        case when t.object_id is null then null else t.trade_return end,
        case when t.object_id is null then null else t.pnl end,
        case when t.object_id is null then null else t.exit_day end
    from event_assessment a
    join ontology_object_version aov
      on aov.object_id = a.object_id and aov.version = a.version
    join event e on e.object_id = a.event_id
    left join trade_record t on t.assessment_id = a.object_id
    left join ontology_object_version tov
      on tov.object_id = t.object_id and tov.version = t.version
    where (aov.known_at)::date <= p_cutoff
      and (t.object_id is null or (tov.known_at)::date <= p_cutoff)
    order by a.as_of, a.event_type, a.object_id;
$$;

-- Research memory read models.
create view v_cmb_current as
select distinct on (v.object_id)
    v.object_id,
    v.version,
    v.company_id,
    v.scope,
    v.topic,
    v.claim_type,
    v.confidence,
    v.status,
    v.promotion_tier,
    v.importance_score,
    v.producer_role_id,
    v.valid_from,
    v.valid_to,
    v.known_at
from cognitive_block v
order by v.object_id, v.version desc;

create view v_cmb_evidence as
select
    c.object_id              as cmb_id,
    l.to_object_id           as source_id,
    case when l.to_object_id like 'filing:%' then 'Filing' else 'Document' end as source_kind,
    l.properties->>'page'              as page,
    l.properties->>'paragraph'         as paragraph,
    l.properties->>'quote'             as quote,
    l.properties->>'verification_level' as verification_level,
    l.properties->>'support'           as support,
    l.properties->>'independence'      as independence
from cognitive_block c
join ontology_link l
  on l.from_object_id = c.object_id
 and l.link_type = 'CITES';

create view v_conflict_index as
select
    c.object_id        as conflict_id,
    c.company_id,
    c.topic,
    c.dimension,
    c.materiality,
    c.status,
    c.scenario_mapping,
    c.known_at,
    c.reviewer,
    count(p.to_object_id)::int as party_count
from conflict c
left join ontology_link p
  on p.from_object_id = c.object_id
 and p.link_type = 'CONFLICT_PARTY'
group by c.object_id, c.company_id, c.topic, c.dimension, c.materiality,
         c.status, c.scenario_mapping, c.known_at, c.reviewer;

create view v_research_view_latest as
select distinct on (company_id, view_type, view_key)
    object_id,
    version,
    company_id,
    view_type,
    view_key,
    as_of,
    known_at,
    method_version,
    sample_size,
    low_sample,
    uncertainty,
    payload,
    status
from research_view
order by company_id, view_type, view_key, as_of desc, version desc;

create view v_consumption_lineage as
select
    cr.object_id               as consumption_id,
    cr.consumer_role,
    cr.cmb_id,
    cb.topic                   as cmb_topic,
    cb.status                  as cmb_status,
    cr.view_id,
    rv.view_type,
    cr.resulting_assumption_id,
    a.metric_key,
    a.period,
    cr.status,
    cr.as_of,
    cr.known_at
from consumption_record cr
left join cognitive_block cb on cb.object_id = cr.cmb_id
left join research_view rv on rv.object_id = cr.view_id
left join assumption a on a.object_id = cr.resulting_assumption_id;

-- TTM from facts in canonical 千元.  For interim periods the formula is
-- FY(previous) + current YTD - prior-year YTD.  Facts are selected by the
-- latest known_at at or before p_known_at; an incomplete set returns NULL
-- rather than a partial TTM.
create or replace function ontology_ttm(
    p_period text,
    p_account_key text,
    p_statement text default 'is',
    p_known_at timestamptz default now()
)
returns numeric
language sql
stable
as $$
    with p as (
        select
            p_period as current_period,
            case when p_period ~ '^FY[0-9]{4}$' then null
                 else 'FY' || (substring(p_period from '([0-9]{4})$')::int - 1)::text
            end as fy_period,
            case when p_period ~ '^FY[0-9]{4}$' then null
                 else split_part(p_period, '_', 1) || '_'
                      || (substring(p_period from '([0-9]{4})$')::int - 1)::text
            end as prior_period
    ),
    wanted(period) as (
        select current_period from p
        union all select fy_period from p where fy_period is not null
        union all select prior_period from p where prior_period is not null
    ),
    selected as (
        select distinct on (f.period)
            f.period,
            f.value * f.unit_multiplier as v
        from v_fact_detail f
        join lateral (
            select ov.known_at
            from ontology_object_version ov
            where ov.object_id = f.fact_id
            order by ov.version desc
            limit 1
        ) k on true
        where f.account_key = p_account_key
          and f.statement = p_statement
          and f.column_role = 'current'
          and f.period in (select period from wanted)
          and k.known_at <= p_known_at
        order by f.period, k.known_at desc
    )
    select case
        when count(distinct s.period) = (select count(*) from wanted)
        then sum(case
            when s.period = p.current_period then s.v
            when s.period = p.fy_period then s.v
            when s.period = p.prior_period then -s.v
            else 0
        end)
        else null
    end
    from selected s cross join p
    where p.current_period is not null;
$$;

create or replace function ontology_event_impact(p_event_id text)
returns table (
    event_id text,
    event_type text,
    announce_date date,
    metric_key text,
    value numeric,
    unit text,
    as_of date,
    impact_properties jsonb
)
language sql
stable
as $$
    select
        e.object_id,
        e.event_type,
        e.announce_date,
        mv.metric_key,
        mv.value,
        mv.unit,
        mv.as_of,
        l.properties
    from event e
    join ontology_link l
      on l.from_object_id = e.object_id
     and l.link_type = 'HAS_IMPACT'
    join metric_value mv on mv.object_id = l.to_object_id
    where e.object_id = p_event_id
    order by mv.metric_key;
$$;

create or replace function ontology_valuation(
    p_security_id text,
    p_scenario_id text,
    p_as_of date
)
returns table (
    valuation_id text,
    security_id text,
    scenario_id text,
    as_of date,
    price numeric,
    shares numeric,
    market_cap numeric,
    pe numeric,
    pb numeric,
    implied_roe numeric,
    expected_return numeric,
    status text
)
language sql
stable
as $$
    select
        v.object_id,
        v.security_id,
        v.scenario_id,
        v.as_of,
        v.price,
        v.shares,
        v.market_cap,
        v.pe,
        v.pb,
        v.implied_roe,
        v.expected_return,
        v.status
    from valuation v
    where v.security_id = p_security_id
      and v.scenario_id = p_scenario_id
      and v.as_of = p_as_of;
$$;

-- Recursive lineage for one metric: DERIVED_FROM Metric -> Fact / Metric.
create or replace function ontology_metric_lineage(p_metric_id text, p_max_depth integer default 10)
returns table (dependency_id text, link_type text, depth integer)
language sql
stable
as $$
    with recursive walk as (
        select l.to_object_id as dependency_id, l.link_type, 1 as depth
        from ontology_link l
        where l.from_object_id = p_metric_id
          and l.link_type = 'DERIVED_FROM'
        union all
        select l.to_object_id, l.link_type, w.depth + 1
        from walk w
        join ontology_link l
          on l.from_object_id = w.dependency_id
         and l.link_type = 'DERIVED_FROM'
        where w.depth < p_max_depth
    )
    select dependency_id, link_type, depth from walk;
$$;

-- Recursive lineage for one cognitive block: CITES evidence / DERIVED_FROM
-- upstream CMB, Fact or Event.  The path array prevents cycles.
create or replace function ontology_cmb_lineage(p_cmb_id text, p_max_depth integer default 10)
returns table (dependency_id text, link_type text, depth integer)
language sql
stable
as $$
    with recursive walk as (
        select
            l.to_object_id as dependency_id,
            l.link_type,
            1 as depth,
            array[l.from_object_id, l.to_object_id] as path
        from ontology_link l
        where l.from_object_id = p_cmb_id
          and l.link_type in ('CITES', 'DERIVED_FROM')
        union all
        select
            l.to_object_id,
            l.link_type,
            w.depth + 1,
            w.path || l.to_object_id
        from walk w
        join ontology_link l
          on l.from_object_id = w.dependency_id
         and l.link_type in ('CITES', 'DERIVED_FROM')
        where w.depth < p_max_depth
          and not (l.to_object_id = any (w.path))
    )
    select distinct dependency_id, link_type, depth from walk;
$$;

commit;
