"""What Kore's room shows: pending things, routines, projects, and the games and figures of the shelf."""
import sqlite3
import time

from . import games, history, mail, memory, modes, reminders, whatsapp, workflows
from .catalog import AppError
from .providers import ProviderError
from .storage import data_path, private_database

# Only which figures were unlocked and when. They stay after the original data is deleted.
_SCHEMA = """
    CREATE TABLE IF NOT EXISTS achievements (id TEXT PRIMARY KEY, unlocked INTEGER NOT NULL);
"""


def _read(source, default):
    """One unreadable file must not empty the rest of the room."""
    try:
        return source()
    except (AppError, ProviderError):
        return default


def _achievements(found: dict[str, object]) -> list[str]:
    try:
        with private_database(data_path("assistant.sqlite3"), _SCHEMA) as db:
            db.executemany("INSERT OR IGNORE INTO achievements VALUES (?, ?)",
                           [(name, int(time.time())) for name, value in found.items() if value])
            return [row["id"] for row in db.execute("SELECT id FROM achievements ORDER BY unlocked, rowid")]
    except (OSError, sqlite3.Error) as exc:
        raise ProviderError("room_error", "No se pudieron leer las figuras del librero.") from exc


def state() -> dict:
    pending = _read(reminders.pending, [])
    routines = sorted(_read(workflows._load, {}))
    memories = _read(memory.items, [])
    return {
        "reminders": [{key: row[key] for key in ("id", "kind", "text", "due", "repeat")} for row in pending],
        "routines": routines,
        "modes": sorted(_read(modes._load, {})),
        "mode": _read(modes.active, ""),
        "projects": sorted({item.project for item in memories if item.project}, key=str.casefold),
        "games": [title.public() for title in _read(games.installed, [])],
        "achievements": _achievements({
            "memory": memories, "reminder": _read(reminders.any_created, False), "routine": routines,
            "chat": _read(history.list_chats, []), "mail": _read(mail.account, None),
            "whatsapp": _read(whatsapp.account, None),
        }),
    }
