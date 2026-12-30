"""Per-user notifications: the bell inbox, Windows pop-ups and Discord messages."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app import alerts, pcnotify
from app.auth import require_user
from app.db import get_conn

router = APIRouter(prefix="/api/notifications", tags=["notifications"])
log = logging.getLogger("eshu.notifications")
CATEGORIES = {
    "automation_success": "Automation completed",
    "automation_failure": "Automation failed",
    "task_complete": "Long-running task completed",
    "approval_required": "Approval required",
    "reminder": "Calendar reminder",
    "service_failure": "Service failure",
    "backup_success": "Backup completed",
    "backup_failure": "Backup failed",
    "discord_disconnect": "Discord disconnected",
    "update_available": "New Eshu version",
    "device_linked": "New device linked",
}
ADMIN_ONLY = {"service_failure", "backup_success", "backup_failure", "update_available"}
QUIET = {"automation_success", "backup_success"}  # routine good news is off until asked for
CHANNELS = ("app", "windows", "discord")
KEEP_READ_DAYS, KEEP_DAYS, KEEP_COUNT = 30, 90, 200


def init_notifications() -> None:
    with get_conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            category TEXT NOT NULL,
            title TEXT NOT NULL,
            body TEXT NOT NULL DEFAULT '',
            target TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            read_at TEXT
        )""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, id DESC)")
        c.execute("""CREATE TABLE IF NOT EXISTS notification_service_state (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            service TEXT NOT NULL, status TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(user_id, service)
        )""")
        for (user_id,) in c.execute("SELECT DISTINCT user_id FROM notifications").fetchall():
            _prune(c, user_id)
        c.execute("""CREATE TABLE IF NOT EXISTS notification_preferences (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            preferences_json TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")


def _prune(c, user_id: int) -> None:
    """Old notifications go away by themselves."""
    c.execute("DELETE FROM notifications WHERE user_id=? AND ((read_at IS NOT NULL AND created_at < datetime('now', ?)) "
              "OR created_at < datetime('now', ?))", (user_id, f"-{KEEP_READ_DAYS} days", f"-{KEEP_DAYS} days"))
    c.execute("DELETE FROM notifications WHERE user_id=? AND id NOT IN "
              "(SELECT id FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT ?)", (user_id, user_id, KEEP_COUNT))


def _routes(user_id: int) -> dict[str, dict[str, bool]]:
    """Where each kind of notification goes for this user."""
    with get_conn() as c:
        row = c.execute("SELECT preferences_json FROM notification_preferences WHERE user_id=?", (user_id,)).fetchone()
    try:
        stored = json.loads(row[0]) if row else {}
    except (TypeError, ValueError):
        stored = {}
    saved = stored.get("routes") or {}
    try:  # Discord reminders that were switched off stay off
        with get_conn() as c:
            lead = c.execute("SELECT lead FROM discord_bots WHERE user_id=?", (user_id,)).fetchone()
    except Exception:
        lead = None
    routes = {}
    for key in CATEGORIES:
        # Settings saved by older versions had one switch per event and one per channel.
        on = bool(stored.get(key, key not in QUIET))
        old = {"app": on and bool(stored.get("in_app", True)), "windows": on,
               "discord": on and bool(stored.get("discord", True))}
        if key == "reminder" and lead and lead[0] is not None and lead[0] < 0:
            old["discord"] = False
        routes[key] = {channel: bool(saved.get(key, old).get(channel, old[channel])) for channel in CHANNELS}
    return routes


def _is_admin(user_id: int) -> bool:
    with get_conn() as c:
        row = c.execute("SELECT role FROM users WHERE id=?", (user_id,)).fetchone()
    return bool(row and row[0] == "admin")


def mark_all(user_id: int) -> int:
    """Marks everything read and returns how many that was."""
    with get_conn() as c:
        return c.execute("UPDATE notifications SET read_at=? WHERE user_id=? AND read_at IS NULL",
                         (datetime.now(timezone.utc).isoformat(), user_id)).rowcount


def create_notification(user_id: int, category: str, title: str, body: str = "", target: str = "") -> int | None:
    """Send an event wherever this user asked for it. Returns the inbox id, if it went to the inbox."""
    if category not in CATEGORIES:
        log.warning("Ignored unknown notification category: %s", category)
        return None
    route = _routes(user_id)[category]
    notification_id = None
    if route["app"]:
        with get_conn() as c:
            notification_id = int(c.execute(
                "INSERT INTO notifications(user_id,category,title,body,target) VALUES(?,?,?,?,?)",
                (user_id, category, title[:180], body[:1000], target[:300])).lastrowid)
            _prune(c, user_id)
    if route["windows"]:
        alerts.push(user_id, title, body or CATEGORIES[category])  # for this person's Portals
    # Pop-ups on this PC are for the admin only.
    if route["windows"] and pcnotify.show and _is_admin(user_id):
        try:
            pcnotify.show(title, body or CATEGORIES[category])
        except Exception:
            log.exception("Windows notification failed")
    if route["discord"]:
        _queue_discord_delivery(user_id, category, title, body)
    return notification_id


def _queue_discord_delivery(user_id: int, category: str, title: str, body: str) -> None:
    """Schedule a DM through this user's running Eshu Discord bot without blocking event producers."""
    try:
        from app import discordbot
        pair = discordbot.running.get(user_id)
        if not pair:
            log.info("Discord notification skipped for user %s: bot is not running", user_id)
            return
        client = pair[0]
        loop = getattr(client, "loop", None)
        if not loop or not loop.is_running():
            log.info("Discord notification skipped for user %s: bot event loop is unavailable", user_id)
            return
        label = CATEGORIES.get(category, category)
        message = f"**Eshu · {label}**\n{title[:180]}"
        if body:
            message += f"\n{body[:900]}"
        future = asyncio.run_coroutine_threadsafe(discordbot.send_owner_dm(user_id, message), loop)
        def completed(result):
            try:
                result.result()
                from app.analytics import record_discord_delivery
                record_discord_delivery(user_id, category, True)
            except Exception as exc:
                log.warning("Discord notification delivery failed for user %s (%s)", user_id, type(exc).__name__)
                try:
                    from app.analytics import record_discord_delivery
                    record_discord_delivery(user_id, category, False, type(exc).__name__)
                except Exception:
                    pass
        future.add_done_callback(completed)
    except Exception:
        log.exception("Could not queue Discord notification for user %s", user_id)


def report_service_state(user_id: int, service: str, status: str) -> None:
    """Notify only on an observed online-to-failed transition, avoiding polling alert storms."""
    with get_conn() as c:
        previous = c.execute("SELECT status FROM notification_service_state WHERE user_id=? AND service=?",
                              (user_id, service)).fetchone()
        c.execute("INSERT INTO notification_service_state(user_id,service,status,updated_at) VALUES(?,?,?,CURRENT_TIMESTAMP) "
                  "ON CONFLICT(user_id,service) DO UPDATE SET status=excluded.status,updated_at=CURRENT_TIMESTAMP",
                  (user_id, service, status))
    if previous and previous["status"] == "online" and status != "online":
        create_notification(user_id, "service_failure", f"{service} is unavailable",
                            f"Eshu detected that {service} is no longer responding.", "/?settings=system-center")


class Route(BaseModel):
    app: bool = True
    windows: bool = True
    discord: bool = True


class Preferences(BaseModel):
    routes: dict[str, Route]


@router.get("")
def list_notifications(limit: int = 30, uid: int = Depends(require_user)):
    limit = max(1, min(limit, 100))
    with get_conn() as c:
        items = [dict(r) for r in c.execute(
            "SELECT id,category,title,body,target,created_at,read_at FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT ?", (uid, limit))]
        unread = c.execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND read_at IS NULL", (uid,)).fetchone()[0]
    return {"items": items, "unread": unread}


@router.delete("")
def clear_all(uid: int = Depends(require_user)):
    with get_conn() as c:
        c.execute("DELETE FROM notifications WHERE user_id=?", (uid,))
    return {"ok": True}


@router.post("/read-all")
def mark_all_read(uid: int = Depends(require_user)):
    mark_all(uid)
    return {"ok": True}


@router.post("/{notification_id}/read")
def mark_read(notification_id: int, uid: int = Depends(require_user)):
    with get_conn() as c:
        cur = c.execute("UPDATE notifications SET read_at=? WHERE id=? AND user_id=? AND read_at IS NULL",
                        (datetime.now(timezone.utc).isoformat(), notification_id, uid))
        if not cur.rowcount:
            exists = c.execute("SELECT 1 FROM notifications WHERE id=? AND user_id=?", (notification_id, uid)).fetchone()
            if not exists:
                raise HTTPException(404, "Notification not found")
    return {"ok": True}


@router.get("/preferences")
def get_preferences(uid: int = Depends(require_user)):
    try:
        from app.discordbot import config as discord_config, running as discord_running
        configured = bool(discord_config(uid))
        connected = bool(uid in discord_running and discord_running[uid][0].is_ready())
    except Exception:
        configured = connected = False
    from app.link import has_portal
    admin = _is_admin(uid)
    return {"routes": _routes(uid),
            "events": [{"key": k, "label": v} for k, v in CATEGORIES.items() if admin or k not in ADMIN_ONLY],
            "windows": (bool(pcnotify.show) and admin) or has_portal(uid),
            "discord": {"configured": configured, "connected": connected}}


@router.put("/preferences")
def save_preferences(body: Preferences, uid: int = Depends(require_user)):
    routes = {**_routes(uid), **{k: v.model_dump() for k, v in body.routes.items() if k in CATEGORIES}}
    with get_conn() as c:
        c.execute("INSERT INTO notification_preferences(user_id,preferences_json,updated_at) VALUES(?,?,CURRENT_TIMESTAMP) "
                  "ON CONFLICT(user_id) DO UPDATE SET preferences_json=excluded.preferences_json,updated_at=CURRENT_TIMESTAMP",
                  (uid, json.dumps({"routes": routes})))
    return {"ok": True, "routes": routes}


@router.post("/windows/test")
def test_windows(uid: int = Depends(require_user)):
    from app.link import has_portal
    here, portals = bool(pcnotify.show) and _is_admin(uid), has_portal(uid)
    if not (here or portals):
        raise HTTPException(409, "Windows pop-ups work in a Portal, and for the admin in the desktop app.")
    test = "Eshu test notification", "Windows pop-ups are working."
    if portals:
        alerts.push(uid, *test)
    if here:
        pcnotify.show(*test)
    return {"ok": True}


@router.post("/discord/test")
async def test_discord_delivery(uid: int = Depends(require_user)):
    try:
        from app.discordbot import send_owner_dm
        await send_owner_dm(uid, "**Eshu · Test notification**\nDiscord notifications are connected and ready.")
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    except Exception as exc:
        log.warning("Discord test notification failed for user %s (%s)", uid, type(exc).__name__)
        raise HTTPException(502, "Discord could not deliver the test message. Check the bot connection and DM privacy settings.") from exc
    return {"ok": True}
