"""Session checks for graphical launches; no compositor command is needed for GIO."""
import os
import stat
from collections.abc import Mapping
from pathlib import Path

from .catalog import AppError

_SESSION_KEYS = (
    "WAYLAND_DISPLAY", "DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "XDG_SESSION_ID",
    "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "HYPRLAND_INSTANCE_SIGNATURE",
    "DBUS_SESSION_BUS_ADDRESS", "XDG_DATA_DIRS", "XDG_CONFIG_DIRS", "XDG_DATA_HOME",
    "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME", "SSH_AUTH_SOCK",
    "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "QT_QPA_PLATFORM",
    "QT_QPA_PLATFORMTHEME", "QT_STYLE_OVERRIDE", "GDK_BACKEND", "GTK_THEME",
    "LC_ALL", "LC_ADDRESS", "LC_COLLATE", "LC_CTYPE", "LC_IDENTIFICATION", "LC_MEASUREMENT",
    "LC_MESSAGES", "LC_MONETARY", "LC_NAME", "LC_NUMERIC", "LC_PAPER", "LC_TELEPHONE", "LC_TIME",
)

SESSION_OVERRIDE_KEYS = frozenset({
    "WAYLAND_DISPLAY", "DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "XDG_SESSION_ID",
    "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP",
    "HYPRLAND_INSTANCE_SIGNATURE", "DBUS_SESSION_BUS_ADDRESS", "XDG_DATA_DIRS",
    "XDG_CONFIG_DIRS", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME",
    "XDG_STATE_HOME",
})


def launch_environment(session_environment: Mapping[str, str] | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k in _SESSION_KEYS}
    if session_environment:
        if any(key not in SESSION_OVERRIDE_KEYS or not isinstance(value, str)
               or len(value) > 2048 or any(ord(char) < 32 or ord(char) == 127 for char in value)
               for key, value in session_environment.items()):
            raise AppError("El contexto de sesión gráfica no es válido.")
        env.update(session_environment)
    env["PATH"] = "/usr/local/bin:/usr/bin:/bin"
    if display := env.get("WAYLAND_DISPLAY"):
        path = Path(display)
        if not path.is_absolute():
            if not env.get("XDG_RUNTIME_DIR") or path.name != display:
                raise AppError("La sesión Wayland no tiene una ruta de socket válida.")
            path = Path(env["XDG_RUNTIME_DIR"]) / path
        try:
            info = path.lstat()
        except OSError as exc:
            raise AppError("No se encontró el socket Wayland. Reinicia Kore en la sesión actual.") from exc
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
            raise AppError("El socket Wayland no pertenece a esta sesión de usuario.")
    elif not env.get("DISPLAY"):
        raise AppError("Kore no tiene acceso a la sesión gráfica.")
    return env
