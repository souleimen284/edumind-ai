"""Phase 1 tests: mastery estimation and weakness classification (pure functions)."""

import pytest

from edumind.learning.analytics import (
    MasteryPolicy, QuizTopicResult, assess_topic, estimate_mastery,
)


def result(correct, total, quiz_id="q", missing=(), points=10.0):
    """A quiz result with `correct` right answers out of `total`, 10 points per question."""
    return QuizTopicResult(
        quiz_id=quiz_id, completed_at=None, earned=correct * points, possible=total * points,
        questions=total, wrong=total - correct, missing_concepts=tuple(missing),
    )


# --- mastery ---------------------------------------------------------------

def test_one_correct_answer_is_not_strong_and_has_low_confidence():
    estimate = estimate_mastery([result(1, 1)])

    assert estimate.score == pytest.approx(66.7, abs=0.1)  # (10 + 10) / (10 + 20)
    assert estimate.level == "insufficient_data"
    assert estimate.confidence == "low"
    assert "Not enough answers" in estimate.explanation


def test_one_wrong_answer_is_not_weak():
    estimate = estimate_mastery([result(0, 1)])

    assert estimate.score == pytest.approx(33.3, abs=0.1)
    assert estimate.level == "insufficient_data"


def test_level_boundaries_with_enough_evidence():
    # 5 perfect questions: (50 + 10) / (50 + 20) = 85.7
    assert estimate_mastery([result(5, 5)]).level == "strong"
    # 3 of 5: (30 + 10) / 70 = 57.1
    assert estimate_mastery([result(3, 5)]).level == "needs_practice"
    # 4 of 5: (40 + 10) / 70 = 71.4
    assert estimate_mastery([result(4, 5)]).level == "developing"
    # 0 of 5: 10 / 70 = 14.3
    assert estimate_mastery([result(0, 5)]).level == "weak"


def test_recent_performance_counts_more_than_old_performance():
    improving = estimate_mastery([result(0, 5, "old"), result(5, 5, "new")])
    regressing = estimate_mastery([result(5, 5, "old"), result(0, 5, "new")])

    assert improving.score == pytest.approx(57.1, abs=0.1)   # (10 + 0 + 50) / (20 + 35 + 50)
    assert regressing.score == pytest.approx(42.9, abs=0.1)  # (10 + 35 + 0) / 105
    assert improving.score > regressing.score


def test_older_results_fade_but_never_vanish():
    with_history = estimate_mastery([result(0, 5, "old"), result(5, 5, "new")])
    latest_only = estimate_mastery([result(5, 5, "new")])

    assert with_history.score < latest_only.score  # the old failure still pulls the score down


def test_bigger_quizzes_carry_more_weight_than_tiny_ones():
    # Same ages, same percentages (0% old, 100% new) but the old quiz is much larger.
    big_old = estimate_mastery([result(0, 10, "old"), result(1, 1, "new")])
    small_old = estimate_mastery([result(0, 1, "old"), result(1, 1, "new")])

    assert big_old.score < small_old.score


def test_empty_history_is_insufficient_data():
    estimate = estimate_mastery([])

    assert estimate.level == "insufficient_data"
    assert estimate.questions == 0


def test_explanation_mentions_latest_and_earlier_quizzes():
    estimate = estimate_mastery([result(2, 5, "a"), result(4, 5, "b")])

    assert "2 quiz" in estimate.explanation
    assert "latest quiz 80%" in estimate.explanation
    assert "earlier quizzes averaged 40%" in estimate.explanation


def test_confidence_grows_with_evidence():
    assert estimate_mastery([result(1, 2)]).confidence == "low"
    assert estimate_mastery([result(3, 5)]).confidence == "medium"
    assert estimate_mastery([result(7, 10)]).confidence == "high"


