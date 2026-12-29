import shutil
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from app import discord_token
from app.auth import require_admin, require_user, verify_password
from app.config import BASE_DATA_DIR, EXPORTS_DIR, SKILLS_DIR
from app.db import get_conn
from app.backup import delete_all_backups, log as audit_log
from app.features import own
from app.security import failed, succeeded, throttled

router = APIRouter(prefix="/api")

class Archive(BaseModel):
    archived: bool

@router.post("/chats/{chat_id}/archive")
def archive(chat_id: int, body: Archive, uid: int = Depends(require_user)):
    with get_conn() as c:
        own(c, "chats", chat_id, uid)
        c.execute("UPDATE chats SET archived=? WHERE id=?", (int(body.archived), chat_id))
    return {"ok": True}

@router.post("/wipe")
def wipe(uid: int = Depends(require_user)):
    """Erases this user's chat history, including archived and journal chats."""
    with get_conn() as c:
        c.execute("PRAGMA secure_delete = ON")
        c.execute("DELETE FROM messages WHERE chat_id IN (SELECT id FROM chats WHERE user_id=?)", (uid,))
        c.execute("DELETE FROM chats WHERE user_id=?", (uid,))
        c.execute("DELETE FROM pending WHERE user_id=?", (uid,))
    return {"ok": True}

class Nuke(BaseModel):
    password: str
    confirm: str
    delete_backups: bool = False

@router.post("/nuke")
def nuke(body: Nuke, admin: int = Depends(require_admin)):
    """Factory reset. Only this admin account and downloaded models survive."""
    key = ("nuke", str(admin))
    if throttled(key):
        raise HTTPException(429, "Too many attempts. Wait 5 minutes and try again.")
    with get_conn() as c:
        row = c.execute("SELECT password_hash FROM users WHERE id=?", (admin,)).fetchone()
    if not verify_password(body.password, row["password_hash"]):
        failed(key)
        raise HTTPException(403, "Wrong password")
    succeeded(key)
    if body.confirm != "NUKE":
        raise HTTPException(400, "Type NUKE to confirm")

    with get_conn() as c:
        c.execute("PRAGMA secure_delete = ON")
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='discord_bots'").fetchone():
            for (user_id,) in c.execute("SELECT user_id FROM discord_bots").fetchall():
                discord_token.forget(user_id)
        # Read the table list from the database so new features are covered too.
        tables = [r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        for table in tables:
            # The Brain's search index is dropped whole: emptying its internal tables would corrupt it
            if table not in ("users", "sessions", "audit") and not table.startswith(("brain_", "folder_")):
                c.execute(f'DELETE FROM "{table}"')
        c.execute("DROP TABLE IF EXISTS brain_index")
        c.execute("DROP TABLE IF EXISTS brain_indexed")
        c.execute("DROP TABLE IF EXISTS folder_index")
        c.execute("DROP TABLE IF EXISTS folder_files")
        c.execute("DELETE FROM sessions WHERE user_id != ?", (admin,))
        c.execute("DELETE FROM users WHERE id != ?", (admin,))
        audit_log(c, admin, "factory reset Eshu", "and deleted backups" if body.delete_backups else "and kept backups")
    if body.delete_backups:
        delete_all_backups()
    for folder in (EXPORTS_DIR, SKILLS_DIR):
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True, exist_ok=True)
    for log in BASE_DATA_DIR.glob("traces*.jsonl"):
        log.unlink(missing_ok=True)
    with get_conn() as c:
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return {"ok": True}
