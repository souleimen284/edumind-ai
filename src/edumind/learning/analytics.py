"""Transparent, rule-based mastery and weakness analysis.

Everything here is a pure function over plain data: no database, no LLM. Each rule
is documented so a student, teacher, or reviewer can see why a topic got its label.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from statistics import mean

from .topics import normalize_text

# Mastery levels. "insufficient_data" means too few answers to judge the topic.
INSUFFICIENT_DATA = "insufficient_data"
WEAK = "weak"
NEEDS_PRACTICE = "needs_practice"
DEVELOPING = "developing"
STRONG = "strong"

# Weakness flags (a topic can have several) and the single primary status.
CONSISTENTLY_LOW = "consistently_low"
REGRESSING = "regressing"
IMPROVING = "improving"
REPEATED_MISTAKES = "repeated_mistakes"
ISOLATED_MISTAKES = "isolated_mistakes"
SINGLE_MISTAKE = "single_mistake"
ON_TRACK = "on_track"

# Most urgent first. "improving" outranks the mistake flags: a student whose latest
# quiz is clearly better than earlier ones is moving in the right direction.
STATUS_PRIORITY = (
    CONSISTENTLY_LOW, REGRESSING, IMPROVING,
    REPEATED_MISTAKES, ISOLATED_MISTAKES, SINGLE_MISTAKE, ON_TRACK,
)
ATTENTION_STATUSES = frozenset({CONSISTENTLY_LOW, REGRESSING, REPEATED_MISTAKES})


# What each exercise difficulty means; included in the quiz-generation prompt.
DIFFICULTY_GUIDE = {
    "easy": (
        "foundational questions: definitions, direct one-step application of a single "
        "rule or formula, with simple numbers and no hidden traps"
    ),
    "medium": (
        "intermediate exercises: multi-step problems that combine two ideas or require "
        "choosing the right method"
    ),
    "hard": (
        "advanced exercises: application and problem-solving that combine several "
        "concepts, unfamiliar situations, and reasoning about why a method works"
    ),
}


@dataclass(frozen=True)
class MasteryPolicy:
    """Tunable constants. Defaults are documented in the README."""

    decay: float = 0.7                 # weight of each older quiz relative to the next newer one
    prior_questions: float = 2.0       # "virtual" questions answered at 50% (shrinks tiny samples)
    min_questions: int = 3             # below this, a topic is "insufficient_data"
    flag_min_questions: int = 5        # below this, trend/consistently_low flags are not raised
    trend_threshold: float = 15.0      # points of change needed to call improving/regressing
    low_quiz_percentage: float = 50.0  # a quiz under this counts as "low"
    weak_below: float = 40.0
    practice_below: float = 60.0
    strong_from: float = 80.0

    def __post_init__(self) -> None:
        if not 0 < self.decay <= 1:
            raise ValueError("decay must be in (0, 1]")
        if self.prior_questions < 0:
            raise ValueError("prior_questions must be non-negative")
        if self.min_questions < 1 or self.flag_min_questions < 1:
            raise ValueError("minimum question counts must be at least 1")
        if not 0 < self.weak_below < self.practice_below < self.strong_from <= 100:
            raise ValueError("level boundaries must be increasing and within (0, 100]")


@dataclass(frozen=True)
class QuizTopicResult:
    """One student's results on one topic inside one completed quiz."""

    quiz_id: str
    completed_at: datetime | None
    earned: float
    possible: float
    questions: int
    wrong: int
    missing_concepts: tuple[str, ...] = ()

    @property
    def percentage(self) -> float:
        return self.earned / self.possible * 100 if self.possible else 0.0


@dataclass(frozen=True)
class MasteryEstimate:
    score: float
    level: str
    confidence: str  # "low" | "medium" | "high"
    questions: int
    quizzes: int
    explanation: str


@dataclass(frozen=True)
class TopicAssessment:
    flags: tuple[str, ...]
    status: str


def difficulty_for_level(level: str) -> str:
    """Exercise difficulty for a topic's mastery level.

    weak / needs_practice -> easy, developing -> medium, strong -> hard. A topic with no
    reliable evidence ("insufficient_data") starts with foundational questions.
    """
    return {STRONG: "hard", DEVELOPING: "medium"}.get(level, "easy")


def difficulty_for_score(score: float, policy: MasteryPolicy | None = None) -> str:
    """Same mapping, from a 0-100 mastery score (used for course-wide quizzes)."""
    policy = policy or MasteryPolicy()
    if score >= policy.strong_from:
        return "hard"
    if score >= policy.practice_below:
        return "medium"
    return "easy"


