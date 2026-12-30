import hashlib
import os
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone
import bcrypt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from app.db import get_conn

COOKIE_NAME = "eshu_session"
LOCAL = ("127.0.0.1", "::1", "localhost", "testclient")
router = APIRouter(prefix="/api/auth", tags=["sessions"])

def hash_password(password: str) -> str:
    if not password:
        raise ValueError("Password must not be empty")
    pw_bytes = password.encode("utf-8")[:72]
    return bcrypt.hashpw(pw_bytes, bcrypt.gensalt()).decode("utf-8")

def verify_password(password: str, password_hash: str) -> bool:
    if not password or not password_hash:
        return False
    pw_bytes = password.encode("utf-8")[:72]
    try:
        return bcrypt.checkpw(pw_bytes, password_hash.encode("utf-8"))
    except ValueError:
        return False

def init_sessions() -> None:
    with get_conn() as c:
        have = {r[1] for r in c.execute("PRAGMA table_info(sessions)")}
        for column in ("created_at", "last_seen", "source", "agent"):
            if column not in have:
                c.execute(f"ALTER TABLE sessions ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
        if "device_id" not in have:  # 0 for a sign-in with a password
            c.execute("ALTER TABLE sessions ADD COLUMN device_id INTEGER NOT NULL DEFAULT 0")
        # Devices that signed in with a link code. app/link.py looks after them; only a hash of each key is kept.
        # AUTOINCREMENT, so the number of an unlinked device is never given to a new one.
        c.execute("""CREATE TABLE IF NOT EXISTS linked_devices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name TEXT NOT NULL, kind TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL, last_seen TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '')""")


def source_of(request: Request) -> str:
    """Where a request came from. The secure address passes on the device's Tailscale address;
    the plain IP forward doesn't, but it still shows in the Host header."""
    host = request.client.host if request.client else ""
    if host and host not in LOCAL:
        return f"from {host}"
    name = request.url.hostname or ""
    return "on this computer" if name in (*LOCAL, "testserver", "") else "through remote access"


def create_session(user_id: int, response: Response, request: Request | None = None, remember: bool = False,
                   device_id: int = 0) -> str:
    _last_noted.pop(user_id, None)  # note the first request of a new sign-in
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(days=30 if remember else 14)).isoformat()
    with get_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now.isoformat(),))
        conn.execute(
            "INSERT INTO sessions (token, user_id, expires_at, created_at, last_seen, source, agent, device_id) VALUES (?,?,?,?,?,?,?,?)",
            (token, user_id, expires_at, now.isoformat(), now.isoformat(), source_of(request) if request else "",
             (request.headers.get("user-agent", "") if request else "")[:300], device_id),
        )
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        # Set COOKIE_SECURE=true when Eshu is served over HTTPS.
        secure=os.getenv("COOKIE_SECURE", "").lower() == "true" or bool(request and request.url.scheme == "https"),
        # Without an age the browser forgets the sign-in when it closes.
        max_age=30 * 86400 if remember else None,
        path="/",
    )
    return token

_last_noted: dict[int, float] = {}
_session_noted: dict[str, float] = {}

def _seen(user_id: int) -> None:
    """Notes when someone was last active, at most once every few minutes."""
    if time.monotonic() - _last_noted.get(user_id, -1e9) < 300:
        return
    _last_noted[user_id] = time.monotonic()
    try:
        with get_conn() as conn:
            conn.execute("INSERT OR REPLACE INTO user_activity(user_id,last_seen) VALUES(?,CURRENT_TIMESTAMP)", (user_id,))
    except sqlite3.Error:
        pass

def require_user(eshu_session: str | None = Cookie(default=None)) -> int:
    if not eshu_session:
        raise HTTPException(status_code=401, detail="Not authenticated")
    now = datetime.now(timezone.utc).isoformat()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT user_id FROM sessions WHERE token = ? AND expires_at > ?",
            (eshu_session, now),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="Session expired")
    _seen(row["user_id"])
    if time.monotonic() - _session_noted.get(eshu_session, -1e9) >= 300:
        _session_noted[eshu_session] = time.monotonic()
        try:
            with get_conn() as conn:
                conn.execute("UPDATE sessions SET last_seen=? WHERE token=?", (now, eshu_session))
        except sqlite3.Error:
            pass
    return row["user_id"]

def require_admin(user_id: int = Depends(require_user)) -> int:
    with get_conn() as conn:
        row = conn.execute("SELECT role FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row or row["role"] != "admin":
        raise HTTPException(status_code=403, detail="Admin privileges required")
    return user_id

def device_name(agent: str) -> str:
    """'Safari on iPhone' from a browser's user agent."""
    system = next((name for mark, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                   ("Windows", "Windows"), ("Macintosh", "Mac"), ("Linux", "Linux")) if mark in agent), "")
    browser = next((name for mark, name in (("Edg", "Edge"), ("Firefox", "Firefox"), ("FxiOS", "Firefox"),
                    ("CriOS", "Chrome"), ("Chrome", "Chrome"), ("Safari", "Safari")) if mark in agent), "")
    if system and browser:
        return f"{browser} on {system}"
    # A home-screen icon on iOS leaves the browser name out.
    return system or browser or "Unknown device"


def _public_id(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()[:16]  # the token itself never leaves the server


@router.get("/sessions")
def sessions(uid: int = Depends(require_user), eshu_session: str | None = Cookie(default=None)):
    with get_conn() as c:
        rows = c.execute("SELECT s.token, s.created_at, s.last_seen, s.source, s.agent, d.name AS linked FROM sessions s "
                         "LEFT JOIN linked_devices d ON d.id=s.device_id WHERE s.user_id=? AND s.expires_at > ?", (uid, datetime.now(timezone.utc).isoformat())).fetchall()
    found = [{"id": _public_id(r["token"]), "device": r["linked"] or device_name(r["agent"]), "linked": bool(r["linked"]), "source": r["source"],
              "created_at": r["created_at"], "last_seen": r["last_seen"], "current": r["token"] == eshu_session}
             for r in rows]
    return sorted(found, key=lambda s: (s["current"], s["last_seen"]), reverse=True)


@router.delete("/sessions/{session_id}")
def end_session(session_id: str, uid: int = Depends(require_user), eshu_session: str | None = Cookie(default=None)):
    """Signs out one other device, or every other one with 'others'. A linked device is unlinked too, or it
    would sign itself back in."""
    from app.link import revoke
    with get_conn() as c:
        rows = c.execute("SELECT token, device_id FROM sessions WHERE user_id=?", (uid,)).fetchall()
        ended = [r for r in rows if r["token"] != eshu_session
                 and session_id in ("others", _public_id(r["token"]))]
        c.executemany("DELETE FROM sessions WHERE token=?", [(r["token"],) for r in ended])
        if session_id == "others":
            revoke(c, uid, keep_token=eshu_session or "")
        for number in {r["device_id"] for r in ended} - {0}:
            revoke(c, uid, number, keep_token=eshu_session or "")
    if not ended and session_id != "others":
        raise HTTPException(404, "That sign-in has already ended.")
    return {"ok": True, "ended": len(ended)}
