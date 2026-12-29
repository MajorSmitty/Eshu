"""The Discord bot token is kept in Windows Credential Manager, not in Eshu's database."""
import logging

from app.config import BASE_DATA_DIR
from app.db import get_conn

STORED = "keyring"  # what the database holds when the token is in Credential Manager
SERVICE = "Eshu"


def _name(uid: int) -> str:
    return f"discord:{BASE_DATA_DIR.resolve()}:{uid}"  # two Eshu installs must not share one entry


def keep(uid: int, token: str) -> str:
    """Store the token and return what belongs in the database column."""
    try:
        import keyring
        keyring.set_password(SERVICE, _name(uid), token)
        if keyring.get_password(SERVICE, _name(uid)) == token:
            return STORED
    except Exception:
        logging.warning("No credential store available; the Discord token stays in the database")
    return token


def load(uid: int, value: str | None) -> str:
    """The real token, or an empty string if it isn't on this computer."""
    if value != STORED:
        return value or ""
    try:
        import keyring
        return keyring.get_password(SERVICE, _name(uid)) or ""
    except Exception:
        logging.exception("Could not read the Discord token")
        return ""


def forget(uid: int) -> None:
    try:
        import keyring
        keyring.delete_password(SERVICE, _name(uid))
    except Exception:
        pass  # nothing was stored


def migrate() -> None:
    """Move tokens saved by earlier versions out of the database."""
    with get_conn() as c:
        rows = c.execute("SELECT user_id, token FROM discord_bots WHERE token IS NOT NULL AND token<>?", (STORED,)).fetchall()
    for uid, token in rows:
        if token and keep(uid, token) == STORED:
            with get_conn() as c:
                c.execute("PRAGMA secure_delete=ON")  # overwrite the old copy, don't just unlink it
                c.execute("UPDATE discord_bots SET token=? WHERE user_id=?", (STORED, uid))
