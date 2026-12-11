"""Self-contained review cockpit: events, price/volume reactions and logic-chain cards."""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

VOLUME_EXPANDED = 1.2
VOLUME_CONTRACTED = 0.8


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8").strip()
    return [json.loads(line) for line in text.splitlines()] if text else []


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _pct(value: Any, digits: int = 2) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value) * 100:.{digits}f}%"
    except (TypeError, ValueError):
        return "—"


def _num(value: Any, digits: int = 2) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "—"


def _badge(value: str, tone: str = "") -> str:
    return f'<span class="badge {tone}">{_esc(value)}</span>'


def _volume_label(ratio: Any) -> str:
    if ratio is None:
        return "unknown"
    try:
        value = float(ratio)
    except (TypeError, ValueError):
        return "unknown"
    if value >= VOLUME_EXPANDED:
        return "expanded"
    if value <= VOLUME_CONTRACTED:
        return "contracted"
    return "normal"


def _price_bar(stats: dict[str, Any]) -> str:
    values = [
        stats.get("min"),
        stats.get("p10"),
        stats.get("p25"),
        stats.get("p50"),
        stats.get("p75"),
        stats.get("p90"),
        stats.get("max"),
    ]
    if any(value is None for value in values):
        return '<div class="muted small">样本不足，无价格分布图</div>'
    low = min(values)
    high = max(values)
    span = high - low or 1.0

    def pct(value: float) -> float:
        return max(0.0, min(100.0, (value - low) / span * 100.0))

    left = pct(stats["p10"])
    right = pct(stats["p90"])
    median = pct(stats["p50"])
    q1 = pct(stats["p25"])
    q3 = pct(stats["p75"])
    zero = pct(0.0)
    return f"""
    <div class="dist">
      <div class="dist-axis"><span>{_pct(low)}</span><span>0</span><span>{_pct(high)}</span></div>
      <div class="dist-track">
        <div class="dist-zero" style="left:{zero:.1f}%"></div>
        <div class="dist-range" style="left:{left:.1f}%;width:{max(1.0,right-left):.1f}%"></div>
        <div class="dist-iqr" style="left:{q1:.1f}%;width:{max(1.0,q3-q1):.1f}%"></div>
        <div class="dist-median" style="left:{median:.1f}%"></div>
      </div>
      <div class="muted small">p10 / p25 / median / p75 / p90：{_pct(stats['p10'])} / {_pct(stats['p25'])} / {_pct(stats['p50'])} / {_pct(stats['p75'])} / {_pct(stats['p90'])}；n={stats.get('n')}</div>
    </div>"""


def _volume_bar(stats: dict[str, Any]) -> str:
    values = [stats.get("p10"), stats.get("p50"), stats.get("p90")]
    if any(value is None for value in values):
        return '<div class="muted small">样本不足，无成交量分布图</div>'
    low = min(values + [1.0])
    high = max(values + [1.0])
    span = high - low or 1.0

    def pct(value: float) -> float:
        return max(0.0, min(100.0, (value - low) / span * 100.0))

    left = pct(stats["p10"])
    right = pct(stats["p90"])
    median = pct(stats["p50"])
    baseline = pct(1.0)
    return f"""
    <div class="dist">
      <div class="dist-axis"><span>{_num(low)}x</span><span>1.0x 基线</span><span>{_num(high)}x</span></div>
      <div class="dist-track">
        <div class="dist-zero" style="left:{baseline:.1f}%"></div>
        <div class="dist-range" style="left:{left:.1f}%;width:{max(1.0,right-left):.1f}%"></div>
        <div class="dist-median" style="left:{median:.1f}%"></div>
      </div>
      <div class="muted small">p10 / median / p90：{_num(stats['p10'])}x / {_num(stats['p50'])}x / {_num(stats['p90'])}x；n={stats.get('n')}；高于基线占比 {_pct(stats.get('above_baseline_share'), 1)}</div>
    </div>"""


