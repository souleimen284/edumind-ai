"""Quiz and student progress endpoints."""

from fastapi import APIRouter, HTTPException

from edumind.learning.schemas import QuizAnswerRequest, QuizGenerateRequest


def create_quiz_router(service) -> APIRouter:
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
    def get_recommendations(student_id: str):
        progress = service.progress(student_id)
        recommendations = []
        for item in progress:
            if item["mastery_level"] in {"weak", "needs_practice"}:
                recommendations.append({
                    "priority": "high",
                    "course_id": item["course_id"],
                    "topic": item["topic"],
                    "recommendation": f"Review {item['topic']} and practice more questions.",
                })
            elif item["mastery_level"] == "insufficient_data":
                recommendations.append({
                    "priority": "low",
                    "course_id": item["course_id"],
                    "topic": item["topic"],
                    "recommendation": f"Answer a few more questions on {item['topic']} so your level can be measured.",
                })
            elif item["mastery_level"] == "developing":
                recommendations.append({
                    "priority": "medium",
                    "course_id": item["course_id"],
                    "topic": item["topic"],
                    "recommendation": f"Continue practicing {item['topic']} with a harder quiz.",
                })
            else:
                recommendations.append({
                    "priority": "low",
                    "course_id": item["course_id"],
                    "topic": item["topic"],
                    "recommendation": f"Performance is strong in {item['topic']}; move to a new topic.",
                })
        return recommendations

    return router
