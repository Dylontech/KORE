"""Tasks for Claude Code: what the user asked for, its review, its own folder and its result. agents.py runs them."""
import os
import re
import shutil
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import activity, review
from .catalog import AppError, fold, normalize
from .commands import CommandAction
from .storage import data_path, private_database

MAX_TASKS = 50
MAX_SHOWN = 30
_STATES = {"proposed": "propuesta", "running": "en marcha", "done": "terminada", "failed": "fallida",
           "cancelled": "cancelada", "interrupted": "interrumpida", "accepted": "aceptada"}
_CRITERIA = "Que pasen las pruebas del proyecto."
_DONE = "Que cumpla el objetivo."
_SOLVED = "Que VS Code deje de señalar esos problemas, sin cambiar más de lo necesario."
_SEVERITIES = {"error": "error", "warning": "aviso", "info": "información", "hint": "sugerencia"}
_CLAUDE = r"claude(?: code)?"
# How the dictation writes «Claude».
_HEARD = r"(?:claude|claud|clod|cloud|clode)(?: (?:code|cod))?"
_PREFIX = r"(?:(?:oye[ ,]+)?kore[ ,:]+)?(?:por favor,? )?(?:puedes )?"
_ORDER = (_PREFIX + r"(?:encarga(?:r?le)?|pide(?:le)?|pedirle|delega(?:r?le)?|asigna(?:r?le)?) (?:(?:una|esta) tarea )?(?:a|en) {name}"
          r"(?: (?:una|esta) tarea)?\s*[:,]?\s+(?P<rest>\S.*)")
