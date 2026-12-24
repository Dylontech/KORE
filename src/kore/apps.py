"""Resolve desktop requests locally. No model output or chat arguments are executable."""
import asyncio
import configparser
from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat
import subprocess
import unicodedata


class AppError(Exception):
    pass


# Only system launchers, not .desktop files a chat request can create in HOME.
_DIRECTORIES = (Path("/usr/share/applications"), Path("/usr/local/share/applications"))
_ALIASES = {
    "vs code": ("com.microsoft.VSCode", "code", "code-oss"),
    "vscode": ("com.microsoft.VSCode", "code", "code-oss"),
    "code": ("com.microsoft.VSCode", "code", "code-oss"),
    "terminal": ("kitty", "org.kde.konsole", "Alacritty", "org.gnome.Terminal"),
    "explorador de archivos": ("org.kde.dolphin", "org.gnome.Nautilus", "thunar"),
    "archivos": ("org.kde.dolphin", "org.gnome.Nautilus", "thunar"),
    "calculadora": ("org.kde.kcalc", "org.gnome.Calculator"),
    "chrome": ("google-chrome", "com.google.Chrome"),
    "brave": ("brave-browser", "brave-origin-nightly"),
}
# Only fixed executable/argument pairs, selected by the installed desktop ID.
_NEW_WINDOWS = {
    "com.microsoft.VSCode": ("/usr/bin/code", "--new-window"),
    "code": ("/usr/bin/code", "--new-window"),
    "code-oss": ("/usr/bin/code", "--new-window"),
    "google-chrome": ("/usr/bin/google-chrome-stable", "--new-window"),
    "chromium": ("/usr/bin/chromium", "--new-window"),
    "firefox": ("/usr/bin/firefox", "--new-window", "about:blank"),
    "brave-browser": ("/usr/bin/brave-browser", "--new-window"),
    "brave-origin-nightly": ("/usr/bin/brave-origin-nightly", "--new-window"),
    "org.kde.kate": ("/usr/bin/kate", "--new"),
    "kitty": ("/usr/bin/kitty",),
    "org.kde.konsole": ("/usr/bin/konsole", "--separate"),
    "org.kde.dolphin": ("/usr/bin/dolphin", "--new-window"),
}

_OPEN = re.compile(
    r"(?:(?:hola |oye )?kore[, :]+)?[¿¡]?(?:por favor[, ]+)?"
    r"(?:(?:me )?(?:puedes|podrias) |quiero que |quiero )?"
    r"(?:abre|abreme|abrir|abrirme|abras|lanza|lanzar|inicia|iniciar|ejecuta|ejecutar) "
    r"(?P<target>.+?)(?:,? (?:por favor|porfa))?"
)
_NEW = re.compile(
    r"(?:(?:una )?(?:nueva |otra )?(?:ventana|instancia)(?: nueva)? de |otr[oa] )(.+)"
    r"|(.+?) en (?:una )?(?:otra |nueva )?(?:ventana|instancia)(?: nueva)?"
)


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFD", text.casefold())
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


def _identity(path: Path) -> tuple[int, int, int]:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & stat.S_IWOTH:
        raise AppError("El lanzador no es un archivo de sistema válido.")
    return info.st_dev, info.st_ino, info.st_ctime_ns


@dataclass(frozen=True)
class Launch:
    name: str
    desktop: Path
    identity: tuple[int, int, int]
    new_window: bool
    command: tuple[str, ...]

    def describe(self) -> tuple[str, str]:
        if self.new_window and self.command[0] != "/usr/bin/gio":
            action = f"Solicitar una ventana nueva de {self.name}."
        elif self.new_window:
            action = (f"Volver a abrir {self.name}. No puedo forzar otra instancia; "
                      "la aplicación podría reutilizar la que ya está abierta.")
        else:
            action = f"Abrir {self.name} en tu escritorio."
        return f"¿Autorizas abrir {self.name}?", f"{action}\n\nLanzador: {self.desktop.name}"

    def validate(self) -> None:
        if _identity(self.desktop) != self.identity:
            raise AppError("El lanzador cambió. Vuelve a solicitar la apertura.")
        if not (os.getenv("WAYLAND_DISPLAY") or os.getenv("DISPLAY")):
            raise AppError("Kore no tiene acceso a la sesión gráfica.")

    def apply(self) -> str:
        try:
            self.validate()
            command = self.command
            # A scope keeps GUI children independent of kored. For a direct program,
            # wait only until systemd confirms exec, not until the window is closed.
            mode = ("--scope",) if command[0] == "/usr/bin/gio" else (
                "--service-type=exec", "--property=ExitType=cgroup",
            )
            env = {k: v for k, v in os.environ.items() if not k.startswith("KORE_")}
            env["PATH"] = "/usr/local/bin:/usr/bin:/bin"
            subprocess.run(
                ["/usr/bin/systemd-run", "--user", "--quiet", "--collect", *mode, "--", *command],
                env=env,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                check=True, timeout=12,
            )
        except subprocess.TimeoutExpired as exc:
            raise AppError("No pude confirmar la apertura. Revisa el escritorio antes de repetir.") from exc
        except (OSError, subprocess.CalledProcessError) as exc:
            raise AppError(f"No se pudo iniciar {self.name}. Revisa el lanzador y la sesión gráfica.") from exc
        return f"Envié al escritorio la solicitud de abrir {self.name}."


