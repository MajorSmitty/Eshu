"""The morning briefing, and quick notes, for the bot owner's direct messages.

gather() collects the facts once; render() writes them and speech_script() says them.
The only text a model writes is the optional news summary (newsdesk.py), which is fact-checked
before either version is made. Everything else is copied as it is.
"""
import logging, re, unicodedata
from datetime import datetime, timedelta
from app import weather
from app.db import get_conn
from app.events import between, parse

SECTIONS = ("weather", "calendar", "week", "todos", "notes", "news")
# Pinned notes are left off until chosen: the briefing travels through Discord.
DEFAULT_SECTIONS = ("weather", "calendar", "week", "todos", "news")
ACRONYMS = {"ai", "us", "uk", "eu", "nfl", "nba", "mlb", "nhl", "it", "tv", "pc", "diy"}


def topics_list(text: str) -> list[str]:
    return [t.strip()[:60] for t in (text or "").split(",") if t.strip()][:5] or ["world news"]


def clock(text: str) -> str | None:
    """'7', '7:30am' or '19:05' as HH:MM."""
    m = re.fullmatch(r"(\d{1,2})(?::(\d\d))?\s*(am|pm)?", text.strip().lower())
    if not m:
        return None
    hour, minute = int(m[1]), int(m[2] or 0)
    if m[3]:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if m[3] == "pm" else 0)
    return f"{hour:02}:{minute:02}" if hour < 24 and minute < 60 else None


def news(topic: str) -> list[dict]:
    """Stories from the past day, searched two ways. Looks back a week when the day has none."""
    from ddgs import DDGS
    for span in ("d", "w"):
        found = []
        for query in (topic, f"{topic} news"):
            try:
                found += [{**item, "older": span == "w"} for item in DDGS().news(query, timelimit=span, max_results=8)]
            except Exception:
                logging.info("News search failed", exc_info=True)
        if found:
            return found
    return []


def topic_title(topic: str) -> str:
    """'ai' as AI and 'space' as Space, leaving capitals the user typed."""
    if topic != topic.lower():
        return topic
    return " ".join(w.upper() if w in ACRONYMS else w.capitalize() for w in topic.split())


def headline(title: str, source: str) -> str:
    """Without the publisher's name repeated on the end."""
    text = " ".join(title.split())
    if source:
        text = re.sub(rf"\s*[-–—|:]\s*{re.escape(source)}\s*$", "", text, flags=re.I)
    return text[:160]


