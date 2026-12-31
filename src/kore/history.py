"""Local storage only for explicitly named chats. Never persist pending approvals."""
import hashlib
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager

from .providers import ProviderError
from .storage import data_path, private_database


def context_key(provider) -> str:
    # A different destination can display the transcript, but must not receive it.
    active = getattr(provider, "chat", provider)
    key = [active.name, getattr(active, "model", None), getattr(active, "url", None)]
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()


_SCHEMA = """
    CREATE TABLE IF NOT EXISTS chats (
        chat_id TEXT PRIMARY KEY, title TEXT NOT NULL, updated INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS turns (
        chat_id TEXT REFERENCES chats ON DELETE CASCADE,
        turn_id TEXT NOT NULL, question TEXT NOT NULL, answer TEXT NOT NULL,
        edited INTEGER NOT NULL, context_key TEXT,
        UNIQUE(chat_id, turn_id)
    );
    CREATE TABLE IF NOT EXISTS turn_memories (
        chat_id TEXT NOT NULL, turn_id TEXT NOT NULL, memory INTEGER NOT NULL, version INTEGER NOT NULL,
        FOREIGN KEY(chat_id, turn_id) REFERENCES turns(chat_id, turn_id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS turn_sources (
        chat_id TEXT NOT NULL, turn_id TEXT NOT NULL, source TEXT NOT NULL,
        FOREIGN KEY(chat_id, turn_id) REFERENCES turns(chat_id, turn_id) ON DELETE CASCADE
    );
"""


def _path():
    return data_path("chats.sqlite3")


@contextmanager
def _database():
    try:
        with private_database(_path(), _SCHEMA) as db:
            yield db
    except (OSError, sqlite3.Error) as exc:
        raise ProviderError("history_error", "No se pudo leer o guardar el historial local.") from exc


def list_chats():
    if not _path().exists():
        return []
    with _database() as db:
        return [dict(row) for row in db.execute(
            """SELECT chat_id, title,
                      2 * (SELECT count(*) FROM turns WHERE turns.chat_id = chats.chat_id)
                          AS message_count
               FROM chats ORDER BY updated DESC"""
        )]


def create(title, entries, results, key):
    chat_id = "saved-" + secrets.token_hex(16)
    with _database() as db:
        db.execute("INSERT INTO chats VALUES (?, ?, ?)", (chat_id, title, time.time_ns()))
        for entry in entries:
            turn = results.get(entry.turn_id)
            trusted = (turn and turn.conversational and turn.message == entry.question
                       and turn.result[0] == entry.answer)
            db.execute("INSERT INTO turns VALUES (?, ?, ?, ?, ?, ?)", (
                chat_id, entry.turn_id, entry.question, entry.answer,
                entry.edited, key if trusted else None,
            ))
            if trusted:
                _use(db, chat_id, entry.turn_id, turn.memories, turn.sources)
    return chat_id


def _use(db, chat_id, turn_id, memories, sources):
    db.executemany("INSERT INTO turn_sources VALUES (?, ?, ?)",
                   [(chat_id, turn_id, source) for source in sources])
    db.executemany("INSERT INTO turn_memories VALUES (?, ?, ?, ?)",
                   [(chat_id, turn_id, number, version) for number, version in memories])


def used(chat_id) -> dict[str, frozenset]:
    """The memories behind each answer: without them it must not be context again."""
    with _database() as db:
        found = {}
        for row in db.execute("SELECT * FROM turn_memories WHERE chat_id=?", (chat_id,)):
            found.setdefault(row["turn_id"], set()).add((row["memory"], row["version"]))
    return {turn: frozenset(items) for turn, items in found.items()}


def sources(chat_id) -> dict[str, frozenset]:
    """What was looked up for each answer, also through earlier ones."""
    with _database() as db:
        found = {}
        for row in db.execute("SELECT * FROM turn_sources WHERE chat_id=?", (chat_id,)):
            found.setdefault(row["turn_id"], set()).add(row["source"])
    return {turn: frozenset(items) for turn, items in found.items()}


def _require(db, chat_id):
    row = db.execute("SELECT title FROM chats WHERE chat_id=?", (chat_id,)).fetchone()
    if not row:
        raise ProviderError("chat_missing", "El chat guardado ya no existe.")
    return row["title"]


def open_chat(chat_id):
    with _database() as db:
        title = _require(db, chat_id)
        entries = db.execute(
            "SELECT turn_id, question, answer, edited FROM turns WHERE chat_id=? ORDER BY rowid",
            (chat_id,),
        )
        return {"chat_id": chat_id, "title": title, "entries": [dict(r) for r in entries]}


def _anchor(db, chat_id, after):
    if not after:
        return 0
    row = db.execute("SELECT rowid FROM turns WHERE chat_id=? AND turn_id=?",
                     (chat_id, after)).fetchone()
    if not row:
        raise ProviderError("history_error", "El historial cambió. Abre el chat de nuevo.")
    return row[0]


def recent(chat_id, after=None):
    with _database() as db:
        _require(db, chat_id)
        sql = "SELECT * FROM turns WHERE chat_id=?"
        params = [chat_id]
        if after is not None:
            sql += " AND rowid<=?"
            params.append(_anchor(db, chat_id, after))
        return db.execute(sql + " ORDER BY rowid DESC LIMIT 10", params).fetchall()[::-1]


def append(chat_id, turn_id, question, answer, resume_after, key, memories=(), sources=()):
    with _database() as db:
        _require(db, chat_id)
        # Only replace an edited branch once its answer is ready, in the same transaction.
        if resume_after is not None:
            anchor = _anchor(db, chat_id, resume_after)
            db.execute("DELETE FROM turns WHERE chat_id=? AND rowid>?", (chat_id, anchor))
        db.execute("INSERT INTO turns VALUES (?, ?, ?, ?, ?, ?)",
                   (chat_id, turn_id, question, answer, resume_after is not None, key))
        _use(db, chat_id, turn_id, memories, sources)
        db.execute("UPDATE chats SET updated=? WHERE chat_id=?", (time.time_ns(), chat_id))


def clear(chat_id):
    with _database() as db:
        _require(db, chat_id)
        db.execute("DELETE FROM turns WHERE chat_id=?", (chat_id,))


def delete(chat_id):
    with _database() as db:
        db.execute("DELETE FROM chats WHERE chat_id=?", (chat_id,))
