"""Calendar events: storage, repeats, reminders and .ics files."""
import calendar
import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel

from app.auth import require_user
from app.db import get_conn
from app.features import own

router = APIRouter(prefix="/api/events", tags=["calendar"])
log = logging.getLogger("eshu.calendar")

LABELS = ("Work", "Personal", "Family", "Health", "Social", "Travel")
REPEATS = ("daily", "weekly", "monthly", "yearly")
FMT = "%Y-%m-%dT%H:%M"
COLUMNS = ("title", "at", "location", "label", "end_at", "all_day", "repeat", "repeat_until", "remind", "skip")
DEFAULT_REMIND, NO_REMIND = -2, -1


def parse(value: str) -> datetime | None:
    try:
        return datetime.strptime(str(value).strip().replace(" ", "T")[:16], FMT)
    except ValueError:
        try:
            return datetime.strptime(str(value).strip()[:10], "%Y-%m-%d")
        except ValueError:
            return None


def clean(e: dict) -> dict:
    """The columns given in e, made safe. Columns that weren't given are left out."""
    out: dict = {}
    if e.get("title") is not None:
        out["title"] = str(e["title"]).strip()[:200]
    when = e.get("when", e.get("at"))
    if when is not None:
        start = parse(when)
        if not start:
            raise HTTPException(400, "Enter a valid date and time")
        out["at"] = start.strftime(FMT)
    if e.get("location") is not None:
        out["location"] = str(e["location"])[:200]
    if e.get("label") is not None:
        label = str(e["label"]).strip().capitalize()
        out["label"] = label if label in LABELS else ""
    if e.get("end_at") is not None:
        end = parse(e["end_at"]) if e["end_at"] else None
        out["end_at"] = end.strftime(FMT) if end else ""
    if e.get("all_day") is not None:
        out["all_day"] = int(bool(e["all_day"]))
    if e.get("repeat") is not None:
        out["repeat"] = e["repeat"] if e["repeat"] in REPEATS else ""
    if e.get("repeat_until") is not None:
        until = parse(e["repeat_until"]) if e["repeat_until"] else None
        out["repeat_until"] = until.strftime("%Y-%m-%d") if until else ""
    if e.get("remind") is not None:
        out["remind"] = max(DEFAULT_REMIND, min(int(e["remind"]), 40320))
    return out


def save_event(c, uid: int, e: dict, eid: int | None = None) -> int:
    values = clean(e)
    if eid is None:
        if not values.get("title") or "at" not in values:
            raise HTTPException(400, "An event needs a name and a date")
        names = ",".join([*values, "user_id"])
        marks = ",".join("?" * (len(values) + 1))
        return c.execute(f"INSERT INTO events ({names}) VALUES ({marks})", [*values.values(), uid]).lastrowid
    old = c.execute("SELECT at, end_at FROM events WHERE id=? AND user_id=?", (eid, uid)).fetchone()
    if old and "at" in values and "end_at" not in values and parse(old["end_at"]) and parse(old["at"]):
        # Moving an event keeps its length.
        values["end_at"] = (parse(values["at"]) + (parse(old["end_at"]) - parse(old["at"]))).strftime(FMT)
    if values:
        c.execute(f"UPDATE events SET {','.join(k + '=?' for k in values)} WHERE id=? AND user_id=?",
                  [*values.values(), eid, uid])
    return eid


def skip_date(c, uid: int, eid: int, day: str) -> None:
    """Removes one occurrence of a repeating event."""
    row = c.execute("SELECT skip FROM events WHERE id=? AND user_id=?", (eid, uid)).fetchone()
    if row:
        days = sorted({*filter(None, row["skip"].split(",")), day[:10]})
        c.execute("UPDATE events SET skip=? WHERE id=? AND user_id=?", (",".join(days), eid, uid))


