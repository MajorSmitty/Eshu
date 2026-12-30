"""Version, credits and updates from the project's GitHub Releases."""
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException

from pydantic import BaseModel

from app.auth import require_admin, require_user, verify_password
from app.config import BASE_DATA_DIR
from app.db import get_conn
from app.security import failed, succeeded, throttled

VERSION = "7.0.0"  # raise this before building each release
REPO = "MajorSmitty/Eshu"  # where releases are published
ASSET = "Eshu-Windows.zip"  # the file attached to each release, made by release.ps1
DISCORD = "https://discord.com/invite/FGsf2wtXQ4"
FEEDBACK = "https://forms.gle/qJqc83KR9XG9rEA89"
CREATOR = "Major Smitty (Kevin L. Smith)"
PROGRAM = ("Eshu.exe", "_internal")  # everything an update replaces; other files are left alone

router = APIRouter(prefix="/api/about")
restart = None  # set by desktop.py: closes Eshu so the new files can be put in place
# Only the desktop window is told this, so a phone or another computer can't uninstall Eshu.
DESKTOP_KEY = secrets.token_urlsafe(32)
_state = {"state": "idle", "percent": 0, "error": ""}
_lock = threading.Lock()


def updates_dir() -> Path:
    return Path(BASE_DATA_DIR) / "updates"


def install_dir() -> Path | None:
    """Where the running program lives, when it is the built Windows app."""
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return None


def _writable(folder: Path) -> bool:
    try:
        probe = folder / ".eshu-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def numbers(version: str) -> tuple[int, ...]:
    found = re.match(r"\s*v?(\d+(?:\.\d+)*)", version or "")
    parts = [int(n) for n in found[1].split(".")] if found else []
    while parts and parts[-1] == 0:
        parts.pop()  # 6.0 and 6.0.0 are the same version
    return tuple(parts)


def latest_release() -> dict | None:
    """The newest published release, or None when nothing has been published."""
    if not REPO:
        raise HTTPException(400, "Updates aren't set up in this copy of Eshu yet.")
    try:
        response = httpx.get(f"https://api.github.com/repos/{REPO}/releases/latest", timeout=15,
                             headers={"Accept": "application/vnd.github+json", "User-Agent": "Eshu"})
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "Couldn't reach GitHub. Check the internet connection and try again.")


def release_for(version: str) -> dict | None:
    """The published release with this version number, for a Portal that follows its main computer."""
    try:
        response = httpx.get(f"https://api.github.com/repos/{REPO}/releases", params={"per_page": 50}, timeout=15,
                             headers={"Accept": "application/vnd.github+json", "User-Agent": "Eshu"})
        response.raise_for_status()
        return next((r for r in response.json() if not r.get("draft") and numbers(str(r.get("tag_name"))) == numbers(version)), None)
    except (httpx.HTTPError, ValueError):
        raise RuntimeError("Couldn't reach GitHub. Check the internet connection and try again.")


def describe(release: dict | None) -> dict:
    if not release:
        return {"latest": VERSION, "newer": False, "notes": "", "page": "", "size": 0, "downloadable": False}
    asset = next((a for a in release.get("assets", []) if a.get("name") == ASSET), None)
    tag = str(release.get("tag_name") or "")
    return {"latest": tag.lstrip("v"), "newer": numbers(tag) > numbers(VERSION), "notes": str(release.get("body") or "")[:8000],
            "page": str(release.get("html_url") or ""), "size": (asset or {}).get("size", 0),
            "downloadable": bool(asset and str(asset.get("digest") or "").startswith("sha256:"))}


