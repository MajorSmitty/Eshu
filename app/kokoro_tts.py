"""Kokoro text-to-speech, running inside Eshu through kokoro-onnx."""
import asyncio
import gc
import hashlib
import io
import logging
import threading
import wave

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.auth import require_admin, require_user
from app.config import BASE_DATA_DIR
from app.db import get_conn

router = APIRouter(prefix="/api/tts", tags=["text-to-speech"])
log = logging.getLogger("eshu.kokoro")
MODEL_DIR = BASE_DATA_DIR / "kokoro"
RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
MODEL_FILES = {  # name: sha256
    "kokoro-v1.0.int8.onnx": "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}
_lock = threading.Lock()  # one download or generation at a time
_engine = None
_fetching = False
_fetch_error = ""
DOWNLOAD_BYTES = 120_000_000  # approximate, for the progress bar

KOKORO_VOICES = {
    "af_heart", "af_bella", "af_nicole", "af_sarah", "af_sky", "af_nova",
    "am_adam", "am_michael", "am_fenrir", "am_puck",
    "bf_emma", "bf_isabella", "bm_george", "bm_daniel",
}
DEFAULT_PREFERENCES = {"voice": "af_heart", "speed": 1.0, "auto_speak": False}


def init_tts_preferences() -> None:
    """Create shared per-Eshu-user TTS preferences and migrate old Discord voice choices."""
    with get_conn() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS tts_preferences (
            user_id INTEGER PRIMARY KEY,
            voice TEXT NOT NULL DEFAULT 'af_heart',
            speed REAL NOT NULL DEFAULT 1.0,
            auto_speak INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        # Keep a previously chosen Discord voice as the initial shared voice.
        try:
            conn.execute("""INSERT OR IGNORE INTO tts_preferences (user_id, voice, speed, auto_speak)
                SELECT user_id, COALESCE(NULLIF(tts_voice, ''), 'af_heart'), 1.0, 0 FROM discord_bots""")
        except Exception:
            # The Discord table is created by its own startup migration; the next startup can migrate it.
            pass


def get_tts_preferences(uid: int) -> dict:
    init_tts_preferences()
    with get_conn() as conn:
        row = conn.execute("SELECT voice, speed, auto_speak FROM tts_preferences WHERE user_id=?", (uid,)).fetchone()
    if not row:
        return dict(DEFAULT_PREFERENCES)
    voice = row["voice"] if row["voice"] in KOKORO_VOICES else DEFAULT_PREFERENCES["voice"]
    try:
        speed = min(1.25, max(0.75, float(row["speed"])))
    except (TypeError, ValueError):
        speed = 1.0
    return {"voice": voice, "speed": speed, "auto_speak": bool(row["auto_speak"])}


def save_tts_preferences(uid: int, *, voice: str | None = None, speed: float | None = None,
                         auto_speak: bool | None = None) -> dict:
    current = get_tts_preferences(uid)
    next_voice = current["voice"] if voice is None else voice
    next_speed = current["speed"] if speed is None else float(speed)
    next_auto = current["auto_speak"] if auto_speak is None else bool(auto_speak)
    if next_voice not in KOKORO_VOICES:
        raise ValueError("Choose a supported Kokoro voice.")
    if not 0.75 <= next_speed <= 1.25:
        raise ValueError("Speech speed must be between 0.75 and 1.25.")
    init_tts_preferences()
    with get_conn() as conn:
        conn.execute("""INSERT INTO tts_preferences (user_id, voice, speed, auto_speak, updated_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id) DO UPDATE SET voice=excluded.voice, speed=excluded.speed,
                auto_speak=excluded.auto_speak, updated_at=CURRENT_TIMESTAMP""",
            (uid, next_voice, next_speed, int(next_auto)))
    return {"voice": next_voice, "speed": next_speed, "auto_speak": next_auto}


class SynthesizePayload(BaseModel):
    text: str = Field(min_length=1, max_length=6000)
    voice: str = Field(default="af_heart", min_length=3, max_length=32)
    speed: float = Field(default=1.0, ge=0.75, le=1.25)


class PreferencesPayload(BaseModel):
    voice: str = Field(default="af_heart", min_length=3, max_length=32)
    speed: float = Field(default=1.0, ge=0.75, le=1.25)
    auto_speak: bool = False


@router.get("/preferences")
async def read_preferences(uid: int = Depends(require_user)):
    return get_tts_preferences(uid)


@router.post("/preferences")
async def update_preferences(payload: PreferencesPayload, uid: int = Depends(require_user)):
    try:
        return save_tts_preferences(uid, voice=payload.voice, speed=payload.speed, auto_speak=payload.auto_speak)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _download(name: str, digest: str) -> None:
    target = MODEL_DIR / name
    if target.exists():
        return
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    part = MODEL_DIR / (name + ".part")
    check = hashlib.sha256()
    try:
        with httpx.stream("GET", RELEASE + name, follow_redirects=True, timeout=60) as response:
            response.raise_for_status()
            with part.open("wb") as out:
                for chunk in response.iter_bytes(1 << 20):
                    check.update(chunk)
                    out.write(chunk)
        if check.hexdigest() != digest:
            raise RuntimeError("The voice download was damaged. Try again.")
        part.replace(target)
    except (httpx.HTTPError, OSError) as exc:
        raise RuntimeError("Voice files are unavailable. Connect to the internet and try again.") from exc
    finally:
        part.unlink(missing_ok=True)


def _generate(text: str, voice: str, speed: float) -> bytes:
    global _engine
    with _lock:
        if _engine is None:
            for name, digest in MODEL_FILES.items():
                _download(name, digest)
            from kokoro_onnx import Kokoro
            _engine = Kokoro(*(str(MODEL_DIR / name) for name in MODEL_FILES))
        samples, rate = _engine.create(text, voice=voice, speed=speed,
                                       lang="en-gb" if voice.startswith("b") else "en-us")
    pcm = (samples.clip(-1, 1) * 32767).astype("<i2")
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(pcm.tobytes())
    return output.getvalue()


def engine_status() -> dict:
    downloaded = all((MODEL_DIR / name).exists() for name in MODEL_FILES)
    size = 0
    for path in MODEL_DIR.glob("*") if MODEL_DIR.exists() else []:
        try:
            size += path.stat().st_size
        except OSError:
            pass
    return {"status": "online", "engine": "kokoro", "model": "Kokoro-82M",
            "downloaded": downloaded, "downloading": _fetching, "size_bytes": size,
            "percent": 100 if downloaded else min(99, size * 100 // DOWNLOAD_BYTES),
            "error": _fetch_error, "loaded_languages": ["en"] if _engine else []}


def _fetch_all() -> None:
    global _fetching, _fetch_error
    try:
        with _lock:
            for name, digest in MODEL_FILES.items():
                _download(name, digest)
    except RuntimeError as exc:
        _fetch_error = str(exc)
    finally:
        _fetching = False


async def synthesize_internal(text: str, voice: str = "af_heart", speed: float = 1.0) -> bytes:
    """Generate a WAV for the browser, Discord and briefings."""
    text = (text or "").strip()
    if not text:
        raise ValueError("Enter some text to speak.")
    if len(text) > 6000:
        raise ValueError("Text must be 6,000 characters or fewer.")
    if voice not in KOKORO_VOICES:
        raise ValueError("That Kokoro voice is not supported.")
    if not 0.75 <= float(speed) <= 1.25:
        raise ValueError("Speech speed must be between 0.75 and 1.25.")

    try:
        return await asyncio.to_thread(_generate, text, voice, float(speed))
    except RuntimeError:
        raise
    except Exception as exc:
        log.exception("Kokoro synthesis failed")
        raise RuntimeError(f"Kokoro could not generate speech ({type(exc).__name__}).") from exc


@router.get("/health")
async def health(_uid: int = Depends(require_user)):
    return engine_status()


@router.post("/download")
async def download_voice(_uid: int = Depends(require_user)):
    global _fetching, _fetch_error
    if not _fetching and not engine_status()["downloaded"]:
        _fetching, _fetch_error = True, ""
        threading.Thread(target=_fetch_all, daemon=True).start()
    return engine_status()


@router.delete("/files")
async def remove_voice(_admin_id: int = Depends(require_admin)):
    global _engine
    if not _lock.acquire(blocking=False):
        raise HTTPException(409, "The voice is in use. Try again in a moment.")
    try:
        _engine = None
        gc.collect()  # lets Windows release the voice file
        for name in MODEL_FILES:
            (MODEL_DIR / name).unlink(missing_ok=True)
    except OSError as exc:
        raise HTTPException(409, "Couldn't remove the files. Quit Eshu from the tray, reopen it and try again.") from exc
    finally:
        _lock.release()
    return engine_status()


@router.post("/synthesize")
async def synthesize(payload: SynthesizePayload, _uid: int = Depends(require_user)):
    try:
        audio = await synthesize_internal(payload.text, payload.voice, payload.speed)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        message = str(exc)
        status = 503 if "unavailable" in message.lower() else 504 if "timed out" in message.lower() else 502
        raise HTTPException(status_code=status, detail=message) from exc

    return Response(
        content=audio,
        media_type="audio/wav",
        headers={
            "Content-Disposition": 'inline; filename="eshu-kokoro.wav"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