def apply(c, uid: int, action: str, args: dict) -> None:
    """Carries out a change the person approved in chat or on Discord."""
    if action == "add_event":
        save_event(c, uid, args)
    elif action == "update_event":
        save_event(c, uid, args, int(args["id"]))
    elif action == "delete_event":
        if args.get("date"):
            skip_date(c, uid, int(args["id"]), args["date"])
        else:
            c.execute("DELETE FROM events WHERE id=? AND user_id=?", (int(args["id"]), uid))


def _starts(start: datetime, repeat: str, lo: datetime, hi: datetime):
    """Start times of a series that could matter between lo and hi."""
    if not repeat:
        yield start
    elif repeat in ("daily", "weekly"):
        step = timedelta(days=1 if repeat == "daily" else 7)
        when = start + step * max(0, (lo - start) // step)
        while when <= hi:
            yield when
            when += step
    else:
        step = 1 if repeat == "monthly" else 12
        n = max(0, ((lo.year - start.year) * 12 + lo.month - start.month) // step - 1)
        while True:
            year, month = divmod(start.year * 12 + start.month - 1 + n * step, 12)
            if year > 9998 or datetime(year, month + 1, 1) > hi:
                return
            # A month without that day (31st, 29 February) is skipped, as other calendars do.
            if start.day <= calendar.monthrange(year, month + 1)[1]:
                yield start.replace(year=year, month=month + 1)
            n += 1


def occurrences(row: dict, lo: datetime, hi: datetime) -> list[dict]:
    start = parse(row["at"])
    if not start:
        return []
    end = parse(row.get("end_at") or "")
    length = end - start if end and end >= start else timedelta()
    until = parse(row.get("repeat_until") or "")
    skipped = set((row.get("skip") or "").split(","))
    found = []
    for when in _starts(start, row.get("repeat") or "", lo - length - timedelta(days=1), hi):
        last = when + length
        if row.get("all_day"):
            last = last.replace(hour=23, minute=59)
        if until and when.date() > until.date():
            break
        if when.date().isoformat() in skipped or last < lo or when > hi:
            continue
        found.append({**row, "at": when.strftime(FMT), "end_at": (when + length).strftime(FMT) if end else "",
                      "series_at": row["at"]})
    return found


def series(uid: int) -> list[dict]:
    with get_conn() as c:
        return [dict(r) for r in c.execute(
            f"SELECT id,{','.join(COLUMNS)} FROM events WHERE user_id=?", (uid,))]


def between(uid: int, start: str, end: str = "", limit: int = 500) -> list[dict]:
    """Every occurrence from start to end. A date without a time covers the whole day."""
    lo = parse(start) or datetime.now()
    hi = parse(end) if end else lo + timedelta(days=366)
    if not hi:
        hi = lo + timedelta(days=366)
    elif len(end) == 10:
        hi = hi.replace(hour=23, minute=59)
    hi = min(hi, lo + timedelta(days=1100))
    found = [item for row in series(uid) for item in occurrences(row, lo, hi)]
    return sorted(found, key=lambda e: (e["at"], e["title"]))[:limit]


def describe_line(e: dict) -> str:
    """One event as a line of plain text for the model, a briefing or Discord."""
    start = parse(e["at"])
    text = f"{start:%a %d %b}" + (" (all day)" if e["all_day"] else f" {start:%H:%M}") + f": {e['title']}"
    text += f" at {e['location']}" if e["location"] else ""
    return text + (f" [{e['label']}]" if e["label"] else "")


# ---- reminders ----
def default_remind(uid: int) -> int:
    with get_conn() as c:
        row = c.execute("SELECT remind FROM event_settings WHERE user_id=?", (uid,)).fetchone()
        if row:
            return row[0]
        try:  # carry over the lead time once set for Discord reminders
            old = c.execute("SELECT lead FROM discord_bots WHERE user_id=?", (uid,)).fetchone()
        except Exception:
            old = None
    return old[0] if old and old[0] is not None and old[0] >= 0 else 30


def due_reminders(uid: int, now: datetime) -> list[dict]:
    fallback, due = default_remind(uid), []
    for e in between(uid, (now - timedelta(days=1)).strftime(FMT), (now + timedelta(days=29)).strftime(FMT), 2000):
        minutes = fallback if e["remind"] == DEFAULT_REMIND else e["remind"]
        if minutes < 0:
            continue
        start = parse(e["at"])
        if e["all_day"]:
            start = start.replace(hour=9, minute=0)  # all-day events remind relative to 9 am
        if start - timedelta(minutes=minutes) <= now < start + timedelta(minutes=10):
            due.append(e)
    return due


def send_reminders(now: datetime | None = None) -> None:
    from app.notifications import create_notification
    now = now or datetime.now()
    with get_conn() as c:
        users = [r[0] for r in c.execute("SELECT DISTINCT user_id FROM events")]
    for uid in users:
        for e in due_reminders(uid, now):
            key = f"{uid}|{e['id']}|{e['at']}|{e['remind']}"
            with get_conn() as c:
                if not c.execute("INSERT OR IGNORE INTO event_reminded (key) VALUES (?)", (key,)).rowcount:
                    continue
            start = parse(e["at"])
            when = f"{start:%a %d %b}, all day" if e["all_day"] else f"{start:%a %d %b} at {start:%I:%M %p}"
            create_notification(uid, "reminder", f"Reminder: {e['title']}",
                                when + (f" · {e['location']}" if e["location"] else ""), "/?view=calendar")


def _reminder_loop() -> None:
    while True:
        try:
            send_reminders()
        except Exception:
            log.exception("Reminder check failed; will retry")
        time.sleep(30)


def start_reminders() -> None:
    threading.Thread(target=_reminder_loop, daemon=True).start()


# ---- .ics files ----
def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def _unescape(text: str) -> str:
    return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) in "nN" else m.group(1), text)


