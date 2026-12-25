"""Small desktop vocabulary. No shell, key injection or arbitrary dispatchers."""
import json
import os
import re
import stat
import subprocess
import time
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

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


def _monitor(name: str, session_environment: dict[str, str] | None = None) -> str:
    matches = [m["name"] for m in _query("monitors", session_environment)
               if isinstance(m.get("name"), str) and m["name"].casefold() == name.casefold()
               and re.fullmatch(_MONITOR, m["name"]) and not m.get("disabled")]
    if len(matches) != 1:
        raise AppError(f"No hay un único monitor activo llamado {name}.")
    return matches[0]


def _window_address(name: str, wait: bool, session_environment: dict[str, str] | None = None) -> str:
    deadline = time.monotonic() + (4 if wait else 0)
    while True:
        matches = [w.get("address") for w in _query("clients", session_environment)
                   if w.get("mapped") is True and isinstance(w.get("class"), str)
                   and w["class"].casefold() == name.casefold()]
        if matches or time.monotonic() >= deadline:
            break
        time.sleep(0.2)
    if (len(matches) != 1 or not isinstance(matches[0], str)
            or not re.fullmatch(r"0x[0-9a-fA-F]{1,16}", matches[0])):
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
        if _hyprctl("dispatch", command, session_environment=session_environment) not in {"ok", ""}:
            raise AppError("Hyprland rechazó la operación. Comprueba el destino y la versión.")
        return "Solicitud enviada a Hyprland: " + self.summary()


def parse_desktop(message: str) -> DesktopStep | None:
    text = re.sub(r"^(?:oye )?kore[, :]+", "", normalize(message).strip("¿?¡!. "))
    # Vosk spells out numbers. Only translate a workspace ID, never a window class.
    text = re.sub(r"\b(escritorio|workspace) (" + "|".join(_NUMBERS) + r")\b",
                  lambda m: f"{m[1]} {_NUMBERS.index(m[2]) + 1}", text)
    for pattern in _COMMANDS:
        if match := re.fullmatch(pattern, text):
            values = {k: v for k, v in match.groupdict().items() if v}
            if "workspace" in values:
                values["workspace"] = int(values["workspace"])
            return DesktopStep(**values)
    if re.match(r"(?:(?:ve al|cambia al|enfoca|mueve) (?:el |la )?(?:escritorio|workspace|monitor|ventana))\b", text):
        raise AppError("Destino no válido. Ejemplo: mueve la ventana de kitty al escritorio 2.")
    return None
