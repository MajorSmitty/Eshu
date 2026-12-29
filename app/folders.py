"""Projects linked to a folder on this PC. Eshu reads the files where they are; nothing is uploaded."""
import logging
import os
import re
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.auth import require_admin
from app.db import get_conn
from app.features import own

router = APIRouter(prefix="/api/projects", tags=["project-folders"])
TEXT = {".txt", ".md", ".rst", ".csv", ".json", ".xml", ".yml", ".yaml", ".toml", ".ini", ".html", ".htm", ".css",
        ".scss", ".js", ".jsx", ".ts", ".tsx", ".vue", ".svelte", ".py", ".go", ".rs", ".java", ".kt", ".c", ".h",
        ".cpp", ".cs", ".php", ".rb", ".swift", ".sql", ".sh", ".ps1", ".bat"}
DOCS = {".pdf", ".docx"}
MAX_FILES, MAX_DOC = 2000, 20_000_000
_lock = threading.Lock()
_scanned: dict[int, float] = {}


def init_folders() -> None:
    with get_conn() as c:
        if "folder" not in {r[1] for r in c.execute("PRAGMA table_info(projects)")}:
            c.execute("ALTER TABLE projects ADD COLUMN folder TEXT")
        _tables(c)


def _tables(c) -> None:
    c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS folder_index USING "
              "fts5(body, project_id UNINDEXED, path UNINDEXED, tokenize='porter unicode61')")
    c.execute("CREATE TABLE IF NOT EXISTS folder_files (project_id INTEGER, path TEXT, stamp TEXT, "
              "PRIMARY KEY (project_id, path))")


def _files(root: Path) -> dict[str, tuple[Path, str]]:
    """Readable files under the folder, skipping secrets, dependencies and links that lead outside it."""
    from app.copilot import MAX_FILE, SKIP_DIRS, secret
    found = {}
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith("."))
        for name in sorted(names):
            path = Path(folder) / name
            kind = path.suffix.lower()
            if kind not in TEXT | DOCS or secret(path) or name.startswith("~$"):
                continue
            try:
                info = path.stat()
                if info.st_size > (MAX_DOC if kind in DOCS else MAX_FILE) or not path.resolve().is_relative_to(root):
                    continue
            except OSError:
                continue
            found[path.relative_to(root).as_posix()] = (path, f"{info.st_mtime_ns}:{info.st_size}")
            if len(found) >= MAX_FILES:
                return found
    return found


def _read(path: Path) -> str:
    kind = path.suffix.lower()
    if kind == ".pdf":  # text only: reading scanned pages with a model is too slow to do unasked
        from pypdf import PdfReader
        return "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)[:4_000_000]
    if kind == ".docx":
        from app.library import _extract_docx
        return _extract_docx(path.read_bytes())
    data = path.read_bytes()
    return "" if b"\x00" in data[:4096] else data.decode("utf-8-sig", errors="replace")


def sync(project_id: int, root: Path) -> None:
    """Index new and changed files and forget deleted ones."""
    from app.brain import _passages
    with _lock:
        files = _files(root)
        with get_conn() as c:
            _tables(c)
            known = dict(c.execute("SELECT path, stamp FROM folder_files WHERE project_id=?", (project_id,)).fetchall())
        stale = [p for p, stamp in known.items() if p not in files or files[p][1] != stamp]
        new = [(p, f, stamp) for p, (f, stamp) in files.items() if known.get(p) != stamp]
        for start in range(0, max(len(stale), 1), 200):
            with get_conn() as c:
                for p in stale[start:start + 200]:
                    c.execute("DELETE FROM folder_index WHERE project_id=? AND path=?", (project_id, p))
                    c.execute("DELETE FROM folder_files WHERE project_id=? AND path=?", (project_id, p))
        for name, path, stamp in new:
            try:
                text = _read(path)
            except Exception:  # a damaged or locked file is skipped, not fatal
                logging.warning("Could not read %s", name)
                text = ""
            with get_conn() as c:
                c.executemany("INSERT INTO folder_index (body, project_id, path) VALUES (?,?,?)",
                              [(part, project_id, name) for part in _passages(text)])
                c.execute("INSERT OR REPLACE INTO folder_files VALUES (?,?,?)", (project_id, name, stamp))
        _scanned[project_id] = time.monotonic()