def title_words(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", title.lower()) if len(w) > 2}


def alike(a: set, b: set) -> float:
    return len(a & b) / (len(a | b) or 1)


def preview(body: str, most: int = 220) -> str:
    """The start of the news search's own description, cut at a sentence where possible."""
    text = re.sub(r"https?://\S+", "", " ".join(str(body or "").split()))
    if len(text) > most:
        head = text[:most]
        end = max(head.rfind(". "), head.rfind("! "), head.rfind("? "))
        text = head[:end + 1] if end >= 60 else head.rsplit(" ", 1)[0] + "…"
    return text.lstrip("#>*-_` ")


def candidates(topic: str) -> list[dict]:
    """Usable stories, the ones that are clearly about the topic first."""
    wanted = set(re.findall(r"[a-z0-9]+", topic.lower())) - {"news", "the", "and", "of"}
    found, urls = [], set()
    for item in news(topic):
        url, source = str(item.get("url", "")), str(item.get("source") or "")
        title = headline(str(item.get("title") or ""), source)
        if not title_words(title) or not url.startswith("http") or url in urls:
            continue
        urls.add(url)
        body = " ".join(str(item.get("body") or "").split())
        match = (2 * len(wanted & set(re.findall(r"[a-z0-9]+", title.lower())))
                 + len(wanted & set(re.findall(r"[a-z0-9]+", body.lower()))))
        found.append({"title": title, "source": source, "url": url, "body": body[:600], "snippet": preview(body),
                      "date": str(item.get("date") or "")[:10] if item.get("older") else "", "match": match})
    return sorted(found, key=lambda s: -s["match"])  # equal matches keep the search's order


def stories(topics: str) -> list[tuple[str, list[dict]]]:
    """Up to 3 headlines a topic, spread across publishers, never the same story twice."""
    seen: list[set] = []
    out = []
    for topic in topics_list(topics):
        found, kept = candidates(topic), []
        for new_publisher in (True, False):
            for story in found:
                words = title_words(story["title"])
                if (len(kept) == 3 or any(alike(words, old) > 0.5 for old in seen)
                        or (new_publisher and any(story["source"] == k["source"] for k in kept))):
                    continue
                seen.append(words)
                # Another publisher running much the same headline is a sign the story is real.
                story["also"] = next((o["source"] for o in found if o["source"] and o["source"] != story["source"]
                                      and alike(words, title_words(o["title"])) >= 0.4), "")
                kept.append(story)
        out.append((topic_title(topic), kept))
    return out


def chosen(value: str) -> set[str]:
    """The sections picked in Settings. Empty means the usual ones."""
    return set((value or "").split(",")) & set(SECTIONS) if value else set(DEFAULT_SECTIONS)


def first_line(title: str, body: str) -> tuple[str, str]:
    lines = [l.strip(" #*->") for l in (body or "").splitlines() if l.strip(" #*->")]
    title = (title or "").strip() or (lines[0] if lines else "Untitled")
    if lines and lines[0].startswith(title):
        lines = lines[1:]
    return title[:60], (lines[0][:120] if lines else "")


def notes_list(c, uid: int, query: str = "") -> str:
    where, args = ("AND instr(lower(title||' '||body), ?) > 0", (query.lower(),)) if query else ("", ())
    rows = c.execute(f"SELECT title, body, pinned FROM notes WHERE user_id=? {where} "
                     "ORDER BY pinned DESC, id DESC LIMIT 8", (uid, *args)).fetchall()
    lines = []
    for title, body, pinned in rows:
        name, rest = first_line(title, body)
        lines.append(("📌 " if pinned else "• ") + f"**{name}**" + (f"\n  {rest}" if rest else ""))
    return "\n".join(lines) or "No notes found."


def gather(uid: int, row, today: datetime) -> dict:
    """Everything this briefing will say. row is the bot's settings, or empty before setup."""
    have = set(row.keys()) if row else set()
    value = lambda name: (row[name] if name in have else "") or ""
    sections = chosen(value("brief_sections"))
    data = {"now": today, "sections": sections}
    day = f"{today:%Y-%m-%d}"
    if "weather" in sections and value("city").strip():
        data["weather"] = weather.today(value("city").strip())
    if "calendar" in sections:
        data["events"] = between(uid, day, day)
    if "week" in sections:
        later, repeats = [], set()
        for e in between(uid, f"{today + timedelta(1):%Y-%m-%d}", f"{today + timedelta(7):%Y-%m-%d}"):
            if e["repeat"]:
                if e["id"] in repeats:
                    continue
                repeats.add(e["id"])
            later.append(e)
        data["week"] = later[:8]
    with get_conn() as c:
        if "todos" in sections:
            rows = [{"id": i, "text": t, "due": d or ""} for i, t, d in c.execute(
                "SELECT id, text, due FROM todos WHERE user_id=? AND done=0 ORDER BY due='', due, id LIMIT 100", (uid,))]
            data["todos"] = {
                "overdue": [t for t in rows if t["due"] and t["due"] < day],
                "today": [t for t in rows if t["due"] == day],
                "later": [t for t in rows if not t["due"] or t["due"] > day]}
        if "notes" in sections:
            data["notes"] = [first_line(t, b) for t, b in c.execute(
                "SELECT title, body FROM notes WHERE user_id=? AND pinned=1 ORDER BY id DESC LIMIT 5", (uid,))]
    if "news" in sections:
        data["news"] = stories(value("topics"))
    return data


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def greeting(when: datetime) -> str:
    return "Good morning" if when.hour < 12 else "Good afternoon" if when.hour < 17 else "Good evening"


def summary(data: dict) -> str:
    parts = []
    if "events" in data:
        parts.append(plural(len(data["events"]), "event") + " today" if data["events"] else "no events today")
    if "todos" in data:
        overdue, due = len(data["todos"]["overdue"]), len(data["todos"]["today"])
        if overdue:
            parts.append(plural(overdue, "overdue task"))
        if due:
            parts.append(plural(due, "task") + " due today")
        if not overdue and not due:
            parts.append("nothing due")
    if not parts:
        return ""
    return "You have " + (parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]) + "."


