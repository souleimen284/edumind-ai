"""Phase 5: math quiz generation validation and equivalence-aware answer evaluation."""

import json

import pytest

from edumind.learning.db import create_session_factory
from edumind.learning.schemas import QuizGenerateRequest
from edumind.learning.services import QuizService
from edumind.retrieval.models import RetrievalResult
from tests.test_grading import question


class MathRetriever:
    def retrieve(self, q, course_id, top_k):
        return [RetrievalResult(
            "Propriété: (u^n)' = n u' u^(n-1).",
            {"source_filename": "math.pdf", "page_number": 140, "chunk_profile": "math",
             "block_type": "property", "block_label": "Propriété 4", "chunk_status": "reliable"}, 1.0)]


class MathLLM:
    """Scripted: returns queued quizzes, a scripted solver answer list, and records prompts."""

    def __init__(self, quizzes, solver=None, grades=()):
        self.quizzes = list(quizzes)
        self.solver = solver
        self.grades = list(grades)
        self.prompts = []

    def generate(self, prompt):
        self.prompts.append(prompt)
        if "Generate exactly" in prompt:
            return json.dumps({"title": "Math quiz", "questions": self.quizzes.pop(0)})
        if "Solve each of the following" in prompt:
            if self.solver is None:
                raise RuntimeError("solver unavailable")
            return json.dumps({"answers": self.solver})
        return json.dumps(self.grades.pop(0))


def sa(text, expected, **kw):
    kw.setdefault("source_page", 140)
    return question(text, "short_answer", expected_answer=expected,
                    explanation="On applique $(u^n)'=nu'u^{n-1}$ avec $u=2x+1$ et $n=3$.", **kw)


def service(tmp_path, llm):
    return QuizService(create_session_factory(tmp_path / "l.sqlite"), MathRetriever(), llm)


def request(count=1, types=("short_answer",)):
    return QuizGenerateRequest(student_id="s1", course_id="math", topic="derivatives",
                               question_count=count, question_types=list(types))


GOOD = sa("Dérivée de $(2x+1)^3$ ?", "6(2x+1)^2")


def test_math_quiz_prompt_has_rules_and_typed_context(tmp_path):
    llm = MathLLM([[GOOD]], solver=[{"index": 1, "answer": "3*2*(2x+1)^2"}])
    quiz = service(tmp_path, llm).generate(request())
    prompt = llm.prompts[0]
    assert "Math quiz rules" in prompt and "type: Propriété" in prompt
    assert quiz["math_validation"] == {"checked_by_solver": True, "verified_questions": 1,
                                       "unverified_questions": 0}


def test_solver_disagreement_triggers_one_regeneration_then_success(tmp_path):
    wrong = sa("Dérivée de $(2x+1)^3$ ?", "3(2x+1)^2")  # forgot the factor u'=2
    llm = MathLLM([[wrong], [GOOD]], solver=[{"index": 1, "answer": "6(2x+1)^2"}])
    quiz = service(tmp_path, llm).generate(request())
    generation_prompts = [p for p in llm.prompts if "Generate exactly" in p]
    assert len(generation_prompts) == 2
    assert "independent solution gives" in generation_prompts[1]
    assert quiz["questions"][0]["question_text"].startswith("Dérivée")


def test_persistent_invalid_quiz_is_rejected(tmp_path):
    wrong = sa("Dérivée de $(2x+1)^3$ ?", "3(2x+1)^2")
    llm = MathLLM([[wrong], [wrong]], solver=[{"index": 1, "answer": "6(2x+1)^2"}])
    with pytest.raises(ValueError, match="failed validation"):
        service(tmp_path, llm).generate(request())


def test_unretrieved_source_page_is_rejected(tmp_path):
    bad = sa("Dérivée de $x^2$ ?", "2x", source_page=77)
    llm = MathLLM([[bad], [bad]], solver=[{"index": 1, "answer": "2x"}])
    with pytest.raises(ValueError, match="not in the retrieved context"):
        service(tmp_path, llm).generate(request())


def test_unbalanced_latex_and_duplicate_options_are_rejected(tmp_path):
    bad = question("Que vaut $x^{2 ?", "mcq", options=["2x+1", "1+2x", "x"], correct_option="x",
                   source_page=140)
    llm = MathLLM([[bad], [bad]], solver=[{"index": 1, "answer": "x"}])
    with pytest.raises(ValueError) as error:
        service(tmp_path, llm).generate(request(types=("mcq",)))
    assert "unbalanced" in str(error.value) and "same answer" in str(error.value)


