"""Data paths do not depend on the folder the server is started from."""

from pathlib import Path

from edumind import config
from edumind.config import PROJECT_ROOT, Settings, anchored


def test_default_paths_are_resolved_against_the_project_folder_from_any_cwd(tmp_path, monkeypatch):
    for name in ("EDUMIND_CHROMA_DIR", "EDUMIND_QUIZ_DATABASE", "EDUMIND_SAMPLE_DATA_DIR",
                 "EDUMIND_MATH_CACHE_DIR", "EDUMIND_MATH_OUTPUT_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)  # e.g. a server started from C:\Users\USER
    settings = Settings.from_environment()
    assert settings.chroma_persist_directory == PROJECT_ROOT / "data/chroma_db"
    assert settings.quiz_database_path == PROJECT_ROOT / "data/chroma_db/learning.sqlite"
    assert settings.math_output_directory == PROJECT_ROOT / "data/math"
    assert not (tmp_path / "data").exists()


def test_absolute_paths_from_the_environment_are_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("EDUMIND_CHROMA_DIR", str(tmp_path / "index"))
    assert Settings.from_environment().chroma_persist_directory == tmp_path / "index"


def test_relative_paths_keep_cwd_meaning_outside_a_source_checkout(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)  # no pyproject.toml here
    assert anchored(Path("data/chroma_db")) == Path("data/chroma_db")
