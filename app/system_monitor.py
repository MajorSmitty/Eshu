"""System Center for the desktop app: what works, how the PC is coping, and where files are."""
import asyncio
import ctypes
import logging
import os
import platform
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException

from app import automations, reference, sandbox
from app.auth import require_admin
from app.backup import all_backups
from app.config import BASE_DATA_DIR, DATABASE_PATH, OLLAMA_BASE_URL
from app.db import get_conn
from app.hardware import limits
from app.kokoro_tts import engine_status
from app.phone_access import status_data as phone_status

router = APIRouter(prefix="/api/system", tags=["system-monitor"])
_STARTED_AT = time.monotonic()
LOG_FILE = BASE_DATA_DIR / "eshu.log"


def _cpu_times() -> tuple[int, int]:
    """(busy, total) processor time since the computer started."""
    if sys.platform == "win32":
        idle, kernel, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        total = kernel.value + user.value  # kernel time includes idle
        return total - idle.value, total
    values = [int(x) for x in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
    return sum(values) - values[3] - values[4], sum(values)


def _cpu_percent() -> float | None:
    try:
        busy, total = _cpu_times()
        time.sleep(0.4)
        busy2, total2 = _cpu_times()
        return round((busy2 - busy) * 100 / (total2 - total), 1) if total2 > total else None
    except (OSError, ValueError, IndexError):
        return None


def _memory() -> tuple[int, int, int | None]:
    """(total, used, used by Eshu) in bytes."""
    if sys.platform == "win32":
        from ctypes import wintypes

        class System(ctypes.Structure):
            _fields_ = [("length", wintypes.DWORD), ("load", wintypes.DWORD)] + [
                (n, ctypes.c_ulonglong) for n in ("total", "free", "tp", "fp", "tv", "fv", "ext")]

        class Process(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
                (n, ctypes.c_size_t) for n in ("peak", "working", "a", "b", "c", "d", "e", "f")]

        system = System()
        system.length = ctypes.sizeof(system)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(system))
        kernel, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Process), wintypes.DWORD]
        process = Process()
        process.cb = ctypes.sizeof(process)
        ok = psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(process), process.cb)
        return system.total, system.total - system.free, process.working if ok else None
    info = {k: int(v.split()[0]) * 1024 for k, v in (x.split(":", 1) for x in Path("/proc/meminfo").read_text().splitlines())}
    return info["MemTotal"], info["MemTotal"] - info["MemAvailable"], None


def _size(path: Path) -> int:
    total = 0
    for folder, _dirs, names in os.walk(path):
        for name in names:
            try:
                total += os.path.getsize(os.path.join(folder, name))
            except OSError:
                pass
    return total


def _host() -> dict:
    cpu = _cpu_percent()
    total, used, eshu = _memory()
    disk = shutil.disk_usage(BASE_DATA_DIR)
    return {
        "system": f"{platform.system()} {platform.release()}", "cpu_count": os.cpu_count(), "cpu_percent": cpu,
        "memory": {"total": total, "used": used, "used_percent": round(used * 100 / total, 1), "eshu": eshu},
        "disk": {"total": disk.total, "free": disk.free, "used_percent": round((disk.total - disk.free) * 100 / disk.total, 1)},
        "uptime_seconds": round(time.monotonic() - _STARTED_AT), **limits(),
    }


async def _ollama() -> dict:
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=1.5)) as client:
            response = await client.get(OLLAMA_BASE_URL + "/api/tags")
            response.raise_for_status()
            names = [m.get("name") for m in response.json().get("models", [])]
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return {"name": "Ollama", "state": "problem", "detail": "Not running. Open Ollama, then refresh."}
    if not names:
        return {"name": "Ollama", "state": "problem", "detail": "Running, but no models are installed."}
    return {"name": "Ollama", "state": "ok", "detail": f"{len(names)} models: {', '.join(names[:8])}"}