def to_ics(rows: list[dict]) -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Eshu//Calendar//EN"]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for row in rows:
        start = parse(row["at"])
        if not start:
            continue
        end = parse(row["end_at"] or "")
        lines += ["BEGIN:VEVENT", f"UID:eshu-{row['id']}@eshu.local", f"DTSTAMP:{stamp}", f"SUMMARY:{_escape(row['title'])}"]
        if row["all_day"]:
            lines += [f"DTSTART;VALUE=DATE:{start:%Y%m%d}",
                      f"DTEND;VALUE=DATE:{(end or start).date() + timedelta(days=1):%Y%m%d}"]
        else:
            lines.append(f"DTSTART:{start:%Y%m%dT%H%M%S}")
            if end:
                lines.append(f"DTEND:{end:%Y%m%dT%H%M%S}")
        if row["repeat"]:
            rule = f"RRULE:FREQ={row['repeat'].upper()}"
            if row["repeat_until"]:
                until = row["repeat_until"].replace("-", "")
                rule += f";UNTIL={until}" + ("" if row["all_day"] else "T235959")
            lines.append(rule)
            for day in filter(None, row["skip"].split(",")):
                day = day.replace("-", "")
                lines.append(f"EXDATE;VALUE=DATE:{day}" if row["all_day"] else f"EXDATE:{day}T{start:%H%M%S}")
        if row["location"]:
            lines.append(f"LOCATION:{_escape(row['location'])}")
        if row["label"]:
            lines.append(f"CATEGORIES:{row['label']}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    folded = []
    for line in lines:  # the format allows 75 bytes a line
        while len(line.encode()) > 74:
            cut = 74
            while len(line[:cut].encode()) > 74:
                cut -= 1
            folded.append(line[:cut])
            line = " " + line[cut:]
        folded.append(line)
    return "\r\n".join(folded) + "\r\n"


def _moment(params: str, value: str) -> tuple[datetime, bool]:
    """An .ics date or time in this computer's time, and whether it is a whole day."""
    value = value.strip()
    if len(value) == 8:
        return datetime.strptime(value, "%Y%m%d"), True
    when = datetime.strptime(value[:15], "%Y%m%dT%H%M%S")
    zone = re.search(r'TZID="?([^;:"]+)', params)
    if value.endswith("Z"):
        when = when.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
    elif zone:
        try:
            when = when.replace(tzinfo=ZoneInfo(zone.group(1))).astimezone().replace(tzinfo=None)
        except (KeyError, ValueError):
            pass  # an unknown zone name: keep the written time
    return when, False


def _repeat(rule: str, start: datetime) -> tuple[str, str, bool]:
    """(repeat, until, exact). Rules Eshu can't follow are imported as a single event."""
    parts = dict(p.split("=", 1) for p in rule.split(";") if "=" in p)
    repeat = parts.get("FREQ", "").lower()
    plain = {"BYDAY": ["MO", "TU", "WE", "TH", "FR", "SA", "SU"][start.weekday()], "BYMONTHDAY": str(start.day),
             "BYMONTH": str(start.month)}
    allowed = {"daily": (), "weekly": ("BYDAY",), "monthly": ("BYMONTHDAY",), "yearly": ("BYMONTH", "BYMONTHDAY")}
    if repeat not in REPEATS or parts.get("INTERVAL", "1") != "1" or any(
            k.startswith("BY") and (k not in allowed[repeat] or v != plain[k]) for k, v in parts.items()):
        return "", "", False
    until = ""
    if parts.get("UNTIL"):
        until = _moment("", parts["UNTIL"])[0].date().isoformat()
    elif parts.get("COUNT", "").isdigit():
        row = {"at": start.strftime(FMT), "repeat": repeat}
        last = occurrences(row, start, start + timedelta(days=366 * 30))[:int(parts["COUNT"])]
        until = last[-1]["at"][:10] if last else ""
    return repeat, until, True


def from_ics(text: str) -> tuple[list[dict], int]:
    """Events in an .ics file, and how many repeating ones had to be simplified."""
    lines: list[str] = []
    for line in text.replace("\r\n", "\n").split("\n"):
        if line[:1] in (" ", "\t") and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)
    blocks, current, nested = [], None, 0
    for line in lines:
        upper = line.upper()
        if upper == "BEGIN:VEVENT":
            current = []
        elif upper == "END:VEVENT" and current is not None:
            blocks.append(current)
            current = None
        elif current is not None:
            if upper.startswith("BEGIN:"):  # alarms inside an event have their own fields
                nested += 1
            elif upper.startswith("END:"):
                nested -= 1
            elif not nested and ":" in line:
                head, value = re.match(r'((?:[^:"]|"[^"]*")*):?(.*)', line).groups()
                name, _, params = head.partition(";")
                current.append((name.upper(), params, value))
    events, simplified, moved = [], 0, []
    for block in blocks:
        fields = {name: (params, value) for name, params, value in block}
        try:
            start, all_day = _moment(*fields["DTSTART"])
            end = _moment(*fields["DTEND"])[0] if "DTEND" in fields else None
            if all_day and end:
                end -= timedelta(days=1)
            repeat, until, exact = _repeat(fields["RRULE"][1], start) if "RRULE" in fields else ("", "", True)
            skip = [_moment(params, v)[0].date().isoformat() for name, params, value in block
                    if name == "EXDATE" for v in value.split(",")]
            uid = fields.get("UID", ("", ""))[1]
            if "RECURRENCE-ID" in fields:  # one changed occurrence of a series
                moved.append((uid, _moment(*fields["RECURRENCE-ID"])[0].date().isoformat()))
        except (KeyError, ValueError, OverflowError):
            continue
        if fields.get("STATUS", ("", ""))[1].upper() == "CANCELLED":
            continue
        simplified += not exact
        category = _unescape(fields.get("CATEGORIES", ("", ""))[1]).split(",")[0].strip().capitalize()
        events.append({"uid": uid, "title": _unescape(fields.get("SUMMARY", ("", ""))[1]).strip()[:200] or "Untitled",
                       "when": start.strftime(FMT), "end_at": end.strftime(FMT) if end and end > start or end and all_day else "",
                       "all_day": all_day, "location": _unescape(fields.get("LOCATION", ("", ""))[1]),
                       "label": category if category in LABELS else "", "repeat": repeat, "repeat_until": until, "skip": skip})
    for uid, day in moved:
        for event in events:
            if event["uid"] == uid and event["repeat"]:
                event["skip"].append(day)
    return events, simplified