def test_unavailable_solver_means_unverified_not_rejected(tmp_path):
    llm = MathLLM([[GOOD]], solver=None)
    quiz = service(tmp_path, llm).generate(request())
    assert quiz["math_validation"]["checked_by_solver"] is False
    assert quiz["math_validation"]["unverified_questions"] == 1


def test_plain_text_answers_are_unverified_never_wrong(tmp_path):
    text_q = sa("Que représente $f'(a)$ ?", "La pente de la tangente en a")
    llm = MathLLM([[text_q]], solver=[{"index": 1, "answer": "le coefficient directeur"}])
    quiz = service(tmp_path, llm).generate(request())
    assert quiz["math_validation"]["unverified_questions"] == 1


def test_non_math_course_quiz_generation_is_unchanged(tmp_path):
    class PlainRetriever:
        def retrieve(self, q, c, k):
            return [RetrievalResult("text", {"source_filename": "math.pdf", "page_number": 10}, 1.0)]
    llm = MathLLM([[question("Q ?")]])
    svc = QuizService(create_session_factory(tmp_path / "p.sqlite"), PlainRetriever(), llm)
    quiz = svc.generate(request(types=("mcq",)))
    assert "math_validation" not in quiz
    assert not any("Solve each of the following" in p for p in llm.prompts)


def submit(svc, quiz, answer):
    qid = quiz["questions"][0]["id"]
    return svc.submit(quiz["id"], "s1", {qid: answer})


def test_equivalent_short_answer_gets_full_marks_without_llm(tmp_path):
    llm = MathLLM([[GOOD]], solver=[{"index": 1, "answer": "6(2x+1)^2"}])
    svc = service(tmp_path, llm)
    quiz = svc.generate(request())
    before = len(llm.prompts)
    result = submit(svc, quiz, "6*(1+2x)^2")
    assert result["total_score"] == 10 and result["correct_answers"] == 1
    assert "equivalent" in result["evaluations"][0]["feedback"]
    assert len(llm.prompts) == before  # no grading call


def test_wrong_math_answer_goes_to_llm_with_the_automatic_check(tmp_path):
    grade = {"score": 3, "feedback": "Il manque le facteur u'=2 (dérivée de la fonction interne).",
             "missing_concepts": ["dérivée composée"]}
    llm = MathLLM([[GOOD]], solver=[{"index": 1, "answer": "6(2x+1)^2"}], grades=[grade])
    svc = service(tmp_path, llm)
    quiz = svc.generate(request())
    result = submit(svc, quiz, "3(2x+1)^2")
    prompt = llm.prompts[-1]
    assert "NOT equivalent" in prompt and "name the specific error" in prompt
    assert result["incorrect_answers"] == 1
    assert "facteur" in result["evaluations"][0]["feedback"]


def test_rounding_difference_is_flagged_to_the_grader(tmp_path):
    q = sa("Calculer $1/3$ ?", "1/3")
    grade = {"score": 8, "feedback": "Arrondi accepté.", "missing_concepts": []}
    llm = MathLLM([[q]], solver=[{"index": 1, "answer": "1/3"}], grades=[grade])
    svc = service(tmp_path, llm)
    quiz = svc.generate(request())
    submit(svc, quiz, "0,33")
    assert "rounding" in llm.prompts[-1]


def test_mcq_equivalent_option_text_is_correct(tmp_path):
    q = question("Dérivée de $x^2+x$ ?", "mcq", options=["2x+1", "2x", "x+1"], correct_option="2x+1",
                 expected_answer="2x+1", source_page=140)
    llm = MathLLM([[q]], solver=[{"index": 1, "answer": "2x+1"}])
    svc = service(tmp_path, llm)
    quiz = svc.generate(request(types=("mcq",)))
    assert submit(svc, quiz, "1 + 2x")["correct_answers"] == 1


def test_mcq_wrong_option_still_wrong(tmp_path):
    q = question("Dérivée de $x^2+x$ ?", "mcq", options=["2x+1", "2x", "x+1"], correct_option="2x+1",
                 expected_answer="2x+1", source_page=140)
    llm = MathLLM([[q]], solver=[{"index": 1, "answer": "2x+1"}])
    svc = service(tmp_path, llm)
    quiz = svc.generate(request(types=("mcq",)))
    assert submit(svc, quiz, "2x")["incorrect_answers"] == 1
