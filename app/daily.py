"""To-do list and evening check-in, for the bot owner's direct messages."""
import re
from datetime import datetime, timedelta
from app.db import get_conn
from app.events import between, describe_line

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
DUE = re.compile(r"\s+(?:by|due)\s+(today|tomorrow|\d{4}-\d\d-\d\d|" + "|".join(DAYS) + r"|[a-z]{3,9} \d{1,2})$", re.I)


def due_date(word: str, today: datetime) -> str:
    word = word.lower()
    if word in ("today", "tomorrow"):
        return f"{today + timedelta(days=word == 'tomorrow'):%Y-%m-%d}"
    if word in DAYS:
        return f"{today + timedelta(days=(DAYS.index(word) - today.weekday()) % 7):%Y-%m-%d}"
    try:
        if word[:4].isdigit():
            return f"{datetime.strptime(word, '%Y-%m-%d'):%Y-%m-%d}"
        month, day = word.split()
        when = datetime.strptime(f"{month[:3]} {day} {today.year}", "%b %d %Y")
        if when.date() < today.date():
            when = when.replace(year=today.year + 1)
        return f"{when:%Y-%m-%d}"
    except ValueError:
        return ""


def todo_list(uid: int, today: datetime) -> str:
    """Open tasks grouped by when they are due, for Discord."""
    with get_conn() as c:
        rows = c.execute("SELECT id, text, due FROM todos WHERE user_id=? AND done=0 "
                         "ORDER BY due='', due, id LIMIT 40", (uid,)).fetchall()
    now = f"{today:%Y-%m-%d}"
    groups: dict[str, list[str]] = {}
    for i, text, due in rows:
        name = "No date" if not due else "Overdue" if due < now else "Today" if due == now else "Upcoming"
        when = ""
        if due and due != now:
            day = datetime.strptime(due, "%Y-%m-%d")
            when = f" — {day:%a}, {day:%b} {day.day}"
        groups.setdefault(name, []).append(f"`#{i}` {text}{when}")
    out = "\n\n".join(f"**{n}**\n" + "\n".join(groups[n]) for n in ("Overdue", "Today", "Upcoming", "No date") if n in groups)
    return out + "\n\nTick one off with `/todo` done." if out else "Nothing on your to-do list."


def daily_command(uid: int, text: str, today: datetime) -> str | None:
    from app.briefing import clock
    name, _, rest = text.strip().partition(" ")
    name, rest = name.lower(), rest.strip()
    if name in ("!todo", "!todos"):
        if not rest:
            return todo_list(uid, today)
        found = DUE.search(rest)
        due = due_date(found[1], today) if found else ""
        item = (rest[:found.start()] if due else rest)[:200]
        with get_conn() as c:
            new = c.execute("INSERT INTO todos (user_id, text, due) VALUES (?,?,?)", (uid, item, due)).lastrowid
        from app.automations import emit_event
        emit_event(uid, "task_created", {"task_id": new, "text": item, "due": due}, f"todo-created:{new}")
        return f"Added #{new}: {item}" + (f" (due {due})" if due else "")
    if name == "!done":
        with get_conn() as c:
            n = c.execute("UPDATE todos SET done=1 WHERE id=? AND user_id=? AND done=0",
                          (rest.lstrip("#"), uid)).rowcount
        return "Ticked off." if n else "Use !done followed by a number from !todo."
    if name == "!checkin":
        value = "" if rest.lower() == "off" else clock(rest)
        if value is None:
            return "Use !checkin 9pm or !checkin off."
        with get_conn() as c:
            c.execute("UPDATE discord_bots SET checkin=? WHERE user_id=?", (value, uid))
        return (f"Evening check-in set for {value}. Your answers pass through Discord and are saved to Journal."
                if value else "Evening check-in turned off.")
    return None


def seen(key: str) -> bool:
    with get_conn() as c:
        return bool(c.execute("SELECT 1 FROM discord_reminded WHERE key=?", (key,)).fetchone())


def mark(key: str) -> None:
    with get_conn() as c:
        c.execute("INSERT OR IGNORE INTO discord_reminded VALUES (?)", (key,))


async def checkin(client, uid: int, row, today: datetime) -> None:
    hour, minute = map(int, row["checkin"].split(":"))
    late = today - today.replace(hour=hour, minute=minute, second=0, microsecond=0)
    key = f"checkin|{uid}|{today:%Y-%m-%d}"
    if not timedelta() <= late < timedelta(hours=2) or seen(key):
        return
    tomorrow = f"{today + timedelta(1):%Y-%m-%d}"
    plan = "\n".join("- " + describe_line(e) for e in between(uid, tomorrow, tomorrow)) or "- Nothing scheduled"
    owner = await client.fetch_user(int(row["allowed"].split(",")[0]))
    await owner.send(f"**How did your day go?** Your next message goes to your Journal (or reply `skip`).\n\n"
                     f"**Tomorrow**\n{plan}"[:1990])
    mark(key)
    # When it was asked, so a reply after midnight still counts.
    mark(f"asked|{uid}|{today:%Y-%m-%dT%H:%M}")


def capture(uid: int, text: str, today: datetime) -> str | None:
    """Saves the reply to a check-in. Returns None when none is waiting."""
    if not text or text.startswith("!"):
        return None
    with get_conn() as c:
        row = c.execute("SELECT key FROM discord_reminded WHERE key LIKE ? ORDER BY key DESC LIMIT 1",
                        (f"asked|{uid}|%",)).fetchone()
        if not row:
            return None
        asked = datetime.fromisoformat(row[0].split("|")[2])
        c.execute("DELETE FROM discord_reminded WHERE key LIKE ?", (f"asked|{uid}|%",))
        if not timedelta(minutes=-1) <= today - asked < timedelta(hours=3):
            return None
        if text.lower().strip(" .!") == "skip":
            return "Skipped for today."
        chat = c.execute("INSERT INTO chats (user_id, title, mode) VALUES (?,?,'journal')",
                         (uid, f"Journal {asked:%Y-%m-%d}")).lastrowid
        c.execute("INSERT INTO messages (chat_id, role, content) VALUES (?,'user',?)", (chat, text))
    return "Saved to your Journal."
