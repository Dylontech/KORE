"""Small desktop vocabulary. No shell, key injection or arbitrary dispatchers."""
import json
import os
import re
import stat
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .apps import Launch, LaunchGroup, parse_launch, window_names
from .catalog import AppError, normalize
from .desktop import launch_environment

_MONITOR = r"[a-zA-Z][a-zA-Z0-9_-]{0,47}"
_CLASS = r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,79}"
_NUMBERS = ["uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez"]
_SPACE = r"(?:escritorio|workspace) (?P<workspace>[1-9][0-9]{0,2})"
_OUTPUT = rf"monitor (?P<monitor>{_MONITOR})"
_COMMANDS = (
    rf"(?:ve al|cambia al|enfoca el|enfoca) (?:{_SPACE}|{_OUTPUT})",
    rf"mueve (?:el )?{_SPACE} al {_OUTPUT}",
    rf"mueve (?:la )?ventana de (?P<window>{_CLASS}) al (?:{_SPACE}|{_OUTPUT})",
)
_APP = r"[^\W_][\w .+-]{0,79}"
_WINDOWS = (
    r"(?:a )?(?:(?P<active>(?:esta|la) ventana(?: activa| actual)?)"
    r"|(?:(?P<one>(?:la |una )?ventana de )|(?:todas )?las ventanas de )?"
    r"(?:el programa |la aplicacion |la app |el |la )?"
    r"(?P<apps>(?!(?:a |al |el |la )*(?:escritorio|workspace|monitor|ventanas?|sesion|archivos? |pestanas?|carpetas?|"
    r"sistema|chat|panel|conexion|puerto|procesos?|esta|este|esto|tod[oa]s?|l[oa]s)\b)[\w .,+-]+?))"
)
_OPEN_AT = re.compile(rf"(?P<open>.+?),? en (?:el )?(?:{_SPACE}|{_OUTPUT})(?:,? (?:por favor|porfa))?")
_ASK = r"(?:por favor[, ]+)?(?:(?:me )?(?:puedes|podrias) |quiero que |quiero )?"
_WINDOW_COMMANDS = (
    ("close", rf"{_ASK}(?:cierra|cierrame|cerrar|cierres) {_WINDOWS}(?:,? (?:por favor|porfa))?"),
    ("move", (rf"{_ASK}(?:mueve|mover|muevas|pasa|pasar|manda|mandar|lleva|llevar|envia|enviar) {_WINDOWS} "
              rf"(?:al?|a el|en|en el|hacia el) (?:{_SPACE}|{_OUTPUT})(?:,? (?:por favor|porfa))?")),
)


