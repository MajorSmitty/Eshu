"""Local speech-to-text transcription for microphone dictation."""
import io
import logging
from functools import lru_cache

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.auth import require_user
from app.config import BASE_DATA_DIR, MAX_UPLOAD_BYTES
from app.features import read_upload

router = APIRouter(prefix="/api")


@lru_cache
def model():
    from faster_whisper import WhisperModel
    # Downloads once, then works offline. Audio never leaves this machine.
    return WhisperModel("base", device="cpu", compute_type="int8", download_root=str(BASE_DATA_DIR / "whisper"))


@router.post("/transcribe")
def transcribe(file: UploadFile = File(...), uid: int = Depends(require_user)):
    data = read_upload(file, min(MAX_UPLOAD_BYTES, 50 * 1024 * 1024))
    try:
        speech = model()
    except Exception as exc:
        logging.exception("Speech model could not load")
        raise HTTPException(503, f"Speech model could not load ({type(exc).__name__}). The first use needs internet.")
    try:
        segments, _ = speech.transcribe(io.BytesIO(data))
        return {"text": " ".join(s.text.strip() for s in segments)}
    except Exception as exc:
        logging.exception("Transcription failed")
        raise HTTPException(400, f"Could not transcribe that recording ({type(exc).__name__})")
