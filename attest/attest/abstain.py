"""M3: saying "you have nothing for this standard" instead of guessing.

This is the feature. Recall@k measures whether the tool can find evidence that
exists; abstention measures whether it keeps quiet about evidence that does not.
For a compliance tool the second failure is far more expensive, because it is
silent: a coordinator who is told "no evidence found for A25" goes and writes the
policy, while a coordinator handed a confident, plausible, wrong passage files it
and discovers the gap during the audit.

So the errors are not symmetric and must not be summarized into one number:

    fabrication      unsupported standard, tool answered anyway   ← the bad one
    false abstention supported standard, tool stayed silent       ← annoying, safe

The threshold trades one for the other. This module collects scores once and
sweeps thresholds offline, so the whole tradeoff curve costs a single pass over
the API rather than one pass per candidate threshold.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .evaluate import GoldenItem
from .retrieve import Hit, Retriever


@dataclass
class Observation:
    """One standard's retrieval result, kept so thresholds can be swept offline."""

    standard_id: str
    unsupported: bool
    top_score: float
    matched_rank: int | None
    top_chunk_id: str


@dataclass
class AbstentionOutcome:
    threshold: float
    correct_answers: int = 0
    wrong_answers: int = 0
    false_abstentions: int = 0
    correct_abstentions: int = 0
    fabrications: int = 0
    n_supported: int = 0
    n_unsupported: int = 0
    fabricated_ids: list[str] = field(default_factory=list)
    falsely_abstained_ids: list[str] = field(default_factory=list)

    @property
    def fabrication_rate(self) -> float:
        """Share of unsupported standards the tool answered anyway. Lower is better."""
        return self.fabrications / self.n_unsupported if self.n_unsupported else 0.0

    @property
    def false_abstention_rate(self) -> float:
        return self.false_abstentions / self.n_supported if self.n_supported else 0.0

    @property
    def useful_answer_rate(self) -> float:
        """Supported standards answered *and* answered correctly."""
        return self.correct_answers / self.n_supported if self.n_supported else 0.0

    @property
    def abstention_precision(self) -> float:
        """Of everything the tool declined to answer, how much genuinely had no evidence."""
        total = self.correct_abstentions + self.false_abstentions
        return self.correct_abstentions / total if total else 1.0


def observe(
    retriever: Retriever,
    queries: dict[str, str],
    golden: list[GoldenItem],
    *,
    k: int = 5,
) -> list[Observation]:
    """One retrieval pass. Everything after this is arithmetic."""
    observations: list[Observation] = []

    for item in golden:
        query = queries.get(item.standard_id)
        if query is None:
            raise KeyError(f"golden set references unknown standard {item.standard_id!r}")

        hits: list[Hit] = retriever.search(query, k=k)
        matched_rank = None
        if not item.unsupported:
            for hit in hits:
                if any(evidence.matched_by(hit) for evidence in item.evidence):
                    matched_rank = hit.rank
                    break

        observations.append(
            Observation(
                standard_id=item.standard_id,
                unsupported=item.unsupported,
                top_score=hits[0].score if hits else 0.0,
                matched_rank=matched_rank,
                top_chunk_id=hits[0].chunk.id if hits else "",
            )
        )

    return observations


def score_threshold(observations: list[Observation], threshold: float) -> AbstentionOutcome:
    """Apply one threshold to already-collected observations.

    A standard is answered when the top hit's score clears the threshold. Answering
    correctly additionally requires the labeled evidence to be somewhere in the
    returned set — the user sees all k citations, so a match at rank 3 is still a
    useful answer, but a top hit that clears the bar with nothing correct behind it
    is a wrong answer.
    """
    outcome = AbstentionOutcome(threshold=threshold)

    for observation in observations:
        answered = observation.top_score >= threshold

        if observation.unsupported:
            outcome.n_unsupported += 1
            if answered:
                outcome.fabrications += 1
                outcome.fabricated_ids.append(observation.standard_id)
            else:
                outcome.correct_abstentions += 1
        else:
            outcome.n_supported += 1
            if not answered:
                outcome.false_abstentions += 1
                outcome.falsely_abstained_ids.append(observation.standard_id)
            elif observation.matched_rank is not None:
                outcome.correct_answers += 1
            else:
                outcome.wrong_answers += 1

    return outcome


def sweep(
    observations: list[Observation], *, steps: int = 40
) -> list[AbstentionOutcome]:
    """Sweep thresholds across the observed score range.

    Bounds come from the data rather than from an assumed scale, because cosine
    similarity and cross-encoder relevance live on completely different ranges and
    hardcoding either would silently break the other.
    """
    scores = [o.top_score for o in observations]
    if not scores:
        return []

    low, high = min(scores), max(scores)
    if high == low:
        return [score_threshold(observations, low)]

    span = high - low
    thresholds = [low - span * 0.02 + (span * 1.04) * i / (steps - 1) for i in range(steps)]
    return [score_threshold(observations, t) for t in thresholds]


def best_operating_point(
    outcomes: list[AbstentionOutcome], *, max_fabrication_rate: float = 0.0
) -> AbstentionOutcome | None:
    """Highest useful-answer rate subject to a fabrication ceiling.

    The constraint comes first and the objective second, deliberately. In this
    domain fabrication is a correctness bound, not a term to be traded off against
    coverage — so the search is "answer as much as possible *while never
    fabricating*", not "maximize some blend of the two".
    """
    eligible = [o for o in outcomes if o.fabrication_rate <= max_fabrication_rate]
    if not eligible:
        return None
    return max(eligible, key=lambda o: (o.useful_answer_rate, -o.threshold))