def time_of(e: dict) -> str:
    return "All day" if e["all_day"] else f"{parse(e['at']):%I:%M %p}".lstrip("0")


def short_date(when: datetime) -> str:
    return f"{when:%a}, {when:%b} {when.day}"


def event_line(e: dict, with_date: bool = False) -> str:
    start = parse(e["at"])
    text = (f"{short_date(start)} · " if with_date else "") + f"{time_of(e)} — {e['title']}"
    text += f" at {e['location']}" if e.get("location") else ""
    text += f" [{e['label']}]" if e.get("label") else ""
    return text + (f" (repeats {e['repeat']})" if with_date and e.get("repeat") else "")


def due_day(due: str) -> str:
    try:
        when = datetime.strptime(due, "%Y-%m-%d")
    except ValueError:
        return due
    return f"{when:%b} {when.day}"


def story_date(day: str) -> str:
    try:
        return short_date(datetime.strptime(day, "%Y-%m-%d"))
    except ValueError:
        return day


def render(data: dict) -> str:
    """The written briefing, as Discord markdown."""
    today = data["now"]
    lines = [f"**{greeting(today)}! {today:%A, %B} {today.day}**"]
    if summary(data):
        lines.append(summary(data))
    sky = data.get("weather")
    if sky:
        if "error" in sky:
            lines += ["", "**Weather**", sky["error"]]
        else:
            rain = f" {sky['rain']}% chance of rain or snow." if sky["rain"] is not None else ""
            lines += ["", f"**Weather · {sky['place']}**",
                      f"{sky['sky'].capitalize()}. High {sky['high']}°{sky['unit']}, low {sky['low']}°{sky['unit']}.{rain}",
                      "-# Weather data by Open-Meteo.com"]
    if "events" in data:
        lines += ["", "**Today's calendar**", *([f"- {event_line(e)}" for e in data["events"]] or ["- Nothing scheduled"])]
    if data.get("week"):
        lines += ["", "**Coming up this week**", *(f"- {event_line(e, True)}" for e in data["week"])]
    if "todos" in data:
        todos = data["todos"]
        rows = [f"- **Overdue:** {t['text']} (was due {due_day(t['due'])}) `#{t['id']}`" for t in todos["overdue"][:10]]
        rows += [f"- **Today:** {t['text']} `#{t['id']}`" for t in todos["today"][:10]]
        rows += [f"- {t['text']}" + (f" (due {due_day(t['due'])})" if t["due"] else "") + f" `#{t['id']}`"
                 for t in todos["later"][:8]]
        left = sum(len(v) for v in todos.values()) - len(rows)
        if left > 0:
            rows.append(f"- …and {left} more. Use /todo to see them all.")
        lines += ["", "**To do**", *(rows or ["- Nothing open"])]
    if data.get("notes"):
        lines += ["", "**Pinned notes**", *(f"- **{t}**" + (f": {r}" if r else "") for t, r in data["notes"])]
    checked = data.get("summaries", {})
    for topic, found in data.get("news", []):
        lines += ["", f"**{topic}**"]
        if checked.get(topic):
            lines += [f"> {' '.join(checked[topic])}", "-# AI summary of these stories, checked against the articles."]
        elif topic in checked and found:
            lines.append("-# No summary: it couldn't be confirmed against the articles.")
        for n in found:
            where = n["source"] or "source"
            where += f", also reported by {n['also']}" if n.get("also") else ""
            where += f", {story_date(n['date'])}" if n.get("date") else ""
            lines.append(f"- {n['title']} ({where}) <{n['url']}>")
            if n.get("snippet"):
                lines.append(f"  {n['snippet']}")
        if not found:
            lines.append("- No new stories found")
    return "\n".join(lines)