def fetch(asset: dict, target: Path) -> None:
    """Download the release file and make sure it is exactly what GitHub lists."""
    digest, size, got = hashlib.sha256(), int(asset.get("size") or 0), 0
    try:
        with httpx.stream("GET", asset["browser_download_url"], follow_redirects=True, timeout=httpx.Timeout(15, read=60),
                          headers={"User-Agent": "Eshu"}) as response:
            response.raise_for_status()
            with target.open("wb") as out:
                for chunk in response.iter_bytes(1024 * 256):
                    out.write(chunk)
                    digest.update(chunk)
                    got += len(chunk)
                    _state["percent"] = min(99, got * 100 // size) if size else 0
    except httpx.HTTPError:
        raise RuntimeError("The download stopped. Check the internet connection and try again.")
    if got != size or "sha256:" + digest.hexdigest() != asset.get("digest"):
        raise RuntimeError("The download doesn't match the release, so it wasn't installed.")


def unpack(archive: Path, folder: Path) -> Path:
    shutil.rmtree(folder, ignore_errors=True)
    try:
        with zipfile.ZipFile(archive) as z:
            z.extractall(folder)  # zipfile drops drive letters and ".." from names
    except (zipfile.BadZipFile, OSError) as error:
        raise RuntimeError(f"The update couldn't be unpacked ({type(error).__name__}). Check the free disk space.")
    if not all((folder / name).exists() for name in PROGRAM):
        raise RuntimeError("That release doesn't contain the Eshu program, so it wasn't installed.")
    return folder


# Runs after Eshu has closed. The old program is moved aside first and put back if anything fails.
APPLY = r"""param([int]$ProcessId, [string]$New, [string]$Target, [string]$Result, [string]$Old)
$ErrorActionPreference = "Stop"
$names = "Eshu.exe", "_internal"
function Report($ok, $message) { @{ ok = $ok; message = $message } | ConvertTo-Json | Set-Content -LiteralPath $Result -Encoding UTF8 }
try {
  Wait-Process -Id $ProcessId -Timeout 90 -ErrorAction SilentlyContinue
  if (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue) { throw "Eshu did not close." }
  if (Test-Path -LiteralPath $Old) { Remove-Item -LiteralPath $Old -Recurse -Force }
  New-Item -ItemType Directory -Force -Path $Old | Out-Null
  try {
    foreach ($name in $names) {
      $path = Join-Path $Target $name
      for ($try = 1; ; $try++) {
        try { Move-Item -LiteralPath $path -Destination $Old; break }
        catch { if ($try -ge 20) { throw }; Start-Sleep -Seconds 1 }
      }
    }
    foreach ($name in $names) { Copy-Item -LiteralPath (Join-Path $New $name) -Destination $Target -Recurse }
  } catch {
    foreach ($name in $names) {
      $saved = Join-Path $Old $name
      if (Test-Path -LiteralPath $saved) {
        $path = Join-Path $Target $name
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
        Move-Item -LiteralPath $saved -Destination $Target
      }
    }
    throw
  }
  Report $true "Eshu was updated."
} catch {
  Report $false "The update couldn't be installed, so the previous version was kept. $($_.Exception.Message)"
}
$exe = Join-Path $Target "Eshu.exe"
if (Test-Path -LiteralPath $exe) { Start-Process -FilePath $exe -WorkingDirectory $Target }
"""


def start_helper(new: Path, target: Path) -> None:
    folder = updates_dir()
    script = folder / "apply.ps1"
    script.write_text(APPLY, encoding="utf-8-sig")
    # The restarted program must not think it is part of this running copy.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    if sys.platform == "win32":  # or the helper would load, and lock, files from the folder being replaced
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", str(script),
                      "-ProcessId", str(os.getpid()), "-New", str(new), "-Target", str(target),
                      "-Result", str(folder / "result.json"), "-Old", str(folder / "previous")],
                     env=env, cwd=str(folder), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _install(asset: dict, target: Path, backup: bool = True) -> None:
    from app.backup import snapshot
    folder = updates_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        archive = folder / ASSET
        _state.update(state="downloading", percent=0)
        fetch(asset, archive)
        _state.update(state="installing", percent=99)
        new = unpack(archive, folder / "new")
        archive.unlink(missing_ok=True)
        if backup:
            snapshot(prune=False)  # a copy of the data from just before the new version touches it
        (folder / "result.json").unlink(missing_ok=True)
        start_helper(new, target)
        _state.update(state="restarting", percent=100)
        threading.Timer(2, restart).start()  # long enough for the page to show it
    except Exception as error:
        logging.exception("Update failed")
        _state.update(state="failed", error=str(error) if isinstance(error, RuntimeError) else "The update failed. Nothing was changed.")
    finally:
        _lock.release()


def _last_result() -> dict | None:
    path = updates_dir() / "result.json"
    try:
        if time.time() - path.stat().st_mtime > 24 * 3600:  # old news
            return None
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


