"""Write the ontology migration bundle to disk and expose the CLI entry point."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

from finval.ontology.mapping import COMPANY_CODE, MigrationBundle, build_bundle
from finval.paths import DATA_DIR

SCHEMA_VERSION = "0.5.0"


def _jsonl(path: Path, rows: Iterable[dict[str, Any]], sort_key) -> int:
    materialized = sorted(rows, key=sort_key)
    with path.open("w", encoding="utf-8") as fh:
        for row in materialized:
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    return len(materialized)


def _object_sort(row: dict[str, Any]):
    return row.get("object_id", "")


def _link_sort(row: dict[str, Any]):
    return (row.get("from_object_id", ""), row.get("link_type", ""), row.get("to_object_id", ""))


def _metric_sort(row: dict[str, Any]):
    return row.get("metric_key", "")


def _typed_sort(row: dict[str, Any]):
    return row.get("object_id", "")


def write_bundle(bundle: MigrationBundle, out_dir: str | Path) -> dict[str, Any]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files: dict[str, dict[str, Any]] = {}

    entries = [
        ("objects.jsonl", bundle.objects, _object_sort),
        ("links.jsonl", bundle.links, _link_sort),
        ("metric_definitions.jsonl", bundle.metric_definitions, _metric_sort),
    ]
    for name, rows, key in entries:
        path = out / name
        files[name] = {"path": name, "rows": _jsonl(path, rows, key)}
    for table, name in (
        ("company", "companies.jsonl"),
        ("security", "securities.jsonl"),
        ("segment", "segments.jsonl"),
        ("filing", "filings.jsonl"),
        ("fact", "facts.jsonl"),
        ("metric_value", "metric_values.jsonl"),
        ("event", "events.jsonl"),
        ("scenario", "scenarios.jsonl"),
        ("valuation", "valuations.jsonl"),
        ("assumption", "assumptions.jsonl"),
        ("document", "documents.jsonl"),
        ("research_role", "research_roles.jsonl"),
        ("research_session", "research_sessions.jsonl"),
        ("cognitive_block", "cognitive_blocks.jsonl"),
        ("research_view", "research_views.jsonl"),
        ("conflict", "conflicts.jsonl"),
        ("consumption_record", "consumption_records.jsonl"),
    ):
        path = out / name
        files[name] = {
            "path": name,
            "rows": _jsonl(path, bundle.typed.get(table, []), _typed_sort),
        }

    failed = [check["name"] for check in bundle.parity.get("checks", []) if not check["passed"]]
    manifest = {
        "company": bundle.company_code,
        "schema_version": SCHEMA_VERSION,
        "ontology_bundle_version": "0.5.0",
        "metric_registry_version": bundle.metric_registry_version,
        "scenario_driver_registry_version": bundle.driver_registry_version,
        "generated_at": bundle.generated_at,
        "source": "finval ontology-migrate",
        "counts": bundle.counts,
        "parity": {
            "passed": bool(bundle.parity.get("passed")),
            "failed_checks": failed,
            "checks": len(bundle.parity.get("checks", [])),
        },
        "sources": bundle.sources,
        "files": files,
        "notes": [
            "Assumption objects are materialized from scenario drivers; Scenario.drivers is kept as the source copy.",
            "Event metrics use scope=event:{event_key}; scenario outputs use scope=scenario:{scenario_id} so same-day values cannot collide.",
            "TTM and parent-equity metrics link to the specific Fact rows via DERIVED_FROM.",
            "Metric values use percent units as percentage points (e.g. 21.26 means 21.26%).",
            "Valuation.implied_roe and expected_return are decimals (0.2126 means 21.26%).",
            "Research-layer projections (documents, roles, sessions, cognitive blocks, views, conflicts, consumption records) are present but empty until P2.",
            "No PostgreSQL execution is performed by this command; load the JSONL after schema review.",
        ],
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (out / "parity.json").write_text(
        json.dumps(bundle.parity, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (out / "MIGRATION.md").write_text(_migration_markdown(bundle, files), encoding="utf-8")
    return {
        "run_dir": str(out),
        "manifest": str(out / "manifest.json"),
        "parity": str(out / "parity.json"),
        "migration_notes": str(out / "MIGRATION.md"),
        "files": files,
        "counts": bundle.counts,
        "parity_passed": bool(bundle.parity.get("passed")),
    }


def _migration_markdown(bundle: MigrationBundle, files: dict[str, dict[str, Any]]) -> str:
    failed = [check for check in bundle.parity.get("checks", []) if not check["passed"]]
    fact_count = bundle.counts.get("typed", {}).get("fact", 0)
    filing_count = bundle.counts.get("typed", {}).get("filing", 0)
    lines = [
        "# BYD 估值 + 事件本体迁移包",
        "",
        f"- 生成时间：{bundle.generated_at}",
        f"- 公司：{bundle.company_code}",
        f"- Schema 版本：{SCHEMA_VERSION}；指标注册表：v{bundle.metric_registry_version}；情景驱动注册表：v{bundle.driver_registry_version}",
        f"- Parity：{'通过' if bundle.parity.get('passed') else '未通过'}",
        f"- 对象：{bundle.counts.get('objects', 0):,}；链接：{bundle.counts.get('links', 0):,}；指标定义：{bundle.counts.get('metric_definitions', 0)}",
        "",
        "## 对象计数",
        "",
        "| 对象类型 | 数量 |",
        "|---|---:|",
    ]
    for key, value in bundle.counts.get("objects_by_type", {}).items():
        lines.append(f"| {key} | {value:,} |")
    lines += [
        "",
        "## 链接计数",
        "",
        "| 链接类型 | 数量 |",
        "|---|---:|",
    ]
    for key, value in bundle.counts.get("links_by_type", {}).items():
        lines.append(f"| {key} | {value:,} |")
    lines += [
        "",
        "## 文件",
        "",
        "| 文件 | 行数 |",
        "|---|---:|",
    ]
    for name, info in files.items():
        lines.append(f"| {name} | {info['rows']:,} |")
    lines += [
        "",
        "## 映射规则",
        "",
        "- `Company`、`Security`、`Segment`：来自公司配置、行情快照和公司目录。",
        f"- `Filing`：来自 `data/catalog/002594_filings.json`，共 {filing_count} 份（含月度产销快报）。",
        f"- `Fact`：来自 `facts.csv`，共 {fact_count:,} 条；保留原始单位、页码、PDF 哈希、原始标签和行文本；",
        f"  `value × unit_multiplier` 统一到千元，并与 `value_kyuan` 做 {fact_count:,} 条 parity。",
        "- `Event`：来自估值事件研究，中文类型映射为 earnings/guidance/policy/rate/corporate；",
        "  来源 URL 与 filing 目录匹配时写入 `source_filing_id`。",
        "- `Metric`：来自指标注册表和历史估值/事件结果；半年度历史 9 个时点用收盘价，",
        "  当前时点用行情快照；事件时点用事件后价格。百分比指标存百分点（21.26 表示 21.26%）。",
        "- 双时间轴：价格/股本类指标 `known_at = as_of`；财务类指标若对应 filing 公告日晚于",
        "  `as_of`，`known_at` 取公告日，避免把 H1 财报的 TTM 利润回填到 6 月 30 日。",
        "- `Scenario`：base/bear/bull 三套 YAML 驱动完整保存在 `Scenario.drivers` 和 typed `scenario.drivers`。",
        "- `Valuation`：三个情景各一个当前快照；`pe` 为 A 股价格 / FY2027E EPS，",
        "  `implied_roe` 和 `expected_return` 为小数。",
        "",
        "## 暂缓项",
        "",
        "- `Assumption` 对象：三套情景的 driver 已拆成一等 Assumption，目标为 driver Metric；",
        "  更新动作会在 `actions/` 生成新的 Scenario 版本和完整假设集。",
        "- 情景输出指标（scenario_revenue / scenario_net_profit_parent 等）暂存在 valuation.inputs，",
        "  因为现有 `metric:{key}:{as_of}:v1` ID 不包含 scenario 维度。",
        "- TTM 指标到 Fact 的逐项血缘暂未展开；当前使用 Metric → Metric 的依赖图。",
        "- 政策/利率事件的 `effective_date` 暂等于事件 `date`；事件配置尚未维护单独生效日。",
        "- 研究层 typed tables 已建（schema 0.4.0），P1 迁移输出为空；P2 由主权研究存储与治理任务填充。",
        "- 验收问题 5 需要加载 `actions/action_log.jsonl`；示例动作由 `ontology-action --demo` 生成。",
        "",
        "## 加载顺序建议",
        "",
        "1. `schema.sql` 中的词表和表结构；",
        "2. `objects.jsonl` → `ontology_object` / `ontology_object_version`；",
        "3. `companies.jsonl`、`securities.jsonl`、`segments.jsonl`、`filings.jsonl`、`facts.jsonl`；",
        "4. `metric_definitions.jsonl` → `metric_values.jsonl`；",
        "5. `events.jsonl`、`scenarios.jsonl`、`valuations.jsonl`；",
        "6. `links.jsonl`；",
        "7. 研究层 JSONL（P1 为空）：`documents.jsonl` → `research_roles.jsonl` → `research_sessions.jsonl` → `cognitive_blocks.jsonl` → `research_views.jsonl` → `conflicts.jsonl` → `consumption_records.jsonl`；",
        "8. `assumptions.jsonl`（378 条情景驱动假设）。",
        "",
        "加载提示：`objects.jsonl` 每行同时含身份字段和版本字段，需拆分到 `ontology_object`",
        "与 `ontology_object_version`；`depends_on_metrics`/`inputs` 为 JSON 数组，需转换为",
        "Postgres `text[]`；`properties`/`drivers`/`inputs` 写入 `jsonb`。",
        "",
    ]
    if failed:
        lines += ["## Parity 失败项", ""]
        for check in failed:
            lines.append(
                f"- `{check['name']}`: expected={check.get('expected')}, actual={check.get('actual')}"
            )
        lines.append("")
    else:
        lines += ["## Parity", "", "全部检查通过。", ""]
    return "\n".join(lines)


def migrate(
    code: str = COMPANY_CODE,
    *,
    out_dir: str | Path | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    bundle = build_bundle(code, generated_at=generated_at)
    destination = Path(out_dir) if out_dir else DATA_DIR / "ontology" / code
    result = write_bundle(bundle, destination)
    result["bundle"] = bundle
    return result
