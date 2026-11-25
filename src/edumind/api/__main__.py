import uvicorn

from edumind.config import Settings

from .app import create_app

settings = Settings.from_environment()
index = settings.chroma_persist_directory
print(f"EduMind index: {index.resolve()}", flush=True)
if not (index / "chroma.sqlite3").exists():
    print(
        "WARNING: no index found there, so every course will look empty. Start the server from the "
        "repository folder or set EDUMIND_CHROMA_DIR to the folder that holds your index.",
        flush=True,
    )

uvicorn.run(create_app(settings), host="127.0.0.1", port=8000)
