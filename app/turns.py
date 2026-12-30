"""Whose turn it is to use the models.

Several people can use one Eshu: through Portals, phones, browsers and Discord. Replies that would not fit in this
computer's memory together wait in line here, instead of making Ollama swap models and slowing everyone down."""
import asyncio
import itertools
import os
import time
from contextlib import aclosing
from typing import AsyncIterator

from app import catalog
from app.hardware import limits

ROOM = 1.2  # a running model needs more than its file size, for the conversation it is reading
SHARE = 0.92  # of the memory for models, as in catalog.installed()
PATIENCE = 600  # after this many seconds, a background job waits no longer than a chat would
REPEAT = 15  # seconds between messages to someone waiting, so the connection stays open


class Turn:
    def __init__(self, who, model: str, gb: float, background: bool):
        self.who, self.model, self.gb, self.background = who, model, gb, background
        self.number, self.since = next(_numbers), time.monotonic()
        self.changed = asyncio.Event()  # it started, or its place in line may be different


_numbers = itertools.count()
_running: list[Turn] = []
_waiting: list[Turn] = []
_served: dict = {}  # who -> the number of their latest start, so that people take turns


def _together() -> int:
    """How many replies Ollama gives at once with one model. It is 1 unless the owner set this for Ollama."""
    try:
        return max(1, int(os.getenv("OLLAMA_NUM_PARALLEL") or 1))
    except ValueError:
        return 1


def _fits(turn: Turn) -> bool:
    if not _running:
        return True  # even a model that is too big gets to try, alone
    same = sum(t.model == turn.model for t in _running)
    if same:
        return same < _together()
    loaded = {t.model: t.gb for t in _running}
    return (sum(loaded.values()) + turn.gb) * ROOM <= limits()["model_budget_gb"] * SHARE


def _line() -> list[Turn]:
    """Chats before background jobs. People take turns, so many chats from one person can't hold up the others."""
    ahead: dict = {}
    for turn in _running:
        ahead[turn.who] = ahead.get(turn.who, 0) + 1
    ranked = []
    for turn in sorted(_waiting, key=lambda t: t.number):
        rank = ahead.get(turn.who, 0)
        ahead[turn.who] = rank + 1
        later = turn.background and time.monotonic() - turn.since < PATIENCE
        ranked.append((later, rank, _served.get(turn.who, -1), turn.number, turn))
    return [entry[-1] for entry in sorted(ranked, key=lambda entry: entry[:4])]


def _move_up() -> None:
    while (line := _line()) and _fits(line[0]):  # only the first may start, so a big model isn't passed forever
        _waiting.remove(line[0])
        _running.append(line[0])
        _served[line[0].who] = next(_numbers)
        line[0].changed.set()
    for turn in _waiting:
        turn.changed.set()


def _place(turn: Turn) -> str:
    ahead = len(_running) + _line().index(turn)
    return "Eshu is busy with another reply. You're next in line…" if ahead == 1 else f"Waiting in line: {ahead} replies are ahead of yours…"


async def _size(model: str) -> float:
    try:
        found = await asyncio.to_thread(catalog.installed)
        return next(m["gb"] for m in found if m["name"] == model)
    except Exception:  # unknown, so it doesn't share the computer
        return float("inf")


async def in_turn(who, model: str, stream: AsyncIterator, stats: dict | None = None, background: bool = False):
    """Everything the stream yields, once it is its turn. Yields {"status": ...} while waiting. stream must be a
    generator, which does nothing until it is read. Don't put one in_turn inside another: it would wait for itself."""
    async with aclosing(stream):
        if "cloud" in model:  # runs on Ollama's servers, not here
            async for item in stream:
                yield item
            return
        turn = Turn(who, model, await _size(model), background)
        _waiting.append(turn)
        try:
            _move_up()
            said, waited = "", turn not in _running
            while turn not in _running:
                turn.changed.clear()
                place = _place(turn)
                if place != said:
                    said = place
                    yield {"status": place}
                    continue  # it may have started while that was being sent
                try:
                    await asyncio.wait_for(turn.changed.wait(), REPEAT)
                except TimeoutError:
                    _move_up()  # a background job may have waited long enough
                    said = ""
            if waited:
                if stats is not None:
                    stats["waited"] = round(time.monotonic() - turn.since, 1)
                yield {"status": "Thinking…"}
            async for item in stream:
                yield item
        finally:  # finished, failed, stopped or disconnected
            (_running if turn in _running else _waiting).remove(turn)
            if _running or _waiting:
                _move_up()
            else:
                _served.clear()


async def text_in_turn(who, model: str, stream: AsyncIterator, background: bool = False) -> AsyncIterator[str]:
    """Only the reply's text, for places that can't show a place in line."""
    async with aclosing(in_turn(who, model, stream, background=background)) as items:
        async for item in items:
            if isinstance(item, str):
                yield item
