"""Calendar over Discord, for the bot owner's direct messages only."""
import asyncio, io, logging
import discord
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from app import calendar_chat, events
from app.newsdesk import add_summaries
from app.briefing import command, event_line, gather, render, short_date, speech_script
from app.discord_audio import synthesize_discord_mp3
from app.kokoro_tts import get_tts_preferences
from app.daily import capture, checkin, daily_command
from app.db import get_conn

waiting: dict[int, tuple[str, dict, datetime]] = {}  # user -> action, event, asked at
FMT = "%Y-%m-%dT%H:%M"
ASK_YES = "? Reply yes or no."


def now(zone: str) -> datetime:
    try:
        return datetime.now(ZoneInfo(zone or "UTC")).replace(tzinfo=None)
    except (KeyError, ValueError):
        return datetime.utcnow()


def calendar_view(uid: int, today: datetime, view: str = "upcoming", search: str = "") -> str:
    """Events grouped by day: today, the next 7 days, or everything coming up."""
    days = {"today": 0, "week": 6}.get(view, 365)
    start = f"{today:%Y-%m-%d}" if view in ("today", "week") else today.strftime(FMT)
    found = events.between(uid, start, f"{today + timedelta(days):%Y-%m-%d}")
    words = search.lower().strip()
    if words:
        found = [e for e in found if words in f"{e['title']} {e['location']} {e['label']}".lower()]
    if view not in ("today", "week") or words:  # show each repeating event once
        first: set[int] = set()
        found = [e for e in found if not (e["repeat"] and (e["id"] in first or first.add(e["id"])))]
    lines, day = [], ""
    for e in found[:25]:
        if e["at"][:10] != day:
            day = e["at"][:10]
            lines.append(f"\n**{short_date(events.parse(e['at']))}**")
        lines.append(f"• {event_line(e)}" + (f" (repeats {e['repeat']})" if e["repeat"] else ""))
    if len(found) > 25:
        lines.append(f"\n…and {len(found) - 25} more in Eshu.")
    return "\n".join(lines).strip() or "Nothing coming up."


class Confirm(discord.ui.View):
    """Confirm and Cancel buttons for the calendar change that is waiting."""

    def __init__(self, uid: int, discord_user_id: int, zone: str):
        super().__init__(timeout=600)
        self.uid, self.owner, self.zone = uid, discord_user_id, zone
        self.request = waiting.get(uid)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.owner

    async def _answer(self, interaction: discord.Interaction, word: str) -> None:
        self.stop()
        if waiting.get(self.uid) is not self.request:
            text = "That request is no longer waiting."
        else:
            text = await handle(self.uid, word, self.zone)
        await interaction.response.edit_message(content=text, view=None)

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._answer(interaction, "yes")

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._answer(interaction, "no")


def confirm_view(uid: int, reply: str, discord_user_id: int, zone: str) -> "Confirm | None":
    """Buttons to send with a reply that is asking for a yes."""
    if uid in waiting and reply.endswith(ASK_YES):
        return Confirm(uid, discord_user_id, zone)
    return None


async def handle(uid: int, text: str, zone: str, history: list | None = None) -> str | None:
    """The reply to a calendar message or owner command, or None if it is ordinary chat."""
    today, answer = now(zone), text.lower().strip(" .!")
    if uid in waiting:
        action, event, asked = waiting.pop(uid)
        if answer in ("yes", "y") and today - asked < timedelta(minutes=10):
            with get_conn() as c:
                events.apply(c, uid, f"{action}_event", event)
            done = {"add": "Added", "update": "Updated", "delete": "Deleted"}[action]
            return f"{done}: {calendar_chat.describe(event)}."
        if answer in ("yes", "y"):
            return "That request expired. Send it again."
        if answer in ("no", "n"):
            return "OK, nothing changed."
    done = command(uid, text) or daily_command(uid, text, today)
    if done:
        return done
    if text.lower().strip() == "!events":
        return calendar_view(uid, today)
    request = "Add to my calendar: " + text[4:].strip() if text.lower().startswith("!add") else text
    turns = [*(history or []), {"role": "user", "content": request}]
    found = await asyncio.to_thread(calendar_chat.read, uid, turns, zone)
    if found is None:
        return capture(uid, text, today)
    if isinstance(found, str):
        return found
    action, event = found
    waiting[uid] = (action, event, today)
    verb = {"add": "Add", "update": "Update to", "delete": "Delete"}[action]
    return f"{verb} {calendar_chat.describe(event)}{ASK_YES}"


