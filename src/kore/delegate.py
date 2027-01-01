"""Tasks for Claude Code: what the user asked for, reviewed and stored. Nothing here runs an agent or sends code."""
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import activity
from .catalog import AppError, fold, normalize
from .storage import data_path, private_database

MAX_TASKS = 50
_CRITERIA = "Que pasen las pruebas del proyecto."
_CLAUDE = r"claude(?: code)?"
# How the dictation writes «Claude».
_HEARD = r"(?:claude|claud|clod|cloud|clode)(?: (?:code|cod))?"
_PREFIX = r"(?:(?:oye[ ,]+)?kore[ ,:]+)?(?:por favor,? )?(?:puedes )?"
_ORDER = (_PREFIX + r"(?:encarga(?:r?le)?|pide(?:le)?|pedirle|delega(?:r?le)?|asigna(?:r?le)?) (?:(?:una|esta) tarea )?(?:a|en) {name}"
          r"(?: (?:una|esta) tarea)?\s*[:,]?\s+(?P<rest>\S.*)")
_LIST = _PREFIX + r"(?:(?:cuales son|muestra(?:me)?|lista|dime|ver) )?(?:(?:mis|las) tareas (?:de|para) {name}|que tareas tiene {name})"
_REMOVE = _PREFIX + r"(?:borra|elimina|quita|cancela|olvida) la tarea (?:numero )?(?P<n>\d{{1,9}}) de {name}"
_SECTION = re.compile(r"(?:^|[.;,\n])\s*(?P<key>limites?|criterios?(?: de aceptacion)?)\s*:\s*")
_CURRENT = ("este proyecto", "el proyecto actual")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, state TEXT NOT NULL, path TEXT NOT NULL, branch TEXT NOT NULL,
    base TEXT NOT NULL, goal TEXT NOT NULL, limits TEXT NOT NULL, criteria TEXT NOT NULL, created INTEGER NOT NULL
);
"""


@contextmanager
def _database():
    try:
        with private_database(data_path("tasks.sqlite3"), _SCHEMA) as db:
            yield db
    except (OSError, sqlite3.Error) as exc:
        raise AppError("No se pudieron leer o guardar las tareas de Claude Code.") from exc


def _checkout(path: Path) -> tuple[str, str]:
    """Branch and commit a task would start from."""
    top = activity.git(path, "rev-parse", "--show-toplevel")
    if not top or Path(top.strip()) != path.resolve():
        # A folder inside a bigger repository would hand over all of it.
        raise AppError(f"{path} no es la carpeta principal de un repositorio git.")
    branch = activity.git(path, "symbolic-ref", "--short", "-q", "HEAD")
    if not branch:
        raise AppError(f"{path.name} no está en ninguna rama. Cambia a una y repite la petición.")
    commit = activity.git(path, "rev-parse", "--verify", "-q", "HEAD")
    if not commit:
        raise AppError(f"{path.name} todavía no tiene ningún commit.")
    return branch.strip(), commit.strip()


class AgentTask(BaseModel):
    """What the user reviews before it is stored."""
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    path: Path
    branch: str
    base: str
    goal: str = Field(min_length=1, max_length=4000)
    limits: str = ""
    criteria: str = _CRITERIA

    def describe(self) -> tuple[str, str]:
        state = activity.git_state(self.path)
        lines = [
            f"Proyecto: {self.path}",
            f"Rama de partida: {self.branch} ({self.base[:8]})",
            f"\nObjetivo:\n{self.goal}",
            "\nLímites:\n" + (f"{self.limits}\n" if self.limits else "")
            + "Trabajar en una copia aparte, sin tocar tus archivos ni tu rama y sin hacer push.",
            f"\nCriterios para aceptarla:\n{self.criteria}",
        ]
        if state and state.changed:
            lines.append(f"\nTienes {state.changed} {'archivo' if state.changed == 1 else 'archivos'} sin commit: "
                         "esos cambios no entrarían en la copia.")
        lines.append("\nGuardarla no inicia Claude Code ni envía nada. Cuando se pueda ejecutar, Kore volverá a pedir permiso, "
                     "porque Claude Code envía a Anthropic el código que lee.")
        return "¿Guardar esta tarea para Claude Code?", "\n".join(lines)

    def apply(self) -> str:
        if _checkout(self.path) != (self.branch, self.base):
            raise AppError("La rama o su último commit cambiaron desde la propuesta. Repite la petición.")
        with _database() as db:
            if db.execute("SELECT count(*) FROM tasks").fetchone()[0] >= MAX_TASKS:
                raise AppError(f"Ya hay {MAX_TASKS} tareas guardadas. Borra alguna antes de añadir otra.")
            number = db.execute(
                "INSERT INTO tasks (state, path, branch, base, goal, limits, criteria, created) VALUES (?,?,?,?,?,?,?,?)",
                ("proposed", str(self.path), self.branch, self.base, self.goal, self.limits, self.criteria,
                 int(time.time()))).lastrowid
        return (f"Guardé la tarea {number} para Claude Code en {self.path.name}. Todavía no ha empezado: "
                "esta versión de Kore prepara las tareas, pero aún no las ejecuta.")


def _listing() -> str:
    with _database() as db:
        rows = db.execute("SELECT id, path, branch, goal FROM tasks ORDER BY id").fetchall()
    if not rows:
        return "No hay tareas para Claude Code. Prueba «encárgale a Claude que corrija las pruebas en MiProyecto»."
    lines = []
    for row in rows:
        goal = " ".join(row["goal"].split())
        lines.append(f"{row['id']}. {goal if len(goal) <= 120 else goal[:119] + '…'} · "
                     f"{Path(row['path']).name}, rama {row['branch']} · propuesta")
    return "Tareas para Claude Code:\n\n" + "\n".join(lines)


def _remove(number: int) -> str:
    with _database() as db:
        found = db.execute("DELETE FROM tasks WHERE id = ?", (number,)).rowcount
    return f"Borré la tarea {number} de Claude Code." if found else f"No hay ninguna tarea {number} de Claude Code."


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


def parse(message: str, *, voice: bool = False) -> AgentTask | str | None:
    """A task to review, the reply to an order about the stored ones, or None."""
    text = message.strip().lstrip("¿¡ ")
    folded = fold(text)
    name = _HEARD if voice else _CLAUDE
    short = normalize(folded).rstrip(" .!?")
    if re.fullmatch(_LIST.format(name=name), short):
        return _listing()
    if match := re.fullmatch(_REMOVE.format(name=name), short):
        return _remove(int(match["n"]))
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
    goal, path = _place(rest[:marks[0].start()] if marks else rest)
    branch, base = _checkout(path)
    try:
        return AgentTask(path=path, branch=branch, base=base, goal=goal, limits="\n".join(parts["l"]),
                         criteria="\n".join(parts["c"]) or _CRITERIA)
    except ValidationError as exc:
        raise AppError("Falta decir qué debe hacer Claude Code.") from exc