def test_policy_can_be_tuned_and_is_validated():
    strict = MasteryPolicy(min_questions=6)
    assert estimate_mastery([result(5, 5)], strict).level == "insufficient_data"
    with pytest.raises(ValueError):
        MasteryPolicy(decay=0)
    with pytest.raises(ValueError):
        MasteryPolicy(weak_below=70, practice_below=60)


# --- weakness detection ----------------------------------------------------

def test_one_or_two_answers_never_make_a_student_consistently_weak():
    one_wrong = assess_topic([result(0, 1, "a")], "derivatives")
    two_quizzes_wrong = assess_topic([result(0, 1, "a"), result(0, 1, "b")], "derivatives")

    assert "consistently_low" not in one_wrong.flags
    assert one_wrong.status == "insufficient_data"
    assert "consistently_low" not in two_quizzes_wrong.flags
    assert two_quizzes_wrong.status == "insufficient_data"


def test_consistently_low_needs_several_quizzes_and_enough_answers():
    assessment = assess_topic(
        [result(0, 2, "a"), result(0, 3, "b"), result(1, 3, "c")], "derivatives"
    )  # 0%, 0%, 33%: every quiz under 50%, 8 answers in total

    assert "consistently_low" in assessment.flags
    assert assessment.status == "consistently_low"
    # A single quiz, however bad, is not "consistent".
    assert "consistently_low" not in assess_topic([result(0, 8, "a")], "derivatives").flags
    # One decent quiz breaks the pattern.
    assert "consistently_low" not in assess_topic(
        [result(0, 3, "a"), result(2, 3, "b")], "derivatives"
    ).flags


def test_single_mistake():
    assessment = assess_topic([result(4, 5, "a")], "derivatives")

    assert assessment.flags == ("single_mistake",)
    assert assessment.status == "single_mistake"


def test_repeated_mistakes_across_quizzes():
    assessment = assess_topic([result(4, 5, "a"), result(4, 5, "b")], "derivatives")

    assert "repeated_mistakes" in assessment.flags
    assert assessment.status == "repeated_mistakes"


def test_repeated_mistakes_when_the_same_concept_is_missed_twice():
    assessment = assess_topic(
        [result(3, 5, "a", missing=["chain rule", "chain rule"])], "derivatives"
    )

    assert "repeated_mistakes" in assessment.flags


def test_several_mistakes_in_one_quiz_without_a_shared_concept_are_isolated():
    assessment = assess_topic(
        [result(3, 5, "a", missing=["chain rule", "limits"])], "derivatives"
    )

    assert assessment.flags == ("isolated_mistakes",)


def test_topic_name_does_not_count_as_a_repeated_concept():
    # MCQ and true/false answers record the topic itself as the "missing concept".
    assessment = assess_topic(
        [result(3, 5, "a", missing=["Derivatives", "derivatives"])], "derivatives"
    )

    assert "repeated_mistakes" not in assessment.flags


def test_improving_and_regressing_trends():
    improving = assess_topic([result(1, 5, "a"), result(4, 5, "b")], "derivatives")
    regressing = assess_topic([result(4, 5, "a"), result(1, 5, "b")], "derivatives")

    assert "improving" in improving.flags
    assert improving.status == "improving"
    assert "regressing" in regressing.flags
    assert regressing.status == "regressing"


def test_trend_needs_enough_evidence():
    # Looks like improvement, but only 4 answers in total (needs 5).
    assessment = assess_topic([result(0, 2, "a"), result(2, 2, "b")], "derivatives")

    assert "improving" not in assessment.flags


def test_stable_performance_has_no_trend_flag():
    assessment = assess_topic([result(4, 5, "a"), result(4, 5, "b")], "derivatives")

    assert "improving" not in assessment.flags
    assert "regressing" not in assessment.flags


def test_perfect_results_are_on_track():
    assessment = assess_topic([result(5, 5, "a"), result(5, 5, "b")], "derivatives")

    assert assessment.flags == ()
    assert assessment.status == "on_track"