def _event_rows(events: list[dict[str, Any]]) -> str:
    rows = []
    for event in events:
        h5 = (event.get("horizons") or {}).get("5") or {}
        volume_ratio = h5.get("volume_ratio")
        volume_state = _volume_label(volume_ratio)
        volume_text = f"{_num(volume_ratio)}x" if volume_ratio is not None else "—"
        tone = (
            "good"
            if volume_state == "expanded"
            else "warn"
            if volume_state == "contracted"
            else ""
        )
        rows.append(
            f"""<tr>
              <td>{_esc(event.get('reaction_date'))}</td>
              <td>{_esc(event.get('event_type'))}<br><span class="muted small">{_esc(event.get('direction'))}</span></td>
              <td>{_esc(event.get('title'))}<br><span class="muted small">{_esc(event.get('summary'))[:120]}</span></td>
              <td class="num">{_pct(h5.get('raw'))}</td>
              <td class="num">{_pct(h5.get('ar_market'))}</td>
              <td class="num"><strong>{_pct(h5.get('ar_sector'))}</strong></td>
              <td class="num">{volume_text}</td>
              <td>{_badge(volume_state, tone)}</td>
              <td>{_badge('fragile' if event.get('fragile') else 'stable', 'warn' if event.get('fragile') else 'good')}</td>
              <td>{_esc(event.get('market_regime'))}<br><span class="muted small">{_esc(event.get('liquidity_bucket'))}</span></td>
            </tr>"""
        )
    return "".join(rows) or '<tr><td colspan="10" class="muted">无事件</td></tr>'


def _chain_rows(card: dict[str, Any]) -> str:
    rows = []
    for step in card.get("logic_chain") or []:
        rows.append(
            f"""<tr>
              <td class="num">{_esc(step.get('step'))}</td>
              <td>{_badge(str(step.get('node') or ''))}</td>
              <td>{_esc(step.get('statement'))}</td>
              <td class="small mono">{_esc(', '.join(step.get('depends_on') or []))}</td>
            </tr>"""
        )
    return "".join(rows) or '<tr><td colspan="4" class="muted">逻辑链缺失</td></tr>'


def _assumption_rows(card: dict[str, Any]) -> str:
    rows = []
    for item in card.get("assumptions") or []:
        status = str(item.get("status") or "open")
        rows.append(
            f"""<tr>
              <td class="mono small">{_esc(item.get('assumption_id'))}</td>
              <td>{_esc(item.get('statement'))}<br><span class="muted small">失效条件：{_esc(item.get('falsifier'))}</span></td>
              <td>{_badge(status, 'warn' if status == 'challenged' else '')}</td>
            </tr>"""
        )
    return "".join(rows) or '<tr><td colspan="3" class="muted">假设缺失</td></tr>'


def _mechanism_html(card: dict[str, Any]) -> str:
    items = []
    for item in card.get("mechanisms") or []:
        role = str(item.get("role") or "")
        cls = "mech primary" if role == "primary" else "mech"
        items.append(
            f"""<div class="{cls}">
              <div>{_badge(role, 'good' if role == 'primary' else '')} <span class="mono small">{_esc(item.get('mechanism_id'))}</span></div>
              <p>{_esc(item.get('statement'))}</p>
              <p class="muted small">依赖假设：{_esc(', '.join(item.get('depends_on') or []))}</p>
            </div>"""
        )
    return "".join(items) or '<div class="muted small">机制缺失</div>'


def _counterexample_rows(card: dict[str, Any]) -> str:
    rows = []
    for item in card.get("counterexamples") or []:
        rows.append(
            f"""<tr>
              <td>{_esc(item.get('reaction_date'))}</td>
              <td>{_esc(item.get('title'))}</td>
              <td class="num">{_pct(item.get('price_car5'))}</td>
              <td class="num">{_num(item.get('volume_ratio'))}x</td>
              <td>{_esc(item.get('failed_step'))}<br><span class="muted small mono">{_esc(', '.join(item.get('failed_assumptions') or []))}</span></td>
              <td>{_esc(item.get('reason'))}</td>
            </tr>"""
        )
    return "".join(rows) or '<tr><td colspan="6" class="muted">样本内未找到反例；仍需按搜索协议继续找。</td></tr>'