def estimate_mastery(results: list[QuizTopicResult], policy: MasteryPolicy | None = None) -> MasteryEstimate:
    """Recency-weighted mastery score (0-100) for one topic.

    `results` are ordered oldest to newest. With k = 0 for the newest quiz:

        weight_k = decay ** k
        score    = (sum(weight_k * earned_k) + prior_earned)
                   / (sum(weight_k * possible_k) + prior_possible) * 100

    The prior is `prior_questions` virtual questions answered at 50%, so a single
    right answer gives about 67%, not 100%. Questions (not quizzes) carry the weight:
    a 10-question quiz outweighs a 1-question quiz of the same age.
    """
    policy = policy or MasteryPolicy()
    if not results:
        return MasteryEstimate(0.0, INSUFFICIENT_DATA, "low", 0, 0, "No completed quizzes on this topic yet.")
    questions = sum(item.questions for item in results)
    possible_total = sum(item.possible for item in results)
    points_per_question = possible_total / questions if questions else 0.0
    prior_possible = policy.prior_questions * points_per_question
    numerator = prior_possible * 0.5
    denominator = prior_possible
    newest = len(results) - 1
    for index, item in enumerate(results):
        weight = policy.decay ** (newest - index)
        numerator += weight * item.earned
        denominator += weight * item.possible
    score = numerator / denominator * 100 if denominator else 0.0

    if questions < policy.min_questions:
        level = INSUFFICIENT_DATA
    elif score < policy.weak_below:
        level = WEAK
    elif score < policy.practice_below:
        level = NEEDS_PRACTICE
    elif score < policy.strong_from:
        level = DEVELOPING
    else:
        level = STRONG
    confidence = "low" if questions < policy.min_questions else "medium" if questions < 10 else "high"

    explanation = (
        f"{score:.0f}% from {len(results)} quiz(zes) and {questions} question(s); "
        f"latest quiz {results[-1].percentage:.0f}%"
    )
    if len(results) > 1:
        explanation += f", earlier quizzes averaged {mean(item.percentage for item in results[:-1]):.0f}%"
    if level == INSUFFICIENT_DATA:
        explanation += f". Not enough answers yet to classify this topic (needs {policy.min_questions})."
    else:
        explanation += "."
    return MasteryEstimate(round(score, 1), level, confidence, questions, len(results), explanation)


def assess_topic(
    results: list[QuizTopicResult], topic: str, policy: MasteryPolicy | None = None
) -> TopicAssessment:
    """Flag weaknesses and trends for one topic. `results` are ordered oldest to newest.

    Flags:
    - consistently_low: at least 2 quizzes and `flag_min_questions` answers, and every
      quiz scored under `low_quiz_percentage`.
    - regressing / improving: same evidence rule, and the latest quiz differs from the
      average of the earlier ones by at least `trend_threshold` points.
    - repeated_mistakes: at least 2 wrong answers, in 2 or more different quizzes, or
      sharing a missing concept (the topic name itself does not count as a concept).
    - isolated_mistakes: several wrong answers, but all in one quiz and without a
      shared concept: not yet a pattern.
    - single_mistake: exactly one wrong answer on the topic so far.

    The primary status is the most urgent flag, or "insufficient_data" while the topic
    has fewer than `min_questions` answers, or "on_track" when nothing is wrong.
    """
    policy = policy or MasteryPolicy()
    questions = sum(item.questions for item in results)
    wrong = sum(item.wrong for item in results)
    flags: list[str] = []

    enough_for_trend = len(results) >= 2 and questions >= policy.flag_min_questions
    if enough_for_trend:
        percentages = [item.percentage for item in results]
        if all(value < policy.low_quiz_percentage for value in percentages):
            flags.append(CONSISTENTLY_LOW)
        change = percentages[-1] - mean(percentages[:-1])
        if change <= -policy.trend_threshold:
            flags.append(REGRESSING)
        elif change >= policy.trend_threshold:
            flags.append(IMPROVING)

    topic_key = normalize_text(topic)
    concepts = Counter(
        concept
        for item in results
        for concept in (normalize_text(value) for value in item.missing_concepts)
        if concept and concept != topic_key
    )
    quizzes_with_mistakes = sum(1 for item in results if item.wrong > 0)
    if wrong >= 2 and (quizzes_with_mistakes >= 2 or any(count >= 2 for count in concepts.values())):
        flags.append(REPEATED_MISTAKES)
    elif wrong >= 2:
        flags.append(ISOLATED_MISTAKES)
    elif wrong == 1:
        flags.append(SINGLE_MISTAKE)

    if questions < policy.min_questions:
        status = INSUFFICIENT_DATA
    else:
        status = next((flag for flag in STATUS_PRIORITY if flag in flags), ON_TRACK)
    return TopicAssessment(tuple(flags), status)
