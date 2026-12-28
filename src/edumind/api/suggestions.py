"""Suggested questions for the tutor, written from the content of the selected course.

They cost one model call per course, then come from a small file until the course changes. When the model is not
available, the chapter titles are used instead, so a physics course never shows mathematics questions.
"""

import json
import logging
import re
import threading
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException

from edumind.config import Settings
from edumind.guardrails.injection_detector import assess
from edumind.guardrails.prompting import wrap_untrusted_context
from edumind.rag.jsonutil import loads_lenient

logger = logging.getLogger("edumind.suggestions")
COUNT = 3
_RETRY_SECONDS = 600  # after a model failure, use the chapter titles for a while before trying again
_SKIPPED_KINDS = {"exercise", "activity", "solution", "application"}
_GENERIC = ["Quelles sont les notions les plus importantes de ce cours ?", "Résume-moi le début de ce cours.",
            "Quelles définitions dois-je connaître dans ce cours ?"]


def _clean(title: object) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f]", " – ", str(title or ""))).strip(" –-")


def pick_passages(documents, limit: int = 8) -> list[str]:
    """Course text spread over the whole book: one passage per chapter first, then evenly spaced ones."""
    usable = [d for d in documents if len(d.page_content) >= 120 and d.metadata.get("block_type") not in _SKIPPED_KINDS
              and not assess(d.page_content, context_mode=True).suspicious]
    chapters: dict[str, list] = {}
    for document in usable:
        chapters.setdefault(_clean(document.metadata.get("chapter_title")), []).append(document)
    chapters.pop("", None)
    if len(chapters) >= 3:
        groups = list(chapters.values())
        step = max(1, len(groups) / limit)
        chosen = [groups[int(i * step)] for i in range(min(limit, len(groups)))]
        picked = [next((d for d in group if d.metadata.get("block_type") == "definition"), group[len(group) // 3]) for group in chosen]
    else:
        step = max(1, len(usable) / limit)
        picked = [usable[int(i * step)] for i in range(min(limit, len(usable)))]
    return [d.page_content[:450] for d in picked]


def from_chapters(documents) -> list[str]:
    titles = list(dict.fromkeys(filter(None, (_clean(d.metadata.get("chapter_title")) for d in documents))))
    step = max(1, len(titles) / COUNT)
    questions = [f"Quelles sont les idées importantes du chapitre « {titles[int(i * step)][:90]} » ?" for i in range(min(COUNT, len(titles)))]
    return [*questions, *_GENERIC][:COUNT]


def suggestion_prompt(passages: list[str]) -> str:
    return f"""Here are passages from one school course:
{wrap_untrusted_context(chr(10).join(f"- {p}" for p in passages))}
Write {COUNT + 1} questions that a student of this course would ask a tutor, about {COUNT + 1} different topics of the passages.
- Same language as the passages, at most 110 characters each, complete and understandable on their own.
- Ask for an explanation, a definition or a method that the course covers. Do not mention "the passage", a page or an exercise number.
- Plain words only: no LaTeX and no formulas.
Return only JSON: {{"questions": ["string"]}}
"""


def usable_questions(raw: str) -> list[str]:
    items = loads_lenient(raw).get("questions", [])
    questions = [re.sub(r"\s+", " ", q).strip() for q in items if isinstance(q, str)] if isinstance(items, list) else []
    return list(dict.fromkeys(q for q in questions if 12 <= len(q) <= 160 and "$" not in q and "\\" not in q
                              and not assess(q, context_mode=True).suspicious))[:COUNT]


def create_suggestions_router(knowledge_base, settings: Settings, llm) -> APIRouter:
    router = APIRouter(tags=["courses"])
    path = Path(settings.chroma_persist_directory) / "suggestions.json"
    lock = threading.Lock()  # two open tabs must not pay for the same questions twice
    failed_at: dict[str, float] = {}

    def load() -> dict:
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            return saved if isinstance(saved, dict) else {}
        except (OSError, ValueError):
            return {}

    @router.get("/courses/{course_id}/suggestions")
    def suggestions(course_id: str) -> dict:
        if not knowledge_base.has_course(course_id):
            raise HTTPException(404, f"Course '{course_id}' has no content yet.")
        with lock:
            documents = knowledge_base.get_documents(course_id)
            saved = load()
            entry = saved.get(course_id)
            if isinstance(entry, dict) and entry.get("passages") == len(documents) and entry.get("questions"):
                return {"course_id": course_id, "questions": entry["questions"]}
            if time.time() - failed_at.get(course_id, 0) > _RETRY_SECONDS:
                try:
                    questions = usable_questions(llm.generate(suggestion_prompt(pick_passages(documents))))
                    if len(questions) == COUNT:
                        saved[course_id] = {"passages": len(documents), "questions": questions}
                        try:
                            path.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
                        except OSError as error:
                            logger.warning("Suggested questions could not be saved: %s", error)
                        return {"course_id": course_id, "questions": questions}
                except Exception as error:  # noqa: BLE001 - suggestions are optional: never break the tutor page
                    logger.warning("No suggested questions from the model for %s: %s", course_id, type(error).__name__)
                failed_at[course_id] = time.time()
            return {"course_id": course_id, "questions": from_chapters(documents)}

    return router