_ITEM = r"(?:la )?tarea (?:numero )?(?P<n>\d{{1,9}}) de {name}"
_LIST = _PREFIX + r"(?:(?:cuales son|muestra(?:me)?|lista|dime|ver) )?(?:(?:mis|las) tareas (?:de|para) {name}|que tareas tiene {name})"
_REMOVE = _PREFIX + r"(?:borra|elimina|quita|olvida) " + _ITEM
_START = _PREFIX + r"(?:empieza|inicia|comienza|ejecuta|lanza) (?:con )?" + _ITEM
_STOP = _PREFIX + r"(?:deten|para|cancela|frena|interrumpe) " + _ITEM
_TESTS = r"las pruebas de "
_TEST = _PREFIX + r"(?:prueba |(?:ejecuta|pasa|corre|lanza) " + _TESTS + ")" + _ITEM + r"(?:\s+con:?\s+(?P<command>\S.*))?"
_STOP_TEST = _PREFIX + r"(?:deten|para|cancela|frena|interrumpe) " + _TESTS + _ITEM
_ACCEPT = _PREFIX + r"(?:acepta|aplica|aprueba) " + _ITEM
_SHOW = _PREFIX + r"(?:muestra(?:me)?|ver|como va|que hizo|abre) " + _ITEM
_SECTION = re.compile(r"(?:^|[.;,\n])\s*(?P<key>limites?|criterios?(?: de aceptacion)?)\s*:\s*")
_CURRENT = ("este proyecto", "el proyecto actual")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, state TEXT NOT NULL, path TEXT NOT NULL, branch TEXT NOT NULL,
    base TEXT NOT NULL, goal TEXT NOT NULL, limits TEXT NOT NULL, criteria TEXT NOT NULL, created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    task_id INTEGER PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE, folder TEXT NOT NULL,
    report TEXT NOT NULL DEFAULT '', finished INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS trials (
    task_id INTEGER PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE, command TEXT NOT NULL, digest TEXT NOT NULL,
    state TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '', output TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS commands (path TEXT PRIMARY KEY, command TEXT NOT NULL);
"""


@contextmanager
def _database():
    try:
        with private_database(data_path("tasks.sqlite3"), _SCHEMA) as db:
            yield db
    except (OSError, sqlite3.Error) as exc:
        raise AppError("No se pudieron leer o guardar las tareas de Claude Code.") from exc


def executable() -> str:
    """The service does not have the PATH of the user's terminal."""
    found = shutil.which("claude", path=f"{Path.home()}/.local/bin:/usr/local/bin:/usr/bin")
    if not found:
        raise AppError("No encontré Claude Code. Instálalo, inicia sesión con `claude` y repite la petición.")
    return found


def skills_folder() -> Path:
    return Path(os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "skills"


def workspace(number: int) -> Path:
    return data_path("claude") / str(number)


def _checkout(path: Path) -> tuple[str, str]:
    """Branch and commit a task would start from. Both empty for a folder without git."""
    if Path.home().is_relative_to(path) or data_path("").is_relative_to(path):
        raise AppError(f"{path} contiene tu carpeta personal o los datos de Kore. Elige un proyecto más concreto.")
    top = activity.git(path, "rev-parse", "--show-toplevel")
    if not top:
        if re.search(r"[][*?{}()!\\]", str(path)):  # They would change the rule that keeps it read-only.
            raise AppError(f"La ruta {path} tiene símbolos que no puedo proteger. Cambia el nombre de la carpeta.")
        return "", ""
    if Path(top.strip()) != path.resolve():
        # A folder inside a bigger repository would hand over all of it.
        raise AppError(f"{path} no es la carpeta principal de su repositorio git.")
    branch = activity.git(path, "symbolic-ref", "--short", "-q", "HEAD")
    if not branch:
        raise AppError(f"{path.name} no está en ninguna rama. Cambia a una y repite la petición.")
    commit = activity.git(path, "rev-parse", "--verify", "-q", "HEAD")
    if not commit:
        raise AppError(f"{path.name} todavía no tiene ningún commit.")
    return branch.strip(), commit.strip()


class AgentOrder:
    """What needs the button of the panel."""


class AgentTask(BaseModel, AgentOrder):
    """What the user reviews before Claude Code starts."""
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    path: Path
    branch: str
    base: str  # Empty for a folder without git.
    goal: str = Field(min_length=1, max_length=4000)
    limits: str = ""
    criteria: str = ""

    def skills(self) -> list[str]:
        """Installed skills that the goal names."""
        try:
            installed = sorted(entry.name for entry in skills_folder().iterdir() if (entry / "SKILL.md").is_file())
        except OSError:
            return []
        return [name for name in installed
                if re.search(rf"(?:usa|usando|con|skill)(?: la)?(?: skill)? /?{re.escape(fold(name))}(?![\w-])", fold(self.goal))]

    def describe(self) -> tuple[str, str]:
        lines = [f"Proyecto: {self.path}"]
        if self.base:
            lines.append(f"Rama de partida: {self.branch} ({self.base[:8]})")
        lines.append(f"\nObjetivo:\n{self.goal}")
        if self.limits:
            lines.append(f"\nLímites:\n{self.limits}")
        lines.append(f"\nCriterios para aceptarla:\n{self.criteria}")
        lines.append("\nCómo trabaja:")
        if self.base:
            lines.append("- En una copia aparte, con una rama nueva. No cambia tus archivos ni tu rama, ni hace push.")
        else:
            lines.append("- Lee toda la carpeta, que no usa git, y escribe solo en una carpeta nueva fuera de ella.")
        if skills := self.skills():
            lines.append(f"- Puede leer tus skills de Claude para seguir: {', '.join(skills)}.")
        lines += ["- No ejecuta comandos ni pruebas.",
                  "- Claude Code envía a Anthropic lo que lee y gasta el uso de tu cuenta."]
        state = activity.git_state(self.path) if self.base else None
        if state and state.changed:
            lines.append(f"\nTienes {state.changed} {'archivo' if state.changed == 1 else 'archivos'} sin commit: "
                         "esos cambios no entran en la copia.")
        return "¿Autorizas que Claude Code empiece esta tarea?", "\n".join(lines)

    def save(self) -> int:
        self.check()
        with _database() as db:
            if db.execute("SELECT count(*) FROM tasks").fetchone()[0] >= MAX_TASKS:
                raise AppError(f"Ya hay {MAX_TASKS} tareas guardadas. Borra alguna antes de añadir otra.")
            return db.execute(
                "INSERT INTO tasks (state, path, branch, base, goal, limits, criteria, created) VALUES (?,?,?,?,?,?,?,?)",
                ("proposed", str(self.path), self.branch, self.base, self.goal, self.limits, self.criteria,
                 int(time.time()))).lastrowid

    def check(self) -> None:
        if _checkout(self.path) != (self.branch, self.base):
            raise AppError("La rama o su último commit cambiaron desde la propuesta. Repite la petición.")


@dataclass(frozen=True)
class StartTask(AgentOrder):
    """A stored task, reviewed again from the current commit."""
    number: int
    task: AgentTask

    def describe(self) -> tuple[str, str]:
        return self.task.describe()


@dataclass(frozen=True)
class RemoveTask(AgentOrder):
    number: int

    def describe(self) -> tuple[str, str]:
        row = _task(self.number)
        return (f"¿Borrar la tarea {self.number} y lo que escribió Claude Code?",
                f"Se borra sin papelera:\n{row['folder']}\n\n{_changes_text(review.read(row))}\n\nTu proyecto no cambia: {row['path']}")

    def apply(self) -> str:
        row = _task(self.number)
        if row["state"] == "running":
            raise AppError(f"La tarea {self.number} sigue en marcha. Detenla antes de borrarla.")
        _not_testing(row)
        kept = _clean(row) if row["folder"] else ""
        with _database() as db:
            db.execute("DELETE FROM tasks WHERE id = ?", (self.number,))
        return f"Borré la tarea {self.number} de Claude Code.{kept}"


@dataclass(frozen=True)
class AcceptTask(AgentOrder):
    number: int
    found: review.Review

    def describe(self) -> tuple[str, str]:
        row = _task(self.number)
        where = f"{row['path']}" + (f", rama {row['branch']}, sin commit" if row["branch"] else "")
        return (f"¿Pasar a tu proyecto los cambios de la tarea {self.number}?",
                f"Destino: {where}\n\n{_changes_text(self.found)}\n\n{self.found.diff}")

    def apply(self) -> str:
        return accept(self.number, self.found.digest)


@dataclass(frozen=True)
class TestTask(AgentOrder):
    __test__ = False  # Not for pytest.
    number: int
    command: str

    def describe(self) -> tuple[str, str]:
        row = _task(self.number)
        return (f"¿Ejecutar este comando para probar la tarea {self.number}?",
                (f"{self.command}\n\nSe ejecuta sobre una copia desechable de la tarea de {Path(row['path']).name}, con el código que "
                "escribió Claude Code. No tiene internet ni puede cambiar tus archivos, pero puede leerlos. Lo que escriba se descarta."))


@dataclass(frozen=True)
class StopTask:
    number: int
    tests: bool = False  # Only its tests.


_ROWS = ("SELECT tasks.*, folder, report, trials.command AS tested, trials.digest, trials.state AS trial, summary, output, "
         "commands.command AS usual FROM tasks LEFT JOIN runs ON runs.task_id = id LEFT JOIN trials ON trials.task_id = id "
         "LEFT JOIN commands ON commands.path = tasks.path")


def _task(number: int) -> sqlite3.Row:
    with _database() as db:
        row = db.execute(f"{_ROWS} WHERE id = ?", (number,)).fetchone()
    if not row:
        raise AppError(f"No hay ninguna tarea {number} de Claude Code.")
    return row


def _branch(number: int) -> str:
    return f"kore/tarea-{number}"


def begin(number: int, task: AgentTask) -> Path:
    """Create the folder of the task and mark it as running."""
    executable()
    task.check()
    if _task(number)["state"] != "proposed":
        raise AppError(f"La tarea {number} ya se inició.")
    folder = workspace(number)
    try:
        folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if task.base:
            if folder.exists() or activity.git(task.path, "worktree", "add", "-b", _branch(number), "--", str(folder),
                                               task.base, limit=60) is None:
                raise AppError(f"No pude crear la copia en {folder}. Comprueba que esa carpeta y la rama "
                               f"{_branch(number)} no existan.")
        else:
            folder.mkdir(mode=0o700)
    except OSError as exc:
        raise AppError(f"No pude crear la carpeta {folder}.") from exc
    with _database() as db:
        db.execute("UPDATE tasks SET state = 'running', branch = ?, base = ? WHERE id = ?", (task.branch, task.base, number))
        db.execute("INSERT INTO runs (task_id, folder) VALUES (?, ?)", (number, str(folder)))
    return folder


def finish(number: int, state: str, report: str) -> None:
    with _database() as db:
        db.execute("UPDATE tasks SET state = ? WHERE id = ?", (state, number))
        db.execute("UPDATE runs SET report = ?, finished = ? WHERE task_id = ?", (report, int(time.time()), number))


def interrupt() -> None:
    """After a crash no task is really running."""
    if data_path("tasks.sqlite3").exists():
        with _database() as db:
            db.execute("UPDATE tasks SET state = 'interrupted' WHERE state = 'running'")
            db.execute("UPDATE trials SET state = 'stopped', summary = 'Se interrumpieron.' WHERE state = 'running'")


def _not_testing(row) -> None:
    if row["trial"] == "running":
        raise AppError(f"Las pruebas de la tarea {row['id']} siguen en marcha. Espera o detenlas.")


def begin_trial(number: int, command: str) -> Path:
    """Remember the command for that project, and what version of the changes it tests. Returns the project."""
    try:
        CommandAction(command=command)  # The reviewed text must be exactly the text that runs.
    except ValidationError as exc:
        raise AppError("Escribe el comando de las pruebas, sin caracteres de control.") from exc
    row = _task(number)
    if not row["folder"] or row["state"] in {"running", "accepted"}:
        raise AppError(f"La tarea {number} está {_STATES[row['state']]}: no hay nada que probar.")
    _not_testing(row)
    digest = review.read(row).digest
    with _database() as db:
        db.execute("INSERT OR REPLACE INTO trials (task_id, command, digest, state) VALUES (?, ?, ?, 'running')",
                   (number, command, digest))
        db.execute("INSERT OR REPLACE INTO commands (path, command) VALUES (?, ?)", (row["path"], command))
    return Path(row["path"])


def finish_trial(number: int, state: str, summary: str, output: str) -> None:
    with _database() as db:
        db.execute("UPDATE trials SET state = ?, summary = ?, output = ? WHERE task_id = ?", (state, summary, output, number))


def _clean(row) -> str:
    """Delete the folder of a task. A branch with commits is kept: someone worked on it."""
    project, folder = Path(row["path"]), Path(row["folder"])
    if folder != workspace(row["id"]):
        raise AppError("La carpeta de la tarea no es la que creó Kore. No borré nada.")
    if row["base"]:
        activity.git(project, "worktree", "remove", "--force", "--", str(folder), limit=60)
    try:
        if folder.exists():
            shutil.rmtree(folder)
    except OSError as exc:
        raise AppError(f"No pude borrar {folder}.") from exc
    if row["base"]:
        activity.git(project, "worktree", "prune")
        branch = f"refs/heads/{_branch(row['id'])}"
        # With the old value, git only deletes it when nothing was added.
        activity.git(project, "update-ref", "-d", branch, row["base"])
        if activity.git(project, "rev-parse", "--verify", "-q", branch):
            return f" Conservé la rama {_branch(row['id'])} porque tiene commits."
    return ""


def _changes_text(found: review.Review) -> str:
    if not found.files:
        return "No hay archivos nuevos ni cambiados."
    more = f"\n- y {len(found.files) - MAX_SHOWN} más" if len(found.files) > MAX_SHOWN else ""
    text = "Archivos:\n" + "\n".join(f"- {review.visible(path)} ({change})" for path, change in found.files[:MAX_SHOWN]) + more
    if found.ignored:
        text += "\n\nGit ignora estos y no se copiarían:\n" + "\n".join(f"- {review.visible(path)}" for path in found.ignored[:MAX_SHOWN])
    return text


def accept(number: int, digest: str) -> str:
    """Bring the reviewed changes to the project and delete the copy."""
    row = _task(number)
    if not row["folder"] or row["state"] in {"running", "accepted"}:
        raise AppError(f"La tarea {number} está {_STATES[row['state']]}: no se puede aceptar.")
    _not_testing(row)
    found = review.apply(row, digest)
    done = (f"Acepté la tarea {number}: {len(found.files)} {'archivo' if len(found.files) == 1 else 'archivos'} en "
            f"{Path(row['path']).name}." + (" Los cambios están sin commit." if row["base"] else ""))
    try:
        with _database() as db:
            db.execute("UPDATE tasks SET state = 'accepted' WHERE id = ?", (number,))
        if found.ignored:
            return f"{done} Conservé su copia en {row['folder']}, porque tiene archivos que git ignora."
        return done + _clean(row)
    except AppError as exc:  # The project already changed: never report that as a failure.
        return f"{done} Pero no pude cerrar la tarea: {exc}"


def review_of(number: int) -> review.Review:
    row = _task(number)
    if not row["folder"]:
        raise AppError(f"La tarea {number} todavía no ha empezado.")
    return review.read(row)


def public() -> list[dict]:
    """For the panel, most recent first."""
    with _database() as db:
        rows = db.execute(f"{_ROWS} ORDER BY id DESC").fetchall()
    return [{"id": row["id"], "goal": row["goal"], "project": Path(row["path"]).name, "state": row["state"],
             "label": _STATES[row["state"]].capitalize(), "report": row["report"] or "", "started": bool(row["folder"]),
             "command": row["usual"] or "", "trial": {
                 "command": row["tested"], "state": row["trial"], "summary": row["summary"], "output": row["output"],
                 "digest": row["digest"]} if row["trial"] else None}
            for row in rows]


def _title(row) -> str:
    goal = " ".join(row["goal"].split())
    place = Path(row["path"]).name + (f", rama {row['branch']}" if row["branch"] else "")
    return f"{goal if len(goal) <= 120 else goal[:119] + '…'} · {place} · {_STATES[row['state']]}"


def _listing() -> str:
    with _database() as db:
        rows = db.execute("SELECT * FROM tasks ORDER BY id").fetchall()
    if not rows:
        return "No hay tareas para Claude Code. Prueba «encárgale a Claude que corrija las pruebas en MiProyecto»."
    return "Tareas para Claude Code:\n\n" + "\n".join(f"{row['id']}. {_title(row)}" for row in rows)


def _show(number: int) -> str:
    row = _task(number)
    text = f"Tarea {number}: {_title(row)}"
    if not row["folder"]:
        return f"{text}\n\nDi «empieza la tarea {number} de Claude» para revisarla e iniciarla."
    if row["report"]:
        text += f"\n\n{row['report']}"
    if row["state"] == "accepted":
        return f"{text}\n\nLos cambios ya están en tu proyecto."
    found = review.read(row)
    text += f"\n\n{_changes_text(found)}\n\nEstán en `{row['folder']}`. Tu proyecto no ha cambiado."
    if row["trial"]:
        old = " Los archivos cambiaron después." if row["digest"] != found.digest else ""
        text += f"\n\nPruebas: {row['summary'] or 'en marcha.'}{old}"
    if found.files and row["state"] != "running":
        text += f" Revísalos en **+ → Ver tareas de Claude** o di «acepta la tarea {number} de Claude»."
    return text


def _remove(number: int) -> RemoveTask | str:
    row = _task(number)
    if row["folder"] or row["state"] == "running":
        if row["state"] == "running":
            raise AppError(f"La tarea {number} sigue en marcha. Detenla antes de borrarla.")
        _not_testing(row)
        return RemoveTask(number)
    with _database() as db:
        db.execute("DELETE FROM tasks WHERE id = ?", (number,))
    return f"Borré la tarea {number} de Claude Code."


def _trial(number: int, command: str) -> TestTask:
    row = _task(number)
    command = command.strip().strip("`").strip() or row["usual"]
    if not command:
        raise AppError(f"¿Con qué comando? Por ejemplo «prueba la tarea {number} de Claude con pytest -q».")
    return TestTask(number, command)


def _acceptance(number: int) -> AcceptTask:
    found = review_of(number)
    if not found.files:
        raise AppError(f"La tarea {number} no tiene cambios que aceptar.")
    return AcceptTask(number, found)


def _resume(number: int) -> StartTask:
    row = _task(number)
    if row["state"] != "proposed":
        raise AppError(f"La tarea {number} ya se inició. Para repetirla, encárgala de nuevo.")
    executable()
    path = Path(row["path"])
    branch, base = _checkout(path)
    return StartTask(number, AgentTask(path=path, branch=branch, base=base, goal=row["goal"],
                                       limits=row["limits"], criteria=row["criteria"]))


def _plain(text: str) -> str:
    return re.sub(r"[-_]", " ", fold(text))  # Same length as the text.


def _place(text: str) -> tuple[str, Path]:
    """Separate the goal from the project, named at the end, right after «Claude» or closing a phrase. Never guess one."""
    projects = activity.recent_projects()
    text = text.strip().rstrip(" .,;")
    plain = _plain(text)
    found: dict[Path, str] = {}
    longest = 0
    names = [(name, project.path) for project in projects for name in (project.name, str(project.path))]
    if projects:
        names += [(name, projects[0].path) for name in _CURRENT]
    for name, path in names:
        escaped = r"en (?:el proyecto )?" + re.escape(_plain(name))
        match = (re.fullmatch(rf"(?P<goal>.+?),?\s+{escaped}", plain, re.DOTALL)
                 or re.fullmatch(rf"{escaped}\s*[,:]?\s+(?P<goal>.+)", plain, re.DOTALL))
        if match and len(name) >= longest:
            if len(name) > longest:
                found, longest = {}, len(name)
            found[path] = text[match.start("goal"):match.end("goal")]
    if not found:  # «… en Faro. Usa pytest»: what follows is part of the goal.
        for name, path in names:
            for match in re.finditer(rf",?\s+en (?:el proyecto )?{re.escape(_plain(name))}(?=\s*[.,;:]\s)", plain):
                found[path] = text[:match.start()] + text[match.end():]
    if not found:
        known = ", ".join(project.name for project in projects[:5])
        raise AppError("¿En qué proyecto? Añade «en» y su nombre al final. " + (
            f"Los últimos que abriste en VS Code: {known}." if known
            else "No encontré proyectos abiertos en VS Code."))
    if len(found) > 1:
        raise AppError("No sé cuál de estos proyectos es. Repite la petición solo con su ruta: "
                       + ", ".join(map(str, found)) + ".")
    path, goal = next(iter(found.items()))
    goal = re.sub(r"^(?:que|de)\s+", "", goal.strip(), flags=re.IGNORECASE).strip()
    return goal[:1].upper() + goal[1:], path


def from_problems(project: str, problems) -> AgentTask:
    """A task with the problems picked in VS Code. They are checked against the commit that Claude Code will see."""
    executable()
    path = Path(project)
    if not path.is_absolute() or not path.is_dir():
        raise AppError("Ese proyecto no es una carpeta de este equipo.")
    branch, base = _checkout(path)
    if not base:
        raise AppError(f"{path.name} no usa git. Sin él, Kore no puede corregir archivos que ya existen.")
    committed = (activity.git(path, "ls-tree", "-r", "--name-only", "-z", base, limit=30) or "").split("\0")
    status = activity.git(path, "status", "--porcelain", "-z", "-uall", "--no-renames", limit=30)
    if status is None:
        raise AppError(f"git no pudo leer el estado de {path.name}.")
    names = {problem.path for problem in problems}
    unseen = (names - set(committed)) | (names & {line[3:] for line in status.split("\0")})
    if unseen:
        raise AppError("Claude trabaja desde el último commit y no vería lo que tienes ahora en "
                       + ", ".join(map(review.visible, sorted(unseen)[:5])) + ". Haz commit y vuelve a enviarlo.")

    def flat(text: str, limit: int) -> str:
        text = review.visible(" ".join(text.split()))
        return text if len(text) <= limit else text[:limit - 1] + "…"
    lines = ["Corrige estos problemas que señala VS Code:"]
    for problem in problems:
        origin = f" ({flat(problem.source, 60)})" if problem.source else ""
        lines.append(f"- {review.visible(problem.path)}:{problem.line}, {_SEVERITIES[problem.severity]}{origin}: {flat(problem.message, 300)}")
        if problem.code:
            lines.append(f"  Línea: {flat(problem.code, 200)}")
    try:
        return AgentTask(path=path, branch=branch, base=base, goal="\n".join(lines), criteria=_SOLVED)
    except ValidationError as exc:
        raise AppError("Son demasiados problemas para una sola tarea. Elige menos.") from exc


def parse(message: str, *, voice: bool = False) -> AgentOrder | StopTask | str | None:
    """An action to review, the reply to an order about the stored ones, or None."""
    text = message.strip().lstrip("¿¡ ")
    folded = fold(text)
    name = _HEARD if voice else _CLAUDE
    short = normalize(folded).rstrip(" .!?")
    if re.fullmatch(_LIST.format(name=name), short):
        return _listing()
    if match := re.fullmatch(_REMOVE.format(name=name), short):
        return _remove(int(match["n"]))
    if match := re.fullmatch(_START.format(name=name), short):
        return _resume(int(match["n"]))
    if match := re.fullmatch(_STOP.format(name=name), short):
        return StopTask(int(match["n"]))
    if match := re.fullmatch(_STOP_TEST.format(name=name), short):
        return StopTask(int(match["n"]), tests=True)
    if match := re.fullmatch(_TEST.format(name=name), folded.rstrip(), re.DOTALL):
        return _trial(int(match["n"]), text[match.start("command"):match.end("command")] if match["command"] else "")
    if match := re.fullmatch(_ACCEPT.format(name=name), short):
        return _acceptance(int(match["n"]))
    if match := re.fullmatch(_SHOW.format(name=name), short):
        return _show(int(match["n"]))
    if not (match := re.fullmatch(_ORDER.format(name=name), folded, re.DOTALL)):
        return None
    rest, plain = text[match.start("rest"):], folded[match.start("rest"):]
    marks = list(_SECTION.finditer(plain))
    parts = {"l": [], "c": []}
    ends = [mark.start() for mark in marks[1:]] + [len(rest)]
    for mark, end in zip(marks, ends, strict=False):  # Without sections there is still one end.
        value = rest[mark.end():end].strip()
        if value:
            parts[mark["key"][0]].append(value)
    executable()
    goal, path = _place(rest[:marks[0].start()] if marks else rest)
    branch, base = _checkout(path)
    try:
        return AgentTask(path=path, branch=branch, base=base, goal=goal, limits="\n".join(parts["l"]),
                         criteria="\n".join(parts["c"]) or (_CRITERIA if base else _DONE))
    except ValidationError as exc:
        raise AppError("Falta decir qué debe hacer Claude Code.") from exc
