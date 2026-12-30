"""Link: lets another device use this Eshu without typing a password. LINK.md describes the protocol.

A signed-in person makes a short code here. The other device trades it, once, for a key of its own.
Each key belongs to one device and one account, and can be taken back from Settings -> Link."""
import asyncio
import hashlib
import secrets
import socket
import threading
import time
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app import alerts
from app.about import VERSION
from app.auth import LOCAL, create_session, device_name, require_user, source_of
from app.backup import log as audit_log
from app.db import get_conn
from app.security import failed, succeeded, throttled

PROTOCOL = 1  # raise only when older Portal or Pocket apps could no longer connect
LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I to misread
CODE_SECONDS, TICKET_SECONDS = 600, 60
ALERT_SECONDS = 20  # how long a request for pop-ups waits for one
router = APIRouter(prefix="/api/link", tags=["link"])

# Kept in memory only, so closing Eshu cancels them.
_codes: dict[int, tuple[str, float]] = {}  # account -> (code, when it ends)
_tickets: dict[str, tuple[int, float]] = {}  # ticket -> (device, when it ends)
_lock = threading.Lock()


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def plain(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())


def tidy(name: str) -> str:
    return " ".join("".join(ch for ch in name if ch.isprintable()).split())[:60]


def _code_active(user_id: int) -> bool:
    with _lock:
        return user_id in _codes and _codes[user_id][1] > time.monotonic()


def _claim(code: str) -> int | None:
    """The account a code belongs to. A code works once."""
    with _lock:
        for user_id, (wanted, ends) in list(_codes.items()):
            if ends <= time.monotonic():
                del _codes[user_id]
            elif secrets.compare_digest(wanted, code):
                del _codes[user_id]
                return user_id
    return None


def revoke(c, user_id: int, device_id: int | None = None, keep_token: str = "") -> int:
    """Takes back one device's key, or all of an account's, except the device using keep_token."""
    row = c.execute("SELECT device_id FROM sessions WHERE token=?", (keep_token,)).fetchone() if keep_token else None
    keep = row["device_id"] if row else 0
    gone = [r["id"] for r in c.execute("SELECT id FROM linked_devices WHERE user_id=?", (user_id,))
            if r["id"] != keep and device_id in (None, r["id"])]
    for number in gone:
        c.execute("DELETE FROM sessions WHERE device_id=?", (number,))
        c.execute("DELETE FROM linked_devices WHERE id=?", (number,))
    if device_id is None:
        with _lock:
            _codes.pop(user_id, None)
    return len(gone)


def _sign_in(device_id: int, user_id: int, request: Request, response: Response) -> None:
    """A fresh sign-in for a device, replacing its last one."""
    with get_conn() as c:
        c.execute("DELETE FROM sessions WHERE device_id=?", (device_id,))
        c.execute("UPDATE linked_devices SET last_seen=?, source=? WHERE id=?", (_now(), source_of(request), device_id))
    create_session(user_id, response, request, remember=True, device_id=device_id)


def linked_device(authorization: str = Header("")) -> dict:
    """The device whose key came with the request, as 'Authorization: Bearer <key>'."""
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() == "bearer" and token:
        with get_conn() as c:
            row = c.execute("SELECT d.id, d.user_id, d.name, u.username FROM linked_devices d "
                            "JOIN users u ON u.id=d.user_id WHERE d.token_hash=?", (_hash(token.strip()),)).fetchone()
        if row:
            return dict(row)
    raise HTTPException(401, "This device isn't linked any more.")


@router.get("/hello")
def hello():
    """Lets a device check that it found an Eshu it can link to. Needs no sign-in, so it says very little."""
    return {"app": "eshu", "link": PROTOCOL}


def _address(request: Request) -> str:
    """Where other devices can reach this Eshu, or nothing when remote access is off."""
    if (request.url.hostname or "") not in (*LOCAL, "testserver", ""):
        return f"{request.url.scheme}://{request.url.netloc}"  # whoever is asking already got here this way
    from app.phone_access import status_data
    try:
        found = status_data()
    except Exception:
        return ""
    if found["secure"]["enabled"] and found["secure"]["url"]:
        return found["secure"]["url"]
    return found["url"] or "" if found["enabled"] else ""


def _devices(user_id: int, token: str) -> list[dict]:
    with get_conn() as c:
        # A linked browser has no key, only its sign-in, so it is gone when that ends.
        c.execute("DELETE FROM linked_devices WHERE kind='browser' AND id NOT IN "
                  "(SELECT device_id FROM sessions WHERE expires_at > ?)", (_now(),))
        rows = c.execute(
            "SELECT d.id, d.name, d.kind, d.created_at, d.source, MAX(d.last_seen, COALESCE(MAX(s.last_seen), '')) AS last_seen, "
            "COALESCE(MAX(s.token=?), 0) AS current FROM linked_devices d LEFT JOIN sessions s ON s.device_id=d.id "
            "WHERE d.user_id=? GROUP BY d.id ORDER BY last_seen DESC", (token, user_id)).fetchall()
    return [{**dict(r), "current": bool(r["current"])} for r in rows]


@router.get("")
def status(request: Request, uid: int = Depends(require_user), eshu_session: str = Cookie("")):
    return {"address": _address(request), "devices": _devices(uid, eshu_session), "waiting": _code_active(uid), "version": VERSION}


@router.post("/code")
def make_code(uid: int = Depends(require_user)):
    """A new code, which cancels this account's earlier one."""
    code = "".join(secrets.choice(LETTERS) for _ in range(8))
    with _lock:
        _codes[uid] = (code, time.monotonic() + CODE_SECONDS)
    return {"code": f"{code[:4]}-{code[4:]}", "seconds": CODE_SECONDS}


