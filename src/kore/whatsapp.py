"""WhatsApp as a linked device. The Node bridge only translates; what is kept and sent is decided here."""
import asyncio
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import time
from base64 import b64decode, b64encode
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

from . import memory
from .catalog import normalize
from .mail import clean
from .providers import ProviderError
from .storage import data_path, private_database

KEEP_DAYS = 30
KEEP_MESSAGES = 200  # Per chat.
MAX_TEXT = 4000
LINE_LIMIT = 16_000_000
SEND_TIMEOUT = 30
MEDIA_TIMEOUT = 40
VIDEO_TIMEOUT = 120
_NOT_ALONE = {"mi", "tu", "su", "el", "la", "los", "las", "de", "del", "y", "un", "una"}  # They name nobody.
SIMILAR = 0.75  # «Anna» and «Ana» are; «Juan» and «Ana» are not.

DETAILS = {
    "off": "Sin vincular.",
    "connecting": "Conectando con WhatsApp…",
    "qr": "Escanea el código desde WhatsApp → Dispositivos vinculados.",
    "open": "Conectado.",
    "waiting": "Sin conexión. Kore volverá a intentarlo.",
    "expired": "Nadie escaneó el código a tiempo. Pulsa Vincular para pedir otro.",
    "logged_out": "La sesión se cerró desde el teléfono. Vincula de nuevo para seguir.",
    "replaced": "Otro programa tomó esta sesión. Pulsa Reconectar para recuperarla.",
    "refused": "WhatsApp rechazó la conexión. Revisa en tu teléfono si la cuenta tiene un aviso antes de reconectar.",
    "storage": "No se pudieron guardar las credenciales. Revisa los permisos y el espacio en disco.",
    "missing": "Falta instalar el puente: ejecuta «npm ci --ignore-scripts» en integrations/whatsapp (Node 22.13 o posterior).",
    "no_qr": "Falta «qrencode», que dibuja el código para vincular. Instálalo y pulsa Vincular.",
}
_FINAL = {"expired", "logged_out", "replaced", "refused", "storage", "missing", "no_qr"}


class WhatsAppError(ProviderError):
    def __init__(self, message: str, code: str = "whatsapp_error"):
        super().__init__(code, message)


_SCHEMA = """
    CREATE TABLE IF NOT EXISTS account (
        id INTEGER PRIMARY KEY CHECK (id = 1), jid TEXT NOT NULL, name TEXT NOT NULL, notify INTEGER NOT NULL,
        voice INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS aliases (lid TEXT PRIMARY KEY, pn TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS contacts (
        id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', notify TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS chats (
        id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', muted INTEGER NOT NULL DEFAULT 0,
        unread INTEGER NOT NULL DEFAULT 0, time INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS messages (
        chat TEXT NOT NULL, id TEXT NOT NULL, sender TEXT NOT NULL, mine INTEGER NOT NULL,
        time INTEGER NOT NULL, text TEXT NOT NULL, media TEXT, PRIMARY KEY (chat, id)
    );
    CREATE INDEX IF NOT EXISTS message_time ON messages (chat, time);
"""

# Columns that databases of earlier versions lack.
_ADDED = (("account", "voice", "INTEGER NOT NULL DEFAULT 0"), ("messages", "media", "TEXT"))