def _card_html(card: dict[str, Any]) -> str:
    reaction = card.get("market_reaction") or {}
    price = reaction.get("price") or {}
    volume = reaction.get("volume") or {}
    price_stats = price.get("stats") or {}
    volume_stats = volume.get("stats") or {}
    pattern = reaction.get("observed_pattern") or {}
    sample = (card.get("condition") or {}).get("sample") or {}
    low = sample.get("low_sample") or price_stats.get("low_sample")
    counterexamples = card.get("counterexamples") or []
    cmb_ids = (card.get("evidence") or {}).get("cmb_ids") or []
    promotion = card.get("promotion") or {}
    claim = card.get("claim") or {}
    reconciliation = card.get("direction_reconciliation") or {}
    blockers = promotion.get("blocking_reasons") or []
    warnings = promotion.get("warnings") or []
    return f"""
    <section class="card">
      <div class="card-head">
        <div>
          <h3>{_esc(card.get('event_type'))} / {_esc(card.get('direction'))}</h3>
          <p class="muted small">{_esc(card.get('card_id'))} · v{_esc(card.get('version'))} · {_esc(card.get('status'))}</p>
        </div>
        <div>{_badge('low_sample' if low else 'n>=5', 'warn' if low else 'good')} {_badge(f"n={sample.get('n', price_stats.get('n'))}")} {_badge('documented' if card.get('status') == 'documented' else str(card.get('status')), 'good' if card.get('status') == 'documented' else 'warn')}</div>
      </div>
      <p class="claim">{_esc(claim.get('statement'))}</p>
      <p class="muted small">因果状态：{_esc(claim.get('causal_status'))}；{_esc(claim.get('identification'))}</p>
      <p class="muted small">方向核对：{_esc(reconciliation.get('note'))} 候选机制：{_esc(reconciliation.get('candidate_mechanism_id') or '—')}</p>
      <div class="grid2">
        <div>
          <h4>条件</h4>
          <pre>{_esc(json.dumps(card.get('condition') or {}, ensure_ascii=False, indent=2))}</pre>
        </div>
        <div>
          <h4>观察到的反应模式</h4>
          <p>{_esc(pattern.get('summary'))}</p>
          <p class="muted small">价格代理：{_esc(reaction.get('price_proxy'))}</p>
          <p class="muted small">成交量代理：{_esc(reaction.get('volume_proxy'))}</p>
        </div>
      </div>
      <h4>价格反应：市场 + 行业调整后 CAR[0,+5]</h4>
      {_price_bar(price_stats)}
      <h4>成交量反应：相对自身 20 日基线</h4>
      {_volume_bar(volume_stats)}
      <h4 style="margin-top:14px">逻辑链：事件 → 信息 → 机制 → 市场反应</h4>
      <div class="table-wrap"><table class="chain-table"><thead><tr><th class="num">步骤</th><th>环节</th><th>陈述</th><th>依赖假设</th></tr></thead><tbody>{_chain_rows(card)}</tbody></table></div>
      <p class="muted small">{_esc(card.get('logic_chain_note'))}</p>
      <div class="grid2" style="margin-top:12px">
        <div>
          <h4>逻辑链依赖的假设</h4>
          <div class="table-wrap"><table><thead><tr><th>ID</th><th>假设 / 失效条件</th><th>状态</th></tr></thead><tbody>{_assumption_rows(card)}</tbody></table></div>
        </div>
        <div>
          <h4>机制</h4>
          {_mechanism_html(card)}
        </div>
      </div>
      <h4 style="margin-top:12px">逻辑链失效的反例</h4>
      <div class="table-wrap"><table><thead><tr><th>日期</th><th>事件</th><th class="num">价格 CAR5</th><th class="num">成交量</th><th>失效环节 / 假设</th><th>原因</th></tr></thead><tbody>{_counterexample_rows(card)}</tbody></table></div>
      <p class="muted small">搜索范围：{_esc((card.get('counterexample_search') or {}).get('scope'))}；找到 {_esc((card.get('counterexample_search') or {}).get('found'))} 个；标准：{_esc((card.get('counterexample_search') or {}).get('criteria'))}</p>
      <div class="grid2" style="margin-top:12px">
        <div>
          <h4>决策边界</h4>
          <p class="small">{_esc((card.get('decision_guidance') or {}).get('usage'))}</p>
          <p class="muted small">人工复核：{_esc((card.get('decision_guidance') or {}).get('human_review'))}</p>
          <p class="muted small">失效条件：{_esc((card.get('decision_guidance') or {}).get('invalidation'))}</p>
          <p class="muted small">晋升阻塞：{_esc('；'.join(blockers) or '无')}</p>
          <p class="muted small">晋升提醒：{_esc('；'.join(warnings) or '无')}</p>
        </div>
        <div>
          <h4>证据与谱系</h4>
          <p class="small">因子模型：<span class="mono">{_esc((card.get('evidence') or {}).get('factor_model', {}).get('model_id'))}</span></p>
          <p class="small">关联 CMB：{_esc(', '.join(cmb_ids)) if cmb_ids else '—'}</p>
          <p class="small">fragile 事件：{_esc((card.get('evidence') or {}).get('fragile_count'))}</p>
          <p class="small">事件数：{_esc(len((card.get('lineage') or {}).get('event_ids') or []))}；反例数：{_esc(len(counterexamples))}</p>
        </div>
      </div>
    </section>"""