def _parts() -> list[dict]:
    def part(name, ok, good, bad, state="problem"):
        return {"name": name, "state": "ok" if ok else state, "detail": good if ok else bad}

    voice = engine_status()
    try:
        phone = phone_status()
    except Exception:
        phone = {}
    worker = automations._worker_task
    return [
        part("Voice", voice["downloaded"], "Kokoro voice files are ready.",
             "Downloads about 120 MB the first time you use speech.", "off"),
        part("Coding reference", reference.pages(),
             f"{reference.pages():,} sections from MDN, Python, TypeScript and PostgreSQL documentation.",
             "Missing. Rebuild or reinstall Eshu."),
        part("Python sandbox", sandbox.WASM.exists(), "Ready.", "Missing. Reinstall Eshu."),
        part("Audio converter (FFmpeg)", shutil.which("ffmpeg"), "Ready for Discord audio.", "Missing. Reinstall Eshu."),
        part("Remote access", phone.get("enabled"), f"On at {phone.get('url')}",
             "Off. Turn it on in Settings, Remote Access.", "off"),
        part("Automations", worker is not None and not worker.done(), "Scheduler is running.",
             "Scheduler stopped. Quit Eshu from the tray and reopen it."),
    ]


def _storage() -> dict:
    try:
        with get_conn() as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            counts = {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                      for t in ("users", "chats", "messages", "projects") if t in tables}
        healthy = True
    except Exception:
        counts, healthy = {}, False
    database = sum(p.stat().st_size for p in (DATABASE_PATH, Path(f"{DATABASE_PATH}-wal")) if p.exists())
    return {"folder": str(BASE_DATA_DIR), "database_ok": healthy, "counts": counts, "sizes": {
        "Chats and settings": database, "Backups": sum(p.stat().st_size for p in all_backups().values()) + _size(BASE_DATA_DIR / "copilot_backups"),
        "Voice files": _size(BASE_DATA_DIR / "kokoro"), "Everything": _size(BASE_DATA_DIR)}}


def _failures() -> list[dict]:
    try:
        with get_conn() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT id, error, created_at, finished_at FROM automation_runs WHERE status='failed' ORDER BY id DESC LIMIT 5")]
    except Exception:
        return []


async def watch_services(every: int = 60) -> None:
    """Tells the admin when Ollama stops, without anyone having to open System Center."""
    from app.notifications import report_service_state
    misses = 0
    while True:
        await asyncio.sleep(every)
        try:
            up = (await _ollama())["state"] == "ok"
            misses = 0 if up else misses + 1
            if up or misses >= 2:  # one missed check is usually just a restart
                with get_conn() as c:
                    admins = [r[0] for r in c.execute("SELECT id FROM users WHERE role='admin'")]
                for admin_id in admins:
                    report_service_state(admin_id, "Ollama", "online" if up else "offline")
        except Exception:
            logging.getLogger("eshu.monitor").exception("Service check failed")


@router.get("/overview")
async def overview(admin_id: int = Depends(require_admin)):
    ollama, parts, host, storage = await asyncio.gather(
        _ollama(), asyncio.to_thread(_parts), asyncio.to_thread(_host), asyncio.to_thread(_storage))
    try:
        from app.analytics import record_system_sample
        record_system_sample({"memory": host["memory"], "disk": host["disk"],
                              "load_average": [host["cpu_percent"]] if host["cpu_percent"] is not None else []})
    except Exception:
        pass
    return {"generated_at": datetime.now(timezone.utc).isoformat(), "host": host,
            "parts": [ollama, *parts], "storage": storage, "failures": _failures()}


@router.get("/log")
def log(_admin_id: int = Depends(require_admin)):
    if not LOG_FILE.exists():
        return {"text": "No log file yet."}
    with LOG_FILE.open("rb") as handle:
        handle.seek(max(0, LOG_FILE.stat().st_size - 20_000))
        text = handle.read().decode("utf-8", "replace")
    # Hide anything that looks like a token before it gets copied into a bug report
    return {"text": re.sub(r"[A-Za-z0-9_\-]{24,}(\.[A-Za-z0-9_\-]{5,})*", "[hidden]", text)}


@router.post("/open-data")
def open_data(_admin_id: int = Depends(require_admin)):
    if sys.platform != "win32":
        raise HTTPException(400, "This only works on the Windows computer running Eshu.")
    os.startfile(BASE_DATA_DIR)
    return {"ok": True}
