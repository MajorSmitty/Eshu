import os
from pathlib import Path

BASE_DATA_DIR = Path(os.getenv("DATA_DIR", "/app/data"))
DATABASE_PATH = Path(os.getenv("DATABASE_URL", "sqlite:////app/data/eshu.db").replace("sqlite:///", "", 1))
if str(DATABASE_PATH).startswith("/"):
    DATABASE_PATH = Path("/" + str(DATABASE_PATH).lstrip("/"))

SESSION_SECRET = os.getenv("SESSION_SECRET", "dev-secret-change-me")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
SKILLS_DIR = Path(os.getenv("SKILLS_DIR", str(BASE_DATA_DIR / "skills")))
EXPORTS_DIR = Path(os.getenv("EXPORTS_DIR", str(BASE_DATA_DIR / "exports")))
try:
    MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "250"))
except ValueError:
    MAX_UPLOAD_MB = 250
# Keep uploads configurable without allowing accidental multi-gigabyte request bodies.
MAX_UPLOAD_MB = max(10, min(MAX_UPLOAD_MB, 1024))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
MAX_REQUEST_BODY_BYTES = MAX_UPLOAD_BYTES + 16 * 1024 * 1024  # multipart and JSON metadata overhead

for p in (DATABASE_PATH.parent, SKILLS_DIR, EXPORTS_DIR):
    p.mkdir(parents=True, exist_ok=True)