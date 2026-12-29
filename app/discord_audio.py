"""Kokoro audio helpers for Discord attachments."""
import asyncio
import io
import logging
import shutil
import subprocess
import wave

from app.kokoro_tts import synthesize_internal

log = logging.getLogger("eshu.discord.audio")


def _wav_to_mp3(wav: bytes) -> bytes:
    """Convert PCM WAV to compact mono MP3 suitable for Discord's audio player."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg is missing. Reinstall Eshu.")
    result = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-i", "pipe:0", "-map_metadata", "-1", "-vn",
            "-codec:a", "libmp3lame", "-b:a", "96k", "-ar", "24000", "-ac", "1",
            "-f", "mp3", "pipe:1",
        ],
        input=wav,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=180,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace")[-500:]
        raise RuntimeError(f"FFmpeg could not encode the Kokoro audio: {detail}")
    mp3 = result.stdout
    if len(mp3) < 128 or not (mp3.startswith(b"ID3") or (len(mp3) > 2 and mp3[0] == 0xFF and (mp3[1] & 0xE0) == 0xE0)):
        raise RuntimeError("FFmpeg returned an invalid MP3 file.")
    return mp3


def _join(wavs: list[bytes], pause: float = 0.6) -> bytes:
    """The clips in order with a short silence between them."""
    output = io.BytesIO()
    with wave.open(output, "wb") as out:
        for index, data in enumerate(wavs):
            with wave.open(io.BytesIO(data)) as part:
                if not index:
                    out.setparams(part.getparams())
                else:
                    out.writeframes(bytes(int(part.getframerate() * pause) * part.getsampwidth() * part.getnchannels()))
                out.writeframes(part.readframes(part.getnframes()))
    return output.getvalue()


async def synthesize_discord_mp3(text: str | list[str], voice: str = "af_heart", speed: float = 1.0) -> bytes:
    """One piece of text, or several to be read with a pause between each."""
    wavs = [await synthesize_internal(part, voice, speed) for part in ([text] if isinstance(text, str) else text)]
    wav = wavs[0] if len(wavs) == 1 else await asyncio.to_thread(_join, wavs)
    mp3 = await asyncio.to_thread(_wav_to_mp3, wav)
    log.info("Prepared Discord Kokoro MP3: voice=%s bytes=%d", voice, len(mp3))
    return mp3
