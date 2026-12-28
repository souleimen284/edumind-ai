"""Quiz and student progress endpoints."""

from fastapi import APIRouter, HTTPException

from edumind.learning.schemas import MistakeRetryRequest, QuizAnswerRequest, QuizGenerateRequest, QuizHintRequest, StudentCreateRequest, StudyRequest
from edumind.learning.students import DuplicateStudentError


def create_quiz_router(service, knowledge_base=None) -> APIRouter:
    router = APIRouter(tags=["learning"])

    @router.post("/quizzes/generate")
    def generate_quiz(request: QuizGenerateRequest):
        try:
            return service.generate(request)
        except (ValueError, RuntimeError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @router.get("/quizzes/{quiz_id}")
    def get_quiz(quiz_id: str, student_id: str):
        try:
            return service.get(quiz_id, student_id)
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @router.post("/quizzes/{quiz_id}/submit")
    def submit_quiz(quiz_id: str, request: QuizAnswerRequest):
        try:
            return service.submit(quiz_id, request.student_id, request.answers)
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except (ValueError, RuntimeError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @router.post("/quizzes/{quiz_id}/questions/{question_id}/hint")
    def quiz_hint(quiz_id: str, question_id: str, request: QuizHintRequest):
        try:
            return service.hints.next_hint(quiz_id, request.student_id, question_id)
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except RuntimeError as error:  # the language model could not be reached
            raise HTTPException(status_code=502, detail=str(error)) from error

    @router.get("/quizzes/{quiz_id}/results")
    def get_results(quiz_id: str, student_id: str):
        try:
            return service.results(quiz_id, student_id)
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @router.get("/quizzes")
    def list_quizzes(student_id: str):
        return service.list_quizzes(student_id)

    @router.get("/students")
    def list_students():
        return service.students.list()

    @router.post("/students", status_code=201)
    def add_student(request: StudentCreateRequest):
        try:
            return service.students.add(request.name)
        except DuplicateStudentError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @router.post("/students/{student_id}/study")
    def study_topic(student_id: str, request: StudyRequest):
        try:
            return service.study.lesson(student_id, request.course_id, request.topic)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except RuntimeError as error:  # the language model could not be reached
            raise HTTPException(status_code=502, detail=str(error)) from error

    @router.get("/students/{student_id}/profile")
    def get_profile(student_id: str, course_id: str | None = None):
        return service.profile(student_id, course_id)

    @router.get("/students/{student_id}/progress")
    def get_progress(student_id: str):
        return service.progress(student_id)

    @router.get("/students/{student_id}/progress/{course_id}")
    def get_course_progress(student_id: str, course_id: str):
        return service.progress(student_id, course_id)

    @router.get("/students/{student_id}/recommendations")
    def get_recommendations(student_id: str, course_id: str | None = None, limit: int = 10):
        return service.recommendations(student_id, course_id, limit)

    @router.get("/students/{student_id}/report")
    def get_report(student_id: str, course_id: str | None = None):
        known = bool(course_id) and knowledge_base is not None and knowledge_base.has_course(course_id)
        return service.reports.report(student_id, course_id, knowledge_base.get_documents(course_id) if known else ())

    @router.get("/students/{student_id}/mistakes")
    def list_mistakes(student_id: str, course_id: str | None = None):
        return service.mistakes.list(student_id, course_id)

    @router.post("/students/{student_id}/mistakes/{question_id}/retry")
    def retry_mistake(student_id: str, question_id: str, request: MistakeRetryRequest):
        try:
            return service.mistakes.retry(student_id, question_id, request.answer)
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except RuntimeError as error:  # the language model could not grade the short answer
            raise HTTPException(status_code=502, detail=str(error)) from error

    return router
