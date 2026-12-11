"""L1/L2/L3 evidence verification.

L1 is deterministic existence: the quote must be found at the claimed locator
in the registered snapshot.  L2 judges whether the quote supports the claim
(not whether the claim is true).  L3 resolves citations to source roots and
counts independent corroboration instead of counting articles.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any, Protocol

from finval.llm.citations import normalize_text
from finval.ontology.ids import slug
from finval.research.documents import DocumentStore
from finval.research.memory import SovereignMemory
from finval.research.models import utc_now
from finval.research.sources import SourceRegistry

L2_VERDICTS = {
    "supports",
    "partially_supports",
    "not_supporting",
    "contradicts",
    "ambiguous",
}
L3_CLASSES = {
    "independent",
    "same_source",
    "syndicated",
    "derived",
    "common_origin",
    "unknown",
}
SUPPORT_VERDICTS = {"supports", "partially_supports"}

_OPPOSITES = (
    ("上升", "下降"),
    ("增加", "减少"),
    ("增长", "下滑"),
    ("高于", "低于"),
    ("盈利", "亏损"),
    ("批准", "否决"),
    ("支持", "反对"),
    ("上调", "下调"),
    ("positive", "negative"),
    ("increase", "decrease"),
    ("rise", "fall"),
)
_NEGATION = re.compile(
    # ``不同``/``不断``/``不仅`` etc. are not logical negations.  Treat the
    # bare ``不`` as negation only when it is not one of these compounds.
    r"不(?!同|断|仅|但|过|久|少|光|锈钢|受|应求)|未(?!来)|没有|无法|否认|不会|不能|"
    r"not\b|no\b|never",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _claim_text(claim: dict[str, Any]) -> str:
    return str(claim.get("statement") or json.dumps(claim, ensure_ascii=False))


def _tokens(text: str) -> set[str]:
    # English words need whitespace; Chinese bigrams use normalized text.
    raw = text.lower()
    ascii_tokens = set(re.findall(r"[a-z0-9]+", raw))
    chinese = re.sub(r"[^一-鿿]", "", normalize_text(raw))
    if len(chinese) > 1:
        bigrams = {chinese[index : index + 2] for index in range(len(chinese) - 1)}
    elif chinese:
        bigrams = {chinese}
    else:
        bigrams = set()
    return ascii_tokens | bigrams


def _numbers(text: str) -> set[str]:
    # Keep whitespace so adjacent table columns do not merge into one number.
    return set(_NUMBER.findall(unicodedata.normalize("NFKC", text)))


def _opposite(claim: str, quote: str) -> bool:
    claim_lower = claim.lower()
    quote_lower = quote.lower()
    for first, second in _OPPOSITES:
        if (first in claim_lower and second in quote_lower) or (
            second in claim_lower and first in quote_lower
        ):
            return True
    return False


def _requires_corroboration(cmb: dict[str, Any]) -> bool:
    claim = cmb.get("claim") or {}
    if claim.get("corroboration_required") or claim.get("corroboration"):
        return True
    text = json.dumps(claim, ensure_ascii=False).lower()
    keywords = (
        "独立来源",
        "多方",
        "共识",
        "交叉验证",
        "independent sources",
        "multiple sources",
        "corroborat",
        "consensus",
    )
    return any(keyword in text for keyword in keywords)


class SupportJudge(Protocol):
    def judge(
        self, claim: dict[str, Any], quote: str, context: str
    ) -> dict[str, Any]: ...


class RuleBasedSupportJudge:
    """Transparent heuristic L2 judge used offline and as a pre-check."""

    rubric_version = "heuristic-v1"

    def judge(
        self, claim: dict[str, Any], quote: str, context: str
    ) -> dict[str, Any]:
        claim_text = _claim_text(claim)
        quote_text = str(quote or "").strip()
        signals: dict[str, Any] = {}
        if not quote_text:
            return {
                "verdict": "not_supporting",
                "rationale": "quote is empty",
                "signals": signals,
            }
        if _opposite(claim_text, quote_text):
            return {
                "verdict": "contradicts",
                "rationale": "claim and quote contain opposite direction words",
                "signals": {"opposite": True},
            }
        claim_numbers = _numbers(claim_text)
        quote_numbers = _numbers(quote_text) | _numbers(context)
        signals["claim_numbers"] = sorted(claim_numbers)
        signals["quote_numbers"] = sorted(quote_numbers)
        if claim_numbers and claim_numbers <= quote_numbers:
            return {
                "verdict": "supports",
                "rationale": "all claim numbers appear in the quote/context",
                "signals": signals,
            }
        if claim_numbers and quote_numbers and not (claim_numbers & quote_numbers):
            return {
                "verdict": "not_supporting",
                "rationale": "claim and quote numbers do not overlap",
                "signals": signals,
            }
        claim_negated = bool(_NEGATION.search(claim_text))
        quote_negated = bool(_NEGATION.search(quote_text))
        signals["claim_negated"] = claim_negated
        signals["quote_negated"] = quote_negated
        if quote_negated and not claim_negated:
            return {
                "verdict": "not_supporting",
                "rationale": "quote contains negation while the claim does not",
                "signals": signals,
            }
        claim_tokens = _tokens(claim_text)
        quote_tokens = _tokens(quote_text) | _tokens(context)
        if not claim_tokens:
            return {
                "verdict": "ambiguous",
                "rationale": "claim has no comparable tokens",
                "signals": signals,
            }
        overlap = len(claim_tokens & quote_tokens) / len(claim_tokens)
        signals["overlap"] = round(overlap, 3)
        if overlap >= 0.50:
            verdict = "supports"
        elif overlap >= 0.25:
            verdict = "partially_supports"
        else:
            verdict = "not_supporting"
        return {
            "verdict": verdict,
            "rationale": f"token overlap {overlap:.2f}",
            "signals": signals,
        }


class LLMSupportJudge:
    """Optional gated L2 judge; returns the same verdict schema."""

    rubric_version = "llm-v1"

    def __init__(
        self,
        client: Any | None = None,
        *,
        model: str = "deepseek-chat",
        allow_data_egress: bool = False,
        config: Any | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> None:
        self.client = client
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        if self.client is None:
            from finval.llm.client import OpenAICompatibleClient
            from finval.llm.proposal import config_from_env

            cfg = config or config_from_env()
            if not cfg.enabled:
                raise NotImplementedError(
                    "LLM L2 judge is disabled. Set ENABLE_LLM=1 and "
                    "DEEPSEEK_API_KEY, or pass an explicit client."
                )
            if not allow_data_egress:
                raise PermissionError(
                    "Refusing to send evidence to an external model without "
                    "allow_data_egress=True."
                )
            self.client = OpenAICompatibleClient(cfg)
            self.model = cfg.model
            self.temperature = cfg.temperature

    def judge(
        self, claim: dict[str, Any], quote: str, context: str
    ) -> dict[str, Any]:
        prompt = f"""你是证据审计员。判断引文是否支持论断；只判断支持关系，不判断事实真假。
