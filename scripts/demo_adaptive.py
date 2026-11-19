"""Offline demonstration of the Milestone 5 adaptive learning engine.

Builds four example students in a temporary database, then shows for each one:
their learning profile, personalized recommendations, the difficulty of their next quiz, and
how the tutor adapts the same explanation request. No API key, network, or embedding model is
needed: a scripted LLM and a stub retriever stand in for Gemini and ChromaDB. The learning logic
(grading, mastery, weakness detection, recommendations, graph routing) is the real code.

Run from the project root, after `pip install -e .`:

    python scripts/demo_adaptive.py            # readable report
    python scripts/demo_adaptive.py --json     # also dump Amina's profile and recommendations as JSON
"""

import argparse
import json
import re
import tempfile
from pathlib import Path

from edumind.graph.tutor_graph import TutorGraph
from edumind.learning.db import create_session_factory
from edumind.learning.schemas import QuizGenerateRequest
from edumind.learning.services import QuizService
from edumind.retrieval.models import RetrievalResult

COURSE = "math"
PDF = "math_bac technique_book.pdf"
PAGES = {"derivatives": 112, "limits": 64, "integrals": 177, "vectors": 140}  # illustrative only

# topic -> list of quizzes -> one bool per question (True = answered correctly)
STUDENTS = {
    "amina": ("Struggling: low results on derivatives every time", {
        "derivatives": [[True, False, False, False], [False, False, True, False], [False, False, False, False]],
        "integrals": [[True, True, True, True, False]],
    }),
    "youssef": ("Improving: derivatives got much better, limits is solid", {
        "derivatives": [[False, False, True, False, False], [True, True, True, False, True]],
        "limits": [[True] * 5, [True] * 5],
    }),
    "lina": ("Strong: derivatives mastered, only one answer on vectors so far", {
        "derivatives": [[True] * 5, [True] * 5],
        "vectors": [[False]],
    }),
    "karim": ("Newcomer: no quiz history at all", {}),
}


class DemoLLM:
    """Scripted stand-in for Gemini: writes simple quizzes and a canned tutor answer."""

    def __init__(self):
        self.tutor_prompts = []
        self._counter = 0

    def generate(self, prompt):
        if "Generate exactly" in prompt:
            count = int(re.search(r"Generate exactly (\d+)", prompt).group(1))
            topic = re.search(r"topic=(.+?)\.\n", prompt).group(1)
            questions = []
            for _ in range(count):
                self._counter += 1
                questions.append({
                    "question_text": f"[{topic}] Practice question {self._counter}",
                    "question_type": "mcq", "topic": topic, "difficulty": "medium",
                    "options": ["Option A", "Option B", "Option C"], "expected_answer": "Option A",
                    "explanation": f"Option A follows from the definition used in the {topic} chapter.",
                    "correct_option": "Option A", "source_filename": PDF,
                    "source_page": PAGES.get(topic, 100),
                })
            return json.dumps({"title": f"{topic.title()} practice", "questions": questions})
        if "Return only JSON with this shape" in prompt:
            self.tutor_prompts.append(prompt)
            return json.dumps({"answer": "(the LLM would now write the explanation)",
                               "insufficient_context": False})
        return "not json"  # intent classification then uses the built-in keyword fallback


class DemoRetriever:
    def retrieve(self, query, course_id, top_k):
        topic = next((name for name in PAGES if name in query.lower()), "derivatives")
        return [RetrievalResult(
            f"(demo excerpt) Course material about {topic}: definitions, rules and worked examples.",
            {"source_filename": PDF, "page_number": PAGES[topic]}, 1.0,
        )]


def take_quiz(service, student, topic, outcomes):
    quiz = service.generate(QuizGenerateRequest(
        student_id=student, course_id=COURSE, topic=topic, question_count=len(outcomes),
        difficulty="medium",
    ))
    answers = {item["id"]: "Option A" if ok else "Option B" for item, ok in zip(quiz["questions"], outcomes)}
    service.submit(quiz["id"], student, answers)


