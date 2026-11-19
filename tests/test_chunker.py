from langchain_core.documents import Document
import pytest

from edumind.ingestion.chunker import DocumentChunker, approximate_token_count


def test_chunker_preserves_metadata_and_adds_chunk_metadata():
    document = Document(
        page_content=" ".join(f"word{i}" for i in range(30)),
        metadata={"source_filename": "notes.pdf", "page_number": 4},
    )
    chunks = DocumentChunker(chunk_size=10, chunk_overlap=2).split_documents([document], "math")

    assert len(chunks) > 1
    assert all(chunk.metadata["course_id"] == "math" for chunk in chunks)
    assert all(chunk.metadata["page_number"] == 4 for chunk in chunks)
    assert [chunk.metadata["chunk_index"] for chunk in chunks] == list(range(len(chunks)))
    assert all(approximate_token_count(chunk.page_content) <= 10 for chunk in chunks)


def test_invalid_chunk_configuration_is_rejected():
    with pytest.raises(ValueError):
        DocumentChunker(chunk_size=2, chunk_overlap=2)
