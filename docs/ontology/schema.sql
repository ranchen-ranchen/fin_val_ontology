-- BYD valuation + event ontology MVP — PostgreSQL 15+ schema
-- Version: 0.3.0 (batch assumption actions)
-- Source of truth for design: docs/ontology/BYD_valuation_event_mvp.md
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
values ('schema_version', '0.3.0')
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
    ('Valuation',  'valuation',  '估值快照');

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
    ('DERIVED_FROM', '{Metric}',               '{Fact,Metric}',           'N:M', true,  '指标依赖事实或指标'),
    ('AFFECTS',      '{Event}',                '{Company,Segment,Security}', 'N:M', true, '事件影响对象'),
    ('HAS_IMPACT',   '{Event}',                '{Metric}',                '1:N', true,  '事件对指标的影响'),
    ('ASSUMES',      '{Scenario}',             '{Assumption}',            '1:N', true,  '情景由假设组成'),
    ('TARGETS',      '{Assumption}',           '{Metric,Segment}',        'N:1', true,  '假设作用于指标或分部'),
    ('USES',         '{Valuation}',            '{Scenario,Metric,Security}', 'N:M', true, '估值使用情景/指标/证券'),
    ('AS_OF',        '{Valuation}',            '{Date}',                  'N:1', false, '估值时点，落为 valuation.as_of 属性');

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
    event_type            text not null check (event_type in ('earnings', 'guidance', 'policy', 'rate', 'corporate')),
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

commit;
