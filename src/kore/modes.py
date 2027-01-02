"""Modes: several saved steps under one name. Entering one reuses open windows, and leaving puts the system back."""
import asyncio
import hashlib
import os
import re
import stat
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from . import browser
from .apps import (
    Launch,
    LaunchGroup,
    SiteLaunch,
    launch_for,
    launch_site,
    parse_launch,
    system_catalog,
    window_names,
)
from .catalog import AppError, normalize
from .config import config_path, write_private
from .controls import OPERATIONS, ControlStep, current, family, parse_control
from .hyprland import (
    _ASK,
    _MONITOR,
    _NUMBERS,
    DesktopStep,
    WindowStep,
    _belongs,
    _dispatch,
    _monitor,
    _query,
    _valid_address,
    parse_desktop,
)
from .storage import data_path
from .workflows import _NAME, AppStep, SiteStep

MAX_STEPS = 24
_ANSWER = 20  # Seconds the reply waits for the windows.
_FOLLOW = 90  # Steam and Epic show an update window long before the real one.
_registry_lock = Lock()
_switching = Lock()


class OpenStep(BaseModel):
    """One window of an application, or a web page, perhaps in its own place."""
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    target: AppStep | SiteStep
    workspace: int | None = Field(None, ge=1, le=999)
    monitor: str | None = Field(None, pattern=f"^{_MONITOR}$")

    @model_validator(mode="after")
    def validate_place(self):
        if self.workspace and self.monitor:
            raise ValueError("Elige un escritorio o un monitor.")
        return self

    @property
    def label(self) -> str:
        return self.target.name if isinstance(self.target, AppStep) else self.target.label

    def summary(self) -> str:
        what = f"Abrir {self.label}" if isinstance(self.target, AppStep) else self.target.summary()
        return what + (f" en el escritorio {self.workspace}" if self.workspace else
                       f" en el monitor {self.monitor}" if self.monitor else "") + "."


Step = OpenStep | WindowStep | ControlStep


