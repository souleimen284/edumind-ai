"""Real LLM smoke test against a RUNNING backend: three calls (tutor FR, tutor math, one-question quiz).

Usage (backend already started with your key in the environment or .env):
    python scripts/smoke_llm.py [--base http://127.0.0.1:8000] [--course COURSE_ID]

It never reads or prints any API key; the backend holds the key. Costs about 4 model calls.
"""

import argparse
import json
import sys
import urllib.error
import urllib.request


def call(base: str, method: str, path: str, body: dict | None = None, timeout: float = 150):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read().decode("utf-8")).get("detail", "")
        except Exception:
            detail = ""
        return error.code, {"detail": detail}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    parser.add_argument("--course", default="math")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    status, info = call(args.base, "GET", "/system/llm")
    print(f"Active LLM: {info}" if status == 200 else f"/system/llm -> HTTP {status}")
    failures = 0
    _, conversation = call(args.base, "POST", "/conversations", {"course_id": args.course})
    cid = conversation.get("conversation_id", "smoke")
    questions = [("French tutoring question", "Qu'est-ce que la dérivée seconde et un point d'inflexion ?"),
                 ("Math explanation", "Comment dériver la fonction (2x+1)^3 ? Explique avec la formule du cours.")]
    for label, text in questions:
        status, body = call(args.base, "POST", f"/conversations/{cid}/messages",
                            {"course_id": args.course, "message": text, "student_id": "smoke"})
        ok = status == 200 and body.get("answer") and not body.get("insufficient_context")
        failures += 0 if ok else 1
        shown = body.get("answer", "")[:300] if status == 200 else body.get("detail")
        print(f"[{'OK' if ok else 'FAIL'}] {label}: HTTP {status}, sources={len(body.get('sources', []))}\n    {shown}")
    status, quiz = call(args.base, "POST", "/quizzes/generate",
                        {"student_id": "smoke", "course_id": args.course, "topic": "dérivées", "question_count": 1,
                         "question_types": ["short_answer"]}, timeout=240)
    ok = status == 200 and len(quiz.get("questions", [])) == 1
    failures += 0 if ok else 1
    print(f"[{'OK' if ok else 'FAIL'}] Structured quiz: HTTP {status}"
          + (f", validation={quiz.get('math_validation')}" if ok else f", {quiz.get('detail')}"))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