# ---- web routes ----
class Event(BaseModel):
    title: str
    when: str
    location: str = ""
    label: str = ""
    end_at: str | None = None
    all_day: bool | None = None
    repeat: str | None = None
    repeat_until: str | None = None
    remind: int | None = None


class Removal(BaseModel):
    date: str = ""  # remove only this occurrence of a repeating event


class Settings(BaseModel):
    remind: int


@router.get("")
def list_events(start: str = "", end: str = "", q: str = "", uid: int = Depends(require_user)):
    if q.strip():
        needle, now = q.strip().lower(), datetime.now()
        found: dict[int, dict] = {}
        for e in between(uid, (now - timedelta(days=365)).strftime(FMT), (now + timedelta(days=730)).strftime(FMT), 20000):
            if needle in f"{e['title']} {e['location']} {e['label']}".lower():
                # One line per event: the next time it happens, else the last.
                if e["id"] not in found or found[e["id"]]["at"] < now.strftime(FMT):
                    found[e["id"]] = e
        items = sorted(found.values(), key=lambda e: e["at"])[:100]
    else:
        items = between(uid, start or datetime.now().strftime("%Y-%m-%d"), end, 1000)
    return {"items": items, "default_remind": default_remind(uid)}


@router.post("")
def add_event(e: Event, uid: int = Depends(require_user)):
    with get_conn() as c:
        return {"ok": True, "id": save_event(c, uid, e.model_dump())}


