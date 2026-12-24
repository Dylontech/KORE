"""One local snapshot per request. Never interpret Exec as a command."""
import configparser
import stat
import unicodedata
from dataclasses import dataclass
from pathlib import Path


class AppError(Exception):
    pass


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFD", text.casefold())
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


def identity(path: Path) -> tuple[int, int, int]:
    try:
        info = path.lstat()
        parent = path.parent.lstat()
    except OSError as exc:
        raise AppError("El lanzador ya no está disponible. Solicita la apertura de nuevo.") from exc
    if (not stat.S_ISREG(info.st_mode) or not stat.S_ISDIR(parent.st_mode)
            or info.st_uid != parent.st_uid
            or (info.st_mode | parent.st_mode) & (stat.S_IWGRP | stat.S_IWOTH)):
        raise AppError("El lanzador no es un archivo de sistema válido.")
    return info.st_dev, info.st_ino, info.st_ctime_ns


@dataclass(frozen=True)
class AppEntry:
    name: str
    localized: str
    desktop: Path
    identity: tuple[int, int, int]


class AppCatalog:
    def __init__(self, directories: tuple[Path, ...]):
        self.entries: dict[str, AppEntry] = {}
        self.ids: dict[str, set[str]] = {}
        self.names: dict[str, set[str]] = {}
        for directory in directories:
            for path in directory.glob("*.desktop"):
                try:
                    stamp = identity(path)
                    parser = configparser.ConfigParser(interpolation=None, strict=False)
                    parser.read(path, encoding="utf-8")
                    entry = parser["Desktop Entry"]
                    if (entry.get("Type") != "Application" or not entry.get("Exec", "").strip()
                            or entry.getboolean("Hidden", False) or entry.getboolean("NoDisplay", False)):
                        continue
                    name = entry["Name"].strip()
                    if name and path.stem:
                        self.entries[path.stem] = AppEntry(name, entry.get("Name[es]", name), path, stamp)
                except (OSError, configparser.Error, KeyError, ValueError, AppError):
                    continue

        # Build secondary indexes only after resolving duplicate desktop IDs.
        for key, app in self.entries.items():
            for value in (key, app.desktop.name):
                if label := normalize(value):
                    self.ids.setdefault(label, set()).add(key)
            for value in (app.name, app.localized):
                if label := normalize(value):
                    self.names.setdefault(label, set()).add(key)

    def exact(self, target: str) -> AppEntry | None:
        matches = self.ids.get(target) or self.names.get(target)
        if not matches:
            return None
        if len(matches) > 1:
            raise AppError("Hay varios lanzadores. Indica uno por su identificador: "
                           + ", ".join(sorted(matches)))
        return self.entries[next(iter(matches))]