def _session(session_environment: dict[str, str] | None = None) -> dict[str, str]:
    env = launch_environment(session_environment)
    signature = env.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    runtime = env.get("XDG_RUNTIME_DIR")
    if (not runtime or not env.get("WAYLAND_DISPLAY")
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", signature)):
        raise AppError("Inicia Kore en una sesión de Hyprland con Wayland.")
    ipc = Path(runtime) / "hypr" / signature / ".socket.sock"
    try:
        info = ipc.lstat()
    except OSError as exc:
        raise AppError("La instancia de Hyprland ya no está disponible.") from exc
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
        raise AppError("La instancia de Hyprland ya no está disponible.")
    return env


def _hyprctl(*args: str, session_environment: dict[str, str] | None = None) -> str:
    try:
        return subprocess.run(
            ["/usr/bin/hyprctl", *args], env=_session(session_environment), stdin=subprocess.DEVNULL,
            capture_output=True, text=True, check=True, timeout=2,
        ).stdout.strip()
    except (OSError, UnicodeError, subprocess.SubprocessError) as exc:
        raise AppError("Hyprland no confirmó la operación. Comprueba la sesión.") from exc


def _query(resource: str, session_environment: dict[str, str] | None = None) -> list[dict]:
    try:
        rows = json.loads(_hyprctl("-j", resource, session_environment=session_environment))
        if isinstance(rows, list) and all(isinstance(row, dict) for row in rows):
            return rows
    except ValueError:
        pass
    raise AppError("Respuesta de Hyprland no válida.")


def open_windows(session_environment: dict[str, str] | None = None) -> list[dict]:
    """The visible windows, the active one first."""
    def recent(row) -> int:
        order = row.get("focusHistoryID")
        return order if isinstance(order, int) and order >= 0 else 10**6

    rows = sorted((row for row in _query("clients", session_environment) if row.get("mapped") is True), key=recent)
    return [{"class": str(row.get("class") or ""), "title": str(row.get("title") or ""),
             "workspace": str((row.get("workspace") or {}).get("name", "")), "active": recent(row) == 0}
            for row in rows]


def _monitor(name: str, session_environment: dict[str, str] | None = None) -> str:
    matches = [m["name"] for m in _query("monitors", session_environment)
               if isinstance(m.get("name"), str) and m["name"].casefold() == name.casefold()
               and re.fullmatch(_MONITOR, m["name"]) and not m.get("disabled")]
    if len(matches) != 1:
        raise AppError(f"No hay un único monitor activo llamado {name}.")
    return matches[0]


def _belongs(row: dict, names: set[str]) -> bool:
    name = row.get("class")
    return isinstance(name, str) and bool({normalize(name), normalize(name.rsplit(".", 1)[-1])} & names)


def _valid_address(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"0x[0-9a-fA-F]{1,16}", value) is not None


def _dispatch(command: str, session_environment: dict[str, str] | None) -> None:
    if _hyprctl("dispatch", command, session_environment=session_environment) not in {"ok", ""}:
        raise AppError("Hyprland rechazó la operación. Comprueba el destino y la versión.")


def _window_address(name: str, wait: bool, session_environment: dict[str, str] | None = None) -> str:
    deadline = time.monotonic() + (4 if wait else 0)
    names = window_names(name)
    while True:
        matches = [w.get("address") for w in _query("clients", session_environment)
                   if w.get("mapped") is True and _belongs(w, names)]
        if matches or time.monotonic() >= deadline:
            break
        time.sleep(0.2)
    if len(matches) != 1 or not _valid_address(matches[0]):
        raise AppError(f"Necesito una sola ventana visible de clase {name}.")
    return matches[0]


class DesktopStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    workspace: int | None = Field(None, ge=1, le=999)
    monitor: str | None = Field(None, pattern=f"^{_MONITOR}$")
    window: str | None = Field(None, pattern=f"^{_CLASS}$")

    @model_validator(mode="after")
    def validate_target(self):
        count = int(bool(self.workspace)) + int(bool(self.monitor))
        if not count or (self.window and count != 1):
            raise ValueError("Se necesita un destino válido.")
        return self

    def summary(self) -> str:
        target = f"monitor {self.monitor}" if self.monitor else f"escritorio {self.workspace}"
        if self.window:
            return f"Mover la única ventana de clase {self.window} al {target}."
        if self.workspace and self.monitor:
            return f"Mover el escritorio {self.workspace} al {target}."
        return f"Enfocar el {target}."

    def describe(self) -> tuple[str, str]:
        return "¿Autorizas este cambio en Hyprland?", self.summary()

    def preflight(self, session_environment: dict[str, str] | None = None) -> None:
        if self.monitor:
            _monitor(self.monitor, session_environment)
        else:
            _session(session_environment)

    def apply(self, *, wait: bool = False, session_environment: dict[str, str] | None = None) -> str:
        # Build only fixed Lua forms. Values crossing this boundary are bounded
        # integers, exact output names and validated addresses, never chat text.
        target = (f'monitor = "{_monitor(self.monitor, session_environment)}"' if self.monitor
                  else f'workspace = "{self.workspace}"')
        if self.window:
            address = _window_address(self.window, wait, session_environment)
            command = f'hl.dsp.window.move({{ window = "address:{address}", {target}, follow = false }})'
        elif self.monitor and self.workspace:
            command = f'hl.dsp.workspace.move({{ workspace = "{self.workspace}", {target} }})'
        else:
            command = f"hl.dsp.focus({{ {target} }})"
        _dispatch(command, session_environment)
        return "Solicitud enviada a Hyprland: " + self.summary()


class WindowStep(BaseModel):
    """Close or move application windows. No application means the last focused window."""
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    operation: Literal["close", "move"]
    apps: tuple[Annotated[str, Field(pattern=f"^{_APP}$")], ...] = Field((), max_length=8)
    every: bool = False
    workspace: int | None = Field(None, ge=1, le=999)
    monitor: str | None = Field(None, pattern=f"^{_MONITOR}$")

    @model_validator(mode="after")
    def validate_target(self):
        destinations = (self.workspace is not None) + (self.monitor is not None)
        if destinations != (self.operation == "move"):
            raise ValueError("Se necesita un destino válido.")
        return self

    def summary(self) -> str:
        if not self.apps:
            what = "la última ventana que usaste"
        else:
            what = ("todas las ventanas" if self.every else "la ventana más reciente") + " de " + ", ".join(self.apps)
        if self.operation == "close":
            return f"Cerrar {what}."
        return f"Mover {what} al " + (f"monitor {self.monitor}." if self.monitor else f"escritorio {self.workspace}.")

    def describe(self) -> tuple[str, str]:
        return "¿Autorizas este cambio en Hyprland?", self.summary()

    def preflight(self, session_environment: dict[str, str] | None = None) -> None:
        if self.monitor:
            _monitor(self.monitor, session_environment)
        else:
            _session(session_environment)

    def _addresses(self, wait: bool, session_environment: dict[str, str] | None) -> list[str]:
        targets = [(app, window_names(app)) for app in self.apps]
        deadline = time.monotonic() + (4 if wait else 0)
        while True:
            # The panel itself has focus while the user types. Never target it.
            rows = [w for w in _query("clients", session_environment)
                    if w.get("mapped") is True and _valid_address(w.get("address"))
                    and not _belongs(w, {"quickshell"})]
            rows.sort(key=lambda w: w["focusHistoryID"] if isinstance(w.get("focusHistoryID"), int) else 9999)
            found, missing = rows[:1] if not targets else [], []
            for app, names in targets:
                matches = [w for w in rows if _belongs(w, names)]
                found.extend(matches if self.every else matches[:1])
                if not matches:
                    missing.append(app)
            if (found and not missing) or time.monotonic() >= deadline:
                break
            time.sleep(0.2)
        if missing or not found:
            raise AppError(f"No hay ventanas abiertas de {', '.join(missing)}. No hice cambios."
                           if missing else "No hay ninguna ventana abierta.")
        return list(dict.fromkeys(w["address"] for w in found))

    def apply(self, *, wait: bool = False, session_environment: dict[str, str] | None = None) -> str:
        target = (f', monitor = "{_monitor(self.monitor, session_environment)}"' if self.monitor
                  else f', workspace = "{self.workspace}"')
        for address in self._addresses(wait, session_environment):
            # Close asks the application politely; it may still prompt for unsaved work.
            command = (f'hl.dsp.window.close({{ window = "address:{address}" }})' if self.operation == "close"
                       else f'hl.dsp.window.move({{ window = "address:{address}"{target}, follow = false }})')
            _dispatch(command, session_environment)
        return "Solicitud enviada a Hyprland: " + self.summary()


@dataclass(frozen=True)
class LaunchAt:
    """Go to a workspace or monitor and open applications there."""
    launch: Launch | LaunchGroup
    place: DesktopStep

    def describe(self) -> tuple[str, str]:
        reason, scope = self.launch.describe()
        return reason, f"{self.place.summary()}\n{scope}"

    def apply(self, *, session_environment: dict[str, str] | None = None) -> str:
        for launch in self.launch.launches if isinstance(self.launch, LaunchGroup) else (self.launch,):
            launch.validate(session_environment)
        moved = self.place.apply(session_environment=session_environment)
        try:
            return f"{moved}\n{self.launch.apply(session_environment=session_environment)}"
        except AppError as exc:
            raise AppError(f"{exc} {moved}") from exc


def _parse_windows(text: str) -> WindowStep | None:
    for operation, pattern in _WINDOW_COMMANDS:
        if match := re.fullmatch(pattern, text):
            names = re.split(r"\s*,\s*(?:(?:y|e) )?| (?:y|e) ", match["apps"] or "")
            apps = tuple(re.sub(r"^(?:a |al )?(?:(?:el|la) )?", "", name.strip()) for name in names if name.strip())
            if len(apps) > 8 or not all(re.fullmatch(_APP, app) for app in apps):
                raise AppError("Indica hasta ocho aplicaciones por su nombre.")
            place = match.groupdict()
            return WindowStep(
                operation=operation, apps=apps, every=bool(apps) and not match["one"],
                workspace=int(place["workspace"]) if place.get("workspace") else None,
                monitor=place.get("monitor"),
            )
    return None


def _digits(text: str) -> str:
    # Vosk spells out numbers. Only translate a workspace ID, never a window class.
    return re.sub(r"\b(escritorio|workspace) (" + "|".join(_NUMBERS) + r")\b",
                  lambda m: f"{m[1]} {_NUMBERS.index(m[2]) + 1}", text)


async def parse_open(message: str, **options) -> Launch | LaunchGroup | LaunchAt | None:
    """Open applications, perhaps «en el escritorio 4»."""
    match = _OPEN_AT.fullmatch(_digits(normalize(message).strip("¿?¡!., ")))
    if not match:
        return await parse_launch(message, **options)
    launch = await parse_launch(match["open"], **options)
    workspace = int(match["workspace"]) if match["workspace"] else None
    return launch and LaunchAt(launch, DesktopStep(workspace=workspace, monitor=match["monitor"]))


def parse_desktop(message: str) -> DesktopStep | WindowStep | None:
    text = _digits(re.sub(r"^(?:oye )?kore[, :]+[¿¡]?", "", normalize(message).strip("¿?¡!. ")))
    for pattern in _COMMANDS:
        if match := re.fullmatch(pattern, text):
            values = {k: v for k, v in match.groupdict().items() if v}
            if "workspace" in values:
                values["workspace"] = int(values["workspace"])
            return DesktopStep(**values)
    if step := _parse_windows(text):
        return step
    if re.match(r"(?:(?:ve al|cambia al|enfoca|mueve) (?:el |la )?(?:escritorio|workspace|monitor|ventana))\b", text):
        raise AppError("Destino no válido. Ejemplo: mueve la ventana de kitty al escritorio 2.")
    return None


def fullscreen(session: dict[str, str]) -> bool:
    """A game, a video or a presentation is on screen."""
    try:
        rows = _query("clients", session)
    except AppError:
        return False
    return any(isinstance(row.get("fullscreen"), int) and row["fullscreen"] & 2 and row.get("visible", True)
               for row in rows)