def command(uid: int, text: str) -> str | None:
    """Replies to !briefing, !topics, !note and !notes. 'now' is handled by the caller."""
    name, _, rest = text.strip().partition(" ")
    name, rest = name.lower(), rest.strip()
    note_id = None
    with get_conn() as c:
        if name == "!briefing":
            if rest.lower() in ("audio on", "audio off"):
                enabled = int(rest.lower() == "audio on")
                c.execute("UPDATE discord_bots SET briefing_audio=? WHERE user_id=?", (enabled, uid))
                return "Morning briefing audio enabled." if enabled else "Morning briefing audio disabled; written briefings will continue."
            value = "" if rest.lower() == "off" else clock(rest)
            if value is None:
                return "Use !briefing 7:30am, !briefing now, !briefing off or !briefing audio on/off."
            c.execute("UPDATE discord_bots SET briefing=? WHERE user_id=?", (value, uid))
            return f"Morning briefing set for {value}." if value else "Morning briefing turned off."
        if name == "!topics":
            if not rest:
                return "Use !topics followed by up to 5, for example: !topics AI, space, Florida"
            c.execute("UPDATE discord_bots SET topics=? WHERE user_id=?", (rest[:300], uid))
            return "Topics saved: " + ", ".join(topics_list(rest))
        if name == "!note":
            if not rest:
                return "Write the note after !note."
            cur = c.execute("INSERT INTO notes (user_id, title, body) VALUES (?,?,?)", (uid, rest.splitlines()[0][:50], rest[:4000]))
            note_id = cur.lastrowid
        if name == "!notes":
            return notes_list(c, uid, rest)
    if name == "!note" and note_id:
        from app.automations import emit_event
        emit_event(uid, "note_saved", {"note_id": note_id, "title": rest.splitlines()[0][:50]}, f"note-saved:{note_id}")
        return "Saved to your notes."
    return None


# ---- the spoken edition ----
ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
        "seventeen eighteen nineteen").split()
TENS = {2: "twenty", 3: "thirty", 4: "forty", 5: "fifty"}
MONEY = {"k": "thousand", "m": "million", "b": "billion", "bn": "billion", "t": "trillion"}