@dataclass(frozen=True)
class LaunchGroup:
    launches: tuple[Launch, ...]

    def describe(self) -> tuple[str, str]:
        apps = "\n".join(f"- {launch.name} · {launch.desktop.name}" for launch in self.launches)
        return (
            f"¿Autorizas abrir estas {len(self.launches)} aplicaciones?",
            "Una sola autorización abrirá toda esta lista:\n" + apps
            + "\n\nSi un inicio falla, las aplicaciones anteriores podrían haberse abierto.",
        )

    def apply(self) -> str:
        for launch in self.launches:
            launch.validate()
        started: list[str] = []
        for launch in self.launches:
            try:
                launch.apply()
            except AppError as exc:
                if not started:
                    raise
                raise AppError(
                    f"{exc} Ya se había solicitado abrir: {', '.join(started)}."
                ) from exc
            started.append(launch.name)
        return "Envié al escritorio las solicitudes de abrir: " + ", ".join(
            launch.name for launch in self.launches
        ) + "."


def _lookup(target: str, new_window: bool) -> Launch:
    matches = {}
    for directory in _DIRECTORIES:
        for path in directory.glob("*.desktop"):
            try:
                identity = _identity(path)
                parser = configparser.ConfigParser(interpolation=None, strict=False)
                parser.read(path, encoding="utf-8")
                entry = parser["Desktop Entry"]
                if (entry.get("Type") != "Application" or not entry.get("Exec")
                        or entry.getboolean("Hidden", False) or entry.getboolean("NoDisplay", False)):
                    continue
                name = entry["Name"]
                names = (name, entry.get("Name[es]", name), path.stem)
                if path.stem in _ALIASES.get(target, ()) or target in map(_normalize, names):
                    command = _NEW_WINDOWS.get(path.stem) if new_window else None
                    if not command or not os.access(command[0], os.X_OK):
                        command = ("/usr/bin/gio", "launch", str(path))
                    matches[path.stem] = Launch(name, path, identity, new_window, command)
            except (OSError, configparser.Error, KeyError, ValueError, AppError):
                continue
    for preferred in _ALIASES.get(target, ()):
        if preferred in matches:
            return matches[preferred]
    if not matches:
        raise AppError("No encontré esa aplicación. Usa solo el nombre del menú, sin rutas ni argumentos.")
    if len(matches) > 1:
        raise AppError("Hay varios lanzadores. Indica uno por su identificador: " + ", ".join(sorted(matches)))
    return next(iter(matches.values()))


def _known_targets() -> list[str]:
    targets = set(_ALIASES)
    for directory in _DIRECTORIES:
        for path in directory.glob("*.desktop"):
            try:
                _identity(path)
                parser = configparser.ConfigParser(interpolation=None, strict=False)
                parser.read(path, encoding="utf-8")
                entry = parser["Desktop Entry"]
                if (
                    entry.get("Type") != "Application"
                    or not entry.get("Exec")
                    or entry.getboolean("Hidden", False)
                    or entry.getboolean("NoDisplay", False)
                ):
                    continue
                names = (
                    entry["Name"],
                    entry.get("Name[es]", entry["Name"]),
                    path.stem,
                )
                targets.update(
                    normalized for name in names if (normalized := _normalize(name))
                )
            except (OSError, configparser.Error, KeyError, ValueError, AppError):
                continue
    return sorted(targets, key=lambda target: (-len(target), target))


def _parse_targets(target: str) -> tuple[Launch, ...]:
    remaining = target
    targets = _known_targets()
    launches: list[Launch] = []
    while remaining.strip(" ,"):
        remaining = remaining.lstrip(" ,")
        conjunction = re.match(r"^(?:y|e|and)\b\s*", remaining)
        if conjunction:
            if not launches:
                raise AppError("La lista de aplicaciones no puede empezar con una conjunción.")
            remaining = remaining[conjunction.end():]
            if not remaining.strip(" ,"):
                raise AppError("Falta una aplicación después de la conjunción.")
            continue
        candidate = next(
            (
                name for name in targets
                if remaining.startswith(name)
                and (len(remaining) == len(name) or remaining[len(name)] in " ,")
            ),
            None,
        )
        if candidate is None:
            raise AppError(
                "No encontré una aplicación de la lista. Usa los nombres del menú del sistema."
            )
        launches.append(_lookup(candidate, False))
        remaining = remaining[len(candidate):]
    if not launches:
        raise AppError("Indica al menos una aplicación del menú del sistema.")
    return tuple(launches)


async def parse_launch(message: str) -> Launch | LaunchGroup | None:
    match = _OPEN.fullmatch(_normalize(message).strip("¿?¡!., "))
    if not match:
        return None
    target = match["target"]
    window = _NEW.fullmatch(target)
    if window:
        target = window[1] or window[2]
        target = re.sub(r"^(?:la (?:aplicacion|app) (?:de )?|el programa |el |la |una? )", "", target)
        return await asyncio.to_thread(_lookup, target, True)
    target = re.sub(r"^(?:la (?:aplicacion|app) (?:de )?|el programa |el |la |una? )", "", target)
    launches = await asyncio.to_thread(_parse_targets, target)
    return launches[0] if len(launches) == 1 else LaunchGroup(launches)
