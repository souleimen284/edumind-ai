"""SQLite checkpoint path helpers."""

from pathlib import Path


def checkpoint_path(chroma_directory: str | Path) -> Path:
    path = Path(chroma_directory)
    path.mkdir(parents=True, exist_ok=True)
    return path / "conversations.sqlite"
