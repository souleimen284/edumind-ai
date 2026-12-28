"""Phase 5: math-aware tutor answers (prompt, context, honesty checks, graph integration)."""

import json

from edumind.graph.tutor_graph import TutorGraph
from edumind.math.tutoring import (
    build_math_context, check_math_answer, extract_formulas, format_check_notes,
    is_math_results, math_tutor_prompt,
)
from edumind.retrieval.models import RetrievalResult


def result(text, page, kind="theorem", status="reliable", profile="math", label="Théorème 3"):
    meta = {"source_filename": "math.pdf", "page_number": page, "chunk_profile": profile,
            "block_type": kind, "block_label": label, "chunk_status": status,
            "chapter_title": "Dérivation"}
    return RetrievalResult(text, meta, 1.0)


def test_is_math_results_only_for_math_profile():
    assert is_math_results([result("x", 1)])
    assert not is_math_results([result("x", 1, profile="default")])
    assert not is_math_results([])


def test_context_labels_kind_page_and_warns_on_unreliable_formulas():
    context = build_math_context([
        result("(u+v)' = u' + v'", 140, kind="property", label="Propriété 2"),
        result("f(x)= ???", 141, kind="activity", status="requires_vision", label="Activité 1"),
    ])
    assert "page 140 | type: Propriété" in context
    assert "page 141 | type: Activité" in context
    assert "WARNING" in context.split("page 141")[1]
    assert "WARNING" not in context.split("page 141")[0]


def test_prompt_requires_grounding_steps_citations_and_honest_refusal():
    prompt = math_tutor_prompt("QUESTION", "Que vaut (uv)' ?", "ctx", "be gentle")
    for expected in ("Base the answer on the course context", "step by step", "cite its page",
                     "insufficient_context to true", "Activité", "WARNING", "be gentle",
                     "Return only JSON with this shape", "cited_pages"):
        assert expected in prompt


def test_extract_formulas_ignores_trivial_symbols():
    formulas = extract_formulas("Soit $x$ et $\\frac{u'}{u}$, puis \\(f'(x)=2x\\) et $$a$$.")
    assert formulas == ["\\frac{u'}{u}", "f'(x)=2x"]


def test_unsupported_citations_detected_in_list_and_in_text():
    docs = [result("t", 10)]
    checks = check_math_answer("Voir (p. 99) et page 10.", [10, 55], docs)
    assert checks.unsupported_citations == [55, 99]
    assert "55, 99" in format_check_notes(checks)


def test_formula_not_in_course_text_is_reported_but_spacing_is_ignored():
    docs = [result("On a \\frac{u'}{u} comme primitive de ln|u|.", 126)]
    ok = check_math_answer("La primitive est $\\frac{ u' }{ u }$", [126], docs)
    assert ok.formulas_not_in_context == []
    bad = check_math_answer("Alors $F(x)=\\sin(x)^3+7$", [126], docs)
    assert bad.formulas_not_in_context == ["F(x)=\\sin(x)^3+7"]
    assert "do not appear in the retrieved course text" in format_check_notes(bad)


def test_unreliable_page_is_reported_when_cited():
    docs = [result("t", 5, status="uncertain"), result("u", 6)]
    assert check_math_answer("a", [5], docs).unreliable_pages == [5]
    assert check_math_answer("a", [6], docs).unreliable_pages == []


def test_clean_answer_has_no_note():
    docs = [result("x^2", 3)]
    checks = check_math_answer("Voir p. 3", [3], docs)
    assert checks.clean and format_check_notes(checks) == ""


class MathRetriever:
    def __init__(self, results):
        self.results = results

    def retrieve(self, question, course_id, top_k):
        return self.results


class TutorLLM:
    def __init__(self, payload):
        self.payload = payload
        self.prompts = []

    def generate(self, prompt):
        if "Classify the latest" in prompt:
            return json.dumps({"intent": "QUESTION"})
        if "Rewrite the latest" in prompt:
            return json.dumps({"standalone_question": "Que vaut la dérivée d'un produit ?"})
        self.prompts.append(prompt)
        return json.dumps(self.payload)


def run_graph(tmp_path, results, payload):
    llm = TutorLLM(payload)
    graph = TutorGraph(MathRetriever(results), llm, tmp_path / "c.sqlite")
    try:
        return graph.invoke("dérivée d'un produit ?", "math", "t1"), llm
    finally:
        graph.close()


def test_graph_uses_math_prompt_and_appends_honest_notes(tmp_path):
    state, llm = run_graph(
        tmp_path, [result("(uv)' = u'v + uv'", 140, kind="property")],
        {"answer": "Voir (p. 140): $(uv)'=u'v+uv'$ puis page 77.", "insufficient_context": False,
         "cited_pages": [140]},
    )
    assert "high-school (Bac) science course" in llm.prompts[0]
    assert "type: Propriété" in llm.prompts[0]
    assert "page(s) 77" in state["answer"]
    assert state["insufficient_context"] is False
    assert state["sources"][0]["page_number"] == 140


def test_graph_math_insufficient_context_is_preserved(tmp_path):
    state, _ = run_graph(
        tmp_path, [result("Texte sans formule", 9, kind="text")],
        {"answer": "Le cours fourni ne contient pas cette formule.", "insufficient_context": True,
         "cited_pages": []},
    )
    assert state["insufficient_context"] is True
    assert "ne contient pas" in state["answer"]


def test_graph_non_math_course_keeps_original_prompt(tmp_path):
    state, llm = run_graph(
        tmp_path, [result("Some text", 2, profile="default")],
        {"answer": "Plain answer.", "insufficient_context": False},
    )
    assert "using only the supplied course context" in llm.prompts[0]
    assert state["answer"] == "Plain answer."


def test_graph_math_invalid_json_falls_back_without_notes(tmp_path):
    llm = TutorLLM({})
    llm.generate = lambda prompt: ("{}" if "Classify" in prompt else "not json")
    graph = TutorGraph(MathRetriever([result("t", 1)]), llm, tmp_path / "c.sqlite")
    try:
        state = graph.invoke("question", "math", "t2")
    finally:
        graph.close()
    assert state["insufficient_context"] is False
    assert state["guardrail"]["category"] == "invalid_output"
    assert "could not produce a reliable answer" in state["answer"]