@router.post("/settings")
def set_settings(body: Settings, uid: int = Depends(require_user)):
    with get_conn() as c:
        c.execute("INSERT OR REPLACE INTO event_settings VALUES (?,?)", (uid, max(NO_REMIND, min(body.remind, 40320))))
    return {"ok": True}


@router.get("/export.ics")
def export_ics(uid: int = Depends(require_user)):
    return Response(to_ics(series(uid)), media_type="text/calendar",
                    headers={"Content-Disposition": 'attachment; filename="eshu-calendar.ics"'})


@router.post("/import")
def import_ics(file: UploadFile = File(...), uid: int = Depends(require_user)):
    data = file.file.read(5_000_001)
    if len(data) > 5_000_000:
        raise HTTPException(413, "That calendar file is over 5 MB")
    events, simplified = from_ics(data.decode("utf-8-sig", errors="replace"))
    if not events:
        raise HTTPException(400, "No events found. Choose an .ics calendar file.")
    added = 0
    with get_conn() as c:
        for e in events[:5000]:
            values = clean(e)
            if c.execute("SELECT 1 FROM events WHERE user_id=? AND title=? AND at=?", (uid, values["title"], values["at"])).fetchone():
                continue
            new = save_event(c, uid, e)
            if e["skip"]:
                c.execute("UPDATE events SET skip=? WHERE id=?", (",".join(sorted(set(e["skip"]))), new))
            added += 1
    return {"added": added, "already_there": len(events[:5000]) - added, "simplified": simplified}


@router.post("/{eid}")
def edit_event(eid: int, e: Event, uid: int = Depends(require_user)):
    with get_conn() as c:
        own(c, "events", eid, uid)
        save_event(c, uid, e.model_dump(), eid)
    return {"ok": True}


@router.post("/{eid}/delete")
def delete_event(eid: int, body: Removal | None = None, uid: int = Depends(require_user)):
    with get_conn() as c:
        own(c, "events", eid, uid)
        apply(c, uid, "delete_event", {"id": eid, "date": body.date if body else ""})
    return {"ok": True}