@contextmanager
def _database():
    try:
        with private_database(data_path("whatsapp.sqlite3"), _SCHEMA) as db:
            for table, column, kind in _ADDED:
                if column not in {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
            yield db
    except (OSError, sqlite3.Error) as exc:
        raise WhatsAppError("No se pudieron leer o guardar los mensajes de WhatsApp.") from exc


def account() -> dict | None:
    with _database() as db:
        row = db.execute("SELECT jid, name, notify, voice FROM account").fetchone()
    return dict(row) if row else None


def set_notify(notify: bool, voice: bool | None = None) -> None:
    with _database() as db:
        db.execute("UPDATE account SET notify=?, voice=COALESCE(?, voice)", (notify, voice))


def forget() -> None:
    """Credentials, contacts and messages. Nothing of the account stays here."""
    folder = credentials()
    if folder.is_symlink():
        raise WhatsAppError("La carpeta de credenciales de WhatsApp no es segura. Revísala antes de continuar.")
    try:
        if folder.exists():
            shutil.rmtree(folder)
    except OSError as exc:
        raise WhatsAppError("No pude borrar las credenciales de WhatsApp de este equipo.") from exc
    with _database() as db:
        for table in ("account", "aliases", "contacts", "chats", "messages"):
            db.execute(f"DELETE FROM {table}")


def credentials() -> Path:
    return data_path("whatsapp")


# --- What arrives from the bridge ---

def _canonical(db, jid: str) -> str:
    row = db.execute("SELECT pn FROM aliases WHERE lid=?", (jid,)).fetchone()
    return row["pn"] if row else jid


def _alias(db, alias: dict | None) -> None:
    """WhatsApp may call the same person by phone and by LID. Join both histories."""
    if not alias or _canonical(db, alias["lid"]) == alias["pn"]:
        return
    lid, pn = alias["lid"], alias["pn"]
    db.execute("INSERT OR REPLACE INTO aliases VALUES (?, ?)", (lid, pn))
    if row := db.execute("SELECT * FROM contacts WHERE id=?", (lid,)).fetchone():
        _contact(db, pn, row["name"], row["notify"])
        db.execute("DELETE FROM contacts WHERE id=?", (lid,))
    if row := db.execute("SELECT * FROM chats WHERE id=?", (lid,)).fetchone():
        db.execute("""INSERT INTO chats VALUES (:pn, :name, :muted, :unread, :time) ON CONFLICT (id) DO UPDATE SET
                      name=CASE chats.name WHEN '' THEN excluded.name ELSE chats.name END,
                      muted=CASE chats.muted WHEN 0 THEN excluded.muted ELSE chats.muted END,
                      unread=chats.unread + excluded.unread, time=MAX(chats.time, excluded.time)""",
                   {**dict(row), "pn": pn})
        db.execute("DELETE FROM chats WHERE id=?", (lid,))
    db.execute("UPDATE OR IGNORE messages SET chat=? WHERE chat=?", (pn, lid))
    db.execute("DELETE FROM messages WHERE chat=?", (lid,))
    db.execute("UPDATE messages SET sender=? WHERE sender=?", (pn, lid))


def _contact(db, jid: str, name: str = "", notify: str = "") -> None:
    db.execute("""INSERT INTO contacts VALUES (?, ?, ?) ON CONFLICT (id) DO UPDATE SET
                  name=CASE excluded.name WHEN '' THEN contacts.name ELSE excluded.name END,
                  notify=CASE excluded.notify WHEN '' THEN contacts.notify ELSE excluded.notify END""",
               (jid, clean(name, 80), clean(notify, 80)))


def _message(db, item: dict, own: str, now: float) -> str | None:
    """Store one message. Returns its chat when it is new."""
    _alias(db, item["alias"])
    chat, sender = _canonical(db, item["chat"]), _canonical(db, item["sender"])
    if item["name"] and sender:
        _contact(db, sender, notify=item["name"])
    if item["time"] < now - KEEP_DAYS * 86400:
        return None
    if not db.execute("""INSERT OR IGNORE INTO messages (chat, id, sender, mine, time, text, media)
                         VALUES (?, ?, ?, ?, ?, ?, ?)""", (
        chat, item["id"], sender, item["mine"], item["time"], item["text"],
        json.dumps(item["media"]) if item.get("media") else None,
    )).rowcount:
        return None
    db.execute("INSERT OR IGNORE INTO chats (id) VALUES (?)", (chat,))
    db.execute("UPDATE chats SET time=MAX(time, ?) WHERE id=?", (item["time"], chat))
    if not item.get("history"):
        # Answering from any device means that the chat was read.
        unread = "0" if item["mine"] or chat == own else "unread + 1"
        db.execute(f"UPDATE chats SET unread={unread} WHERE id=?", (chat,))
    return chat


def _store(db, event: str, item: dict, account, now: float) -> dict | None:
    """Keep one item. Returns its notice, if it deserves one."""
    own = account["jid"] if account else ""
    if event == "aliases":
        _alias(db, item)
    elif event == "contacts":
        _alias(db, item["alias"])
        _contact(db, _canonical(db, item["id"]), item["name"], item["notify"])
    elif event == "chats":
        _alias(db, item.get("alias"))
        jid = _canonical(db, item["id"])
        db.execute("INSERT OR IGNORE INTO chats (id) VALUES (?)", (jid,))
        for key in ("muted", "unread"):
            if key in item:
                db.execute(f"UPDATE chats SET {key}=? WHERE id=?", (int(item[key]), jid))
        if item.get("name"):
            db.execute("UPDATE chats SET name=? WHERE id=?", (clean(item["name"], 80), jid))
        if item.get("time"):
            db.execute("UPDATE chats SET time=MAX(time, ?) WHERE id=?", (int(item["time"]), jid))
    elif event == "deleted":
        jid = _canonical(db, item["id"])
        db.execute("DELETE FROM chats WHERE id=?", (jid,))
        db.execute("DELETE FROM messages WHERE chat=?", (jid,))
    elif event == "removed":
        db.execute("DELETE FROM messages WHERE chat=? AND id=?", (_canonical(db, item["chat"]), item["id"]))
    elif event == "reads":
        # Read up to that message on another device. What arrived later is still unread.
        chat = _canonical(db, item["chat"])
        if row := db.execute("SELECT time FROM messages WHERE chat=? AND id=?", (chat, item["id"])).fetchone():
            db.execute("""UPDATE chats SET unread=MIN(unread, (
                          SELECT COUNT(*) FROM messages WHERE chat=? AND mine=0 AND time > ?)) WHERE id=?""",
                       (chat, row["time"], chat))
    elif event == "changes":
        db.execute("UPDATE messages SET text=?, media=CASE WHEN ? THEN NULL ELSE media END WHERE chat=? AND id=?",
                   (item["text"], bool(item.get("removed")), _canonical(db, item["chat"]), item["id"]))
    elif event == "messages":
        chat = _message(db, item, own, now)
        if not chat or not item["live"] or item["mine"] or chat == own or chat.endswith("@g.us"):
            return None
        muted = db.execute("SELECT muted FROM chats WHERE id=?", (chat,)).fetchone()["muted"]
        if account and account["notify"] and 0 <= muted <= now * 1000:
            return {"chat": chat, "name": _names(db, own)(chat), "text": item["text"], "id": item["id"],
                    "saved": _saved(db, chat)}
    return None


def store(event: str, items: list[dict], now: float | None = None) -> list[dict]:
    """Keep a batch. Returns the messages worth a notice: new, live, from a person and not muted."""
    now = time.time() if now is None else now
    notices, kept = [], []
    with _database() as db:
        saved = db.execute("SELECT * FROM account").fetchone()
        db.execute("BEGIN")  # Otherwise each savepoint would be written to disk on its own.
        for item in items:
            db.execute("SAVEPOINT item")
            try:
                if notice := _store(db, event, item, saved, now):
                    notices.append(notice)
                kept.append(item)
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
                # Written by others: one bad item must not lose the rest nor end the session.
                db.execute("ROLLBACK TO item")
                print(f"kore: whatsapp: {event}: {type(exc).__name__}", file=sys.stderr, flush=True)
            db.execute("RELEASE item")
        if event == "messages":
            db.execute("DELETE FROM messages WHERE time < ?", (now - KEEP_DAYS * 86400,))
            for chat in {_canonical(db, item["chat"]) for item in kept}:
                db.execute("""DELETE FROM messages WHERE chat=? AND id NOT IN (
                              SELECT id FROM messages WHERE chat=? ORDER BY time DESC, rowid DESC LIMIT ?)""",
                           (chat, chat, KEEP_MESSAGES))
    return notices


# --- What the user can ask for ---

@dataclass(frozen=True)
class Chat:
    jid: str
    name: str
    unread: int = 0
    time: int = 0

    @property
    def group(self) -> bool:
        return self.jid.endswith("@g.us")

    @property
    def detail(self) -> str:
        """Tells apart two people with the same name."""
        if self.group:
            return "grupo"
        user, _, server = self.jid.partition("@")
        return f"número terminado en {user[-4:]}" if server == "s.whatsapp.net" else "número oculto"


@dataclass(frozen=True)
class Message:
    sender: str
    mine: bool
    time: int
    text: str

    def line(self) -> str:
        return f"[{datetime.fromtimestamp(self.time):%d/%m %H:%M}] {self.sender}: {clean(self.text, 1500, lines=True)}"


def _names(db, own: str):
    def name(jid: str) -> str:
        if jid == own:
            return "Tú"
        contact = db.execute("SELECT * FROM contacts WHERE id=?", (jid,)).fetchone()
        chat = db.execute("SELECT name FROM chats WHERE id=?", (jid,)).fetchone()
        user, _, server = jid.partition("@")
        return ((contact and contact["name"]) or (chat and chat["name"]) or (contact and contact["notify"])
                or ("Grupo sin nombre" if server == "g.us" else f"+{user}" if server == "s.whatsapp.net"
                    else "Contacto sin nombre"))
    return name


def _saved(db, jid: str) -> bool:
    """Whether the name was given by the user and not by the other person."""
    return db.execute("""SELECT 1 FROM contacts WHERE id=:jid AND name != '' UNION
                         SELECT 1 FROM chats WHERE id=:jid AND name != ''""", {"jid": jid}).fetchone() is not None


def stored(chat: str, ids: list[str]) -> list[dict]:
    """Those messages as they are now: they may have been edited or deleted since they arrived."""
    with _database() as db:
        rows = [db.execute("SELECT text, media, time FROM messages WHERE chat=? AND id=?",
                           (_canonical(db, chat), number)).fetchone() for number in ids]
    return [{"text": row["text"], "media": json.loads(row["media"]) if row["media"] else None}
            for row in sorted(filter(None, rows), key=lambda row: row["time"])]


def unread(chat: str) -> bool:
    with _database() as db:
        row = db.execute("SELECT unread FROM chats WHERE id=?", (_canonical(db, chat),)).fetchone()
    return bool(row and row["unread"])


def canonical(jids: set[str]) -> set[str]:
    with _database() as db:
        return {_canonical(db, jid) for jid in jids}


def _attended(event: str, items: list[dict]) -> set[str]:
    """Chats that another device has just read or answered. Kore's own messages do not come from the bridge."""
    if event == "reads":
        return {item["chat"] for item in items}
    if event == "messages":
        return {item["chat"] for item in items if item["mine"] and not item.get("history")}
    if event == "chats":
        return {item["id"] for item in items if item.get("unread") == 0 and "time" not in item}
    return set()


def conversation(chat: Chat, limit: int) -> tuple[Chat, list[dict]]:
    """The chat as it is called now and its last messages, for its window."""
    with _database() as db:
        jid = _canonical(db, chat.jid)
        rows = db.execute("SELECT * FROM messages WHERE chat=? ORDER BY time DESC, rowid DESC LIMIT ?",
                          (jid, limit)).fetchall()
        found = Chat(jid, _names(db, _own(db))(jid))
    return found, [{"id": row["id"], "mine": bool(row["mine"]), "time": row["time"], "text": row["text"],
                    "media": json.loads(row["media"]) if row["media"] else None} for row in reversed(rows)]


def _own(db) -> str:
    row = db.execute("SELECT jid FROM account").fetchone()
    if not row:
        raise WhatsAppError("Vincula tu WhatsApp en ⚙ → WhatsApp.")
    return row["jid"]


def chats(*, unread: bool = False, limit: int = 10) -> list[Chat]:
    with _database() as db:
        name = _names(db, _own(db))
        where = "unread != 0" if unread else "time > 0"
        rows = db.execute(f"SELECT * FROM chats WHERE {where} ORDER BY time DESC LIMIT ?", (limit,)).fetchall()
        return [Chat(row["id"], name(row["id"]), max(1, row["unread"]) if row["unread"] else 0, row["time"])
                for row in rows]


def read(jid: str, limit: int = 15) -> list[Message]:
    with _database() as db:
        name = _names(db, _own(db))
        rows = db.execute("SELECT * FROM messages WHERE chat=? ORDER BY time DESC, rowid DESC LIMIT ?",
                          (_canonical(db, jid), limit)).fetchall()  # The list may have the other identity.
        return [Message("Tú" if row["mine"] else name(row["sender"]), bool(row["mine"]), row["time"], row["text"])
                for row in reversed(rows)]


_EVERYONE = """SELECT ids.id, chats.name, COALESCE(chats.time, 0) AS time FROM
               (SELECT id FROM chats UNION SELECT id FROM contacts UNION SELECT jid FROM account) AS ids
               LEFT JOIN chats ON chats.id = ids.id ORDER BY time DESC"""


def find(query: str, *, group: bool = False) -> tuple[list[Chat], list[Chat]]:
    """As _named, and «mi hermana» is also who the user said it is. A contact with that name comes first."""
    exact, partial = _named(query, group=group)
    words = query.split()
    count, names = (0, []) if exact or group else memory.called(words)
    if not names or count != len(words):
        return exact, partial
    for name in names:
        same, close = _named(name)
        exact += same
        partial += close
    exact, partial = ([*{chat.jid: chat for chat in found}.values()] for found in (exact, partial))
    if len(names) > 1 or (exact and _named(query)[1]):
        # Several people fit, even if only one has that exact name.
        return [], [*{chat.jid: chat for chat in [*exact, *partial]}.values()]
    return exact, partial


def _named(query: str, *, group: bool = False) -> tuple[list[Chat], list[Chat]]:
    """Chats and contacts called exactly that, and those that only contain it. Never guesses between them."""
    wanted = normalize(query).strip("¿?¡!.,;:«»\"' ")
    if not wanted:
        return [], []
    exact, partial, person = [], [], False
    with _database() as db:
        own = _own(db)
        name = _names(db, own)
        for row in db.execute(_EVERYONE).fetchall():
            jid = row["id"]
            label = name(jid)
            contact = db.execute("SELECT * FROM contacts WHERE id=?", (jid,)).fetchone()
            called = {normalize(label), *({"yo", "mi", "mi mismo", "mi misma"} if jid == own else ())}
            # The public name is chosen by the other person: it never counts as exact.
            public = normalize(contact["notify"]) if contact else ""
            saved = jid == own or (contact and contact["name"]) or row["name"]
            if wanted in called and saved:
                exact.append(Chat(jid, label, time=row["time"]))
            elif any(all(any(part.startswith(word) for part in text.split()) for word in wanted.split())
                     for text in {*called, public} if text):
                partial.append(Chat(jid, label, time=row["time"]))
                person = person or bool(contact and contact["name"])
    if person and not group and all(chat.group for chat in exact):
        return [], exact + partial  # Anyone can name a group like a contact of the user.
    return exact, partial


def _similar(query: str) -> list[Chat]:
    """Names the user knows that sound close to a badly transcribed one, best first."""
    wanted = " ".join(normalize(query).strip("¿?¡!.,;:«»\"' ").split())
    if not wanted:
        return []
    found = []
    with _database() as db:
        own = _own(db)
        name = _names(db, own)
        for row in db.execute(_EVERYONE).fetchall():
            if row["id"] == own or not _saved(db, row["id"]):
                continue
            label = name(row["id"])
            words = normalize(label).split()
            score = max(SequenceMatcher(None, wanted, text).ratio()
                        for text in (" ".join(words), " ".join(words[:len(wanted.split())])))
            if score >= SIMILAR:
                found.append((score, Chat(row["id"], label, time=row["time"])))
    return [chat for _, chat in sorted(found, key=lambda item: -item[0])]


def leading_name(words: list[str]) -> int:
    """How many of the first words name somebody the user knows: the most that fit, only whole words."""
    plain = [normalize(word).strip("¿?¡!.,;:«»\"'()") for word in words[:8]]
    with _database() as db:
        own = _own(db)
        name = _names(db, own)
        labels = [set(normalize(name(row["id"])).split()) for row in db.execute(_EVERYONE).fetchall()
                  if row["id"] != own and _saved(db, row["id"])]
    for count in range(len(plain), 0, -1):
        wanted = set(plain[:count]) - {""}
        if wanted - _NOT_ALONE and any(wanted <= label for label in labels):
            return count
    if count := memory.called(words)[0]:
        return count
    # «a mí» is the user, but «a mi hermana» is not.
    if plain[:2] in (["mi", "mismo"], ["mi", "misma"]):
        return 2
    return int(plain[:1] == ["mi"] and (normalize(words[0]) != "mi" or "í" in words[0].lower()))


def candidates(spoken: str) -> list[Chat]:
    """Who a dictated name may be. The user must confirm it, even when there is only one."""
    name = re.sub(r"^(?:el )?grupo (?:de )?(?=.)", "", spoken.strip(), flags=re.IGNORECASE)
    exact, partial = find(name, group=name != spoken.strip())
    return exact or partial or _similar(name)


def saved(jid: str) -> bool:
    """Whether the user gave that chat its name. Their own chat counts."""
    with _database() as db:
        return jid == _own(db) or _saved(db, jid)


@dataclass(frozen=True)
class SendMessage:
    """One text for one chat. The recipient is fixed before asking."""
    chat: Chat
    text: str
    # Chosen before sending: WhatsApp drops a repeated ID, so nothing can arrive twice.
    id: str = field(default_factory=lambda: "3EB0" + secrets.token_hex(9).upper())

    def describe(self) -> tuple[str, str]:
        return (f"¿Envío este WhatsApp a {self.chat.name}?",
                f"Para: {self.chat.name} ({self.chat.detail})\n\n{self.text}")


# --- The process ---

def bridge_folder() -> Path:
    return Path(os.getenv("KORE_WHATSAPP_BRIDGE") or Path(__file__).resolve().parents[2] / "integrations/whatsapp")


def _command() -> list[str]:
    node, folder = shutil.which("node"), bridge_folder()
    if not node or not (folder / "node_modules/@whiskeysockets/baileys").is_dir():
        raise WhatsAppError(DETAILS["missing"], "missing")
    if not shutil.which("qrencode") and not account():
        raise WhatsAppError(DETAILS["no_qr"], "no_qr")
    own = credentials()
    own.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if own.is_symlink():
        raise WhatsAppError(DETAILS["storage"], "storage")
    own.mkdir(mode=0o700, exist_ok=True)
    own.chmod(0o700)
    # Third-party code: no other files, no programs and none of Kore's keys.
    # Since Node 25 the network needs its own permission, and earlier versions reject the option.
    network = ["--allow-net"] if subprocess.run(
        [node, "--allow-net", "-e", "0"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, timeout=10, check=False).returncode == 0 else []
    return [node, "--permission", *network, f"--allow-fs-read={folder.resolve()}", f"--allow-fs-read={own}",
            f"--allow-fs-write={own}", str(folder.resolve() / "bridge.mjs"), str(own)]


async def _picture(text: str) -> str:
    try:
        process = await asyncio.create_subprocess_exec(
            "qrencode", "-t", "PNG", "-s", "6", "-m", "3", "-o", "-", stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    except OSError:
        return ""
    png, _ = await process.communicate(text.encode())
    return "data:image/png;base64," + b64encode(png).decode() if png else ""


class Bridge:
    """Keeps the linked session alive. A failure here never reaches the rest of Kore."""
    def __init__(self, scheduler, command=_command):
        self.scheduler = scheduler
        self.command = command
        self.state = "off"
        self.qr = ""
        self.linking = False
        self.stopped = False
        self.process = None
        self.wake = asyncio.Event()
        self.idle = asyncio.Event()
        self.idle.set()
        self.waiting: dict[str, asyncio.Future] = {}
        self.parts: dict[str, bytearray] = {}  # Files being downloaded.
        self.closed = False  # WhatsApp confirmed the last unlink.
        self.failures = 0
        self.arrived = lambda notices: None
        self.elsewhere = None  # Told which chats were read or answered on another device.
        self.forgotten = lambda: None  # The account is gone: open chats must drop what they keep of it.

    async def run(self) -> None:
        while True:
            self.wake.clear()
            delay = None
            try:
                if not self.stopped and (self.linking or await asyncio.to_thread(account)):
                    await self._session()
                    if self.state not in _FINAL and not self.stopped:
                        self.failures += 1
                        delay = min(300, 5 * 2 ** min(self.failures, 6))
                        self.state = "waiting"
            except (ProviderError, OSError, ValueError, KeyError, TypeError) as exc:
                # Never its text: it could quote a message.
                print(f"kore: whatsapp: {type(exc).__name__}", file=sys.stderr, flush=True)
                self.failures += 1
                delay = min(300, 5 * 2 ** min(self.failures, 6))
                if self.state not in _FINAL:
                    self.state = "waiting"
            with suppress(TimeoutError):
                await asyncio.wait_for(self.wake.wait(), delay)

    async def _session(self) -> None:
        try:
            command = await asyncio.to_thread(self.command)
        except WhatsAppError as exc:
            self.state, self.stopped, self.linking = exc.code if exc.code in _FINAL else "missing", True, False
            return
        except subprocess.TimeoutExpired as exc:
            raise OSError("node did not answer") from exc
        if self.stopped:  # Unlinked while preparing.
            return
        self.idle.clear()
        self.state = "connecting"
        try:
            self.process = await asyncio.create_subprocess_exec(
                *command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, limit=LINE_LIMIT,
                env={key: os.environ[key] for key in ("PATH", "HOME", "LANG", "TZ") if key in os.environ})
            while line := await self.process.stdout.readline():
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    await self._event(event)
        finally:
            process, self.process = self.process, None
            self.qr = ""
            for future in self.waiting.values():
                if not future.done():
                    future.set_result({"outcome": "unknown"})
            if process:
                with suppress(ProcessLookupError):
                    process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), 5)
                except TimeoutError:
                    process.kill()
                    await process.wait()
            self.idle.set()

    async def _event(self, event: dict) -> None:
        kind = event.get("event")
        if kind == "qr":
            self.qr = await _picture(event["qr"])
            self.state = "qr"
        elif kind == "result":
            future = self.waiting.get(event.get("request"))
            if future and not future.done():
                future.set_result(event)
        elif kind == "state":
            await self._state(event)
        elif kind in {"aliases", "contacts", "chats", "deleted", "removed", "reads", "changes", "messages"}:
            notices = await asyncio.to_thread(store, kind, event["items"])
            if notices:
                self.arrived(notices)
            if self.elsewhere and (found := _attended(kind, event["items"])):
                for chat in await asyncio.to_thread(canonical, found):
                    await self.elsewhere(chat)
        elif kind == "part" and event.get("request") in self.parts:
            self.parts[event["request"]] += b64decode(event["data"])

    async def _state(self, event: dict) -> None:
        state = event["state"]
        if state == "open":
            await asyncio.to_thread(self._connected, event)
            self.linking, self.failures, self.qr = False, 0, ""
        elif state in _FINAL:
            self.linking, self.stopped, self.qr = False, True, ""
            if state == "logged_out" and self.state != "leaving":
                await asyncio.to_thread(forget)
                self.forgotten()
            if state != "expired" and self.state != "leaving":
                await self.scheduler.announce("WhatsApp desconectado", DETAILS[state])
        if self.state == "leaving":
            self.closed = state == "logged_out"
        elif state in DETAILS:
            self.state = state

    @staticmethod
    def _connected(event: dict) -> None:
        jid, name = event["id"], clean(event.get("name") or "", 80)
        with _database() as db:
            db.execute("""INSERT INTO account (id, jid, name, notify) VALUES (1, ?, ?, 1)
                          ON CONFLICT (id) DO UPDATE SET jid=excluded.jid, name=excluded.name""", (jid, name))
            if event.get("lid"):
                _alias(db, {"lid": event["lid"], "pn": jid})

    # --- Requests of the panel and the chat ---

    def link(self) -> None:
        """Start, or start again after a stop."""
        self.linking = self.linking or self.state != "open"
        self.stopped, self.failures = False, 0
        if self.process is None:
            self.state = "connecting"
        self.wake.set()

    async def unlink(self) -> bool:
        """True when no device stays linked: WhatsApp confirmed it or there was none."""
        self.closed = self.process is None and await asyncio.to_thread(account) is None
        self.stopped, self.linking = True, False
        if self.process:
            self.state = "leaving"
            await self._write({"action": "logout"})
            try:
                await asyncio.wait_for(self.idle.wait(), 15)
            except TimeoutError:
                with suppress(ProcessLookupError, AttributeError):
                    self.process.kill()
                await self.idle.wait()
        self.state = "off"
        await asyncio.to_thread(forget)
        self.forgotten()
        return self.closed

    async def _write(self, command: dict) -> None:
        with suppress(ConnectionError, AttributeError):
            self.process.stdin.write((json.dumps(command) + "\n").encode())
            await self.process.stdin.drain()

    async def _request(self, command: dict, limit: float, request: str = "") -> dict:
        request = request or secrets.token_hex(8)
        future = self.waiting[request] = asyncio.get_running_loop().create_future()
        try:
            await self._write({**command, "request": request})
            return await asyncio.wait_for(future, limit)
        except TimeoutError:
            return {"outcome": "unknown"}
        finally:
            del self.waiting[request]

    async def media(self, media: dict) -> bytes:
        """Download one file. Only when the user asks for it or has its chat in view."""
        kind = media.get("kind", "audio")
        if self.state != "open" or not self.process:
            raise WhatsAppError("WhatsApp no está conectado. No pude descargar el archivo.")
        request = secrets.token_hex(8)
        self.parts[request] = bytearray()
        try:
            reply = await self._request({"action": "media", "media": {
                key: media.get(key, "") for key in ("url", "directPath", "mediaKey")} | {"kind": kind}},
                VIDEO_TIMEOUT if kind == "video" else MEDIA_TIMEOUT, request)
            data = bytes(self.parts[request])
        finally:
            del self.parts[request]
        if reply.get("outcome") == "large":
            raise WhatsAppError("Ese archivo es demasiado grande. Ábrelo en tu teléfono.")
        if reply.get("outcome") != "media" or len(data) != reply.get("size"):
            raise WhatsAppError("No pude descargar el archivo. Ábrelo en tu teléfono.")
        return data

    async def send(self, message: SendMessage) -> str:
        """Try once. Returns what is known about the delivery and never repeats it."""
        if self.state != "open" or not self.process:
            raise WhatsAppError("WhatsApp no está conectado. No envié el mensaje.")
        outcome = (await self._request({"action": "send", "chat": message.chat.jid, "text": message.text,
                                        "id": message.id}, SEND_TIMEOUT)).get("outcome")
        if outcome == "sent":
            with suppress(ProviderError):  # It was sent: a local failure must not suggest repeating it.
                await asyncio.to_thread(store, "messages", [{
                    "id": message.id, "chat": message.chat.jid, "sender": "", "mine": True, "name": "",
                    "time": int(time.time()), "text": message.text, "live": False, "alias": None}])
            return f"Enviado a {message.chat.name}: «{message.text}»"
        if outcome == "unknown":
            return (f"No pude confirmar si el mensaje para {message.chat.name} se envió. "
                    "Revisa el chat en tu teléfono antes de repetirlo.")
        raise WhatsAppError("WhatsApp no está conectado. No envié el mensaje." if outcome == "offline"
                            else "WhatsApp rechazó el mensaje. No se envió.")