def refresh(project_id: int, root: Path, wait: float = 0) -> None:
    """Rescan in the background, at most every 30 seconds."""
    if time.monotonic() - _scanned.get(project_id, -999) < 30:
        return
    _scanned[project_id] = time.monotonic()

    def work():
        try:
            sync(project_id, root)
        except Exception:
            logging.exception("Folder scan failed")

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(wait)


def search(user_id: int, project_id: int, question: str, limit: int = 40) -> list[dict]:
    """Passages from a project's folder. Only for the admin who owns the project."""
    from app.brain import STOP
    with get_conn() as c:
        row = c.execute("SELECT p.folder FROM projects p JOIN users u ON u.id=p.user_id "
                        "WHERE p.id=? AND p.user_id=? AND u.role='admin'", (project_id, user_id)).fetchone()
    if not row or not row[0] or not Path(row[0]).is_dir():
        return []
    with get_conn() as c:
        indexed = c.execute("SELECT 1 FROM folder_files WHERE project_id=? LIMIT 1", (project_id,)).fetchone()
    refresh(project_id, Path(row[0]), wait=0 if indexed else 3)  # a chat shouldn't stall on a rescan
    words = [w for w in dict.fromkeys(re.findall(r"\w{2,}", question[:4000].lower())) if w not in STOP][:24]
    if not words:
        return []
    with get_conn() as c:
        rows = c.execute("SELECT path, body FROM folder_index WHERE folder_index MATCH ? AND project_id=? "
                         "ORDER BY bm25(folder_index) LIMIT ?",
                         (" OR ".join(f'"{w}"' for w in words), project_id, limit)).fetchall()
    return [{"path": r[0], "content": r[1]} for r in rows]


def forget(project_id: int | None = None) -> None:
    """Drop the index for one project, or for every project that no longer has a folder."""
    with get_conn() as c:
        _tables(c)
        for table in ("folder_index", "folder_files"):
            if project_id is None:
                c.execute(f"DELETE FROM {table} WHERE project_id NOT IN (SELECT id FROM projects WHERE folder IS NOT NULL)")
            else:
                c.execute(f"DELETE FROM {table} WHERE project_id=?", (project_id,))


class Folder(BaseModel):
    path: str = ""


def _status(project_id: int, folder: str | None) -> dict:
    with get_conn() as c:
        _tables(c)
        count = c.execute("SELECT COUNT(*) FROM folder_files WHERE project_id=?", (project_id,)).fetchone()[0]
    return {"folder": folder or "", "files": count, "scanning": _lock.locked(),
            "missing": bool(folder) and not Path(folder).is_dir()}


@router.get("/{pid}/folder")
def read_folder(pid: int, uid: int = Depends(require_admin)):
    with get_conn() as c:
        own(c, "projects", pid, uid)
        folder = c.execute("SELECT folder FROM projects WHERE id=?", (pid,)).fetchone()[0]
    if folder and Path(folder).is_dir():
        refresh(pid, Path(folder))
    return _status(pid, folder)


@router.post("/{pid}/folder")
def link_folder(pid: int, body: Folder, uid: int = Depends(require_admin)):
    from app.copilot import check_root
    with get_conn() as c:
        own(c, "projects", pid, uid)
    root = check_root(body.path) if body.path.strip() else None
    with get_conn() as c:
        c.execute("UPDATE projects SET folder=? WHERE id=?", (str(root) if root else None, pid))
    forget(pid)
    _scanned.pop(pid, None)
    if root:
        refresh(pid, root, wait=5)
    return _status(pid, str(root) if root else None)
