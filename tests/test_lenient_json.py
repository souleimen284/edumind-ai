"""Model replies with LaTeX must not turn into 'I could not produce a reliable answer'."""

import json
import logging

from edumind.graph.tutor_graph import TutorGraph
from edumind.rag.jsonutil import loads_lenient
from tests.test_math_tutoring import MathRetriever, TutorLLM, result

SINGLE_BACKSLASH = (
    '{"answer": "La dérivée seconde $f\'\'$ vaut $\\frac{a}{b}$, et $\\sqrt{x}$ ou \\(\\theta\\) '
    'avec $u \\cdot v \\right)$.", "insufficient_context": false, "cited_pages": [44]}'
)


def test_single_backslash_latex_is_parsed_without_corruption():
    payload = loads_lenient(SINGLE_BACKSLASH)
    text = payload["answer"]
    assert "\\frac{a}{b}" in text and "\\sqrt{x}" in text and "\\theta" in text and "\\right" in text
    assert "\x0c" not in text and "\r" not in text and "\t" not in text  # \f \r \t were not turned into controls
    assert "\\(" in text


def test_json_that_is_already_correct_is_unchanged():
    raw = json.dumps({"answer": "Ligne 1\nLigne 2 avec \\frac{1}{2} et \"guillemets\"", "n": 3})
    assert loads_lenient(raw) == json.loads(raw)
    assert loads_lenient("```json\n" + raw + "\n```") == json.loads(raw)


def test_truly_invalid_text_still_raises():
    for bad in ("not json", "", "{"):
        try:
            loads_lenient(bad)
            raise AssertionError(bad)
        except json.JSONDecodeError:
            pass


def graph_with_reply(tmp_path, reply):
    llm = TutorLLM({})
    llm.generate = lambda prompt: ("{}" if "Classify" in prompt else reply)
    return TutorGraph(MathRetriever([result("Théorème", 44)]), llm, tmp_path / "c.sqlite")


def test_tutor_shows_the_answer_when_the_model_wrote_latex_with_single_backslashes(tmp_path):
    graph = graph_with_reply(tmp_path, SINGLE_BACKSLASH)
    try:
        state = graph.invoke("dérivée seconde ?", "math", "t1")
    finally:
        graph.close()
    assert state["answer"].startswith("La dérivée seconde")
    assert "\\frac{a}{b}" in state["answer"]
    assert state["insufficient_context"] is False
    assert state["sources"][0]["page_number"] == 44


def test_a_reply_without_the_insufficient_flag_is_still_an_answer(tmp_path):
    graph = graph_with_reply(tmp_path, json.dumps({"answer": "Réponse sans drapeau.", "cited_pages": [44]}))
    try:
        state = graph.invoke("question", "math", "t2")
    finally:
        graph.close()
    assert state["answer"].startswith("Réponse sans drapeau.")
    assert state["insufficient_context"] is False


def test_failure_says_why_and_logs_it_without_the_prompt(tmp_path, caplog):
    graph = graph_with_reply(tmp_path, "This is prose, not JSON.")
    try:
        with caplog.at_level(logging.WARNING, logger="edumind.tutor"):
            state = graph.invoke("question secrète", "math", "t3")
    finally:
        graph.close()
    assert "could not produce a reliable answer" in state["answer"]
    assert "JSONDecodeError" in state["answer"]
    # an unusable model reply is its own category, not "the course lacks material"
    assert state["insufficient_context"] is False
    assert state["guardrail"]["status"] == "failed" and state["guardrail"]["category"] == "invalid_output"
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "This is prose" in logged and "question secrète" not in logged
