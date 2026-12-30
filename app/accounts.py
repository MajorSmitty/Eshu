from fastapi import APIRouter, Cookie, Depends, HTTPException
from pydantic import BaseModel
from app import discord_token, discordbot
from app.auth import COOKIE_NAME, hash_password, require_admin
from app.db import get_conn
from app.backup import log, username
from app.link import revoke

router = APIRouter(prefix="/api/admin/users")

class Password(BaseModel):
    password: str

def exists(conn, user_id: int) -> None:
    if not conn.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone():
        raise HTTPException(404, "Account not found")

DATA_TABLES = ("repository_analysis_runs", "repository_files", "repositories", "chats", "projects", "skills", "notes", "documents", "facts", "events", "pending", "prompts", "pictures", "discord_bots", "todos", "tts_preferences", "knowledge_settings", "library_collections", "library_files", "automation_runs", "automations", "import_history", "user_model", "notifications", "event_settings")

def erase_data(c, user_id: int) -> None:
    """Everything a user has stored. The account and its sign-in are left alone."""
    c.execute("PRAGMA secure_delete = ON")
    discord_token.forget(user_id)
    c.execute("DELETE FROM messages WHERE chat_id IN (SELECT id FROM chats WHERE user_id=?)", (user_id,))
    # Discord conversations are keyed through owner_id rather than user_id.
    c.execute("DELETE FROM discord_messages WHERE conversation_id IN (SELECT id FROM discord_conversations WHERE owner_id=?)", (user_id,))
    c.execute("DELETE FROM discord_conversations WHERE owner_id=?", (user_id,))
    for table in DATA_TABLES:
        c.execute(f"DELETE FROM {table} WHERE user_id=?", (user_id,))

def refresh_search() -> None:
    from app.brain import safe_sync
    from app.folders import forget
    safe_sync()
    forget()

@router.post("/{user_id}/erase")
async def erase_user(user_id: int, admin: int = Depends(require_admin)):
    with get_conn() as c:
        exists(c, user_id)
    await discordbot.stop(user_id)
    with get_conn() as c:
        erase_data(c, user_id)
        log(c, admin, "erased the data of", username(c, user_id))
    refresh_search()
    return {"ok": True}

@router.get("")
def users(admin: int = Depends(require_admin)):
    with get_conn() as c:
        return [{**dict(r), "you": r["id"] == admin} for r in c.execute(
            "SELECT u.id, u.username, u.role, a.last_seen FROM users u LEFT JOIN user_activity a ON a.user_id=u.id ORDER BY u.id")]

class Role(BaseModel):
    role: str

@router.post("/{user_id}/role")
def set_role(user_id: int, body: Role, admin: int = Depends(require_admin)):
    # Admins can't change their own role, so there is always at least one.
    if user_id == admin:
        raise HTTPException(400, "You can't change your own role")
    if body.role not in ("user", "admin"):
        raise HTTPException(400, "Role must be user or admin")
    with get_conn() as c:
        exists(c, user_id)
        c.execute("UPDATE users SET role=? WHERE id=?", (body.role, user_id))
        log(c, admin, f"changed the role to {body.role} for the account", username(c, user_id))
    return {"ok": True}

@router.post("/{user_id}/signout")
def sign_out(user_id: int, admin: int = Depends(require_admin),
             eshu_session: str | None = Cookie(default=None, alias=COOKIE_NAME)):
    with get_conn() as c:
        exists(c, user_id)
        revoke(c, user_id, keep_token=eshu_session or "")
        c.execute("DELETE FROM sessions WHERE user_id=? AND token != ?", (user_id, eshu_session or ""))
        log(c, admin, "signed out all devices of the account", username(c, user_id))
    return {"ok": True}

@router.post("/{user_id}/password")
def set_password(user_id: int, body: Password, admin: int = Depends(require_admin),
                 eshu_session: str | None = Cookie(default=None, alias=COOKIE_NAME)):
    if user_id == admin:
        raise HTTPException(400, "Change your own password in Settings, under General")
    if len(body.password) < 8:
        raise HTTPException(400, "Use at least 8 characters")
    with get_conn() as c:
        exists(c, user_id)
        c.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(body.password), user_id))
        log(c, admin, "changed the password of", username(c, user_id))
        # Signs that account out everywhere.
        revoke(c, user_id, keep_token=eshu_session or "")
        c.execute("DELETE FROM sessions WHERE user_id=? AND token != ?", (user_id, eshu_session or ""))
    return {"ok": True}

@router.post("/{user_id}/delete")
async def delete_user(user_id: int, admin: int = Depends(require_admin)):
    # Blocking self-deletion also guarantees that one admin always remains.
    if user_id == admin:
        raise HTTPException(400, "You can't delete your own account")
    with get_conn() as c:
        exists(c, user_id)
    await discordbot.stop(user_id)
    with get_conn() as c:
        log(c, admin, "deleted the account", username(c, user_id))
        erase_data(c, user_id)
        revoke(c, user_id)
        c.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        c.execute("DELETE FROM users WHERE id=?", (user_id,))
    refresh_search()
    return {"ok": True}
