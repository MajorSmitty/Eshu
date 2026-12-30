"""A one-time code that lets an admin who forgot their password back in."""
import secrets

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from app.about import DESKTOP_KEY
from app.auth import hash_password, require_admin, verify_password
from app.backup import log as audit_log
from app.db import get_conn
from app.link import revoke
from app.security import failed, succeeded, throttled

router = APIRouter(prefix="/api/recovery")
LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I to misread
WAIT = "Too many attempts. Wait 5 minutes and try again."


def plain(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())


def issue(conn, user_id: int) -> str:
    """Makes a new code, which replaces any earlier one. Only its hash is kept."""
    code = "".join(secrets.choice(LETTERS) for _ in range(16))
    conn.execute("UPDATE users SET recovery_hash=? WHERE id=?", (hash_password(code), user_id))
    return "-".join(code[i:i + 4] for i in range(0, 16, 4))


class Password(BaseModel):
    password: str


class Reset(BaseModel):
    username: str
    code: str = Field(max_length=64)
    new_password: str = Field(min_length=8, max_length=200)


@router.get("")
def status(admin: int = Depends(require_admin)):
    with get_conn() as c:
        row = c.execute("SELECT recovery_hash FROM users WHERE id=?", (admin,)).fetchone()
    return {"set": bool(row and row["recovery_hash"])}


@router.post("/code")
def new_code(body: Password, admin: int = Depends(require_admin)):
    key = ("recovery-code", str(admin))
    if throttled(key):
        raise HTTPException(429, WAIT)
    with get_conn() as c:
        row = c.execute("SELECT password_hash FROM users WHERE id=?", (admin,)).fetchone()
        if not verify_password(body.password, row["password_hash"]):
            failed(key)
            raise HTTPException(403, "Wrong password")
        succeeded(key)
        code = issue(c, admin)
        audit_log(c, admin, "made a new recovery code", "")
    return {"code": code}


@router.post("/reset")
def reset(body: Reset, x_eshu_desktop: str = Header("")):
    # Not signed in, so the request has to come from the Eshu window on this computer.
    if not secrets.compare_digest(x_eshu_desktop.encode(), DESKTOP_KEY.encode()):
        raise HTTPException(403, "Reset the password from the Eshu window on the computer where it's installed.")
    key = ("recovery-reset",)
    if throttled(key):
        raise HTTPException(429, WAIT)
    with get_conn() as c:
        row = c.execute("SELECT id, recovery_hash FROM users WHERE username=? AND role='admin'",
                        (body.username,)).fetchone()
        if not (row and row["recovery_hash"] and verify_password(plain(body.code), row["recovery_hash"])):
            failed(key)
            raise HTTPException(403, "That username and recovery code don't match.")
        succeeded(key)
        c.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(body.new_password), row["id"]))
        revoke(c, row["id"])
        c.execute("DELETE FROM sessions WHERE user_id=?", (row["id"],))
        code = issue(c, row["id"])  # the old code is used up
        audit_log(c, row["id"], "reset the password with the recovery code", "")
    return {"code": code}