def build_review_dashboard(
    run_dir: str | Path,
    out: str | Path | None = None,
) -> dict[str, Any]:
    directory = Path(run_dir)
    run = _read_json(directory / "run.json")
    events = _read_jsonl(directory / "events.jsonl")
    from finval.review.promotion import latest_cards

    cards = latest_cards(_read_jsonl(directory / "cards.jsonl"))
    if not run:
        raise FileNotFoundError(f"missing review run: {directory / 'run.json'}")
    destination = Path(out) if out else directory / "review_dashboard.html"
    page = TEMPLATE.replace("__RUN_SUMMARY__", _esc(json.dumps(run, ensure_ascii=False, indent=2)))
    page = page.replace("__EVENT_ROWS__", _event_rows(events))
    page = page.replace("__CARDS__", "".join(_card_html(card) for card in cards) or '<div class="empty">暂无卡片</div>')
    page = page.replace("__FACTOR_MODEL__", _esc(json.dumps(run.get("factor_model") or {}, ensure_ascii=False, indent=2)))
    page = page.replace("__NOTES__", "".join(f"<li>{_esc(item)}</li>" for item in run.get("notes") or []))
    try:
        from finval.report.dashboard import _embed_font_face

        page = _embed_font_face(page)
    except Exception:  # noqa: BLE001
        page = page.replace("__FONT_FACE__", "")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(page, encoding="utf-8")
    return {
        "html": str(destination),
        "bytes": destination.stat().st_size,
        "events": len(events),
        "cards": len(cards),
        "documented_cards": sum(
            1 for card in cards if card.get("status") == "documented"
        ),
    }


TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Event Reaction Review Cockpit</title>
<style>
__FONT_FACE__
:root{
  --bg:#f5f7fa; --surface:#fff; --surface2:#f0f4f9; --ink:#17202b; --muted:#5d6b7c;
  --line:#dfe5ec; --accent:#1f6feb; --good:#137a4b; --good-soft:#e7f6ee;
  --warn:#9a6700; --warn-soft:#fff4d6; --bad:#b42318; --bad-soft:#fdecea;
}
@media (prefers-color-scheme: dark){
  :root{--bg:#0e141b;--surface:#151d26;--surface2:#1b2531;--ink:#e8eef6;--muted:#9aa8b8;
  --line:#283545;--accent:#7db4ff;--good:#66d19e;--good-soft:#123526;--warn:#f0c36a;
  --warn-soft:#34280e;--bad:#ff8b82;--bad-soft:#3a1715;}
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.55 "Dashboard CJK",-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans SC","Microsoft YaHei",sans-serif}
.wrap{max-width:1320px;margin:0 auto;padding:0 22px}
header{background:linear-gradient(135deg,var(--surface),#e8f0ff);border-bottom:1px solid var(--line)}
header .wrap{padding:26px 22px 16px}
.eyebrow{color:var(--accent);font-size:12px;font-weight:750;letter-spacing:.12em;text-transform:uppercase}
h1{font-size:28px;margin:6px 0}
h2{font-size:20px;margin:0 0 4px}h3{font-size:16px;margin:0 0 4px}h4{font-size:13px;margin:12px 0 6px;color:var(--muted)}
p{margin:6px 0}.muted{color:var(--muted)}.small{font-size:12px}.mono{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px}
main{padding:18px 0 50px}
.card{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:16px;margin:0 0 16px;box-shadow:0 8px 24px rgba(18,32,52,.05)}
.card-head{display:flex;justify-content:space-between;gap:12px;align-items:flex-start;flex-wrap:wrap}
.claim{font-size:15px;font-weight:650;border-left:3px solid var(--accent);padding-left:10px}
.badge{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--surface2);color:var(--muted);font-size:11px;font-weight:650}
.badge.good{background:var(--good-soft);color:var(--good)}.badge.warn{background:var(--warn-soft);color:var(--warn)}.badge.bad{background:var(--bad-soft);color:var(--bad)}
.table-wrap{overflow:auto;max-height:620px;border:1px solid var(--line);border-radius:12px}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:11px;color:var(--muted);font-weight:700;text-transform:uppercase;letter-spacing:.04em}
td.num,th.num{text-align:right;white-space:nowrap}
tr:last-child td{border-bottom:0}
pre{white-space:pre-wrap;word-break:break-word;background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:10px;max-height:260px;overflow:auto;font-size:11px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.dist{margin:8px 0}.dist-axis{display:flex;justify-content:space-between;color:var(--muted);font-size:11px}
.dist-track{position:relative;height:23px;background:var(--surface2);border-radius:8px;margin:5px 0;border:1px solid var(--line)}
.dist-zero{position:absolute;top:-3px;bottom:-3px;width:1px;background:var(--muted)}
.dist-range{position:absolute;top:6px;height:9px;background:#9cc3ff;border-radius:5px}
.dist-iqr{position:absolute;top:4px;height:13px;background:var(--accent);opacity:.55;border-radius:6px}
.dist-median{position:absolute;top:1px;height:19px;width:3px;background:var(--ink);border-radius:2px}
.mech{border:1px solid var(--line);border-radius:10px;padding:8px 10px;margin:6px 0;background:var(--bg)}
.mech.primary{border-left:3px solid var(--accent)}
.empty{color:var(--muted);text-align:center;padding:20px;border:1px dashed var(--line);border-radius:12px}
footer{color:var(--muted);font-size:12px;padding:10px 0 30px}
@media(max-width:900px){.grid2{grid-template-columns:1fr}}
@media(max-width:600px){.wrap{padding:0 14px}}
</style>
</head>
<body>
<header><div class="wrap">
  <div class="eyebrow">Event → market/industry-adjusted price + volume reaction → logic chain → card</div>
  <h1>复盘 Agent：条件化事件—市场反应知识库</h1>
  <p class="muted">价格反应剥离市场与行业；成交量使用自身 20 日基线。卡片记录候选逻辑链、依赖假设、机制与反例；不做统计显著性检验，不是因果识别，也不是交易信号。</p>
</div></header>
<main class="wrap">
  <section class="card">
    <h2>总览</h2>
    <div id="summary"><pre>__RUN_SUMMARY__</pre></div>
    <div class="grid2" style="margin-top:12px">
      <div><h4>价格/成交量代理与因子模型</h4><pre>__FACTOR_MODEL__</pre></div>
      <div><h4>边界</h4><ul>__NOTES__</ul></div>
    </div>
  </section>

  <section class="card">
    <h2>事件与反应</h2>
    <p class="muted small"><strong>ar_sector</strong> 为市场 + 行业 OLS 残差，是价格反应的主指标；raw / ar_market 保留用于审计。成交量倍数为事件窗口日均成交量 / 前 20 日均量。fragile 表示 raw / market / sector 符号不一致。</p>
    <div class="table-wrap"><table><thead><tr><th>反应日</th><th>事件</th><th>标题</th><th class="num">raw</th><th class="num">market</th><th class="num">sector</th><th class="num">成交量</th><th>量能</th><th>模型一致性</th><th>状态</th></tr></thead><tbody>__EVENT_ROWS__</tbody></table></div>
  </section>

  <section class="card">
    <h2>条件化知识卡片</h2>
    <p class="muted small">每张卡片包含：条件、价格与成交量反应、逻辑链、依赖假设、机制、逻辑链失效反例。`documented` 表示结构完整，不等于因果成立或已批准。</p>
    __CARDS__
  </section>
</main>
<footer class="wrap">只读页面 · 数据源：本地事件/价格/指数 + 研究 CMB · 不是投资建议 · 无统计显著性检验</footer>
</body>
</html>
"""