def adaptation_block(prompt):
    match = re.search(r"Student profile and teaching adaptation:\n(.+?)\nAdapt depth", prompt, re.S)
    return match.group(1) if match else None


def show_student(name, description, service, graph, llm):
    print(f"\n{'=' * 78}\n{name.upper()}  ({description})\n{'=' * 78}")
    profile = service.profile(name, COURSE)
    totals = profile["totals"]
    print(f"\nPROFILE: {totals['quizzes_completed']} quizzes, {totals['questions_answered']} answers, "
          f"{totals['overall_percentage']:.0f}% overall")
    for topic in profile["topics"]:
        trend = " -> ".join(f"{entry['percentage']:.0f}%" for entry in topic["history"])
        print(f"  - {topic['topic']}: {topic['mastery_level']} ({topic['mastery_score']:.0f}%), "
              f"status={topic['status']}, confidence={topic['confidence']}")
        print(f"      quiz history: {trend}")
        print(f"      why: {topic['explanation']}")
    if not profile["topics"]:
        print("  (no history yet)")

    print("\nRECOMMENDATIONS:")
    recommendations = service.recommendations(name, COURSE)
    for item in recommendations:
        print(f"  [{item['priority']}] {item['topic']}: {item['recommendation']}")
        print(f"      evidence: {item['reason']}")
        if item["sources"]:
            print("      course pages: " + ", ".join(f"{s['filename']} p.{s['page_number']}" for s in item["sources"]))
    if not recommendations:
        print("  (none: no quiz results to base them on)")

    print("\nNEXT QUIZ DIFFICULTY (adaptive):")
    for topic in sorted({*STUDENTS[name][1]} or {"derivatives"}):
        difficulty, reason = service.choose_difficulty(QuizGenerateRequest(
            student_id=name, course_id=COURSE, topic=topic))
        print(f"  - {topic}: {difficulty}")

    print("\nTUTOR, asked 'Explain derivatives':")
    state = graph.invoke("Explain derivatives", COURSE, f"demo-{name}-explain", student_id=name)
    adaptation = state["adaptation"]
    if adaptation.get("personalized"):
        print(f"  style={adaptation['style']} (mastery of {adaptation['focus_topic']}: "
              f"{adaptation['mastery_level']}, status {adaptation['status']})")
        print(f"  instruction given to the LLM: {adaptation_block(llm.tutor_prompts[-1])}")
    else:
        print("  not personalized (no usable history on this topic): standard explanation")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="also print Amina's profile and recommendations as JSON")
    arguments = parser.parse_args()

    with tempfile.TemporaryDirectory() as directory:
        llm, retriever = DemoLLM(), DemoRetriever()
        service = QuizService(create_session_factory(Path(directory) / "learning.sqlite"), retriever, llm)
        graph = TutorGraph(retriever, llm, Path(directory) / "conversations.sqlite", learning=service)
        for name, (_description, plan) in STUDENTS.items():
            for topic, quizzes in plan.items():
                for outcomes in quizzes:
                    take_quiz(service, name, topic, outcomes)

        print("EduMind AI - Milestone 5 demo (scripted LLM and stub retriever; pages are illustrative)")
        for name, (description, _plan) in STUDENTS.items():
            show_student(name, description, service, graph, llm)

        print(f"\n{'=' * 78}\nCHAT: Amina talks to the tutor\n{'=' * 78}")
        for number, message in enumerate(
            ["How am I doing?", "What should I review?", "Give me a quiz on integrals", "Explain my wrong answer"]
        ):
            state = graph.invoke(message, COURSE, "demo-amina-chat", student_id="amina")
            print(f"\nAmina: {message}\nTutor: " + state["answer"].replace("\n", "\n       "))

        if arguments.json:
            print("\n@@PROFILE_JSON@@")
            print(json.dumps(service.profile("amina", COURSE), indent=2))
            print("\n@@RECOMMENDATIONS_JSON@@")
            print(json.dumps(service.recommendations("amina", COURSE), indent=2))
        graph.close()


if __name__ == "__main__":
    main()
