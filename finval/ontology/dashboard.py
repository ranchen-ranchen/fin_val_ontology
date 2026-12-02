"""Generate a self-contained read-only ontology dashboard.

The page is a static HTML file with inline JSON; it has no CDN, server or
external font dependency.  It is an explorer for the five acceptance questions,
event impacts, scenario assumptions, action history and PGlite checks.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from finval.ontology.api import OntologyStore
from finval.paths import DATA_DIR


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _metric_dict(store: OntologyStore, event_id: str) -> dict[str, dict[str, Any]]:
    impact = store.event_impact(event_id)
    return {
        key: {
            "value": metric["value"],
            "unit": metric["unit"],
            "as_of": metric["as_of"],
            "truncated": metric.get("truncated", False),
            "window_end": metric.get("window_end"),
        }
        for key, metric in impact["metrics"].items()
    }


def build_data(code: str = "002594") -> dict[str, Any]:
    store = OntologyStore.from_dir(DATA_DIR / "ontology" / code)
    object_counts = Counter(obj["object_type"] for obj in store.objects)
    link_counts = Counter(link["link_type"] for link in store.links)
    events = []
    for event in store.typed["event"]:
        events.append(
            {
                "event_id": event["object_id"],
                "date": event["announce_date"],
                "reaction_date": event["market_reaction_date"],
                "type": event["event_type"],
                "title": event["title"],
                "mechanical": event["mechanical"],
                "direction": event["direction"],
                "metrics": _metric_dict(store, event["object_id"]),
            }
        )
    events.sort(key=lambda row: (row["date"], row["event_id"]), reverse=True)
    assumptions = []
    for row in store.typed["assumption"]:
        scenario = store.scenario_by_id.get(row["scenario_id"], {})
        assumptions.append(
            {
                "object_id": row["object_id"],
                "scenario_id": row["scenario_id"],
                "scenario_name": scenario.get("name", row["scenario_id"]),
                "scenario_version": scenario.get("scenario_version", 1),
                "scenario_status": scenario.get("status", "unknown"),
                "metric_key": row["metric_key"],
                "period": row["period"],
                "value": row["value"],
                "unit": row["unit"],
                "supersedes_id": row["supersedes_id"],
            }
        )
    assumptions.sort(key=lambda row: (row["scenario_id"], row["period"], row["metric_key"]))
    actions = []
    for action in store.action_log:
        payload = action.get("input") or {}
        actions.append(
            {
                "action_type": action.get("action_type"),
                "actor": action.get("actor"),
                "actor_role": action.get("actor_role"),
                "created_at": action.get("created_at"),
                "status": action.get("status"),
                "scenario_id": payload.get("scenario_id"),
                "new_scenario_id": payload.get("new_scenario_id"),
                "batch_id": payload.get("batch_id"),
                "changes": (
                    payload.get("changes")
                    if action.get("action_type") == "UpdateAssumptions"
                    else None
                ),
                "metric_key": payload.get("metric_key"),
                "period": payload.get("period"),
                "old_value": payload.get("old_value"),
                "new_value": payload.get("new_value"),
                "unit": payload.get("unit"),
                "reason": action.get("reason") or payload.get("reason"),
                "impact": payload.get("impact"),
                "demo": bool(payload.get("demo")),
            }
        )
    pglite = None
    pglite_path = DATA_DIR / "ontology" / code / "pglite_check.json"
    if pglite_path.exists():
        pglite = json.loads(pglite_path.read_text(encoding="utf-8"))
    return {
        "company": code,
        "generated_at": _now(),
        "counts": {
            "objects": len(store.objects),
            "links": len(store.links),
            "facts": len(store.typed["fact"]),
            "filings": len(store.typed["filing"]),
            "events": len(store.typed["event"]),
            "assumptions": len(store.typed["assumption"]),
            "actions": len(store.action_log),
            "objects_by_type": dict(sorted(object_counts.items())),
            "links_by_type": dict(sorted(link_counts.items())),
        },
        "acceptance": store.acceptance("all"),
        "events": events,
        "assumptions": assumptions,
        "actions": actions,
        "pglite": pglite,
    }


def _html(data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return TEMPLATE.replace("__DATA__", payload)


def build_dashboard(code: str = "002594", out: str | Path | None = None) -> dict[str, Any]:
    data = build_data(code)
    destination = Path(out) if out else DATA_DIR / "ontology" / code / "ontology_dashboard.html"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(_html(data), encoding="utf-8")
    return {
        "html": str(destination),
        "bytes": destination.stat().st_size,
        "counts": data["counts"],
        "generated_at": data["generated_at"],
    }


TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>比亚迪估值 + 事件本体 · Ontology Explorer</title>
<style>
:root{
  --bg:#f6f7f9; --surface:#ffffff; --ink:#18202b; --muted:#5f6b7a;
  --line:#e1e5ea; --accent:#1f6feb; --accent-soft:#e8f0ff;
  --pos:#137a4b; --pos-soft:#e7f6ee; --neg:#b42318; --neg-soft:#fdecea;
  --warn:#8a5a00; --warn-soft:#fff4d6;
}
@media (prefers-color-scheme: dark){
  :root{
    --bg:#0f141b; --surface:#151c25; --ink:#e7edf5; --muted:#9aa7b6;
    --line:#263241; --accent:#7db4ff; --accent-soft:#1b2b44;
    --pos:#66d19e; --pos-soft:#123526; --neg:#ff8b82; --neg-soft:#3a1715;
    --warn:#f0c36a; --warn-soft:#33270e;
  }
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans SC","Microsoft YaHei",sans-serif}
a{color:var(--accent);text-decoration:none}
header{background:linear-gradient(135deg,var(--surface),var(--accent-soft));border-bottom:1px solid var(--line)}
.wrap{max-width:1240px;margin:0 auto;padding:28px 22px}
h1{font-size:26px;line-height:1.2;margin:0 0 6px}
h2{font-size:19px;margin:0 0 4px}
h3{font-size:15px;margin:0 0 8px}
p{margin:6px 0}
.muted{color:var(--muted)}
.small{font-size:12px}
.stats{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:10px;margin-top:18px}
.stat{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:12px}
.stat .n{font-size:22px;font-weight:700;font-variant-numeric:tabular-nums}
.stat .l{color:var(--muted);font-size:12px;margin-top:2px}
nav{display:flex;gap:14px;flex-wrap:wrap;margin-top:16px;font-size:13px}
main .wrap{padding-top:22px}
section{margin:0 0 26px}
.card{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:16px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
.badge{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--accent-soft);color:var(--accent);font-size:12px;font-weight:600}
.badge.pos{background:var(--pos-soft);color:var(--pos)}
.badge.neg{background:var(--neg-soft);color:var(--neg)}
.badge.warn{background:var(--warn-soft);color:var(--warn)}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:12px;color:var(--muted);font-weight:600;white-space:nowrap}
td.num,th.num{text-align:right;white-space:nowrap}
tr:last-child td{border-bottom:0}
tbody tr.click{cursor:pointer}
tbody tr.click:hover{background:var(--accent-soft)}
.pos{color:var(--pos)} .neg{color:var(--neg)}
.controls{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:8px 0 12px}
button,select{font:inherit;color:var(--ink);background:var(--surface);border:1px solid var(--line);border-radius:9px;padding:6px 10px}
button{cursor:pointer}
button.active{background:var(--accent);color:#fff;border-color:var(--accent)}
.timeline{display:grid;gap:10px}
.action{border:1px solid var(--line);border-radius:12px;padding:12px;background:var(--surface)}
.action .top{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px}
pre{white-space:pre-wrap;word-break:break-word;background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:10px;max-height:360px;overflow:auto}
.note{border-left:3px solid var(--accent);padding:8px 12px;background:var(--accent-soft);border-radius:0 10px 10px 0}
footer{color:var(--muted);font-size:12px;padding:10px 0 28px}
@media (max-width:900px){.stats{grid-template-columns:repeat(3,1fr)}.grid2,.grid3{grid-template-columns:1fr}}
@media (max-width:560px){.stats{grid-template-columns:repeat(2,1fr)}.wrap{padding:20px 14px}}
</style>
</head>
<body>
<header><div class="wrap">
  <h1>比亚迪估值 + 事件本体</h1>
  <p class="muted">Object / link / assumption / action explorer · 数据截止 <span id="generated"></span></p>
  <div class="stats" id="stats"></div>
  <nav>
    <a href="#acceptance">验收问题</a><a href="#events">事件浏览</a><a href="#assumptions">情景假设</a><a href="#actions">动作审计</a><a href="#checks">数据库检查</a>
  </nav>
</div></header>
<main><div class="wrap">

<section id="acceptance">
  <div class="grid2">
    <div class="card"><h2>Q1 · H1 2026 财报窗口</h2><p class="muted small">2026-08-29 财报事件，1/5/20 日价格与 P/E 变化。</p><div id="q1"></div></div>
    <div class="card"><h2>Q2 · H1 2026 市值桥</h2><p class="muted small">价格/股本桥与盈利/重估桥，两条桥都回到同一市值变化。</p><div id="q2"></div></div>
  </div>
  <div class="grid2" style="margin-top:14px">
    <div class="card"><h2>Q3 · 2027 销量增速 -5pp</h2><p class="muted small">基准情景 FY2027E/FY2030E 的利润与 15x 退出价值变化。</p><div id="q3"></div></div>
    <div class="card"><h2>Q4 · 2025-07-29 拆股</h2><p class="muted small">机械拆股的价格效应与股本效应。</p><div id="q4"></div></div>
  </div>
  <div class="card" style="margin-top:14px"><h2>Q5 · 假设变更审计</h2><p class="muted small">谁、何时、把哪个假设从 A 改成 B、影响多少。</p><div id="q5"></div></div>
</section>

<section id="events" class="card">
  <h2>事件浏览</h2>
  <p class="muted small">51 个事件；点击行查看该事件的完整指标。</p>
  <div class="controls" id="eventFilters"></div>
  <div style="overflow:auto"><table><thead><tr><th>日期</th><th>类型</th><th>标题</th><th class="num">1 日价格</th><th class="num">1 日 P/E</th><th class="num">1 日市值</th></tr></thead><tbody id="eventRows"></tbody></table></div>
  <div id="eventDetail" style="margin-top:14px"></div>
</section>

<section id="assumptions" class="card">
  <h2>情景假设</h2>
  <p class="muted small">Assumption 对象按情景和期间筛选；带“supersedes”的行来自动作生成的新版本。</p>
  <div class="controls"><select id="scenarioSelect"></select><select id="periodSelect"></select></div>
  <div style="overflow:auto;max-height:520px"><table><thead><tr><th>指标</th><th>期间</th><th class="num">值</th><th>单位</th><th>版本</th></tr></thead><tbody id="assumptionRows"></tbody></table></div>
</section>

<section id="actions" class="card">
  <h2>动作审计</h2>
  <p class="muted small">UpdateAssumption(s) / ApproveScenario / PublishValuation；demo 动作会明确标注。</p>
  <div id="actionList"></div>
</section>

<section id="checks" class="card">
  <h2>数据库检查</h2>
  <p class="muted small">PGlite（PostgreSQL-compatible WASM）执行 DDL、加载基础包与动作账本后的结果。</p>
  <div id="checkSummary"></div>
  <div style="overflow:auto;max-height:420px;margin-top:10px"><table><thead><tr><th>检查</th><th>结果</th><th>实际值</th></tr></thead><tbody id="checkRows"></tbody></table></div>
</section>

<footer>
  本页由 <span class="mono">python -m finval ontology-dashboard</span> 生成；内嵌数据，无外部依赖。示例动作 <span class="mono">demo=true</span>，不代表真实分析师操作。
</footer>
</div></main>
<script>
const DATA = __DATA__;
const METRIC = {
  event_price_1d:['价格 1 日','%'], event_price_5d:['价格 5 日','%'], event_price_20d:['价格 20 日','%'],
  event_pe_jump_1d:['P/E 1 日','%'], event_pe_jump_5d:['P/E 5 日','%'], event_pe_jump_20d:['P/E 20 日','%'],
  event_mc_change_yi:['市值 1 日','亿元'], event_mc_change_5d_yi:['市值 5 日','亿元'], event_mc_change_20d_yi:['市值 20 日','亿元'],
  event_price_effect_yi:['价格效应','亿元'], event_share_effect_yi:['股本效应','亿元'],
  event_fundamental_effect_yi:['盈利修正','亿元'], event_rerating_effect_yi:['估值重估','亿元']
};
const TYPE_LABEL={earnings:'财报',guidance:'指引',policy:'政策',rate:'利率',corporate:'公告'};
function esc(v){return String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function fmt(v,d=2){if(v===null||v===undefined||Number.isNaN(Number(v)))return 'n/a';return Number(v).toLocaleString('zh-CN',{maximumFractionDigits:d,minimumFractionDigits:0});}
function sign(v){return Number(v)>0?'pos':Number(v)<0?'neg':'';}
function metricLabel(k){return METRIC[k]?.[0]||k;}
function metricUnit(k){return METRIC[k]?.[1]||'';}
function metricTable(metrics,keys){return `<table><tbody>${keys.map(k=>{const m=metrics[k]||{};return `<tr><td>${esc(metricLabel(k))}</td><td class="num ${sign(m.value)}">${fmt(m.value)}</td><td class="muted">${esc(m.unit||metricUnit(k))}</td></tr>`}).join('')}</tbody></table>`;}
function renderStats(){
  const c=DATA.counts;
  const items=[['objects','对象'],['links','链接'],['facts','Fact'],['events','Event'],['assumptions','Assumption'],['actions','动作']];
  document.getElementById('stats').innerHTML=items.map(([k,l])=>`<div class="stat"><div class="n">${fmt(c[k],0)}</div><div class="l">${l}</div></div>`).join('');
  document.getElementById('generated').textContent=DATA.generated_at.slice(0,10);
}
function renderAcceptance(){
  const a=DATA.acceptance||{};
  document.getElementById('q1').innerHTML=a.q1?metricTable(a.q1.metrics,['event_price_1d','event_price_5d','event_price_20d','event_pe_jump_1d','event_pe_jump_5d','event_pe_jump_20d']):'<p class="muted">无数据</p>';
  document.getElementById('q2').innerHTML=a.q2?metricTable(a.q2.metrics,['event_mc_change_yi','event_price_effect_yi','event_share_effect_yi','event_fundamental_effect_yi','event_rerating_effect_yi']):'<p class="muted">无数据</p>';
  if(a.q3){
    const p=a.q3.periods;
    document.getElementById('q3').innerHTML=`<table><thead><tr><th>期间</th><th class="num">基准净利</th><th class="num">冲击净利</th><th class="num">Δ净利</th><th class="num">Δ价值</th></tr></thead><tbody>${Object.entries(p).map(([k,v])=>`<tr><td>${esc(k)}</td><td class="num">${fmt(v.base_net_profit_parent_yi)}</td><td class="num">${fmt(v.shock_net_profit_parent_yi)}</td><td class="num ${sign(v.delta_net_profit_parent_yi)}">${fmt(v.delta_net_profit_parent_yi)}</td><td class="num ${sign(v.delta_value_at_exit_pe)}">${fmt(v.delta_value_at_exit_pe)}</td></tr>`).join('')}</tbody></table><p class="muted small">单位为亿元 / 元/股；退出 P/E ${fmt(a.q3.exit_pe,0)}x。</p>`;
  } else document.getElementById('q3').innerHTML='<p class="muted">无数据</p>';
  document.getElementById('q4').innerHTML=a.q4?metricTable(a.q4.metrics,['event_price_1d','event_price_effect_yi','event_share_effect_yi','event_pe_jump_1d']):'<p class="muted">无数据</p>';
  const q5=document.getElementById('q5');
  if(!a.q5||!a.q5.available){q5.innerHTML=`<p class="muted">${esc(a.q5?.reason||'暂无动作记录')}</p>`;return;}
  q5.innerHTML=`<div class="timeline">${a.q5.changes.map(c=>{const imp=c.impact||{};const fy=imp.FY2027E||{};return `<div class="action"><div class="top"><div><span class="badge ${c.demo?'warn':''}">${c.demo?'demo':'update'}</span> <strong>${esc(c.actor)}</strong> <span class="muted">${esc(c.actor_role)}</span></div><div class="muted small">${esc(c.created_at)}</div></div><p><span class="mono">${esc(c.metric_key)}</span> · ${esc(c.period)}：<strong>${fmt(c.old_value)} ${esc(c.unit)} → ${fmt(c.new_value)} ${esc(c.unit)}</strong></p><p class="muted small">${esc(c.reason||'')}</p><p>新版本 <span class="mono">${esc(c.new_scenario_id)}</span>；FY2027E 净利 <span class="${sign(fy.delta_net_profit_parent_yi)}">${fmt(fy.delta_net_profit_parent_yi)} 亿元</span>，15x 价值 <span class="${sign(fy.delta_value_at_exit_pe)}">${fmt(fy.delta_value_at_exit_pe)} 元/股</span>。</p></div>`}).join('')}</div>`;
}
function renderEvents(){
  const filters=[['all','全部'],['earnings','财报'],['guidance','指引'],['policy','政策'],['rate','利率'],['corporate','公告']];
  document.getElementById('eventFilters').innerHTML=filters.map(([k,l])=>`<button data-filter="${k}" class="${k==='all'?'active':''}">${l}</button>`).join('');
  document.querySelectorAll('#eventFilters button').forEach(b=>b.onclick=()=>{document.querySelectorAll('#eventFilters button').forEach(x=>x.classList.remove('active'));b.classList.add('active');drawEvents(b.dataset.filter);});
  drawEvents('all');
}
function drawEvents(filter){
  const rows=DATA.events.filter(e=>filter==='all'||e.type===filter);
  document.getElementById('eventRows').innerHTML=rows.map((e,i)=>{const m=e.metrics||{};const p=m.event_price_1d?.value, pe=m.event_pe_jump_1d?.value, mc=m.event_mc_change_yi?.value;return `<tr class="click" data-id="${esc(e.event_id)}"><td>${esc(e.date)}</td><td><span class="badge">${esc(TYPE_LABEL[e.type]||e.type)}</span></td><td>${esc(e.title)}</td><td class="num ${sign(p)}">${fmt(p)}%</td><td class="num ${sign(pe)}">${fmt(pe)}%</td><td class="num ${sign(mc)}">${fmt(mc)}</td></tr>`}).join('');
  document.querySelectorAll('#eventRows tr').forEach(tr=>tr.onclick=()=>showEvent(tr.dataset.id));
}
function showEvent(id){
  const e=DATA.events.find(x=>x.event_id===id); if(!e)return;
  const keys=Object.keys(e.metrics||{}).sort();
  document.getElementById('eventDetail').innerHTML=`<h3>${esc(e.title)} <span class="badge">${esc(TYPE_LABEL[e.type]||e.type)}</span></h3><p class="muted small">事件日 ${esc(e.date)} · 反应日 ${esc(e.reaction_date||'')} · ${esc(e.event_id)}</p><div style="overflow:auto"><table><thead><tr><th>指标</th><th class="num">值</th><th>单位</th></tr></thead><tbody>${keys.map(k=>`<tr><td>${esc(metricLabel(k))}</td><td class="num ${sign(e.metrics[k].value)}">${fmt(e.metrics[k].value)}</td><td class="muted">${esc(e.metrics[k].unit||'')}</td></tr>`).join('')}</tbody></table></div>`;
}
function renderAssumptions(){
  const scen=[...new Map(DATA.assumptions.map(a=>[a.scenario_id,`${a.scenario_name} v${a.scenario_version} (${a.scenario_status})`])).entries()];
  const periods=[...new Set(DATA.assumptions.map(a=>a.period))].sort();
  const ss=document.getElementById('scenarioSelect'), ps=document.getElementById('periodSelect');
  ss.innerHTML=scen.map(([id,label])=>`<option value="${esc(id)}">${esc(label)}</option>`).join('');
  ps.innerHTML=`<option value="all">全部期间</option>`+periods.map(p=>`<option value="${esc(p)}">${esc(p)}</option>`).join('');
  const draw=()=>{const sid=ss.value,period=ps.value;const rows=DATA.assumptions.filter(a=>a.scenario_id===sid&&(period==='all'||a.period===period));document.getElementById('assumptionRows').innerHTML=rows.map(a=>`<tr><td class="mono">${esc(a.metric_key)}</td><td>${esc(a.period)}</td><td class="num">${fmt(a.value,3)}</td><td>${esc(a.unit)}</td><td class="muted small">${a.supersedes_id?'supersedes '+esc(a.supersedes_id):'base'}</td></tr>`).join('');};
  ss.onchange=draw;ps.onchange=draw;draw();
}
function renderActions(){
  const rows=DATA.actions;
  document.getElementById('actionList').innerHTML=rows.length?`<div class="timeline">${rows.map(a=>`<div class="action"><div class="top"><div><span class="badge ${a.demo?'warn':''}">${esc(a.action_type)}</span> <strong>${esc(a.actor)}</strong> <span class="muted">${esc(a.actor_role)}</span></div><div class="muted small">${esc(a.created_at)}</div></div><p class="small">${esc(a.reason||'')}</p><p class="mono">${esc(a.scenario_id||'')}${a.batch_id?` · ${esc(a.batch_id)}`:''} ${a.metric_key?`· ${esc(a.metric_key)} ${esc(a.period||'')} · ${fmt(a.old_value)} → ${fmt(a.new_value)} ${esc(a.unit||'')}`:''}</p>${a.changes?`<ul class="small mono">${a.changes.map(c=>`<li>${esc(c.metric_key)} ${esc(c.period)}: ${fmt(c.old_value)} → ${fmt(c.new_value)} ${esc(c.unit||'')}</li>`).join('')}</ul>`:''}</div>`).join('')}</div>`:'<p class="muted">暂无动作</p>';
}
function renderChecks(){
  const p=DATA.pglite;const sum=document.getElementById('checkSummary');
  if(!p){sum.innerHTML='<p class="muted">尚未运行 PGlite 检查。</p>';document.getElementById('checkRows').innerHTML='';return;}
  const passed=p.checks.filter(c=>c.passed).length;
  sum.innerHTML=`<p><span class="badge ${p.passed?'pos':'neg'}">${p.passed?'PASS':'FAIL'}</span> ${passed}/${p.checks.length} 项通过；引擎 ${esc(p.engine)}；known gaps ${p.known_gaps?.length||0}。</p>`;
  document.getElementById('checkRows').innerHTML=p.checks.map(c=>`<tr><td class="mono">${esc(c.name)}</td><td><span class="badge ${c.passed?'pos':(c.known_gap?'warn':'neg')}">${c.passed?'PASS':(c.known_gap?'GAP':'FAIL')}</span></td><td class="num">${esc(JSON.stringify(c.actual))}</td></tr>`).join('');
}
renderStats();renderAcceptance();renderEvents();renderAssumptions();renderActions();renderChecks();
</script>
</body>
</html>
"""
