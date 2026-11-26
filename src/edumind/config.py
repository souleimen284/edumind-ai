"""Central configuration for Milestone 1."""

from dataclasses import dataclass, replace
from pathlib import Path
import os

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def anchored(path: Path) -> Path:
    """Resolve a relative data path against the project folder, not the current directory.

    Starting the server from another folder would otherwise silently open (and create) an empty index
    there. When the package is not running from a source checkout, relative paths keep their old meaning.
    """
    path = Path(path)
    if path.is_absolute() or not (PROJECT_ROOT / "pyproject.toml").exists():
        return path
    return PROJECT_ROOT / path


def load_dotenv(path: Path | None = None) -> None:
    """Tiny .env reader: KEY=VALUE lines, never overrides variables already set in the environment.

    Skipped when EDUMIND_NO_DOTENV is set (tests). The file is gitignored; secrets are never logged.
    """
    if os.environ.get("EDUMIND_NO_DOTENV"):
        return
    path = path or PROJECT_ROOT / ".env"
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip("\"'")
        if key and value and key not in os.environ:
            os.environ[key] = value


DEFAULT_MODELS = {"groq": "openai/gpt-oss-120b", "gemini": "gemini-3.5-flash"}


def _env(*names: str, default: str = "") -> str:
    for name in names:
        value = os.getenv(name)
        if value:
            return value
    return default


@dataclass(frozen=True)
class Settings:
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    chunk_size: int = 700
    chunk_overlap: int = 100
    chroma_persist_directory: Path = Path("data/chroma_db")
    default_top_k: int = 5
    rrf_constant: int = 60
    upload_directory: Path = Path("data/uploads")
    max_upload_mb: int = 100
    llm_provider: str = "groq"
    llm_model: str = "openai/gpt-oss-120b"
    reranker_enabled: bool = False
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    sample_data_directory: Path = Path("data/sample_courses")
    quiz_database_path: Path = Path("data/chroma_db/learning.sqlite")
    passing_threshold: float = 0.6
    mastery_decay: float = 0.7
    mastery_prior_questions: float = 2.0
    mastery_min_questions: int = 3
    flag_min_questions: int = 5
    trend_threshold: float = 15.0
    low_quiz_percentage: float = 50.0
    math_cache_directory: Path = Path("data/math_cache")
    math_output_directory: Path = Path("data/math")
    math_vision_model: str = ""  # empty = use llm_model
    math_vision_max_pages: int = 5
    bm25_tokenizer: str = "default"  # "math" = opt-in math-aware BM25 tokens

    @classmethod
    def from_environment(cls) -> "Settings":
        load_dotenv()
        llm_provider = _env("EDUMIND_LLM_PROVIDER", "LLM_PROVIDER", default=cls.llm_provider).strip().lower()
        settings = cls(
            embedding_model=os.getenv("EDUMIND_EMBEDDING_MODEL", cls.embedding_model),
            chunk_size=int(os.getenv("EDUMIND_CHUNK_SIZE", cls.chunk_size)),
            chunk_overlap=int(os.getenv("EDUMIND_CHUNK_OVERLAP", cls.chunk_overlap)),
            chroma_persist_directory=Path(
                os.getenv("EDUMIND_CHROMA_DIR", str(cls.chroma_persist_directory))
            ),
            default_top_k=int(os.getenv("EDUMIND_TOP_K", cls.default_top_k)),
            rrf_constant=int(os.getenv("EDUMIND_RRF_CONSTANT", cls.rrf_constant)),
            upload_directory=Path(os.getenv("EDUMIND_UPLOAD_DIR", str(cls.upload_directory))),
            max_upload_mb=int(os.getenv("EDUMIND_MAX_UPLOAD_MB", cls.max_upload_mb)),
            llm_provider=llm_provider,
            llm_model=_env("EDUMIND_LLM_MODEL", "LLM_MODEL", default=DEFAULT_MODELS.get(llm_provider, cls.llm_model)),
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
            mastery_decay=float(os.getenv("EDUMIND_MASTERY_DECAY", str(cls.mastery_decay))),
            mastery_prior_questions=float(
                os.getenv("EDUMIND_MASTERY_PRIOR_QUESTIONS", str(cls.mastery_prior_questions))
            ),
            mastery_min_questions=int(
                os.getenv("EDUMIND_MASTERY_MIN_QUESTIONS", str(cls.mastery_min_questions))
            ),
            flag_min_questions=int(
                os.getenv("EDUMIND_FLAG_MIN_QUESTIONS", str(cls.flag_min_questions))
            ),
            trend_threshold=float(os.getenv("EDUMIND_TREND_THRESHOLD", str(cls.trend_threshold))),
            low_quiz_percentage=float(
                os.getenv("EDUMIND_LOW_QUIZ_PERCENTAGE", str(cls.low_quiz_percentage))
            ),
            math_cache_directory=Path(
                os.getenv("EDUMIND_MATH_CACHE_DIR", str(cls.math_cache_directory))
            ),
            math_output_directory=Path(
                os.getenv("EDUMIND_MATH_OUTPUT_DIR", str(cls.math_output_directory))
            ),
            math_vision_model=os.getenv("EDUMIND_MATH_VISION_MODEL", cls.math_vision_model),
            math_vision_max_pages=int(
                os.getenv("EDUMIND_MATH_VISION_MAX_PAGES", str(cls.math_vision_max_pages))
            ),
            bm25_tokenizer=os.getenv("EDUMIND_BM25_TOKENIZER", cls.bm25_tokenizer).lower(),
        )
        return replace(
            settings,
            chroma_persist_directory=anchored(settings.chroma_persist_directory),
            sample_data_directory=anchored(settings.sample_data_directory),
            quiz_database_path=anchored(settings.quiz_database_path),
            upload_directory=anchored(settings.upload_directory),
            math_cache_directory=anchored(settings.math_cache_directory),
            math_output_directory=anchored(settings.math_output_directory),
        )