@router.get("")
def about(uid: int = Depends(require_user)):
    with get_conn() as c:
        row = c.execute("SELECT role FROM users WHERE id=?", (uid,)).fetchone()
    admin = bool(row) and row["role"] == "admin"
    target = install_dir()
    return {"version": VERSION, "creator": CREATOR, "discord": DISCORD, "feedback": FEEDBACK,
            "releases": f"https://github.com/{REPO}/releases" if REPO else "",
            "auto_check": watch_settings()["enabled"], "can_install": admin and bool(target) and restart is not None and _writable(target),
            "installed_app": bool(target), "admin": admin,
            "progress": dict(_state) if admin else None, "last": _last_result() if admin else None}


@router.post("/check")
def check(admin: int = Depends(require_admin)):
    return describe(latest_release())


@router.post("/install")
def install(admin: int = Depends(require_admin)):
    target = install_dir()
    if not target or restart is None or not _writable(target):
        raise HTTPException(400, "This copy of Eshu can't update itself. Download the new version instead.")
    release = latest_release()
    info = describe(release)
    if not info["newer"] or not info["downloadable"]:
        raise HTTPException(400, "There is no newer version that can be installed.")
    if not _lock.acquire(blocking=False):
        raise HTTPException(409, "An update is already running.")
    _state.update(state="downloading", percent=0, error="")
    asset = next(a for a in release["assets"] if a.get("name") == ASSET)
    threading.Thread(target=_install, args=(asset, target), daemon=True).start()
    return {"ok": True}


# Runs from the temp folder after Eshu has closed.
REMOVE = r"""param([int]$ProcessId, [string]$Target, [string]$Data, [int]$DeleteData)
$ErrorActionPreference = "Stop"
function Tell($message) { try { (New-Object -ComObject WScript.Shell).Popup($message, 0, "Eshu", 64) | Out-Null } catch {} }
function Remove($path) {
  for ($try = 1; (Test-Path -LiteralPath $path); $try++) {
    try { Remove-Item -LiteralPath $path -Recurse -Force }
    catch { if ($try -ge 20) { throw }; Start-Sleep -Seconds 1 }
  }
}
try {
  Wait-Process -Id $ProcessId -Timeout 90 -ErrorAction SilentlyContinue
  if (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue) { throw "Eshu did not close." }
  $setup = Get-ChildItem -LiteralPath $Target -Filter "unins*.exe" | Sort-Object Name | Select-Object -Last 1
  if ($setup) {
    # Installed with Eshu-Setup.exe: its uninstaller also removes the shortcuts and the Windows apps entry.
    Start-Process -FilePath $setup.FullName -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -Wait
    if (Test-Path -LiteralPath (Join-Path $Target "Eshu.exe")) { throw "The uninstaller did not finish." }
  } else {
    # An unzipped copy may share its folder with other things, so only Eshu's own files go.
    Remove (Join-Path $Target "Eshu.exe")
    Remove (Join-Path $Target "_internal")
    try {
      $key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
      $start = (Get-ItemProperty -Path $key -Name "Eshu" -ErrorAction Stop).Eshu
      if ($start -like "*$Target\*") { Remove-ItemProperty -Path $key -Name "Eshu" }
    } catch {}
    if (-not (Get-ChildItem -LiteralPath $Target -Force)) { Remove $Target }
  }
  Remove (Join-Path $Data "updates")
  if ($DeleteData -and (Test-Path -LiteralPath (Join-Path $Data "eshu.db"))) { Remove $Data }
  if ($DeleteData) { Tell "Eshu and its data were removed." } else { Tell "Eshu was removed. Your data is still in $Data" }
} catch {
  Tell "Eshu couldn't be completely removed. $($_.Exception.Message)"
}
"""