@router.delete("/code")
def cancel_code(uid: int = Depends(require_user)):
    with _lock:
        _codes.pop(uid, None)
    return {"ok": True}


class Pair(BaseModel):
    code: str = Field(max_length=32)
    name: str = Field("", max_length=200)
    kind: Literal["portal", "pocket", "browser"]


@router.post("/pair")
def pair(body: Pair, request: Request, response: Response):
    """Trades a code for a device key. A browser gets a sign-in instead, so no key is left in the page."""
    key = ("link", request.client.host if request.client else "")
    anywhere = ("link", "*")
    if throttled(key) or throttled(anywhere, 20):
        raise HTTPException(429, "Too many attempts. Wait 5 minutes and try again.")
    user_id = _claim(plain(body.code))
    if user_id is None:
        failed(key)
        failed(anywhere)
        raise HTTPException(403, "That code is wrong or has expired. Make a new one in Settings, under Link.")
    succeeded(key)
    name = tidy(body.name) or device_name(request.headers.get("user-agent", ""))
    token = secrets.token_urlsafe(32)
    with get_conn() as c:
        user = c.execute("SELECT username FROM users WHERE id=?", (user_id,)).fetchone()
        if not user:
            raise HTTPException(403, "That account no longer exists.")
        device_id = c.execute(
            "INSERT INTO linked_devices (user_id, name, kind, token_hash, created_at, last_seen, source) VALUES (?,?,?,?,?,?,?)",
            (user_id, name, body.kind, _hash(token), _now(), _now(), source_of(request))).lastrowid
        audit_log(c, user_id, "linked the device", name)
    if body.kind == "browser":
        _sign_in(device_id, user_id, request, response)
    try:
        from app.notifications import create_notification
        create_notification(user_id, "device_linked", f"{name} was linked to your account",
                            "If this wasn't you, unlink it in Settings → Link and change your password.", "/?settings=link")
    except Exception:  # the device is linked either way
        import logging
        logging.exception("No notification for a linked device")
    return {"device_id": device_id, "name": name, "username": user["username"], "host": socket.gethostname(),
            "version": VERSION, "link": PROTOCOL, **({} if body.kind == "browser" else {"token": token})}


class Session(BaseModel):
    window: bool = False


@router.post("/session")
def session(body: Session, request: Request, response: Response, device: dict = Depends(linked_device)):
    """Signs a linked device in. An app that shows Eshu in a web view asks for a ticket to open there."""
    if not body.window:
        _sign_in(device["id"], device["user_id"], request, response)
        return {"username": device["username"], "version": VERSION}
    ticket, now = secrets.token_urlsafe(32), time.monotonic()
    with _lock:
        for old in [t for t, (_, ends) in _tickets.items() if ends <= now]:
            del _tickets[old]
        _tickets[ticket] = (device["id"], now + TICKET_SECONDS)
    return {"username": device["username"], "version": VERSION, "ticket": ticket}


class Ticket(BaseModel):
    ticket: str = Field(max_length=100)


@router.post("/enter")
def enter(body: Ticket, request: Request, response: Response):
    """The web view's side of a ticket. Works once."""
    with _lock:
        device_id, ends = _tickets.pop(body.ticket, (0, 0.0))
    with get_conn() as c:  # looked up again, in case it was unlinked in between
        row = c.execute("SELECT user_id FROM linked_devices WHERE id=?", (device_id,)).fetchone()
    if not row or ends <= time.monotonic():
        raise HTTPException(403, "That sign-in has expired.")
    _sign_in(device_id, row["user_id"], request, response)
    return {"ok": True}


def has_portal(user_id: int) -> bool:
    with get_conn() as c:
        return bool(c.execute("SELECT 1 FROM linked_devices WHERE user_id=? AND kind='portal'", (user_id,)).fetchone())


@router.get("/alerts")
async def next_alerts(boot: str = "", after: int = 0, device: dict = Depends(linked_device), authorization: str = Header("")):
    """Pop-ups for this device's account. Answers when there is one, or after a while with none."""
    until = time.monotonic() + ALERT_SECONDS
    found = alerts.since(device["user_id"], boot, after)
    while boot and not found["alerts"] and time.monotonic() < until and not alerts.closing:
        await asyncio.sleep(1)
        found = alerts.since(device["user_id"], boot, after)
    if found["alerts"]:
        await asyncio.to_thread(linked_device, authorization)  # it may have been unlinked during the wait
    return {**found, "version": VERSION}


@router.delete("/self")
def leave(device: dict = Depends(linked_device)):
    """A device unlinking itself."""
    with get_conn() as c:
        revoke(c, device["user_id"], device["id"])
        audit_log(c, device["user_id"], "unlinked the device", device["name"])
    return {"ok": True}


def _own(c, user_id: int, device_id: int) -> str:
    row = c.execute("SELECT name FROM linked_devices WHERE id=? AND user_id=?", (device_id, user_id)).fetchone()
    if not row:
        raise HTTPException(404, "That device is already unlinked.")
    return row["name"]


class Name(BaseModel):
    name: str = Field(max_length=200)


@router.post("/devices/{device_id}/rename")
def rename(device_id: int, body: Name, uid: int = Depends(require_user)):
    name = tidy(body.name)
    if not name:
        raise HTTPException(400, "Enter a name")
    with get_conn() as c:
        _own(c, uid, device_id)
        c.execute("UPDATE linked_devices SET name=? WHERE id=?", (name, device_id))
    return {"ok": True}


@router.delete("/devices/{device_id}")
def unlink(device_id: int, uid: int = Depends(require_user)):
    with get_conn() as c:
        name = _own(c, uid, device_id)
        revoke(c, uid, device_id)
        audit_log(c, uid, "unlinked the device", name)
    return {"ok": True}