class Mode(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    name: str = Field(pattern=f"^{_NAME}$")
    steps: tuple[Step, ...] = Field(min_length=1, max_length=MAX_STEPS)

    @model_validator(mode="after")
    def validate_steps(self):
        if any(isinstance(step, WindowStep) and (step.operation != "close" or not step.apps) for step in self.steps):
            raise ValueError("Un modo solo cierra programas por su nombre.")
        return self

    def preview(self) -> str:
        return "\n".join(f"{i}. {step.summary()}" for i, step in enumerate(self.steps, 1))

    def describe(self) -> tuple[str, str]:
        return f"¿Activar el modo «{self.name}»?", self.preview()

    def fingerprint(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()

    def apply(self, *, session_environment: dict[str, str] | None = None) -> str:
        with _only_one():
            if _load().get(self.name) != self:
                raise AppError("El modo cambió. Consulta «mis modos».")
            _stop_following()
            report = _Report()
            closed = _close([s for s in self.steps if isinstance(s, WindowStep)], report, session_environment)
            _set_system(self, report, session_environment)
            waiting = _open([s for s in self.steps if isinstance(s, OpenStep)], closed, report, session_environment)
        if not report.done and report.failed:
            raise AppError(f"No pude activar el modo «{self.name}». " + " ".join(report.failed))
        text = f"Modo «{self.name}» activado."
        if report.done:
            text += "\n" + "\n".join(f"- {line}" for line in report.done)
        if waiting:
            text += "\n\nSigo esperando la ventana de " + ", ".join(waiting) + ". La colocaré cuando aparezca."
        return text + report.problems()


@dataclass
class _Report:
    done: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)

    def problems(self) -> str:
        return "\n\nNo pude:\n" + "\n".join(f"- {line}" for line in self.failed) if self.failed else ""


class _only_one:
    def __enter__(self):
        if not _switching.acquire(blocking=False):
            raise AppError("Todavía estoy cambiando de modo. Espera un momento.")

    def __exit__(self, *_):
        _switching.release()


# ---- Saved modes and the state to put back

class _Registry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[1]
    modes: dict[str, Mode] = Field(max_length=64)


class _State(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    active: str = ""
    original: dict[Literal["game", "power", "ai"], Literal[OPERATIONS]] = {}


def _read(path: Path, model, default):
    try:
        info = path.lstat()
        if (path.parent.is_symlink() or not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_size > 1_000_000):
            raise AppError(f"El archivo {path.name} no es privado o no es válido.")
        return model.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return default
    except (OSError, ValidationError) as exc:
        raise AppError(f"No se pudo leer {path.name}. No hice cambios.") from exc


def _registry_path() -> Path:
    return config_path().with_name("modes.json")


def _load() -> dict[str, Mode]:
    entries = {}
    for fingerprint, mode in _read(_registry_path(), _Registry, _Registry(version=1, modes={})).modes.items():
        if fingerprint != mode.fingerprint() or mode.name in entries:
            raise AppError("Los modos guardados no coinciden con los que autorizaste. Revisa modes.json.")
        entries[mode.name] = mode
    return entries


def _state() -> _State:
    return _read(data_path("mode_state.json"), _State, _State())


def _save_state(state: _State) -> None:
    try:
        write_private(data_path("mode_state.json"), state.model_dump_json())
    except OSError as exc:
        raise AppError("No pude guardar el estado del modo.") from exc


def active() -> str:
    return _state().active


def previews() -> dict[str, str]:
    return {name: mode.preview() for name, mode in sorted(_load().items())}


def authorized(name: str) -> Mode:
    entries = _load()
    if mode := entries.get(normalize(name)):
        return mode
    known = "Tienes: " + ", ".join(sorted(entries)) + "." if entries else \
        "Crea uno con «crea modo trabajo: abre la terminal en el escritorio 1»."
    hint = " El de end-4 se activa con «activa el modo juego de end-4»." if normalize(name) == "juego" else ""
    raise AppError(f"No hay un modo «{normalize(name)}». {known}{hint}")


@dataclass(frozen=True)
class ModeChange:
    mode: Mode
    previous: Mode | None = None  # The one it replaces.
    remove: bool = False

    def describe(self) -> tuple[str, str]:
        name = self.mode.name
        if self.remove:
            return f"¿Borrar el modo «{name}»?", self.mode.preview()
        return (f"¿{'Sustituir' if self.previous else 'Guardar'} el modo «{name}»?",
                self.mode.preview() + f"\n\nGuardar no ejecuta los pasos. Al escribir «activa el modo {name}» se harán "
                "sin otro aviso; si lo dictas, pediré confirmación.")

    def apply(self) -> str:
        name = self.mode.name
        if not self.remove:
            _check_name(name)
            catalog = system_catalog()
            for step in self.mode.steps:  # Reject changed launchers before granting access.
                if isinstance(step, OpenStep):
                    _launch(step, catalog)
        with _registry_lock:
            entries = _load()
            expected = self.mode if self.remove else self.previous
            # A mode saved under another name leaves the old one.
            if entries.get(expected.name if expected else name) != expected:
                raise AppError("Los modos cambiaron mientras los revisabas. Inténtalo de nuevo.")
            if expected:
                del entries[expected.name]
            if not self.remove:
                if name in entries:
                    raise AppError(f"Ya hay un modo «{name}».")
                if len(entries) >= 64:
                    raise AppError("Ya hay 64 modos. Borra uno antes de guardar otro.")
                entries[name] = self.mode
            registry = _Registry(version=1, modes={mode.fingerprint(): mode for mode in entries.values()})
            try:
                write_private(_registry_path(), registry.model_dump_json())
            except OSError as exc:
                raise AppError("No se pudieron guardar los modos.") from exc
        if self.remove:
            return f"Borré el modo «{name}»."
        return f"Modo guardado. Para usarlo envía «activa el modo {name}»."


@dataclass(frozen=True)
class LeaveMode:
    def describe(self) -> tuple[str, str]:
        state = _state()
        lines = [ControlStep(operation=operation).summary() for operation in state.original.values()]
        return (f"¿Salir del modo «{state.active}»?" if state.active else "¿Reponer los ajustes del sistema?",
                "\n".join(lines) or "Ese modo no cambió ajustes que haya que reponer.")

    def apply(self, *, session_environment: dict[str, str] | None = None) -> str:
        with _only_one():
            state = _state()
            if not state.active and not state.original:
                raise AppError("No hay ningún modo activo.")
            _stop_following()
            report = _Report()
            left = _restore(state.original, report, session_environment)
            _save_state(_State(original=left))  # What failed can be tried again.
        text = f"Saliste del modo «{state.active}»." if state.active else "Repuse los ajustes."
        if report.done:
            text += "\n" + "\n".join(f"- {line}" for line in report.done)
        return text + report.problems() + ("\n\nPara reintentarlo di «sal del modo»." if left else "")


# ---- System settings

def _restore(original: dict, report: _Report, session_environment) -> dict:
    """Put settings back. Returns those that could not be."""
    left = {}
    for name, operation in original.items():
        try:
            if current(name, session_environment) != operation:
                report.done.append(ControlStep(operation=operation).apply(session_environment=session_environment))
        except AppError as exc:
            left[name] = operation
            report.failed.append(str(exc))
    return left


def _set_system(mode: Mode, report: _Report, session_environment) -> None:
    steps = [step for step in mode.steps if isinstance(step, ControlStep)]
    wanted = {family(step.operation) for step in steps} - {None}
    state = _state()
    original = {name: value for name, value in state.original.items() if name in wanted}
    # Settings of the mode before this one that this one does not touch.
    left = _restore({name: value for name, value in state.original.items() if name not in wanted}, report, session_environment)
    for name in sorted(wanted - original.keys()):
        try:
            original[name] = current(name, session_environment)
        except AppError:
            pass  # Its own step explains it below.
    _save_state(_State(active=mode.name, original=original | left))
    for step in steps:
        try:
            report.done.append(step.apply(session_environment=session_environment))
        except AppError as exc:
            report.failed.append(f"{step.summary()} {exc}")


# ---- Windows

def _windows(session_environment) -> list[dict]:
    """The latest used first. Never the panel."""
    rows = [row for row in _query("clients", session_environment)
            if row.get("mapped") is True and _valid_address(row.get("address")) and not _belongs(row, {"quickshell"})]
    return sorted(rows, key=lambda row: row["focusHistoryID"] if isinstance(row.get("focusHistoryID"), int) else 9999)


def _close(steps: list[WindowStep], report: _Report, session_environment) -> set[str]:
    """Ask programs to close. One that is not open is already as the mode wants it."""
    closed: set[str] = set()
    for step in steps:
        for app in step.apps:
            try:
                names = window_names(app)
                found = [row["address"] for row in _windows(session_environment)
                         if _belongs(row, names) and row["address"] not in closed]
                for address in found if step.every else found[:1]:
                    _dispatch(f'hl.dsp.window.close({{ window = "address:{address}" }})', session_environment)
                    closed.add(address)
                if found:
                    report.done.append(f"Pedí cerrar {app}.")
            except AppError as exc:
                report.failed.append(f"Cerrar {app}: {exc}")
    return closed


def _launch(step: OpenStep, catalog, new_window: bool = False) -> Launch:
    target = step.target
    if isinstance(target, SiteStep):
        return launch_site(catalog, browser.Site(target.label, target.url), browser.Choice(target.account), True)
    entry = catalog.entries.get(target.desktop_id)
    if not entry or entry.identity != target.identity or entry.name != target.name:
        raise AppError(f"Cambió {target.name}, quizá por una actualización. Edita y vuelve a guardar el modo.")
    return launch_for(entry, new_window)


@dataclass
class _Wanted:
    """A window to open, and where it goes."""
    step: OpenStep
    launch: Launch
    names: set[str]
    launched: bool = False
    address: str = ""


class _Placer:
    """Opens what is missing and takes each new window to its place. Windows of one program go one at a time:
    otherwise nothing would tell which is which."""

    def __init__(self, known: set[str], report: _Report, session_environment):
        self.known = known
        self.report = report
        self.session = session_environment
        self.queues: dict[str, list[_Wanted]] = {}
        self.placed: list[_Wanted] = []
        self.stop = Event()
        self.thread: Thread | None = None

    def add(self, wanted: _Wanted) -> None:
        self.queues.setdefault(wanted.launch.desktop.stem, []).append(wanted)

    @property
    def waiting(self) -> list[str]:
        return list(dict.fromkeys(wanted.step.label for queue in self.queues.values() for wanted in queue))

    def _place(self, wanted: _Wanted, address: str) -> None:
        _move(wanted.step, address, self.session)
        self.known.add(address)
        wanted.address = address

    def tick(self) -> None:
        for queue in self.queues.values():
            while queue and not queue[0].launched:
                try:
                    queue[0].launch.apply(session_environment=self.session)
                    queue[0].launched = True
                except AppError as exc:
                    self.report.failed.append(f"{queue.pop(0).step.summary()} {exc}")
        rows = _windows(self.session)
        alive = {row["address"] for row in rows}
        for row in rows:
            address = row["address"]
            if address in self.known:
                continue
            # A launcher replaces its update window with the real one.
            replaced = next((w for w in self.placed if w.address not in alive and _belongs(row, w.names)), None)
            queue = next((q for q in self.queues.values() if q and q[0].launched and _belongs(row, q[0].names)), None)
            if queue:
                wanted = queue[0]
                self._place(wanted, address)
                queue.pop(0)
                self.placed.append(wanted)
                self.report.done.append(wanted.step.summary())
            elif replaced:
                self._place(replaced, address)

    def run(self, seconds: float, *, until_placed: bool) -> None:
        deadline = time.monotonic() + seconds
        while not self.stop.is_set():
            self.tick()
            if (until_placed and not self.waiting) or time.monotonic() >= deadline:
                return
            self.stop.wait(0.3)

    def follow(self) -> None:
        try:
            self.run(_FOLLOW - _ANSWER, until_placed=False)
        except AppError:
            pass  # The session is closing, or a window went away. There is nobody to tell.


_following: _Placer | None = None


def _stop_following() -> None:
    if _following:
        _following.stop.set()
        if _following.thread:
            _following.thread.join(5)  # It must not take a window of the next mode.


def _move(step: OpenStep, address: str, session_environment) -> None:
    if step.workspace:
        target = f'workspace = "{step.workspace}"'
    elif step.monitor:
        target = f'monitor = "{_monitor(step.monitor, session_environment)}"'
    else:
        return
    _dispatch(f'hl.dsp.window.move({{ window = "address:{address}", {target}, follow = false }})', session_environment)


def _is_at(row: dict, step: OpenStep, monitors: dict[str, int]) -> bool:
    if step.workspace:
        return (row.get("workspace") or {}).get("id") == step.workspace
    return not step.monitor or row.get("monitor") == monitors.get(step.monitor.casefold(), -1)


def _open(steps: list[OpenStep], closed: set[str], report: _Report, session_environment) -> list[str]:
    """Reuse the open windows, launch the rest, and return the programs whose window has not appeared yet."""
    global _following
    if not steps:
        return []
    try:
        rows = _windows(session_environment)
        monitors = {str(m.get("name")).casefold(): m.get("id") for m in _query("monitors", session_environment)} if any(
            step.monitor for step in steps) else {}
    except AppError as exc:
        report.failed.append(f"Abrir los programas: {exc}")
        return []
    catalog = system_catalog()
    free = [row for row in rows if row["address"] not in closed]
    apps = [step for step in steps if isinstance(step.target, AppStep)]
    count = Counter(step.target.desktop_id for step in apps)
    names = {key: window_names(key) for key in count}
    reused: dict[int, dict] = {}
    # First those already in place, so that a second time moves nothing.
    for in_place in (True, False):
        for i, step in enumerate(steps):
            if i in reused or step not in apps:
                continue
            row = next((row for row in free if _belongs(row, names[step.target.desktop_id])
                        and (not in_place or _is_at(row, step, monitors))), None)
            if row:
                reused[i] = row
                free.remove(row)
    placer = _Placer({row["address"] for row in rows}, report, session_environment)
    for i, step in enumerate(steps):
        try:
            if row := reused.get(i):
                if not _is_at(row, step, monitors):
                    _move(step, row["address"], session_environment)
                report.done.append(f"{step.label} ya estaba abierto"
                                   + (f": escritorio {step.workspace}." if step.workspace else
                                      f": monitor {step.monitor}." if step.monitor else "."))
                continue
            if step.monitor:
                _monitor(step.monitor, session_environment)
            again = step in apps and (count[step.target.desktop_id] > 1
                                      or any(_belongs(row, names[step.target.desktop_id]) for row in rows))
            launch = _launch(step, catalog, again)
            launch.validate(session_environment)
            placer.add(_Wanted(step, launch, window_names(launch.desktop.stem)))
        except AppError as exc:
            report.failed.append(f"{step.summary()} {exc}")
    try:
        if placer.waiting:
            placer.run(_ANSWER, until_placed=True)
        if first := next((step for step in steps if step.workspace or step.monitor), None):
            DesktopStep(workspace=first.workspace, monitor=first.monitor).apply(session_environment=session_environment)
    except AppError as exc:
        report.failed.append(f"Colocar las ventanas: {exc}")
    waiting = placer.waiting
    if waiting or placer.placed:
        _following = placer
        # From here on, its report belongs to nobody.
        placer.report = _Report()
        placer.thread = Thread(target=placer.follow, name="kore-mode", daemon=True)
        placer.thread.start()
    return waiting


# ---- Orders

_NUMBER = r"(?:[1-9][0-9]{0,2}|" + "|".join(_NUMBERS) + r")\b"
_PLACES = rf"(?:escritorios?|workspaces?) (?P<numbers>{_NUMBER}(?:(?:, | y |, y ){_NUMBER})*)"
_AT = re.compile(rf"(?P<open>.+?),? en (?:(?:el|los) )?(?:{_PLACES}|monitor (?P<monitor>{_MONITOR}))")
_NEXT = re.compile(rf"(?P<place>(?:escritorios?|workspaces?) {_NUMBER}(?:(?:, | y |, y ){_NUMBER})*)(?:, y | y |, )(?=[a-z])")
_SAVE = r"(?:crea|crear|creame|guarda|guardar|define|edita|cambia)"
_ENTER = r"(?:activa|activar|activame|pon|poner|ponme|inicia|iniciar|entra en|entra al|entrar en|cambia a|cambia al|ejecuta|usa)"
_LEAVE = r"(?:sal|salir|salte|quita|quitar|desactiva|desactivar|termina|terminar|apaga)"
_VERB = r"(?:abr|cierr|cerr|para |activ|pon |quit|desactiv|sub|baj|volumen|modo )"


def _check_name(name: str) -> None:
    """«Activa el modo oscuro» already means something else."""
    if not re.fullmatch(_NAME, name):
        raise AppError("El nombre admite hasta 40 letras, números, espacios y guiones.")
    if any(parse_control(text + name) for text in ("activa el modo ", "quita el modo ", "modo ")):
        raise AppError(f"«Modo {name}» ya es un control del equipo. Elige otro nombre.")


def _place_numbers(text: str) -> list[int]:
    return [int(n) if n.isdigit() else _NUMBERS.index(n) + 1 for n in re.findall(_NUMBER, text)]


async def _steps(actions: str, voice: bool) -> tuple[Step, ...]:
    steps: list[Step] = []
    place: dict = {}
    catalog = None
    opening = False
    parts = re.split(r"[;\n]| y luego ", _NEXT.sub(r"\g<place>; ", actions))
    for part in filter(None, (part.strip(" .,") for part in parts)):
        if re.fullmatch(r"(?:(?:activa|activar|pon) )?(?:el )?modo juego", part):
            part = "activa el modo juego de end-4"  # Inside a mode it can only be this one.
        control = parse_control(part)
        if isinstance(control, ControlStep):
            steps.append(control)
            opening = False
            continue
        match = _AT.fullmatch(part)
        desktop = None if match and re.match(r"abr", part) else parse_desktop(part)
        if isinstance(desktop, WindowStep):
            if desktop.operation != "close" or not desktop.apps:
                raise AppError("Un modo cierra programas por su nombre. Para colocarlos di «abre kitty en el escritorio 2».")
            steps.append(desktop)
            opening = False
            continue
        if desktop:  # «Ve al escritorio 2; abre la terminal».
            if desktop.window or (desktop.workspace and desktop.monitor):
                raise AppError("Para colocar un programa di «abre kitty en el escritorio 2».")
            place = {"workspace": desktop.workspace, "monitor": desktop.monitor}
            continue
        places = [place]
        what = part
        if match:
            what = match["open"]
            places = ([{"workspace": n} for n in _place_numbers(match["numbers"])] if match["numbers"]
                      else [{"monitor": match["monitor"]}])
        what = re.sub(r"\b(?:una |dos |tres |cuatro )?(?:instancias?|ventanas?) de ", "", what)
        if catalog is None:
            catalog = await asyncio.to_thread(system_catalog)
        launch = await parse_launch(what, voice=voice, catalog=catalog)
        if not launch and opening:  # «Abre vscode en el escritorio 1 y chrome en el 3».
            launch = await parse_launch("abre " + what, voice=voice, catalog=catalog)
        if not launch:
            raise AppError(f"No entendí «{part}». Un modo puede abrir y cerrar programas, abrir sitios y usar controles como el volumen.")
        opening = True
        for app in launch.launches if isinstance(launch, LaunchGroup) else (launch,):
            target = (SiteStep(label=app.name, url=app.site.url, account=app.account) if isinstance(app, SiteLaunch)
                      else AppStep(desktop_id=app.desktop.stem, name=app.name, identity=app.identity))
            steps.extend(OpenStep(target=target, **where) for where in places)
    if not steps:
        raise AppError("Indica al menos un paso. Ejemplo: crea modo trabajo: abre la terminal en el escritorio 1")
    if len(steps) > MAX_STEPS:
        raise AppError(f"Un modo admite hasta {MAX_STEPS} pasos, contando cada ventana.")
    return tuple(steps)


async def parse_mode(message: str, *, voice: bool) -> Mode | ModeChange | LeaveMode | str | None:
    text = normalize(message.replace("\n", "; ")).strip("¿?¡!.; ")
    text = re.sub(r"^(?:(?:oye |hola )?kore[, :]+)?[¿¡]?", "", text)
    text = re.sub(r",? (?:por favor|porfa)$", "", re.sub(rf"^{_ASK}", "", text))
    if "modo" not in text:
        return None
    if re.fullmatch(r"(?:(?:lista|muestra|muestrame|ver) )?mis modos|que modos (?:hay|tengo)", text):
        entries = await asyncio.to_thread(previews)
        now = await asyncio.to_thread(active)
        return "\n\n".join(f"«{name}»{' (activo)' if name == now else ''}\n{steps}" for name, steps in entries.items()) \
            or "No hay modos. Crea uno con «crea modo trabajo: abre la terminal en el escritorio 1»."
    if match := re.fullmatch(rf"{_SAVE} (?:un |el |mi )?(?:nuevo )?modo (?:llamado )?({_NAME}?)(?:\s*:[ ;]*|,? (?:para|con|que) (?={_VERB}))(.+)", text):
        name = match[1].strip()
        _check_name(name)
        steps = await _steps(match[2], voice)
        return ModeChange(Mode(name=name, steps=steps), (await asyncio.to_thread(_load)).get(name))
    if re.fullmatch(rf"{_SAVE} (?:(?:un |el |mi )?(?:nuevo )?modo {_NAME}:|modo {_NAME})", text):
        raise AppError("Faltan los pasos. Ejemplo: crea modo trabajo: abre la terminal en el escritorio 1")
    if match := re.fullmatch(rf"(?:borra|borrar|elimina|eliminar|olvida) (?:el |mi )?modo ({_NAME})", text):
        return ModeChange(await asyncio.to_thread(authorized, match[1]), remove=True)
    match = re.fullmatch(rf"(?P<verb>{_ENTER}|{_LEAVE})(?: del| de| el| al)?(?: este| mi)? modo(?: (?P<name>{_NAME}))?", text)
    bare = re.fullmatch(rf"modo ({_NAME})", text)
    if not match and not bare:
        return None
    if parse_control(text):  # «Pon el modo oscuro». No mode can have that name.
        return None
    if bare:
        return (await asyncio.to_thread(_load)).get(bare[1])
    name = match["name"]
    if re.fullmatch(_ENTER, match["verb"]):
        return await asyncio.to_thread(authorized, name) if name else None
    state = await asyncio.to_thread(_state)
    if not name:
        return LeaveMode() if state.active or state.original else "No hay ningún modo activo."
    if name != state.active:
        await asyncio.to_thread(authorized, name)  # Explains an unknown name.
        raise AppError(f"El modo «{name}» no está activo." + (f" Ahora está «{state.active}»." if state.active else ""))
    return LeaveMode()


# ---- The editor of the panel

def public() -> dict:
    """The saved modes and what a step can be."""
    def row(step: Step) -> dict:
        data = {"summary": step.summary()}
        if isinstance(step, ControlStep):
            return data | {"kind": "control", "operation": step.operation, "value": step.value, "name": step.name}
        if isinstance(step, WindowStep):
            return data | {"kind": "close", "apps": list(step.apps), "every": step.every}
        where = {"workspace": step.workspace, "monitor": step.monitor}
        if isinstance(step.target, SiteStep):
            return data | where | {"kind": "site", "label": step.label, "url": step.target.url, "account": step.target.account}
        return data | where | {"kind": "open", "app": step.target.desktop_id}

    entries = _load()
    catalog = system_catalog()
    return {
        "active": active(),
        "modes": [{"name": name, "steps": [row(step) for step in entries[name].steps]} for name in sorted(entries)],
        "apps": [{"id": key, "label": label} for key, label in sorted(
            catalog.choices("")[0], key=lambda item: normalize(item[1]))],
        "controls": [{"operation": name, "level": name.startswith(("volume_", "brightness_")),
                      "label": ControlStep.model_construct(operation=name, value="…").summary().rstrip(".")}
                     for name in OPERATIONS if not (name.startswith("panel_") or name.endswith("connect"))],
    }


def _from_row(row: dict, catalog) -> Step:
    place = {"workspace": row.get("workspace"), "monitor": row.get("monitor")}
    if row["kind"] == "control":
        return ControlStep(operation=row.get("operation"), value=row.get("value"), name=row.get("name"))
    if row["kind"] == "close":
        return WindowStep(operation="close", apps=tuple(row.get("apps") or ()), every=row.get("every", True))
    if row["kind"] == "open":
        if not (entry := catalog.entries.get(row.get("app"))):
            raise AppError("Ese programa ya no está instalado. Quita su paso.")
        return OpenStep(target=AppStep(desktop_id=entry.desktop.stem, name=entry.name, identity=entry.identity), **place)
    url, label = row.get("url") or "", row.get("label") or ""
    if not label:  # As the user wrote it: a known site or an address.
        site = browser.SITES.get(normalize(url)) or browser.address(normalize(url), url)
        if not site:
            raise AppError(f"No conozco el sitio «{url}». Escribe su dirección, como ejemplo.com.")
        url, label = site.url, site.label
    return OpenStep(target=SiteStep(label=label, url=url, account=row.get("account") or ""), **place)


def save(name: str, rows: list[dict], replaces: str = "") -> str:
    """What the user sees in the editor is what they authorize."""
    name = normalize(name)
    _check_name(name)
    catalog = system_catalog()
    try:
        mode = Mode(name=name, steps=tuple(_from_row(row, catalog) for row in rows))
    except ValidationError as exc:
        raise AppError(f"Un modo necesita de 1 a {MAX_STEPS} pasos completos.") from exc
    previous = authorized(replaces) if replaces else None
    if not previous and name in _load():
        raise AppError(f"Ya hay un modo «{name}». Edítalo o usa otro nombre.")
    return ModeChange(mode, previous).apply()


def remove(name: str) -> str:
    return ModeChange(authorized(name), remove=True).apply()