def start_remover(target: Path, delete_data: bool) -> None:
    folder = Path(tempfile.mkdtemp(prefix="eshu-uninstall-"))  # outside everything being deleted
    script = folder / "remove.ps1"
    script.write_text(REMOVE, encoding="utf-8-sig")
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", str(script),
                      "-ProcessId", str(os.getpid()), "-Target", str(target), "-Data", str(BASE_DATA_DIR),
                      "-DeleteData", str(int(delete_data))],
                     cwd=str(folder), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def forget_secrets() -> None:
    """What Eshu keeps outside its data folder: backups elsewhere, and entries in Windows Credential Manager."""
    from app import discord_token
    from app.backup import delete_all_backups
    delete_all_backups()
    with get_conn() as c:
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='discord_bots'").fetchone():
            for (user_id,) in c.execute("SELECT user_id FROM discord_bots").fetchall():
                discord_token.forget(user_id)
    try:
        import keyring
        keyring.delete_password("Eshu", "login")
    except Exception:
        pass  # nothing was saved


class Uninstall(BaseModel):
    password: str
    confirm: str
    delete_data: bool = False


@router.post("/uninstall")
def uninstall(body: Uninstall, admin: int = Depends(require_admin), x_eshu_desktop: str = Header("")):
    target = install_dir()
    if not secrets.compare_digest(x_eshu_desktop.encode(), DESKTOP_KEY.encode()):
        raise HTTPException(403, "Uninstall from the Eshu window on the computer where it's installed.")
    if not target or restart is None:
        raise HTTPException(400, "Only the built Eshu app can uninstall itself.")
    key = ("uninstall", str(admin))
    if throttled(key):
        raise HTTPException(429, "Too many attempts. Wait 5 minutes and try again.")
    with get_conn() as c:
        row = c.execute("SELECT password_hash FROM users WHERE id=?", (admin,)).fetchone()
    if not verify_password(body.password, row["password_hash"]):
        failed(key)
        raise HTTPException(403, "Wrong password")
    succeeded(key)
    if body.confirm != "UNINSTALL":
        raise HTTPException(400, "Type UNINSTALL to confirm")
    if not _lock.acquire(blocking=False):
        raise HTTPException(409, "An update is being installed. Try again after it finishes.")
    try:
        try:
            from app.phone_access import disable
            disable(admin)  # or Tailscale would keep forwarding to a program that's gone
        except Exception:
            logging.info("Remote access was not switched off", exc_info=True)
        if body.delete_data:
            forget_secrets()
        start_remover(target, body.delete_data)
    except Exception:
        _lock.release()
        logging.exception("Uninstall failed")
        raise HTTPException(500, "The uninstall couldn't be started.")
    threading.Timer(2, restart).start()
    return {"ok": True}


# ---- telling admins about a new version ----
FIRST_CHECK, BETWEEN_CHECKS = 120, 24 * 3600  # the wait at start gives the Discord bot time to connect


def _watch_file() -> Path:
    return BASE_DATA_DIR / "update_watch.json"


def watch_settings() -> dict:
    try:
        saved = json.loads(_watch_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    return {"enabled": bool(saved.get("enabled", True)), "notified": str(saved.get("notified", ""))}


def _save_watch(**changes) -> None:
    _watch_file().write_text(json.dumps({**watch_settings(), **changes}), encoding="utf-8")


def check_and_tell() -> str:
    """Notifies every admin once about each new version. Returns the version announced, if any."""
    settings = watch_settings()
    if not settings["enabled"] or not REPO or not install_dir():
        return ""
    found = describe(latest_release())
    if not found["newer"] or found["latest"] == settings["notified"]:
        return ""
    from app.notifications import create_notification
    with get_conn() as c:
        admins = [r["id"] for r in c.execute("SELECT id FROM users WHERE role='admin'")]
    for admin in admins:
        create_notification(admin, "update_available", f"Eshu {found['latest']} is available",
                            "Open Settings → About to update.", "/?settings=about")
    _save_watch(notified=found["latest"])
    return found["latest"]


def start_watch() -> None:
    def run():
        time.sleep(FIRST_CHECK)
        while True:
            try:
                check_and_tell()
            except Exception:  # offline is normal; try again tomorrow
                logging.info("Couldn't check for updates", exc_info=True)
            time.sleep(BETWEEN_CHECKS)
    threading.Thread(target=run, daemon=True).start()


class Watch(BaseModel):
    enabled: bool


@router.post("/watch")
def set_watch(body: Watch, admin: int = Depends(require_admin)):
    _save_watch(enabled=body.enabled)
    return {"ok": True}
