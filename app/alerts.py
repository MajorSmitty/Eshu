"""Windows pop-ups on their way to Portals.

Kept in memory for a few minutes only: a pop-up about something long past is no use, and the bell has it anyway."""
import secrets
import threading
import time
from collections import deque

KEEP_SECONDS = 15 * 60
BOOT = secrets.token_hex(4)  # tells a Portal that Eshu was restarted and the numbers began again
closing = False  # set when Eshu quits, so that waiting Portals don't hold it up
_lock = threading.Lock()  # reminders come from another thread
_sent: deque = deque(maxlen=500)  # (number, time, account, title, body)
_last = 0


def push(user_id: int, title: str, body: str) -> None:
    global _last
    with _lock:
        _last += 1
        _sent.append((_last, time.monotonic(), user_id, title[:180], body[:1000]))


def since(user_id: int, boot: str, after: int) -> dict:
    """What a Portal hasn't shown yet. One that just started, and sends no boot, gets only what comes next."""
    with _lock:
        if boot != BOOT:
            after = 0 if boot else _last
        fresh = time.monotonic() - KEEP_SECONDS
        found = [{"title": title, "body": body} for number, at, who, title, body in _sent
                 if number > after and who == user_id and at > fresh]
        return {"boot": BOOT, "after": _last, "alerts": found}