def split(text: str, size: int = 1800) -> list[str]:
    """Split written briefings into Discord-safe messages without losing overflow."""
    parts: list[str] = []
    remaining = (text or "").strip()
    while remaining:
        if len(remaining) <= size:
            parts.append(remaining)
            break
        cut = remaining.rfind("\n", size // 2, size)
        if cut < 1:
            cut = remaining.rfind(" ", size // 2, size)
        if cut < 1:
            cut = size
        parts.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip()
    return parts or ["Your morning briefing is empty."]


async def deliver_briefing(destination, uid: int, row, today: datetime) -> bool:
    """Send the readable briefing and, when enabled, a playable Kokoro MP3 attachment."""
    data = await asyncio.to_thread(gather, uid, row, today)
    await add_summaries(data, row)  # checked before any text or audio is made
    text = render(data)
    audio_enabled = bool(row["briefing_audio"]) if "briefing_audio" in row.keys() else True
    tts_preferences = get_tts_preferences(uid)
    voice = tts_preferences["voice"]
    speed = tts_preferences["speed"]
    audio = None
    audio_error = ""
    if audio_enabled:
        try:
            audio = await synthesize_discord_mp3(speech_script(data), voice, speed)
        except Exception as exc:
            logging.exception("Kokoro audio generation failed for the morning briefing")
            audio_error = str(exc)[:200] or type(exc).__name__

    parts = split(text, 1650)  # leave room for the audio note under Discord's 2,000 limit
    first = parts[0]
    if audio:
        first += "\n\n🎧 **Audio edition** — listen to the attached briefing, or read the full version below."
        await destination.send(
            content=first,
            file=discord.File(io.BytesIO(audio), filename=f"eshu-morning-briefing-{today:%Y-%m-%d}.mp3"),
            allowed_mentions=discord.AllowedMentions.none(),
        )
    else:
        if audio_enabled:
            first += "\n\n_(The written briefing is ready; its audio edition could not be generated: " + audio_error + ")_"
        await destination.send(content=first, allowed_mentions=discord.AllowedMentions.none())

    for part in parts[1:]:
        await destination.send(content=part, allowed_mentions=discord.AllowedMentions.none())
    return bool(audio)


async def briefing(client, uid: int, row) -> None:
    """Once a day at the chosen time, or up to 3 hours late if Eshu was off."""
    today = now(row["tz"])
    hour, minute = map(int, row["briefing"].split(":"))
    due = today.replace(hour=hour, minute=minute, second=0, microsecond=0)
    key = f"brief|{uid}|{today:%Y-%m-%d}"
    if not timedelta() <= today - due < timedelta(hours=3):
        return
    with get_conn() as c:
        if c.execute("SELECT 1 FROM discord_reminded WHERE key=?", (key,)).fetchone():
            return
    owner = await client.fetch_user(int(row["allowed"].split(",")[0]))
    await deliver_briefing(owner, uid, row, today)
    with get_conn() as c:
        c.execute("INSERT OR IGNORE INTO discord_reminded VALUES (?)", (key,))


async def remind(client, uid: int, config) -> None:
    """Sends the morning briefing and evening check-in. Event reminders come from app.events."""
    await client.wait_until_ready()
    while not client.is_closed():
        try:
            row = config(uid)
            if row and row["briefing"]:
                await briefing(client, uid, row)
            if row and row["checkin"]:
                await checkin(client, uid, row, now(row["tz"]))
        except Exception:
            logging.exception("Reminder failed; will retry")
        await asyncio.sleep(60)
