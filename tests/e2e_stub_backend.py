"""STUB BACKEND for frontend integration tests. It is NOT EduMind's real retrieval or LLM.

It runs the real FastAPI application (real routers, real schemas, real quiz grading logic,
real SQLite learning database, real LangGraph conversation graph) with a scripted retriever
and a scripted "LLM", so the frontend can be exercised end to end where Gemini and the
embedding model are unreachable (or when you do not want to spend API calls).

    python -m tests.e2e_stub_backend [--port 8765]

Courses: "math" (math-profile passages, one marked uncertain), "history" (plain passages),
"empty" (nothing retrieved -> insufficient context). Answers are canned: never judge answer
quality from this server, only the plumbing.
"""

import argparse
import json
import re
import tempfile
from pathlib import Path

import uvicorn

from langchain_core.documents import Document

from edumind.api.app import create_app
from edumind.config import Settings
from edumind.graph.tutor_graph import TutorGraph
from edumind.retrieval.models import RetrievalResult

MATH_FILE = "math_bac technique_book.pdf"
MCQ_OPTIONS = ["$x_0 = -1$", "$x_0 = 1$", "$x_0 = -6$", "$x_0 = 0$"]
SHORT_REFERENCE = "$(C_f)$ traverse sa tangente en $M_0$"


class StubRetriever:
    def retrieve(self, question, course_id, top_k):
        if course_id == "math":
            def meta(page, kind, status):
                return {"source_filename": MATH_FILE, "page_number": page, "chunk_profile": "math",
                        "block_type": kind, "block_label": "Définitions", "chunk_status": status,
                        "chapter_title": "Dérivabilité"}
            return [
                RetrievalResult("Dérivée seconde : si $f'$ est dérivable sur $I$, $f$ est deux fois dérivable. "
                                "Point d'inflexion : $(C_f)$ traverse sa tangente en $M_0$.", meta(44, "definition", "reliable"), 1.0),
                RetrievalResult("Exemple : $f''(x) = -6x - 6$ s'annule en $x_0 = -1$ en changeant de signe.",
                                meta(43, "example", "reliable"), 0.9),
                RetrievalResult("Extrema : remarques (extraction incertaine).", meta(47, "remark", "uncertain"), 0.8),
            ][:max(top_k, 1)]
        if course_id == "history":
            return [RetrievalResult("The French Revolution began in 1789.",
                                    {"source_filename": "history.pdf", "page_number": 3}, 1.0)]
        return []


