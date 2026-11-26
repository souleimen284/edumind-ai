"""Course management API: list indexed courses and add a course from an uploaded PDF.

Upload is the raw PDF as the request body (no multipart dependency); indexing runs in a background
thread because embedding a book takes minutes. Clients poll ``GET /courses/jobs/{id}``.
"""

import logging
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request

from edumind.config import Settings
from edumind.guardrails.injection_detector import assess
from edumind.ingestion.chunker import DocumentChunker
from edumind.ingestion.pdf_loader import PDFLoader
from edumind.ingestion.vector_store import ChromaKnowledgeBase

logger = logging.getLogger("edumind.courses")
COURSE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,49}$")
PROFILES = ("default", "math")


@dataclass
class IngestJob:
    id: str
    course_id: str
    filename: str
    profile: str
    status: str = "queued"  # queued | running | done | failed
    message: str = "Waiting to start"
    pages: int = 0
    text_pages: int = 0
    chunks_added: int = 0
    suspicious_passages: int = 0  # passages with AI-directed instructions: kept out of answers by the context guard
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None


def _safe_filename(name: str) -> str:
    stem = re.sub(r"[^\w.\- ]+", "_", Path(name or "course.pdf").name, flags=re.UNICODE).strip(" .") or "course.pdf"
    return stem if stem.lower().endswith(".pdf") else f"{stem}.pdf"


def create_courses_router(knowledge_base: ChromaKnowledgeBase, settings: Settings) -> APIRouter:
    router = APIRouter(tags=["courses"])
    jobs: dict[str, IngestJob] = {}
    ingest_lock = threading.Lock()  # one book at a time: embedding is memory- and CPU-heavy

    def run(job: IngestJob, path: Path) -> None:
        with ingest_lock:
            try:
                job.status, job.message = "running", "Reading the PDF pages"
                pages = PDFLoader().load(path)
                job.pages = len(pages)
                job.text_pages = sum(1 for page in pages if page.page_content.strip())
                if not job.text_pages:
                    raise ValueError(
                        "No selectable text found in this PDF (it may be scanned images; OCR is not supported)."
                    )
                job.message = "Splitting the text into passages"
                if job.profile == "math":
                    from edumind.math.chunking import load_piece_counter, math_chunks_for_pdf

                    chunks = math_chunks_for_pdf(path, job.course_id, load_piece_counter(settings.embedding_model))
                else:
                    chunks = DocumentChunker(settings.chunk_size, settings.chunk_overlap).split_documents(
                        pages, job.course_id
                    )
                job.suspicious_passages = sum(1 for chunk in chunks if assess(chunk.page_content, context_mode=True).suspicious)
                job.message = f"Indexing {len(chunks)} passages (this can take a few minutes)"
                job.chunks_added = knowledge_base.add_documents(chunks, job.course_id)
                job.status = "done"
                job.message = (
                    f"Indexed {job.chunks_added} new passages." if job.chunks_added
                    else "Nothing new: this exact content was already indexed for this course."
                )
                if job.suspicious_passages:
                    job.message += (f" {job.suspicious_passages} passage(s) contain text that looks like instructions to an AI; "
                                    "they are ignored when answering.")
            except Exception as error:  # reported to the user; never crash the server thread
                logger.warning("Course ingestion failed for %s: %s", job.course_id, error)
                job.status, job.message = "failed", f"{type(error).__name__}: {error}"[:300]
            finally:
                job.finished_at = time.time()

    @router.get("/courses")
    def list_courses() -> dict:
        return {"courses": knowledge_base.list_courses()}

    @router.post("/courses", status_code=202)
    async def add_course(
        request: Request,
        course_id: str = Query(..., description="Short id, letters/digits/-/_ (max 50)"),
        filename: str = Query("course.pdf"),
        chunking_profile: str = Query("default"),
        append: bool = Query(False, description="Allow adding to a course that already has content"),
    ) -> dict:
        if not COURSE_ID.match(course_id):
            raise HTTPException(400, "Course id must be 1-50 characters: letters, digits, '-' or '_', starting with a letter or digit.")
        if chunking_profile not in PROFILES:
            raise HTTPException(400, f"chunking_profile must be one of: {', '.join(PROFILES)}")
        limit = settings.max_upload_mb * 1024 * 1024
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > limit:
            raise HTTPException(413, f"PDF too large (limit {settings.max_upload_mb} MB).")
        data = await request.body()
        if len(data) > limit:
            raise HTTPException(413, f"PDF too large (limit {settings.max_upload_mb} MB).")
        if not data.startswith(b"%PDF-"):
            raise HTTPException(400, "The uploaded file is not a PDF.")
        if knowledge_base.has_course(course_id) and not append:
            raise HTTPException(
                409,
                f"Course '{course_id}' already exists. Choose another id, or confirm adding this PDF to the existing course.",
            )
        folder = Path(settings.upload_directory) / course_id
        folder.mkdir(parents=True, exist_ok=True)
        name = _safe_filename(filename)
        target = folder / name
        counter = 2
        while target.exists():
            target = folder / f"{Path(name).stem}-{counter}.pdf"
            counter += 1
        target.write_bytes(data)
        job = IngestJob(id=uuid.uuid4().hex, course_id=course_id, filename=target.name, profile=chunking_profile)
        jobs[job.id] = job
        threading.Thread(target=run, args=(job, target), daemon=True).start()
        return asdict(job)

    @router.get("/courses/jobs/{job_id}")
    def job_status(job_id: str) -> dict:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "Unknown ingestion job (the server may have restarted).")
        return asdict(job)

    return router
