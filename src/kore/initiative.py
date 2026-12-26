"""Suggestions Kore makes by itself. Each one only informs or offers buttons; nothing runs unasked."""
import asyncio
import json
import os
import re
import sqlite3
import sys
from contextlib import contextmanager, suppress
from datetime import date, datetime, timedelta
from pathlib import Path

from . import activity, deadlines, hyprland, mail, reminders
from .catalog import AppError
from .config import Suggestions, load_speech_output, load_suggestions, save_suggestions
from .notify import MESSAGE
from .providers import ProviderError
from .scheduler import NOTICE_LIMIT
from .storage import data_path, private_database

SETTLE = 5  # Steam and VS Code open and rename windows while they start.
PULSE = 60
OFFER_LIMIT = 600
AGAIN = 3 * 3600
QUIET = 600  # Between suggestions that no action of the user triggered.
USAGE = 2 * 3600
IDLE = 300
LATER = 900
MAX_RETRY = 60
_CODE = {"com.microsoft.vscode", "code"}
_USER_EVENTS = {"activewindow", "workspace", "openwindow", "closewindow", "movewindow"}
_MUTE = {"mute": "Hoy no preguntes"}

_SCHEMA = """
    CREATE TABLE IF NOT EXISTS initiative (
        kind TEXT PRIMARY KEY, last REAL NOT NULL DEFAULT 0, muted TEXT NOT NULL DEFAULT ''
    );
"""


class InitiativeError(ProviderError):
    def __init__(self, message: str):
        super().__init__("initiative_error", message)


@contextmanager
def _database():
    try:
        with private_database(data_path("assistant.sqlite3"), _SCHEMA) as db:
            yield db
    except (OSError, sqlite3.Error) as exc:
        raise InitiativeError("No se pudo leer o guardar el estado de las sugerencias.") from exc


def _last(kind: str) -> float:
    with _database() as db:
        row = db.execute("SELECT last FROM initiative WHERE kind=?", (kind,)).fetchone()
    return row["last"] if row else 0


def _mark(kind: str, now: float) -> None:
    with _database() as db:
        db.execute("INSERT INTO initiative (kind, last) VALUES (?, ?) "
                   "ON CONFLICT (kind) DO UPDATE SET last=excluded.last", (kind, now))


def _mute(kind: str, today: date) -> None:
    with _database() as db:
        db.execute("INSERT INTO initiative (kind, muted) VALUES (?, ?) "
                   "ON CONFLICT (kind) DO UPDATE SET muted=excluded.muted", (kind, today.isoformat()))


def _muted(kind: str, today: date) -> bool:
    with _database() as db:
        return db.execute("SELECT 1 FROM initiative WHERE kind IN (?, 'all') AND muted=?",
                          (kind, today.isoformat())).fetchone() is not None


def _family(window_class: str) -> str:
    name = window_class.casefold()
    return "games" if name == "steam" else "projects" if name in _CODE else ""


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


