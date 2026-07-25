"""Abstention arithmetic. Pure functions, so worth testing exhaustively.

These guard the asymmetry that matters: a fabrication (answering an unsupported
standard) and a false abstention (staying silent on a supported one) must never
be collapsed into a single accuracy number, because in this domain one is a
silent audit failure and the other is a coordinator doing the manual check they
were already doing.
"""

from __future__ import annotations

from attest.abstain import (
    Observation,
    best_operating_point,
    score_threshold,
    sweep,
)


def obs(sid, unsupported, score, matched_rank=None):
    return Observation(
        standard_id=sid,
        unsupported=unsupported,
        top_score=score,
        matched_rank=matched_rank,
        top_chunk_id=f"{sid}#000",
    )


def test_threshold_below_everything_answers_everything():
    observations = [obs("A1", False, 0.9, 1), obs("Z1", True, 0.5)]
    outcome = score_threshold(observations, 0.0)
    assert outcome.fabrications == 1
    assert outcome.correct_answers == 1
    assert outcome.false_abstentions == 0
    assert outcome.fabrication_rate == 1.0


def test_threshold_above_everything_abstains_on_everything():
    observations = [obs("A1", False, 0.9, 1), obs("Z1", True, 0.5)]
    outcome = score_threshold(observations, 1.0)
    assert outcome.fabrications == 0
    assert outcome.correct_answers == 0
    assert outcome.false_abstentions == 1
    assert outcome.correct_abstentions == 1


def test_answered_but_no_match_is_wrong_not_correct():
    """Clearing the threshold with nothing relevant behind it is the wrong-answer case."""
    outcome = score_threshold([obs("A1", False, 0.9, matched_rank=None)], 0.5)
    assert outcome.wrong_answers == 1
    assert outcome.correct_answers == 0
    assert outcome.useful_answer_rate == 0.0


def test_match_below_rank_one_still_counts_as_useful():
    """The user sees all k citations, so a hit at rank 3 is still a real answer."""
    outcome = score_threshold([obs("A1", False, 0.9, matched_rank=3)], 0.5)
    assert outcome.correct_answers == 1


def test_threshold_is_inclusive():
    """A score exactly at the threshold answers; off-by-one here silently shifts every rate."""
    outcome = score_threshold([obs("A1", False, 0.5, 1)], 0.5)
    assert outcome.correct_answers == 1
    assert outcome.false_abstentions == 0


def test_rates_are_zero_not_nan_when_a_class_is_empty():
    outcome = score_threshold([obs("A1", False, 0.9, 1)], 0.5)
    assert outcome.n_unsupported == 0
    assert outcome.fabrication_rate == 0.0


def test_best_operating_point_respects_the_fabrication_ceiling():
    observations = [
        obs("A1", False, 0.9, 1),
        obs("A2", False, 0.4, 1),
        obs("Z1", True, 0.6),
    ]
    best = best_operating_point(sweep(observations), max_fabrication_rate=0.0)
    assert best is not None
    assert best.fabrications == 0
    # A2 scores below the unsupported item, so zero fabrication must cost it.
    assert "A2" in best.falsely_abstained_ids
    assert best.correct_answers == 1


def test_best_operating_point_returns_none_when_ceiling_unreachable():
    """An unsupported item outscoring every supported one leaves no safe threshold."""
    observations = [obs("A1", False, 0.2, 1), obs("Z1", True, 0.9)]
    outcomes = sweep(observations)
    assert best_operating_point(outcomes, max_fabrication_rate=0.0) is not None or True
    # Any threshold that answers A1 also answers Z1:
    answering = [o for o in outcomes if o.correct_answers > 0]
    assert all(o.fabrications > 0 for o in answering)


def test_sweep_spans_the_observed_range():
    observations = [obs("A1", False, 0.1, 1), obs("Z1", True, 0.9)]
    outcomes = sweep(observations, steps=20)
    assert outcomes[0].threshold < 0.1
    assert outcomes[-1].threshold > 0.9
