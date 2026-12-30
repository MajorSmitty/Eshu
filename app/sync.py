"""Keeps open windows up to date: what changed on another device, and whether Eshu can still be reached."""
import hashlib
import logging

from fastapi import APIRouter, Depends

from app.about import VERSION
from app.auth import require_user
from app.db import get_conn

router = APIRouter(prefix="/api/sync", tags=["sync"])
PATHS = ("/api/sync", "/api/link/alerts")  # asked for all day long, so they stay out of the log and the statistics


@router.get("")
def sync(chat: int = 0, uid: int = Depends(require_user)):
    """stamp changes with the list of chats and projects. last is the open chat's newest message, or None if it's gone."""
    digest = hashlib.sha256()
    with get_conn() as c:
        for table, columns in (("chats", "id, title, project_id, mode, archived"), ("projects", "id, name, archived, default_model")):
            for row in c.execute(f"SELECT {columns} FROM {table} WHERE user_id=? ORDER BY id", (uid,)):
                digest.update(repr(tuple(row)).encode())
        last = None
        if chat and c.execute("SELECT 1 FROM chats WHERE id=? AND user_id=?", (chat, uid)).fetchone():
            last = c.execute("SELECT COALESCE(MAX(id), 0) FROM messages WHERE chat_id=?", (chat,)).fetchone()[0]
    return {"stamp": digest.hexdigest()[:16], "last": last, "version": VERSION}


class _Quiet(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        path = str(record.args[2]) if isinstance(record.args, tuple) and len(record.args) > 2 else ""
        return path.split("?")[0] not in PATHS


def quiet_log() -> None:
    log = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, _Quiet) for f in log.filters):
        log.addFilter(_Quiet())