只输出 JSON 对象，字段为 verdict、rationale、signals。
verdict 只能是 supports、partially_supports、not_supporting、contradicts、ambiguous。

论断：
{json.dumps(claim, ensure_ascii=False)}

引文：
{quote}

上下文：
{context[:4000]}
"""
        response = self.client.chat.completions.create(
            model=self.model,
            temperature=self.temperature,
            max_tokens=self.max_tokens,
            messages=[
                {"role": "system", "content": "你只输出合法 JSON，不输出解释。"},
                {"role": "user", "content": prompt},
            ],
        )
        content = response.choices[0].message.content
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", (content or "").strip())
        data = json.loads(text)
        verdict = str(data.get("verdict") or "")
        if verdict not in L2_VERDICTS:
            raise ValueError(f"invalid L2 verdict: {verdict!r}")
        return {
            "verdict": verdict,
            "rationale": str(data.get("rationale") or ""),
            "signals": data.get("signals") or {},
        }


class L1Verifier:
    def __init__(
        self,
        documents: DocumentStore,
        source_registry: SourceRegistry,
        *,
        code: str = "002594",
    ) -> None:
        self.documents = documents
        self.source_registry = source_registry
        self.code = code

    def verify(
        self, source_id: str, locator: Any, quote: str
    ) -> dict[str, Any]:
        if not source_id:
            return {"l1_status": "fail", "l1_reason": "source_id is required"}
        if self.source_registry.sources and not self.source_registry.exists(
            source_id
        ):
            return {
                "l1_status": "fail",
                "l1_reason": f"source is not registered: {source_id}",
            }
        if self.source_registry.is_retracted(source_id):
            return {
                "l1_status": "fail",
                "l1_reason": f"source is retracted: {source_id}",
            }
        if source_id.startswith("doc:"):
            result = self.documents.find_quote(source_id, locator, quote)
            return {
                "l1_status": "pass" if result.get("ok") else "fail",
                "l1_reason": result.get("reason"),
                "context": result.get("context") or "",
            }
        if source_id.startswith("filing:"):
            page = None
            if isinstance(locator, dict):
                page = locator.get("page")
            if page is None:
                return {
                    "l1_status": "fail",
                    "l1_reason": "filing citations require a page locator",
                }
            from finval.llm.citations import CitationVerifier

            result = CitationVerifier(self.code).verify(
                {
                    "filing_id": source_id.removeprefix("filing:"),
                    "page": page,
                    "quote": quote,
                }
            )
            return {
                "l1_status": "pass" if result.get("ok") else "fail",
                "l1_reason": result.get("reason"),
                "context": "",
            }
        return {
            "l1_status": "fail",
            "l1_reason": f"unsupported source kind: {source_id}",
        }


class IndependenceAnalyzer:
    def __init__(self, source_registry: SourceRegistry) -> None:
        self.source_registry = source_registry

    def root_of(self, source_id: str) -> str:
        if str(source_id).startswith("filing:"):
            return str(source_id)
        info = self.source_registry.sources.get(str(source_id), {})
        return (
            info.get("root_source_id")
            or info.get("parent_doc_id")
            or str(source_id)
        )

    def analyze(
        self,
        cmb: dict[str, Any],
        verification_rows: list[dict[str, Any]],
    ) -> dict[str, Any]:
        supported = [
            row
            for row in verification_rows
            if row.get("l1_status") == "pass"
            and row.get("l2_verdict") in SUPPORT_VERDICTS
        ]
        roots: dict[str, str] = {}
        for row in supported:
            source_id = str(row.get("source_id") or "")
            roots[source_id] = self.root_of(source_id)
        independent_roots = sorted(set(roots.values()))
        classes: dict[str, str] = {}
        for source_id, root in roots.items():
            same_root_others = [
                other
                for other, other_root in roots.items()
                if other != source_id and other_root == root
            ]
            if not same_root_others:
                classes[source_id] = "independent"
                continue
            info = self.source_registry.sources.get(source_id, {})
            if info.get("parent_doc_id"):
                classes[source_id] = "derived"
            else:
                classes[source_id] = "syndicated"
        if not roots:
            corroboration_status = "none"
        elif len(independent_roots) == 1:
            corroboration_status = "single_source"
        else:
            corroboration_status = "corroborated"
        return {
            "independent_source_count": len(independent_roots),
            "root_source_ids": independent_roots,
            "corroboration_required": _requires_corroboration(cmb),
            "corroboration_status": corroboration_status,
            "source_roots": roots,
            "source_classes": classes,
        }


def _next_version(
    memory: SovereignMemory,
    cmb_id: str,
    source_id: str,
    locator_hash: str,
    quote_hash: str,
) -> int:
    versions = [
        int(row.get("version", 1))
        for row in memory.verifications(
            cmb_id=cmb_id, include_all_versions=True
        )
        if row.get("source_id") == source_id
        and row.get("locator_hash") == locator_hash
        and row.get("quote_hash") == quote_hash
    ]
    return max(versions, default=0) + 1


def verify_cmb(
    memory: SovereignMemory,
    cmb: dict[str, Any],
    *,
    documents: DocumentStore | None = None,
    registry: SourceRegistry | None = None,
    judge: SupportJudge | None = None,
    actor: str = "auditor:heuristic",
    checker_type: str = "rule",
) -> dict[str, Any]:
    registry = registry or memory.source_registry
    documents = documents or DocumentStore(memory.company, root=memory.root)
    l1_verifier = L1Verifier(documents, registry, code=memory.company)
    judge = judge or RuleBasedSupportJudge()
    analyzer = IndependenceAnalyzer(registry)
    claim = cmb.get("claim") or {}
    claim_hash = _hash(claim)
    rows: list[dict[str, Any]] = []
    for evidence in cmb.get("evidence_sources") or []:
        source_id = str(evidence.get("source_id") or "")
        locator = evidence.get("locator")
        quote = str(evidence.get("quote") or "")
        l1 = l1_verifier.verify(source_id, locator, quote)
        if l1.get("l1_status") == "pass":
            l2 = judge.judge(claim, quote, l1.get("context") or "")
        else:
            l2 = {
                "verdict": "not_supporting",
                "rationale": "L1 failed; support was not judged",
                "signals": {},
            }
        rows.append(
            {
                "cmb_id": cmb["object_id"],
                "source_id": source_id,
                "locator": locator,
                "locator_hash": _hash(locator),
                "quote_hash": str(
                    evidence.get("quote_hash")
                    or hashlib.sha256(normalize_text(quote).encode("utf-8")).hexdigest()
                ),
                "claim_hash": claim_hash,
                "l1_status": l1.get("l1_status"),
                "l1_reason": l1.get("l1_reason"),
                "l1_context": (l1.get("context") or "")[:4000],
                "l2_verdict": l2["verdict"],
                "l2_rationale": l2.get("rationale"),
                "l2_signals": l2.get("signals") or {},
                "l2_rubric_version": getattr(judge, "rubric_version", "unknown"),
                "checker_type": checker_type,
                "checker_id": actor,
                "checked_at": utc_now(),
            }
        )
    analysis = analyzer.analyze(cmb, rows)
    for row in rows:
        source_id = str(row["source_id"])
        row["l3_class"] = analysis["source_classes"].get(source_id, "unknown")
        row["l3_root_source_id"] = analysis["source_roots"].get(source_id)
        row["l3_signals"] = {
            "independent_source_count": analysis["independent_source_count"],
            "root_source_ids": analysis["root_source_ids"],
            "corroboration_status": analysis["corroboration_status"],
        }
        if row["l1_status"] == "pass" and row["l2_verdict"] in SUPPORT_VERDICTS:
            row["status"] = "verified"
        elif row["l1_status"] != "pass":
            row["status"] = "failed"
        else:
            row["status"] = "failed"
        version = _next_version(
            memory,
            cmb["object_id"],
            source_id,
            row["locator_hash"],
            row["quote_hash"],
        )
        previous = [
            item
            for item in memory.verifications(
                cmb_id=cmb["object_id"], include_all_versions=True
            )
            if item.get("source_id") == source_id
            and item.get("locator_hash") == row["locator_hash"]
            and item.get("quote_hash") == row["quote_hash"]
        ]
        previous.sort(key=lambda item: int(item.get("version", 1)))
        row["version"] = version
        row["supersedes_id"] = (
            previous[-1].get("object_id") if previous else None
        )
        row["object_id"] = (
            f"verification:{cmb['object_id']}:{slug(source_id)}:"
            f"{row['locator_hash'][:8]}:v{version}"
        )
        memory.record_verification(row)
    l2_counts = Counter(row["l2_verdict"] for row in rows)
    l1_pass = sum(1 for row in rows if row["l1_status"] == "pass")
    support_count = sum(
        1 for row in rows if row["l2_verdict"] in SUPPORT_VERDICTS
    )
    contradiction_count = sum(
        1 for row in rows if row["l2_verdict"] == "contradicts"
    )
    if l1_pass == len(rows) and support_count > 0 and contradiction_count == 0:
        status = "verified"
    elif support_count > 0 and contradiction_count == 0:
        status = "partial"
    else:
        status = "failed"
    return {
        "cmb_id": cmb["object_id"],
        "status": status,
        "l1_pass": l1_pass,
        "l1_fail": len(rows) - l1_pass,
        "l2_verdicts": dict(sorted(l2_counts.items())),
        "l2_support": support_count,
        "l2_contradictions": contradiction_count,
        "independent_source_count": analysis["independent_source_count"],
        "root_source_ids": analysis["root_source_ids"],
        "corroboration_required": analysis["corroboration_required"],
        "corroboration_status": analysis["corroboration_status"],
        "verifications": [row["object_id"] for row in rows],
    }


def verification_summary(
    memory: SovereignMemory,
    cmb: dict[str, Any],
    *,
    registry: SourceRegistry | None = None,
) -> dict[str, Any]:
    registry = registry or memory.source_registry
    analyzer = IndependenceAnalyzer(registry)
    records = memory.verifications_for(cmb["object_id"])
    by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in records:
        by_source[str(row.get("source_id") or "")].append(row)
    missing = []
    l1_all_pass = True
    support_count = 0
    contradiction_count = 0
    not_supporting_count = 0
    best_rows: list[dict[str, Any]] = []
    for evidence in cmb.get("evidence_sources") or []:
        source_id = str(evidence.get("source_id") or "")
        rows = by_source.get(source_id, [])
        if not rows:
            missing.append(source_id)
            l1_all_pass = False
            continue
        rows.sort(key=lambda row: int(row.get("version", 1)))
        latest = rows[-1]
        best_rows.append(latest)
        if latest.get("l1_status") != "pass":
            l1_all_pass = False
        if latest.get("l2_verdict") in SUPPORT_VERDICTS:
            support_count += 1
        elif latest.get("l2_verdict") == "contradicts":
            contradiction_count += 1
        elif latest.get("l2_verdict") == "not_supporting":
            not_supporting_count += 1
    analysis = analyzer.analyze(cmb, best_rows)
    return {
        "missing_sources": missing,
        "l1_all_pass": l1_all_pass,
        "l2_support_count": support_count,
        "l2_contradiction_count": contradiction_count,
        "l2_not_supporting_count": not_supporting_count,
        "independent_source_count": analysis["independent_source_count"],
        "root_source_ids": analysis["root_source_ids"],
        "corroboration_required": analysis["corroboration_required"],
        "corroboration_status": analysis["corroboration_status"],
    }


def verify_all(
    memory: SovereignMemory,
    *,
    documents: DocumentStore | None = None,
    registry: SourceRegistry | None = None,
    judge: SupportJudge | None = None,
    actor: str = "auditor:heuristic",
) -> list[dict[str, Any]]:
    results = []
    for cmb in memory.current_cmbs():
        results.append(
            verify_cmb(
                memory,
                cmb,
                documents=documents,
                registry=registry,
                judge=judge,
                actor=actor,
            )
        )
    return results
