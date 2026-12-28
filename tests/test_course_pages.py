"""Showing a page of the course PDF: only files the course contains, never an arbitrary path."""

import pytest
from fastapi.testclient import TestClient

from edumind.api.app import create_app
from edumind.config import Settings
from edumind.graph.tutor_graph import TutorGraph
from tests.test_courses_api import NoLLM, make_pdf
from tests.test_math_quiz import MathRetriever


class Store:
    def __init__(self, *courses):
        self.courses = [{"course_id": c, "files": files, "chunks": 1, "pages": 1} for c, files in courses]

    def list_courses(self):
        return self.courses


@pytest.fixture
def http(tmp_path):
    (tmp_path / "samples").mkdir()
    (tmp_path / "samples" / "math book.pdf").write_bytes(make_pdf(["un", "deux"]))
    (tmp_path / "samples" / "private.pdf").write_bytes(make_pdf(["secret"]))
    (tmp_path / "uploads" / "physique").mkdir(parents=True)
    (tmp_path / "uploads" / "physique" / "livre.pdf").write_bytes(make_pdf(["a", "b", "c"]))
    (tmp_path / "outside.pdf").write_bytes(make_pdf(["outside"]))
    store = Store(("math", ["math book.pdf", "gone.pdf", "../outside.pdf"]), ("physique", ["livre.pdf"]))
    settings = Settings(quiz_database_path=tmp_path / "l.sqlite", upload_directory=tmp_path / "uploads",
                        sample_data_directory=tmp_path / "samples")
    tutor = TutorGraph(MathRetriever(), NoLLM(), tmp_path / "c.sqlite")
    return TestClient(create_app(settings=settings, tutor=tutor, knowledge_base=store))


def page(http, course, number, filename):
    return http.get(f"/courses/{course}/pages/{number}", params={"filename": filename})


@pytest.mark.parametrize("course,filename,count", [("math", "math book.pdf", "2"), ("physique", "livre.pdf", "3")])
def test_returns_the_page_as_png_with_the_page_count(http, course, filename, count):
    response = page(http, course, 2, filename)
    assert response.status_code == 200 and response.content.startswith(b"\x89PNG")
    assert response.headers["content-type"] == "image/png" and response.headers["x-page-count"] == count


def test_different_pages_give_different_images(http):
    assert page(http, "math", 1, "math book.pdf").content != page(http, "math", 2, "math book.pdf").content


@pytest.mark.parametrize("number", [0, 3, -1])
def test_a_page_outside_the_book_is_a_clear_404(http, number):
    response = page(http, "math", number, "math book.pdf")
    assert response.status_code == 404 and "pages 1 to 2" in response.json()["detail"]


@pytest.mark.parametrize("course,filename", [
    ("math", "private.pdf"),          # exists, but is not part of the course
    ("math", "gone.pdf"),             # indexed, file no longer on disk
    ("math", "../outside.pdf"), ("math", "..\\outside.pdf"), ("math", "C:outside.pdf"),
    ("physique", "math book.pdf"),    # belongs to another course
    ("unknown", "livre.pdf"), ("math", "notes.txt"),
])
def test_other_files_are_never_served(http, course, filename):
    assert page(http, course, 1, filename).status_code == 404
