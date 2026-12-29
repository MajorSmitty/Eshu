"""Reads this computer's memory and graphics card to set safe model limits."""
import ctypes
import os
import shutil
import subprocess
import sys
from functools import lru_cache

GIB = 1024 ** 3


def _ram() -> int:
    if sys.platform == "win32":
        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (n, ctypes.c_ulonglong) for n in ("total", "avail", "tp", "ap", "tv", "av", "ext")]
        status = Status()
        status.length = ctypes.sizeof(status)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        return status.total
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")


def _vram() -> int:
    best = 0
    if shutil.which("nvidia-smi"):
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=10,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            best = max((int(x) * 1024 ** 2 for x in out.split()), default=0)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    if not best and sys.platform == "win32":  # AMD and Intel cards
        import winreg
        base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        for i in range(8):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{base}\\{i:04d}") as key:
                    best = max(best, int(winreg.QueryValueEx(key, "HardwareInformation.qwMemorySize")[0]))
            except (OSError, ValueError, TypeError):
                continue
    return best


@lru_cache(maxsize=1)
def limits() -> dict:
    ram, vram = _ram() / GIB, _vram() / GIB
    budget = vram if vram >= 4 else ram / 2  # no real graphics card: run on the processor
    context = 8192 if budget < 8 else 16384 if budget < 15 else 32768
    return {"ram_gb": round(ram, 1), "vram_gb": round(vram, 1), "model_budget_gb": round(budget, 1), "context": context}
