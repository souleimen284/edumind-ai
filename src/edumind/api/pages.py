"""Show one page of a course PDF as an image, so a student can check a cited page in the real book."""

import re
import threading
from pathlib import Path

import pymupdf
from fastapi import APIRouter, HTTPException, Query, Response

from edumind.config import Settings

from .courses import COURSE_ID

_ZOOM = 2.0  # 144 dpi: formulas stay sharp, a page stays a few hundred kB


def create_pages_router(knowledge_base, settings: Settings) -> APIRouter:
    router = APIRouter(tags=["courses"])
    render_lock = threading.Lock()  # PyMuPDF is not thread-safe
    indexed: set[tuple[str, str]] = set()

    def is_indexed(course_id: str, filename: str) -> bool:
        if (course_id, filename) not in indexed:
            indexed.clear()
            indexed.update((c["course_id"], name) for c in knowledge_base.list_courses() for name in c["files"])
        return (course_id, filename) in indexed

    def find_pdf(course_id: str, filename: str) -> Path | None:
        """Only a plain file name that the course really contains; never a path from the request."""
        if re.search(r"[/\\:\x00]", filename) or not filename.lower().endswith(".pdf") or not is_indexed(course_id, filename):
            return None
        folders = [Path(settings.sample_data_directory)]
        if COURSE_ID.match(course_id):
            folders.insert(0, Path(settings.upload_directory) / course_id)
        return next((folder / filename for folder in folders if (folder / filename).is_file()), None)

    @router.get("/courses/{course_id}/pages/{page_number}", response_class=Response,
                responses={200: {"content": {"image/png": {}}}})
    def course_page(course_id: str, page_number: int, filename: str = Query(..., min_length=1, max_length=300)):
        path = find_pdf(course_id, filename)
        if path is None:
            raise HTTPException(404, "The PDF of this course is not stored on the server, so the page cannot be shown.")
        try:
            with render_lock, pymupdf.open(path) as document:
                count = document.page_count
                image = None
                if 1 <= page_number <= count:
                    image = document[page_number - 1].get_pixmap(matrix=pymupdf.Matrix(_ZOOM, _ZOOM), alpha=False).tobytes("png")
        except Exception as error:  # damaged or password-protected file
            raise HTTPException(422, "This PDF page could not be displayed.") from error
        if image is None:
            raise HTTPException(404, f"This book has pages 1 to {count}.")
        return Response(image, media_type="image/png",
                        headers={"X-Page-Count": str(count), "Cache-Control": "private, max-age=3600"})

    return router
