"""The eval harness. Built before the retrieval got interesting, on purpose.

Design decision worth stating: golden labels point at **documents plus a quote**,
never at chunk ids. Chunk ids move whenever chunking parameters change, so a
chunk-labeled golden set silently invalidates itself the first time you tune
`target_chars` — and you find out by watching your numbers drift for no reason.
Labeling (doc_id, quote) survives re-chunking, which means the eval can sweep
chunk size honestly.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .retrieve import Hit, Retriever

RECALL_AT = (1, 3, 5, 10)

FAILURE_CODES = {
    "VOCAB": "no shared vocabulary; retrieval never bridged the register gap",
    "SPLIT": "correct evidence straddles a chunk boundary",
    "DISTRACT": "a superficially similar wrong passage outranked the right one",
    "ABSENT": "no adequate evidence in corpus (abstention is the correct behaviour)",
    "MULTI": "requires evidence assembled from several documents",
}


@dataclass(frozen=True)
class Evidence:
    doc_id: str
    quote: str = ""

    def matched_by(self, hit: Hit) -> bool:
        if hit.chunk.doc_id != self.doc_id:
            return False
        if not self.quote:
            return True
        return _normalize(self.quote) in _normalize(hit.chunk.text)


@dataclass(frozen=True)
class GoldenItem:
    standard_id: str
    evidence: tuple[Evidence, ...]
    unsupported: bool = False
    expected_failure: str = ""
    note: str = ""


@dataclass
class StandardResult:
    standard_id: str
    hit_rank: int | None
    unsupported: bool
    top_hits: list[str] = field(default_factory=list)

    @property
    def found(self) -> bool:
        return self.hit_rank is not None


@dataclass
class EvalReport:
    retriever: str
    timestamp: str
    n_standards: int
    n_supported: int
    n_unsupported: int
    recall: dict[int, float]
    mrr: float
    results: list[StandardResult]
    params: dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "retriever": self.retriever,
            "timestamp": self.timestamp,
            "params": self.params,
            "n_standards": self.n_standards,
            "n_supported": self.n_supported,
            "n_unsupported": self.n_unsupported,
            "recall": {f"recall@{k}": round(v, 4) for k, v in self.recall.items()},
            "mrr": round(self.mrr, 4),
            # Every rank, not just the misses. Once recall saturates, rank
            # movement is the only signal left to compare stages on.
            "ranks": {
                r.standard_id: r.hit_rank
                for r in self.results
                if not r.unsupported
            },
            "misses": [
                {"standard_id": r.standard_id, "top_hits": r.top_hits}
                for r in self.results
                if not r.found and not r.unsupported
            ],
        }

    def summary(self) -> str:
        lines = [
            f"retriever   {self.retriever}",
            f"standards   {self.n_supported} supported, {self.n_unsupported} unsupported",
        ]
        for k in sorted(self.recall):
            lines.append(f"recall@{k:<3}   {self.recall[k]:.3f}")
        lines.append(f"MRR         {self.mrr:.3f}")

        misses = [r for r in self.results if not r.found and not r.unsupported]
        if misses:
            lines.append("")
            lines.append(f"misses ({len(misses)}):")
            for result in misses:
                top = result.top_hits[0] if result.top_hits else "(nothing retrieved)"
                lines.append(f"  {result.standard_id:<10} top hit was {top}")

        # Once recall@k saturates these are the only rows that still move.
        not_first = [
            r for r in self.results if r.found and r.hit_rank and r.hit_rank > 1
        ]
        if not_first:
            lines.append("")
            lines.append(f"found but not ranked first ({len(not_first)}):")
            for result in sorted(not_first, key=lambda r: -(r.hit_rank or 0)):
                lines.append(
                    f"  {result.standard_id:<10} rank {result.hit_rank}"
                    f"   outranked by {result.top_hits[0]}"
                )
        return "\n".join(lines)


def load_golden(path: Path) -> list[GoldenItem]:
    items: list[GoldenItem] = []
    with path.open(encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, start=1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{lineno} is not valid JSON: {exc}") from exc

            code = raw.get("expected_failure", "")
            if code and code not in FAILURE_CODES:
                raise ValueError(
                    f"{path}:{lineno} unknown failure code {code!r}; "
                    f"expected one of {sorted(FAILURE_CODES)}"
                )

            items.append(
                GoldenItem(
                    standard_id=raw["standard_id"],
                    evidence=tuple(
                        Evidence(doc_id=e["doc_id"], quote=e.get("quote", ""))
                        for e in raw.get("evidence", [])
                    ),
                    unsupported=raw.get("unsupported", False),
                    expected_failure=code,
                    note=raw.get("note", ""),
                )
            )

    for item in items:
        if not item.unsupported and not item.evidence:
            raise ValueError(
                f"{item.standard_id} has no evidence and is not marked unsupported — "
                "an unlabeled item silently counts as a miss forever"
            )
    return items


def evaluate(
    retriever: Retriever,
    standards_by_id: dict[str, str],
    golden: list[GoldenItem],
    *,
    params: dict[str, object] | None = None,
) -> EvalReport:
    """Run every golden query and score the ranked results.

    Unsupported standards are excluded from recall and MRR — they measure
    abstention (M3), which needs a confidence threshold that does not exist
    until v3. They are counted and carried so the denominator is never
    quietly wrong.
    """
    max_k = max(RECALL_AT)
    results: list[StandardResult] = []

    for item in golden:
        query = standards_by_id.get(item.standard_id)
        if query is None:
            raise KeyError(
                f"golden set references unknown standard {item.standard_id!r}"
            )

        hits = retriever.search(query, k=max_k)
        hit_rank: int | None = None
        if not item.unsupported:
            for hit in hits:
                if any(ev.matched_by(hit) for ev in item.evidence):
                    hit_rank = hit.rank
                    break

        results.append(
            StandardResult(
                standard_id=item.standard_id,
                hit_rank=hit_rank,
                unsupported=item.unsupported,
                top_hits=[h.chunk.id for h in hits[:3]],
            )
        )

    supported = [r for r in results if not r.unsupported]
    n = len(supported)

    recall = {
        k: (sum(1 for r in supported if r.hit_rank is not None and r.hit_rank <= k) / n)
        if n
        else 0.0
        for k in RECALL_AT
    }
    mrr = (
        sum(1.0 / r.hit_rank for r in supported if r.hit_rank is not None) / n
        if n
        else 0.0
    )

    return EvalReport(
        retriever=retriever.name,
        timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        n_standards=len(results),
        n_supported=n,
        n_unsupported=len(results) - n,
        recall=recall,
        mrr=mrr,
        results=results,
        params=params or {},
    )


def write_report(report: EvalReport, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    stamp = report.timestamp.replace(":", "").replace("-", "")
    path = directory / f"{stamp}-{report.retriever}.json"
    path.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")
    return path


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()
