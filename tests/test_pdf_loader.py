import fitz
import pytest

from edumind.ingestion.pdf_loader import PDFLoader


def test_loader_extracts_pages_and_metadata(tmp_path):
    path = tmp_path / "course.pdf"
    pdf = fitz.open()
    pdf.new_page().insert_text((72, 72), "First page")
    pdf.new_page()
    pdf.new_page().insert_text((72, 72), "Third page")
    pdf.save(path)
    pdf.close()

    pages = PDFLoader().load(path)

    assert len(pages) == 3
    assert pages[0].page_content == "First page"
    assert pages[1].page_content == ""
    assert pages[2].metadata["page_number"] == 3
    assert pages[0].metadata["source_filename"] == "course.pdf"


def test_loader_warns_for_pdf_without_text(tmp_path):
    path = tmp_path / "empty.pdf"
    pdf = fitz.open()
    pdf.new_page()
    pdf.save(path)
    pdf.close()

    with pytest.warns(UserWarning, match="No extractable text"):
        assert PDFLoader().load(path)[0].page_content == ""
