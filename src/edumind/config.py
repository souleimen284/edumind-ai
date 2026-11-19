"""Central configuration for Milestone 1."""

from dataclasses import dataclass
from pathlib import Path
import os


@dataclass(frozen=True)
class Settings:
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    chunk_size: int = 700
    chunk_overlap: int = 100
    chroma_persist_directory: Path = Path("data/chroma_db")
    default_top_k: int = 5
    rrf_constant: int = 60
    llm_provider: str = "gemini"
    llm_model: str = "gemini-3.5-flash"
    reranker_enabled: bool = False
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    sample_data_directory: Path = Path("data/sample_courses")
    quiz_database_path: Path = Path("data/chroma_db/learning.sqlite")
    passing_threshold: float = 0.6

    @classmethod
    def from_environment(cls) -> "Settings":
        return cls(
            embedding_model=os.getenv("EDUMIND_EMBEDDING_MODEL", cls.embedding_model),
            chunk_size=int(os.getenv("EDUMIND_CHUNK_SIZE", cls.chunk_size)),
            chunk_overlap=int(os.getenv("EDUMIND_CHUNK_OVERLAP", cls.chunk_overlap)),
            chroma_persist_directory=Path(
                os.getenv("EDUMIND_CHROMA_DIR", str(cls.chroma_persist_directory))
            ),
            default_top_k=int(os.getenv("EDUMIND_TOP_K", cls.default_top_k)),
            rrf_constant=int(os.getenv("EDUMIND_RRF_CONSTANT", cls.rrf_constant)),
            llm_provider=os.getenv("EDUMIND_LLM_PROVIDER", cls.llm_provider),
            llm_model=os.getenv("EDUMIND_LLM_MODEL", cls.llm_model),
            reranker_enabled=os.getenv("EDUMIND_RERANKER_ENABLED", "false").lower() == "true",
            reranker_model=os.getenv(
                "EDUMIND_RERANKER_MODEL", cls.reranker_model
            ),
            sample_data_directory=Path(
                os.getenv("EDUMIND_SAMPLE_DATA_DIR", str(cls.sample_data_directory))
            ),
            quiz_database_path=Path(
                os.getenv("EDUMIND_QUIZ_DATABASE", str(cls.quiz_database_path))
            ),
            passing_threshold=float(
                os.getenv("EDUMIND_PASSING_THRESHOLD", str(cls.passing_threshold))
            ),
        )