class Initiative:
    def __init__(self, assistant):
        self.assistant = assistant
        self.scheduler = assistant.scheduler
        self.settings = load_suggestions()
        self.changed = asyncio.Event()
        self.windows: dict[str, tuple[str, str]] = {}  # Address: class and title.
        self.session: dict[str, str] = {}
        self.asking: set[str] = set()
        self.active = False
        self.cursor = ""
        self.pulsed = self.used = self.rest = 0.0

    def now(self) -> float:
        return self.scheduler.clock()

    def today(self) -> date:
        return datetime.fromtimestamp(self.now()).date()

    def configure(self, settings: Suggestions) -> None:
        save_suggestions(settings)
        self.settings = settings
        self.changed.set()

    def silence(self) -> None:
        _mute("all", self.today())

    async def run(self) -> None:
        """Turned off, it neither watches windows nor reads mail."""
        while True:
            self.changed.clear()
            tasks = [asyncio.create_task(self._keep(work)) for work in (self.listen, self.pulses, self.scans)
                     ] if self.settings.enabled else []
            try:
                await self.changed.wait()
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    async def _keep(self, work) -> None:
        """One failing source must not stop the others or the reminders."""
        while True:
            try:
                await work()
            except Exception as exc:  # noqa: BLE001 - Reported; the source starts again.
                self._log(exc)
            await asyncio.sleep(MAX_RETRY)

    @staticmethod
    def _log(exc: Exception) -> None:
        print(f"kore: iniciativa: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)

    # Windows
    async def listen(self) -> None:
        wait = 2
        while True:
            writer = None
            try:
                self.session = await asyncio.to_thread(activity.session)
                env = os.environ | self.session
                signature = env.get("HYPRLAND_INSTANCE_SIGNATURE", "")
                if not env.get("XDG_RUNTIME_DIR") or not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", signature):
                    raise OSError("no session")
                path = Path(env["XDG_RUNTIME_DIR"]) / "hypr" / signature / ".socket2.sock"
                reader, writer = await asyncio.open_unix_connection(str(path))
                # What was already open is not news.
                rows = await asyncio.to_thread(hyprland._query, "clients", self.session)
                self.windows = {str(row.get("address", "")).removeprefix("0x"):
                                (str(row.get("class", "")), str(row.get("title", ""))) for row in rows}
                wait = 2
                while line := await reader.readline():
                    self.event(line.decode("utf-8", "replace").rstrip("\n"))
            except (OSError, ValueError, AppError):
                pass  # The compositor is not there yet, or it restarted.
            finally:
                if writer:
                    writer.close()
            await asyncio.sleep(wait)
            wait = min(wait * 2, MAX_RETRY)

    def event(self, line: str) -> None:
        name, _, data = line.partition(">>")
        if name in _USER_EVENTS:
            self.active = True
        if name == "openwindow" and data.count(",") >= 3:
            address, _, window_class, title = data.split(",", 3)
            family = _family(window_class)
            first = family and family not in {_family(c) for c, _ in self.windows.values()}
            self.windows[address] = (window_class, title)
            if first and getattr(self.settings, family) and family not in self.asking:
                self.asking.add(family)
                self.scheduler.spawn(self._ask(family))
        elif name == "windowtitlev2":
            address, _, title = data.partition(",")
            if address in self.windows:
                self.windows[address] = (self.windows[address][0], title)
        elif name == "closewindow":
            window_class, title = self.windows.pop(data, ("", ""))
            if self.settings.git and _family(window_class) == "projects":
                self.scheduler.spawn(self._unsaved(title))

    def _titles(self, family: str) -> list[str]:
        return [title for window_class, title in self.windows.values() if _family(window_class) == family]

    async def _ask(self, family: str) -> None:
        try:
            await asyncio.sleep(SETTLE)
            if (not self._titles(family) or _muted(family, self.today())
                    or self.now() - _last(family) < AGAIN):
                return
            await (self._ask_game() if family == "games" else self._ask_project())
        finally:
            self.asking.discard(family)

    async def _ask_game(self) -> None:
        if (any(c.startswith("steam_app_") for c, _ in self.windows.values())
                or await asyncio.to_thread(activity.game_starting)):
            return
        games = await asyncio.to_thread(activity.recent_games)
        if not games:
            return
        chosen = await self._offer("games", "¿A qué vas a jugar?", f"Lo último fue {games[0].name}.",
                                   [game.name for game in games])
        if chosen is not None:
            await self._open(games[chosen])

    async def _ask_project(self) -> None:
        projects = await asyncio.to_thread(activity.recent_projects)
        titles = self._titles("projects")
        current = next(filter(None, (activity.project_of(title, projects) for title in titles)), None)
        others = [project for project in projects if project != current][:3]
        if not others:
            return
        if current:
            title, body = f"Estás en {current.name}. ¿Seguimos ahí o cambias?", "Puedes abrir otro proyecto:"
        else:
            title, body = "¿En qué proyecto trabajamos?", f"Lo último fue {others[0].name}."
        chosen = await self._offer("projects", title, body, [project.name for project in others])
        if chosen is not None:
            await self._open(others[chosen], reuse=not current and len(titles) == 1)

    async def _unsaved(self, title: str) -> None:
        projects = await asyncio.to_thread(activity.recent_projects)
        project = activity.project_of(title, projects)
        if not project or any(activity.project_of(other, projects) == project for other in self._titles("projects")):
            return
        state = await asyncio.to_thread(activity.git_state, project.path)
        kind = f"git:{project.path}"
        if (not state or not state.summary() or _muted("git", self.today())
                or self.now() - _last(kind) < AGAIN):
            return
        text = f"{project.name} tiene {state.summary()}"
        answer = await self._show(kind, "Trabajo sin guardar en git", f"{text}.",
                                  {"tomorrow": "Recuérdamelo mañana", "open": "Reabrir"}, spoken=f"{text}.")
        if answer == "tomorrow":
            await self._remind(f"Guardar en git: {text}")
        elif answer == "open":
            await self._open(project)

    async def _open(self, target, **options) -> None:
        try:
            await asyncio.to_thread(lambda: target.open(self.session, **options))
        except (AppError, OSError, ValueError, activity.subprocess.SubprocessError) as exc:
            self._log(exc)
            await self.scheduler.announce("No se pudo abrir", f"No pude abrir {target.name}.")

    # Notices
    async def _offer(self, kind: str, title: str, body: str, names: list[str]) -> int | None:
        labels = {str(i): mail.clean(name, 40) for i, name in enumerate(names)}
        answer = await self._show(kind, title, body, labels | _MUTE, spoken=title)
        return int(answer) if answer in labels else None

    async def _show(self, kind: str, title: str, body: str, actions: dict[str, str], *, spoken: str,
                    private: bool = False, limit: float = OFFER_LIMIT, told=None) -> str | None:
        """The chosen button, an empty string if ignored, or None if it could not be shown."""
        notice = await self.scheduler.desktop.show(title, body, actions=actions)
        if notice is None:
            return None
        _mark(kind, self.now())
        if told:
            told()
        self.scheduler.spawn(self._sound(spoken, private))
        answer = await self.scheduler.reply(notice, limit)
        if answer == "mute":
            _mute(kind, self.today())
        return answer

    async def _sound(self, text: str, private: bool) -> None:
        output = await asyncio.to_thread(load_speech_output)
        if not self.settings.voice or not output.enabled or (private and not output.read_private):
            await self.scheduler.desktop.play(MESSAGE)
            return
        # The panel pauses the microphone while it speaks. Only without a panel does the daemon speak.
        done = await self._run("/usr/bin/qs", "ipc", "--config", "kore", "call", "kore", "say",
                               text, str(output.volume), limit=5)
        if done not in {"ok", "busy"}:
            await self._run(sys.executable, "-m", "kore.korectl", "speak", limit=60,
                            line=json.dumps({"text": text, "volume": output.volume}) + "\n")

    async def _run(self, *command: str, limit: float, line: str = "") -> str:
        """The output of a helper, or an empty string if it failed."""
        try:
            process = await asyncio.create_subprocess_exec(
                *command, env=os.environ | self.session, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        except OSError:
            return ""
        try:
            out, _ = await asyncio.wait_for(process.communicate(line.encode()), limit)
            return out.decode("utf-8", "replace").strip() if process.returncode == 0 else ""
        except TimeoutError:
            return ""
        finally:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.terminate()
                await process.wait()

    async def _remind(self, text: str, due: float | None = None) -> None:
        if due is None:
            due = datetime.combine(self.today() + timedelta(days=1), datetime.min.time()).replace(hour=10).timestamp()
        await asyncio.to_thread(reminders.add, reminders.Draft("reminder", text[:reminders.MAX_TEXT], int(due)))
        self.scheduler.wake.set()

    # Time
    async def pulses(self) -> None:
        while True:
            await self.pulse()
            await asyncio.sleep(PULSE)

    async def pulse(self) -> None:
        now = self.now()
        if not 0 <= now - self.pulsed <= 3 * PULSE:  # Suspended, or just started.
            self.rest = 0
        self.pulsed = now
        if not await self._in_use(now) or await self._busy_screen():
            return
        if now - _last("any") < QUIET or _muted("any", self.today()):
            return
        for suggest in (self._digest, self._deadline, self._pause):
            if work := await suggest(now):
                _mark("any", now)
                self.scheduler.spawn(work)
                return

    async def _in_use(self, now: float) -> bool:
        try:
            cursor = await asyncio.to_thread(hyprland._hyprctl, "cursorpos", session_environment=self.session)
        except AppError:
            cursor = self.cursor
        used = self.active or bool(self.cursor and cursor != self.cursor)
        self.cursor, self.active = cursor, False
        if used:
            self.used = now
            self.rest = self.rest or now + USAGE
        elif now - self.used >= IDLE:
            self.rest = 0
        return used

    async def _busy_screen(self) -> bool:
        try:
            rows = await asyncio.to_thread(hyprland._query, "clients", self.session)
        except AppError:
            return False
        return any(isinstance(row.get("fullscreen"), int) and row["fullscreen"] & 2 and row.get("visible", True)
                   for row in rows)

    async def _digest(self, now: float):
        moment = datetime.fromtimestamp(now)
        if (not self.settings.digest or moment.hour < 5
                or datetime.fromtimestamp(_last("digest")).date() == moment.date()):
            return None
        today = moment.date()
        due = [row for row in await asyncio.to_thread(reminders.pending)
               if datetime.fromtimestamp(row["due"]).date() == today]
        near = [row for row in await asyncio.to_thread(deadlines.pending, today)
                if date.fromisoformat(row["due"]) <= today + timedelta(days=7)] if self.settings.deadlines else []
        unread = 0
        if not self.assistant.watcher.rejected:
            with suppress(mail.MailError):
                if await asyncio.to_thread(mail.account):
                    unread = (await asyncio.to_thread(lambda: mail.latest(unread=True)))[1]
        counts = [_plural(len(due), "recordatorio", "recordatorios")] if due else []
        counts += [_plural(len(near), "vencimiento cercano", "vencimientos cercanos")] if near else []
        counts += [_plural(unread, "correo sin leer", "correos sin leer")] if unread else []
        if not counts:
            _mark("digest", now)
            return None
        summary = "Hoy tienes " + (", ".join(counts[:-1]) + " y " if counts[1:] else "") + counts[-1] + "."
        lines = [f"• {row['text']} · {reminders.spoken(row['due'], now).rpartition(', ')[2]}" for row in due[:4]]
        lines += [f"• {row['sender']}: {deadlines.spoken(row, today)}" for row in near[:4]]
        hello = "Buenos días" if moment.hour < 12 else "Buenas tardes" if moment.hour < 19 else "Buenas noches"

        async def show():
            shown = {row["id"] for row in near[:4]}
            await self._show(
                "digest", hello, "\n".join([summary, *lines]), {}, spoken=f"{hello}. {summary}", limit=NOTICE_LIMIT,
                told=lambda: deadlines.mark_told(
                    [row for row in deadlines.to_tell(today) if row["id"] in shown], today))
        return show()

    async def _deadline(self, now: float):
        if not self.settings.deadlines or not 9 <= datetime.fromtimestamp(now).hour < 21:
            return None
        today = self.today()
        rows = await asyncio.to_thread(deadlines.to_tell, today)
        if not rows:
            return None
        row = rows[0]
        last_day = row["due"] == today.isoformat()
        text = f"Según un correo de {row['sender']}, {deadlines.spoken(row, today)}."

        async def show():
            answer = await self._show(
                "deadline", "Vencimiento cercano", f"{text}\n«{row['subject']}»",
                {"later": "Recuérdamelo en 2 h" if last_day else "Recuérdamelo mañana", "done": "Ya lo resolví"},
                spoken=text, private=True, told=lambda: deadlines.mark_told([row], today))
            if answer == "done":
                deadlines.solve(row["id"])
            elif answer == "later":
                await self._remind(f"Vence el {row['due']}: {row['sender']}, {row['subject']}",
                                   self.now() + 7200 if last_day else None)
        return show()

    async def _pause(self, now: float):
        if not self.settings.breaks or not self.rest or now < self.rest or _muted("breaks", self.today()):
            return None
        self.rest = now + USAGE

        async def show():
            answer = await self._show("breaks", "¿Hacemos una pausa?", "Llevas unas dos horas seguidas.",
                                      {"later": "En 15 min", "mute": "Hoy no"},
                                      spoken="Llevas unas dos horas seguidas. ¿Hacemos una pausa?")
            if answer == "later":
                self.rest = self.now() + LATER
        return show()

    # Mail
    async def scans(self) -> None:
        failures = 0
        watcher = self.assistant.watcher
        while True:
            if self.settings.deadlines and not watcher.rejected:
                try:
                    await deadlines.scan(self.assistant.provider, use_api=self.settings.deadlines_api, now=self.now())
                    failures = 0
                except mail.Rejected:
                    if not watcher.rejected:
                        await watcher.reject()
                except mail.MailError as exc:
                    failures += 1
                    self._log(exc)
            await asyncio.sleep(min(mail.POLL * 2 ** min(failures, 4), mail.MAX_WAIT))
