"""Add or change calendar events from ordinary chat. Nothing is saved without approval."""
import json, logging, re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from app import events
from app.agent import ask, propose
from app.events import LABELS
from app.router import signal

DAY = (r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|tonight|tomorrow|next week|noon|midnight"
       r"|at \d|\d{1,2}(:\d\d)? ?[ap]m\b|on the \d|(january|february|march|april|may|june|july|august|september|october|november|december) \d)")
THING = r"(calendar|event(?! ?(listener|handler|loop))|appointment|meeting|reminder|lunch|dinner|breakfast|interview|flight|reservation|class|lesson|exam|party)"
DAY = (r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|tonight|tomorrow|next week|noon|midnight"
       r"|at \d|\d{1,2}(:\d\d)? ?[ap]m\b|on the \d|(january|february|march|april|may|june|july|august|september|october|november|december) \d)")
THING = r"(calendar|event(?! ?(listener|handler|loop))|appointment|meeting|reminder|lunch|dinner|breakfast|interview|flight|reservation|class|lesson|exam|party)"
INTENT = re.compile(
    r"^!add\b|\bremind me\b|\b(reschedule|postpone)\b"
    r"|\b(add|put|schedule|create|update|change|move|set|rename|label|mark)\b.*\b(calendar|event|appointment|meeting|reminder|monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|tomorrow)\b"
    rf"|\bi(?:'m| am|'ve| have| have got|'ve got| got)\b.{{0,60}}\b{THING}\b.{{0,60}}\b{DAY}"
    rf"|\b(set up|book|plan|schedule)\b.{{0,60}}\b{THING}\b.{{0,60}}\b{DAY}"
    rf"|\b(cancel|delete|remove|call off)\b.{{0,60}}\b{THING}\b"
    rf"|\b(move|change|push|shift)\b.{{0,60}}\b{THING}\b.{{0,60}}\b(to|until)\b", re.I)
ASK = "To put that on your calendar"
FMT = "%Y-%m-%dT%H:%M"
FIELDS = ("action", "id", "title", "when", "location", "label", "repeat")


def describe(event: dict) -> str:
    text = f"**{event['title']}** on {datetime.strptime(event['when'], FMT):%a %b %d, %Y at %I:%M %p}"
    text += f", at {event['location']}" if event.get("location") else ""
    text += f" ({event['label']})" if event.get("label") else ""
    if event.get("repeat"):
        only = event.get("date")
        text += f", only this one (it repeats {event['repeat']})" if only else f", repeating {event['repeat']}"
    return text


def read(uid: int, history: list, zone: str) -> tuple[str, dict] | str | None:
    """(action, event) to confirm, a question for the user, or None for normal chat."""
    text = history[-1]["content"]
    before = next((m["content"] for m in reversed(history[:-1]) if m["role"] == "assistant"), "")
    if not (INTENT.search(text) or before.startswith(ASK)):
        return None
    # "Remove the class from this div" is about code, not the calendar.
    if signal(text) == "code" and not re.search(r"\b(calendar|remind me|appointment|meeting)\b", text, re.I):
        return None
    try:
        today = datetime.now(ZoneInfo(zone or "UTC")).replace(tzinfo=None)
    except (KeyError, ValueError):
        today = datetime.utcnow()
    known: dict[int, dict] = {}
    for e in events.between(uid, f"{today - timedelta(days=1):%Y-%m-%d}", f"{today + timedelta(days=400):%Y-%m-%d}", 400):
        if len(known) < 30 and e["id"] not in known:  # the next time each event happens
            known[e["id"]] = {"id": e["id"], "title": e["title"], "when": e["at"], "location": e["location"],
                              "label": e["label"], "repeat": e["repeat"], "series_at": e["series_at"]}
    days = ", ".join(f"{today + timedelta(n):%a %Y-%m-%d}" for n in range(15))
    talk = "\\n".join(f"{m['role']}: {m['content'][:600]}" for m in history[-6:])
    try:
        found = json.loads(ask(
            f"Now is {today:%A} {today:{FMT}}. Coming days: {days}.\\n"
            f"Existing events: {json.dumps([{k: v for k, v in e.items() if k != 'series_at'} for e in known.values()])}\\nConversation:\\n{talk}\\n"
            "Decide what the LAST user message asks to do to the calendar: add, update or delete (an existing event, give its id), "
            "or none (only asking or chatting). A statement such as 'I have a dentist appointment Friday at 2' asks to add it. "
            "Take details from earlier messages if needed. "
            f"when is YYYY-MM-DDTHH:MM, 24-hour. label is one of {', '.join(LABELS)} or empty. "
            f"repeat is {', '.join(events.REPEATS)}, or empty for a single event. "
            "Use empty strings (id 0) for anything not given. Never invent a date, time or place.",
            format={"type": "object", "required": list(FIELDS), "properties": {
                k: {"type": "integer" if k == "id" else "string"} for k in FIELDS}}))
        action = found["action"].lower()
        if action not in ("add", "update", "delete"):
            return None
        event = {k: str(found.get(k) or "").strip() for k in FIELDS[2:]}
        event["repeat"] = event["repeat"].lower() if event["repeat"].lower() in events.REPEATS else ""
        old = known.get(found.get("id"))
        if action != "add" and not old:
            return f"{ASK}, I need to know which event you mean. What is it called?"
        if action == "delete":
            event = {k: old[k] for k in ("id", "title", "when", "location", "label", "repeat")}
            # One occurrence unless they clearly mean the whole series.
            if old["repeat"] and not re.search(r"\b(all|every|series|entire|whole|repeating|recurring)\b", text, re.I):
                event["date"] = old["when"][:10]
        elif action == "update":
            event = {k: event[k] or old[k] for k in event} | {"id": old["id"]}
    except Exception:
        logging.exception("Could not read a calendar request")
        return "I couldn't read that calendar request, so nothing was changed. Please try again."
    try:
        when = datetime.strptime(event["when"][:16].replace(" ", "T"), FMT)
    except ValueError:
        when = None
    if not event["title"] or not when:
        return f"{ASK}, I need a name, a date and a time. What should they be?"
    event["when"] = when.strftime(FMT)
    if action == "update" and event["repeat"] and when.date().isoformat() == old["when"][:10]:
        # Only the time changed, so the series keeps its first date.
        event["when"] = f"{old['series_at'][:10]}T{when:%H:%M}"
    return action, event


def handle(uid: int, history: list, zone: str) -> str | None:
    """Browser chat: queue the change for the approve button."""
    found = read(uid, history, zone)
    if not isinstance(found, tuple):
        return found
    action, event = found
    shown = describe(event)
    propose(uid, f"{action}_event", event | {"summary": shown.replace("**", "")})
    verb = {"add": "add", "update": "update it to", "delete": "delete"}[action]
    return f"I'm ready to {verb} {shown}. Press **approve** to confirm."
