"""A saved routine grants only the reviewed local steps, not its trigger text."""
import asyncio
import hashlib
import os
import re
import stat
from dataclasses import dataclass
from threading import Lock
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .apps import (
    MAX_LAUNCHES,
    Launch,
    LaunchGroup,
    SiteLaunch,
    launch_for,
    launch_site,
    parse_launch,
    system_catalog,
)
from .browser import Choice, Site
from .catalog import AppError, normalize
from .config import config_path, write_private
from .controls import ControlStep, parse_control
from .hyprland import DesktopStep, WindowStep, parse_desktop

_NAME = r"[a-z0-9][a-z0-9 -]{0,39}"
_registry_lock = Lock()


class AppStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    desktop_id: str
    name: str
    identity: tuple[int, int, int]

    def summary(self) -> str:
        return f"Abrir {self.name} · {self.desktop_id}.desktop"


class SiteStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    label: str = Field(min_length=1, max_length=250)
    url: str = Field(pattern=r"^https?://\S+$", max_length=2000)
    account: str = Field("", max_length=80)

    def summary(self) -> str:
        return f"Abrir {self.label} en el navegador" + (f" con la cuenta «{self.account}»" if self.account else "")


class Workflow(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    name: str = Field(pattern=f"^{_NAME}$")
    steps: tuple[AppStep | SiteStep | DesktopStep | WindowStep | ControlStep, ...] = Field(min_length=1, max_length=MAX_LAUNCHES)

    def preview(self) -> str:
        return "\n".join(f"{i}. {step.summary()}" for i, step in enumerate(self.steps, 1))

    def describe(self) -> tuple[str, str]:
        return f"¿Ejecutar ahora la rutina «{self.name}»?", self.preview()

    def fingerprint(self) -> str:
        # Detect accidental changes to the reviewed plan, not attacks by the account owner.
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()

    def resolve(self) -> list[Launch | DesktopStep | WindowStep | ControlStep]:
        catalog = None
        plan = []
        for step in self.steps:
            if isinstance(step, (DesktopStep, WindowStep, ControlStep)):
                plan.append(step)
                continue
            if catalog is None:
                catalog = system_catalog()
            if isinstance(step, SiteStep):
                plan.append(launch_site(catalog, Site(step.label, step.url), Choice(step.account)))
                continue
            entry = catalog.entries.get(step.desktop_id)
            if not entry or entry.identity != step.identity or entry.name != step.name:
                raise AppError(f"Cambió {step.name}. Revoca y vuelve a guardar la rutina.")
            plan.append(launch_for(entry))
        return plan

    def apply(self, *, session_environment: dict[str, str] | None = None) -> str:
        plan = self.resolve()
        # Check outputs before opening anything. Windows may only exist after a launch.
        for step in plan:
            if isinstance(step, Launch):
                step.validate(session_environment)
            else:
                step.preflight(session_environment)
        started = False
        for i, step in enumerate(plan, 1):
            try:
                if _load().get(self.name) != self:
                    raise AppError("La autorización de la rutina cambió.")
                if isinstance(step, Launch):
                    step.apply(session_environment=session_environment)
                    started = True
                else:
                    step.apply(wait=started, session_environment=session_environment)
            except AppError as exc:
                raise AppError(f"Paso {i}: {exc} Pasos previos solicitados: {i - 1}.") from exc
        return f"Rutina «{self.name}»: envié {len(plan)} solicitudes al escritorio."


class _Registry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[1]
    routines: dict[str, Workflow] = Field(max_length=64)


def _load() -> dict[str, Workflow]:
    path = config_path().with_name("routines.json")
    try:
        info = path.lstat()
        if (path.parent.is_symlink() or not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_size > 1_000_000):
            raise AppError("El registro de rutinas no es privado o no es válido.")
        registry = _Registry.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return {}
    except (OSError, ValidationError) as exc:
        raise AppError("No se pudo leer el registro de rutinas. No ejecuté ninguna.") from exc
    entries = {}
    for fingerprint, routine in registry.routines.items():
        if fingerprint != routine.fingerprint() or routine.name in entries:
            raise AppError("El registro no coincide con los planes autorizados. Revisa routines.json.")
        entries[routine.name] = routine
    return entries


def previews() -> dict[str, str]:
    """The steps of each authorized routine, by name."""
    return {name: routine.preview() for name, routine in _load().items()}


def authorized(name: str) -> Workflow:
    routine = _load().get(normalize(name))
    if not routine:
        raise AppError("Esa rutina no está autorizada. Consulta «mis rutinas».")
    return routine


@dataclass(frozen=True)
class RoutineChange:
    workflow: Workflow
    revoke: bool

    def describe(self) -> tuple[str, str]:
        name = self.workflow.name
        if self.revoke:
            return f"¿Revocar el permiso y eliminar «{name}»?", self.workflow.preview()
        return (
            f"¿Autorizar de forma persistente la rutina «{name}»?",
            self.workflow.preview() + f"\n\nGuardar no ejecuta los pasos. Al escribir «ejecuta rutina {name}» "
            f"se ejecutarán sin otro aviso; si la dictas, pediré confirmación. Para revocarla, envía «olvida rutina {name}».",
        )

    def apply(self) -> str:
        name = self.workflow.name
        if not self.revoke:
            self.workflow.resolve()  # Reject changed launchers before granting access.
        with _registry_lock:
            entries = _load()
            if self.revoke:
                if entries.get(name) != self.workflow:
                    raise AppError("La rutina ya no coincide con la que revisaste.")
                del entries[name]
            else:
                if name in entries:
                    raise AppError("Esa rutina ya existe. Revócala antes de sustituirla.")
                if len(entries) >= 64:
                    raise AppError("Ya hay 64 rutinas. Revoca una antes de guardar otra.")
                entries[name] = self.workflow
            registry = _Registry(version=1, routines={w.fingerprint(): w for w in entries.values()})
            try:
                write_private(config_path().with_name("routines.json"), registry.model_dump_json())
            except OSError as exc:
                raise AppError("No se pudo actualizar el registro de rutinas.") from exc
        if self.revoke:
            return f"Revocada la rutina «{name}»."
        return f"Rutina autorizada. Para usarla envía «ejecuta rutina {name}»."


async def _prepare(name: str, actions: str, voice: bool) -> Workflow:
    parts = re.split(r";| y luego ", actions)
    if len(parts) > MAX_LAUNCHES:
        raise AppError(f"Se admiten hasta {MAX_LAUNCHES} pasos por rutina.")
    catalog = None
    steps = []
    seen = set()
    for part in parts:
        if desktop := parse_desktop(part):
            steps.append(desktop)
            continue
        control = parse_control(part)
        if isinstance(control, ControlStep):
            steps.append(control)
            continue
        if catalog is None:
            catalog = await asyncio.to_thread(system_catalog)
        launch = await parse_launch(part, voice=voice, catalog=catalog)
        if not launch:
            raise AppError("Solo se permiten abrir, cerrar y mover aplicaciones o escritorios, y controles como el volumen.")
        for app in launch.launches if isinstance(launch, LaunchGroup) else (launch,):
            key = app.site.url if isinstance(app, SiteLaunch) else app.desktop
            if app.new_window or key in seen:
                raise AppError("Usa aperturas normales sin repetir aplicaciones en una rutina.")
            seen.add(key)
            if isinstance(app, SiteLaunch):
                steps.append(SiteStep(label=app.name, url=app.site.url, account=app.account))
                continue
            steps.append(AppStep(desktop_id=app.desktop.stem, name=app.name, identity=app.identity))
    if len(steps) > MAX_LAUNCHES:
        raise AppError(f"Se admiten hasta {MAX_LAUNCHES} pasos por rutina, contando cada aplicación.")
    return Workflow(name=name, steps=tuple(steps))


async def parse_workflow(message: str, *, voice: bool) -> RoutineChange | Workflow | str | None:
    text = re.sub(r"^(?:oye )?kore[, :]+", "", normalize(message).strip("¿?¡!. "))
    if text in {"mis rutinas", "lista mis rutinas"}:
        entries = await asyncio.to_thread(previews)
        return "\n\n".join(f"«{name}»\n{steps}" for name, steps in entries.items()) or "No hay rutinas autorizadas."
    if not re.match(r"^(?:guarda|ejecuta|olvida) (?:la )?rutina\b", text):
        return None
    if match := re.fullmatch(rf"guarda (?:la )?rutina ({_NAME}?)(?:: *| para )(.+)", text):
        name, actions = match.groups()
        return RoutineChange(await _prepare(name.strip(), actions, voice), revoke=False)
    if match := re.fullmatch(rf"(ejecuta|olvida) (?:la )?rutina ({_NAME})", text):
        operation, name = match.groups()
        workflow = await asyncio.to_thread(authorized, name)
        return RoutineChange(workflow, revoke=True) if operation == "olvida" else workflow
    raise AppError("Ejemplo: guarda rutina trabajo: ve al escritorio 2; abre la terminal")