class ScriptedLLM:
    def generate(self, prompt: str) -> str:
        if "Classify the latest" in prompt:
            return json.dumps({"intent": "QUESTION"})
        if "Rewrite the latest" in prompt:
            return json.dumps({"standalone_question": "Dérivée seconde et point d'inflexion ?"})
        if "without giving the answer" in prompt:  # quiz hint
            return json.dumps({"hint": "Pose l'équation $f''(x) = 0$, puis étudie le signe de part et d'autre." if "ONE bigger hint" in prompt
                               else "Que doit faire $f''$ en un point d'inflexion ?"})
        if "is weak in this topic" in prompt:  # study lesson
            return json.dumps({
                "goal": "Tu sauras reconnaître un point d'inflexion à partir de la dérivée seconde.",
                "key_ideas": [{"title": "La dérivée seconde", "text": "C'est la dérivée de la dérivée : $f'' = (f')'$. Elle dit dans quel sens la courbe se plie.", "page": 44},
                              {"title": "Le point d'inflexion", "text": "La courbe y traverse sa tangente. Il faut que $f''$ s'annule **et change de signe**.", "page": 999}],
                "corrections": [{"mistake": "Tu as choisi $x_0 = 1$ en oubliant le signe moins.", "correction": "Résous $-6x - 6 = 0$ : on ajoute 6, puis on divise par $-6$, donc $x = -1$."}],
                "example": {"problem": "Trouver le point d'inflexion de $f(x) = x^3 - 3x^2$.",
                            "steps": ["On dérive une fois : $f'(x) = 3x^2 - 6x$.", "On dérive encore : $f''(x) = 6x - 6$.", "$f''(x) = 0$ donne $x = 1$, et le signe change."],
                            "result": "Le point d'inflexion est en $x = 1$."},
                "cards": [{"front": "Que faut-il vérifier en plus de $f''(x_0) = 0$ ?", "back": "Que $f''$ change de signe en $x_0$."},
                          {"front": "Que fait la courbe en un point d'inflexion ?", "back": "Elle traverse sa tangente."},
                          {"front": "Que vaut la dérivée de $x^3$ ?", "back": "$3x^2$"}]})
        if "would ask a tutor" in prompt:  # suggested questions
            return json.dumps({"questions": ["Comment se charge un condensateur ?", "Qu'est-ce que la demi-vie d'un noyau ?",
                                             "Comment décrire une onde progressive ?"] if "condensateur" in prompt else
                               ["À quoi sert la dérivée seconde ?", "Comment étudier les variations d'une fonction ?", "Qu'est-ce qu'une limite ?"]})
        if "Return only JSON with this shape" in prompt:  # math tutor prompt
            return json.dumps({"answer": "La **dérivée seconde** de $f$ est $f''(x) = (f'(x))'$. Un point d'inflexion "
                                         "est un point où $(C_f)$ traverse sa tangente (p. 44). Voir aussi la page 99.\n\n$$f''(x) = -6x - 6$$",
                               "insufficient_context": False, "cited_pages": [44, 47, 99]})
        if "Generate exactly" in prompt:
            return self._quiz(prompt)
        if "Solve each of the following" in prompt:
            items = json.loads(prompt.split("Questions:\n", 1)[1])
            answers = []
            for item in items:
                kind = item["type"]
                answers.append({"index": item["index"], "answer": MCQ_OPTIONS[0] if kind == "mcq"
                                else "true" if kind == "true_false" else SHORT_REFERENCE})
            return json.dumps({"answers": answers})
        if "grading a high-school student's short answer" in prompt:
            student = re.search(r"Student answer: (.*)", prompt).group(1)
            if "tangente" in student.lower():
                return json.dumps({"score": 10, "feedback": "Correct : la courbe traverse sa tangente.", "missing_concepts": []})
            return json.dumps({"score": 3, "feedback": "Il manque l'idée de la **tangente**.", "missing_concepts": ["tangente"]})
        return json.dumps({"answer": "Réponse simulée pour le cours d'histoire (stub).", "insufficient_context": False})

    @staticmethod
    def _quiz(prompt: str) -> str:
        count = int(re.search(r"Generate exactly (\d+)", prompt).group(1))
        types = re.findall(r"'(\w+)'", re.search(r"types=\[(.*?)\]", prompt).group(1)) or ["mcq"]
        math = MATH_FILE in prompt
        file, page = (MATH_FILE, 44) if math else ("history.pdf", 3)
        questions = []
        for index in range(count):
            kind = types[index % len(types)]
            base = {"question_type": kind, "topic": "dérivée seconde", "difficulty": "medium",
                    "source_filename": file, "source_page": page,
                    "explanation": "D'après le cours : on résout $f''(x)=0$ puis on étudie le signe."}
            if kind == "mcq":
                questions.append({**base, "question_text": f"Q{index + 1}. Pour quelle valeur $x_0$ la dérivée seconde "
                                  "$f''(x) = -6x - 6$ s'annule-t-elle en changeant de signe ?",
                                  "options": MCQ_OPTIONS, "correct_option": MCQ_OPTIONS[0], "expected_answer": MCQ_OPTIONS[0]})
            elif kind == "true_false":
                questions.append({**base, "question_text": f"Q{index + 1}. Vrai ou faux : $f''(-1) = 0$ pour $f''(x) = -6x - 6$.",
                                  "options": [], "expected_answer": "true", "correct_option": None})
            else:
                questions.append({**base, "question_text": f"Q{index + 1}. Quelle propriété géométrique caractérise un point "
                                  "d'inflexion de $(C_f)$ ?", "options": [], "expected_answer": SHORT_REFERENCE,
                                  "correct_option": None})
        return json.dumps({"title": "Quiz de démonstration (stub)", "questions": questions})


class StubStore:
    """Lists the math book so that its pages can be opened (the real PDF when it is on this machine)."""

    def list_courses(self):
        return [{"course_id": "math", "files": [MATH_FILE], "chunks": 3, "pages": 3},
                {"course_id": "physique", "files": ["physique.pdf"], "chunks": 3, "pages": 3}]

    def has_course(self, course_id):
        return course_id in ("math", "physique")

    def get_documents(self, course_id):
        topics = ["condensateur", "noyau", "onde"] if course_id == "physique" else ["dérivée", "limite", "suite"]
        return [Document(page_content=f"Le cours définit : {topic}. " * 8, metadata={"chapter_title": topic}) for topic in topics]


def build_app(directory: Path):
    tutor = TutorGraph(StubRetriever(), ScriptedLLM(), directory / "conversations.sqlite")
    return create_app(settings=Settings(quiz_database_path=directory / "learning.sqlite", chroma_persist_directory=directory), tutor=tutor, knowledge_base=StubStore())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="edumind-stub-") as directory:
        print("STUB BACKEND: scripted retriever and LLM, temporary databases. Not for judging answer quality.", flush=True)
        uvicorn.run(build_app(Path(directory)), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
