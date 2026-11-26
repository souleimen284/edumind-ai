"""Course upload API: validation, background indexing, listing, protection of existing courses."""

import time

import pymupdf
from fastapi.testclient import TestClient
from langchain_core.embeddings import Embeddings

from edumind.api.app import create_app
from edumind.config import Settings
from edumind.graph.tutor_graph import TutorGraph
from edumind.ingestion.vector_store import ChromaKnowledgeBase
from tests.test_math_quiz import MathRetriever


class FakeEmbeddings(Embeddings):
    def embed_documents(self, texts):
        return [[float(len(text) % 7), 1.0] for text in texts]

    def embed_query(self, text):
        return [0.0, 1.0]


class NoLLM:
    def generate(self, prompt):
        raise RuntimeError("not used")


def make_pdf(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def client(tmp_path, max_upload_mb=100):
    settings = Settings(
        quiz_database_path=tmp_path / "l.sqlite",
        upload_directory=tmp_path / "uploads",
        chroma_persist_directory=tmp_path / "chroma",
        max_upload_mb=max_upload_mb,
    )
    store = ChromaKnowledgeBase(tmp_path / "chroma", FakeEmbeddings())
    tutor = TutorGraph(MathRetriever(), NoLLM(), tmp_path / "c.sqlite")
    return TestClient(create_app(settings=settings, tutor=tutor, knowledge_base=store)), tutor


def wait(http, job_id, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = http.get(f"/courses/jobs/{job_id}").json()
        if job["status"] in ("done", "failed"):
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def upload(http, course="physique", pdf=None, **params):
    pdf = pdf if pdf is not None else make_pdf(["La dérivée mesure la variation. " * 5, "Seconde page du cours."])
    return http.post("/courses", params={"course_id": course, "filename": "livre.pdf", **params}, content=pdf,
                     headers={"Content-Type": "application/pdf"})


def test_upload_indexes_in_background_and_lists_the_course(tmp_path):
    http, tutor = client(tmp_path)
    try:
        assert http.get("/courses").json() == {"courses": []}
        response = upload(http)
        assert response.status_code == 202
        job = wait(http, response.json()["id"])
        assert job["status"] == "done" and job["chunks_added"] >= 1 and job["text_pages"] == 2
        listed = http.get("/courses").json()["courses"]
        assert listed[0]["course_id"] == "physique" and listed[0]["files"] == ["livre.pdf"]
        assert listed[0]["chunks"] == job["chunks_added"] and listed[0]["pages"] == 2
        assert (tmp_path / "uploads" / "physique" / "livre.pdf").read_bytes().startswith(b"%PDF-")
    finally:
        tutor.close()


def test_existing_course_is_protected_unless_append_is_confirmed(tmp_path):
    http, tutor = client(tmp_path)
    try:
        wait(http, upload(http).json()["id"])
        refused = upload(http, pdf=make_pdf(["Autre livre entièrement différent."]))
        assert refused.status_code == 409 and "already exists" in refused.json()["detail"]
        accepted = upload(http, pdf=make_pdf(["Autre livre entièrement différent."]), append="true")
        assert accepted.status_code == 202
        assert wait(http, accepted.json()["id"])["status"] == "done"
        files = http.get("/courses").json()["courses"][0]["files"]
        assert files == ["livre-2.pdf", "livre.pdf"]  # never overwrites the first upload
    finally:
        tutor.close()


def test_rejects_bad_course_id_non_pdf_unknown_profile_and_oversize(tmp_path):
    http, tutor = client(tmp_path, max_upload_mb=1)
    try:
        assert upload(http, course="../etc").status_code == 400
        assert upload(http, course="").status_code in (400, 422)
        assert upload(http, pdf=b"not a pdf at all").status_code == 400
        assert upload(http, chunking_profile="weird").status_code == 400
        too_big = make_pdf(["x"]) + b"0" * (1024 * 1024)
        assert upload(http, pdf=too_big).status_code == 413
        assert http.get("/courses").json() == {"courses": []}
        assert not (tmp_path / "uploads").exists()  # nothing saved for rejected uploads
    finally:
        tutor.close()


def test_scanned_pdf_without_text_fails_with_a_clear_message_and_creates_no_course(tmp_path):
    http, tutor = client(tmp_path)
    try:
        job = wait(http, upload(http, pdf=make_pdf(["", ""])).json()["id"])
        assert job["status"] == "failed" and "No selectable text" in job["message"]
        assert http.get("/courses").json() == {"courses": []}
    finally:
        tutor.close()


def test_unknown_job_is_404(tmp_path):
    http, tutor = client(tmp_path)
    try:
        assert http.get("/courses/jobs/nope").status_code == 404
    finally:
        tutor.close()


def test_uploaded_course_is_searchable(tmp_path):
    http, tutor = client(tmp_path)
    try:
        wait(http, upload(http).json()["id"])
        store = ChromaKnowledgeBase(tmp_path / "chroma", FakeEmbeddings())
        assert store.search("dérivée", "physique", 3)
    finally:
        tutor.close()