def number(n: int) -> str:
    if n < 20:
        return ONES[n]
    if n < 60:
        return TENS[n // 10] + (f" {ONES[n % 10]}" if n % 10 else "")
    return str(n)


def spoken_time(when: datetime) -> str:
    if when.minute == 0 and when.hour in (0, 12):
        return "midnight" if when.hour == 0 else "noon"
    minute = "" if not when.minute else f" oh {number(when.minute)}" if when.minute < 10 else f" {number(when.minute)}"
    return f"{number(when.hour % 12 or 12)}{minute} {'AM' if when.hour < 12 else 'PM'}"


def ordinal(day: int) -> str:
    end = "th" if 11 <= day % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return f"{day}{end}"


def spoken_date(when: datetime) -> str:
    return f"{when:%B} {ordinal(when.day)}"


def say(text: str) -> str:
    """Text as it should be heard: no links, symbols or markup."""
    text = re.sub(r"<?https?://\S+>?", "", str(text))
    text = re.sub(r"\$(\d+(?:[,.]\d+)*)(?:\s?(million|billion|trillion|bn|k|m|b|t)\b)?",
                  lambda m: f"{m[1]} {MONEY.get(m[2].lower(), m[2].lower()) + ' ' if m[2] else ''}dollars", text, flags=re.I)
    text = re.sub(r"\bvs\.?(?=\s)", "versus", text).replace("&", " and ").replace("w/", "with ")
    text = re.sub(r"#(?=\d)", "number ", text)
    text = re.sub(r"\s*[(\[{]([^)\]}]*)[)\]}]", r", \1,", text)
    text = re.sub(r"\s+[-–—|]\s+", ", ", text)
    text = "".join(ch for ch in text if unicodedata.category(ch) not in ("So", "Sk", "Cs") and ch not in "*_`~#<>")
    return re.sub(r"\s+", " ", re.sub(r"\s*,(\s*,)+", ",", text)).strip(" ,.;:-")


def sentence(text: str) -> str:
    text = text.strip(" ,;:")
    return text if not text or text[-1] in ".!?" else text + "."


def spoken_event(e: dict, day: bool = False) -> str:
    start = parse(e["at"])
    when = f"{start:%A}, " if day else ""
    when += "all day" if e["all_day"] else f"at {spoken_time(start)}"
    place = f", at {say(e['location'])}" if e.get("location") else ""
    return sentence(f"{when[0].upper()}{when[1:]}, {say(e['title'])}{place}")


def speech_script(data: dict, max_chars: int = 5400) -> list[str]:
    """The spoken briefing, one string per section so the audio can pause between them."""
    today = data["now"]
    opening = f"{greeting(today)}. It's {today:%A}, {spoken_date(today)}."
    if summary(data):
        opening += " " + summary(data)
    parts = [opening]

    sky = data.get("weather")
    if sky and "error" not in sky:
        degrees = lambda n: f"minus {abs(n)}" if n < 0 else str(n)
        text = (f"The weather in {say(sky['place'].split(',')[0])}: {sky['sky']}, with a high of {degrees(sky['high'])} "
                f"degrees and a low of {degrees(sky['low'])}.")
        if sky["rain"] is not None and sky["rain"] >= 20:
            text += f" There's a {sky['rain']} percent chance of rain or snow."
        parts.append(text)

    if "events" in data:
        events = data["events"]
        parts.append(" ".join(["On your calendar today.", *map(spoken_event, events[:8]),
                               *([f"Plus {len(events) - 8} more."] if len(events) > 8 else [])])
                     if events else "Your calendar is clear today.")
    if data.get("week"):
        parts.append(" ".join(["Coming up this week.", *(spoken_event(e, True) for e in data["week"][:5])]))

    if "todos" in data:
        todos = data["todos"]
        text = []
        for key, lead in (("overdue", "Overdue"), ("today", "Due today")):
            found = todos[key]
            if found:
                text.append(f"{lead}:")
                for t in found[:5]:
                    was = f", which was due {spoken_date(datetime.strptime(t['due'], '%Y-%m-%d'))}" \
                        if key == "overdue" and re.fullmatch(r"\d{4}-\d\d-\d\d", t["due"]) else ""
                    text.append(sentence(say(t["text"]) + was))
                if len(found) > 5:
                    text.append(f"And {len(found) - 5} more.")
        later = todos["later"]
        if later and not text:
            text = ["Nothing is due today. Still open:", *(sentence(say(t["text"])) for t in later[:3])]
            if len(later) > 3:
                text.append(f"And {len(later) - 3} more in the written list.")
        elif later:
            text.append(f"There {'is' if len(later) == 1 else 'are'} also {plural(len(later), 'other open task')}.")
        parts.append(" ".join(text) or "Your to-do list is clear.")

    if data.get("notes"):
        parts.append(" ".join(["Your pinned notes.", *(sentence(say(t) + (f". {say(r)}" if say(r) else ""))
                                                       for t, r in data["notes"])]))

    outro = "That's your briefing. Have a good day." if today.hour < 12 else "That's your briefing."
    found = [(topic, items) for topic, items in data.get("news", []) if items]
    if found:
        outro = "The story links are in your message. " + outro
    room = max_chars - sum(map(len, parts)) - len(outro)
    checked = data.get("summaries", {})
    for index, (topic, items) in enumerate(found):
        start = f"Now for the headlines. First, {say(topic)}." if not index else \
            f"{'Finally,' if index == len(found) - 1 else 'Next,'} {say(topic)}."
        share = room // (len(found) - index)  # so the first topic can't use up everyone's time
        text = [start]
        if checked.get(topic):
            summed = " ".join(["In short.", *(sentence(say(s)) for s in checked[topic])])
            if len(start) + len(summed) < share:
                text.append(summed)
        for item in items:
            source = say(item["source"])
            line = sentence((f"From {source}: " if source else "") + say(item["title"]))
            if item.get("date"):
                line = f"On {spoken_date(datetime.strptime(item['date'], '%Y-%m-%d'))}. {line}" \
                    if re.fullmatch(r"\d{4}-\d\d-\d\d", item["date"]) else line
            more = item.get("snippet", "")
            # Only whole sentences are read; a cut-off one sounds broken. A summary replaces them.
            if more.endswith((".", "!", "?")) and not checked.get(topic):
                longer = f"{line} {sentence(say(more))}"
                if len(" ".join([*text, longer])) <= share:
                    line = longer
            if len(" ".join([*text, line])) > share:
                break
            text.append(line)
        if len(text) == 1:
            break
        parts.append(" ".join(text))
        room -= len(parts[-1])
    parts.append(outro)
    return parts
