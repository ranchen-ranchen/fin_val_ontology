# Replay Narrative Layer

The replay stores a structured reasoning record per event: framework, consensus,
impact, reaction, decision, trade and postmortem. The narrative layer turns that
record into a readable explanation **without letting the model do arithmetic**.

## Two modes

| Mode | How it works | Network |
|---|---|---|
| Template (default) | Deterministic Chinese narrative built from reasoning fields; citations are field paths plus core filing/fact evidence IDs | none |
| LLM (optional) | Sends the reasoning JSON to DeepSeek/OpenAI-compatible endpoint; model returns `narrative` + field-path or evidence-ID citations; citations are validated against the record | gated |

LLM mode requires all three:

```bash
ENABLE_LLM=1
DEEPSEEK_API_KEY=...
python -m finval mvp-narrate --run-dir ... --llm --allow-data-egress
```

Without `--llm`, no network call is made. Without `--allow-data-egress`, the
LLM path refuses to run.

## Commands

```bash
# Generate drafts (template by default)
python -m finval mvp-narrate --run-dir output/002594/mvp/<run_id>

# Optional gated LLM path
python -m finval mvp-narrate --run-dir ... --llm --allow-data-egress

# Human review: approve drafts
python -m finval mvp-narrative-review \
  --path output/002594/mvp/<run_id>/narratives.jsonl \
  --approve --reviewer human:analyst --reason "checked against reasoning fields"

# Archive: only approved narratives enter the replay ontology
python -m finval mvp-archive --run-dir output/002594/mvp/<run_id>
```

`mvp-narrate` writes:

- `narratives.jsonl` — one record per event;
- `narratives.md` — a readable table for review.

Existing approved narratives are preserved when drafts are regenerated.

## Record schema

```json
{
  "narrative_id": "narrative:<run_id>:<as_of>:<event_type>:<period>:v1",
  "reasoning_id": "reasoning:<run_id>:<as_of>:<event_type>:<period>",
  "company": "002594",
  "event_type": "monthly",
  "period": "2025-02",
  "as_of": "2025-03-04",
  "narrative": "2025-03-04 月度销量事件（2025-02）：实际 ...；决策：不交易 ...",
  "citations": [
    "event.surprise",
    "event.filing_id",
    "reaction.ratio",
    "filing:monthly_2025_02:page:1",
    "fact:9m_2024:is:net_profit_parent:9M_2024:current"
  ],
  "evidence": [
    "filing:monthly_2025_02",
    "filing:monthly_2025_02:page:1",
    "filing:monthly_2025_02:sha256:<hash>",
    "filing:9m_2024",
    "fact:..."
  ],
  "model": "template:v1",
  "prompt_version": "narrative-v1",
  "generated_at": "...",
  "status": "draft",
  "reviewed_by": null,
  "reviewed_at": null,
  "llm_error": null
}
```

## Template narrative

The template explains:

1. event type, period, actual vs expected range and surprise;
2. stock / market / abnormal return and raw vs adjusted reaction ratio;
3. assessment label and decision;
4. paper trade entry/exit/return (if executed);
5. postmortem outcome and attribution;
6. event-time framework (latest report, TTM NP, P/E, P/B, implied ROE).

Every sentence is built from a field in the reasoning record. Citations are the
field paths used, e.g. `event.surprise`, `reaction.ratio`, `decision.reason`,
`postmortem.attribution`.

The citation list also carries **evidence IDs** when the record contains them:

- `event.filing_id` / `event.pdf_page` / `event.filing_sha256`;
- `filing:<doc_id>`, `filing:<doc_id>:page:<n>`,
  `filing:<doc_id>:sha256:<hash>`;
- `framework.source_filing_id` / `framework.source_filing_sha256`;
- the TTM component fact IDs (`fact:<doc>:<statement>:<account>:<period>:<role>`)
  and `framework.parent_equity_fact_id`.

These are derived from the record; the narrative layer never invents an ID.

## LLM path and safety

- The prompt contains only the reasoning record; no API key is logged.
- The model must return strict JSON with `narrative` and `citations`.
- Every citation is checked against the set of field paths **and** the evidence
  IDs derivable from the record; a citation that does not exist rejects the LLM
  output.
- If the LLM fails, the template narrative is used and the error is recorded in
  `llm_error`.
- The narrative is always `draft`; it cannot be archived until a human runs
  `mvp-narrative-review --approve`.

## Archive integration

`archive_replay` reads `narratives.jsonl` and:

- archives only `status == "approved"` rows;
- writes them to the replay archive as `narratives.jsonl`;
- adds `narrative_id` / `narrative_status` to the assessment properties;
- records `narratives` and `narratives_skipped_draft` counts in the manifest.

`ReplayStore.timeline()` returns the approved narrative alongside the assessment
and trade. Draft narratives stay in the replay run directory and are excluded
from the ontology archive.

## Current demo

The test suite generates one template narrative, approves it, archives it, and
verifies that:

- the assessment carries the `narrative_id`;
- `narratives.jsonl` exists in the archive;
- `mvp-timeline` returns the approved narrative.

The default archive only contains approved narratives; run `mvp-narrate` and
`mvp-narrative-review --approve` before re-archiving to populate it.

## Limitations

- Template narratives are factual but deterministic; they are not independent
  research insight.
- Evidence citations identify the filing/page/hash and fact cells, but the
  model does not read the PDF itself; the deterministic facts remain the
  source of truth.
- The LLM is not allowed to calculate or modify numbers; all arithmetic remains
  in the deterministic replay.
- Review is a simple approval flag, not a full audit workflow.
