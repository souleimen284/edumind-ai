import os

# A developer's local .env must never change test behaviour.
os.environ.setdefault("EDUMIND_NO_DOTENV", "1")
