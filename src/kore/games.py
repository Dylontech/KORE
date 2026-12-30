"""The installed games on Kore's shelf. Reads local files only; the panel can only choose one of these."""
import json
import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import activity
from .apps import _DIRECTORIES, launch_for, run_detached
from .catalog import AppCatalog, AppError, normalize
from .desktop import launch_environment

_EPIC = Path("/usr/bin/EpicGamesLauncher")
_EPIC_ID = re.compile(r"[\w.-]{1,100}", re.ASCII)
# Programs that list themselves as games: stores, players of music and emulators without a genre.
_STORES = {"steam", "heroic", "epic-games-launcher", "net.lutris.Lutris"}
_OTHER_KINDS = {"Network", "Audio", "AudioVideo", "Music", "Development", "Utility", "Settings", "System"}
_GENRES = {"ActionGame", "AdventureGame", "ArcadeGame", "BoardGame", "BlocksGame", "CardGame", "KidsGame",
           "LogicGame", "RolePlaying", "Shooter", "Simulation", "SportsGame", "StrategyGame"}
_ICON_FOLDERS = ("pixmaps", *(f"icons/hicolor/{size}/apps" for size in
                              ("512x512", "256x256", "scalable", "192x192", "128x128", "64x64", "48x48")))


@dataclass(frozen=True)
class Title:
    id: str
    name: str
    store: str
    open: Callable[[dict[str, str]], object]
    cover: Path | None = None  # A portrait picture.
    icon: Path | None = None
    played: int = 0

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "store": self.store,
                "cover": self.cover.as_uri() if self.cover else "", "icon": self.icon.as_uri() if self.icon else ""}


def _steam() -> list[Title]:
    pictures = activity.steam_folder() / "appcache/librarycache"

    def cover(number: str) -> Path | None:
        # Newer versions of Steam keep each picture in a folder with its hash.
        for pattern in ("library_600x900.jpg", "*/library_600x900.jpg", "*/library_capsule.jpg"):
            if found := next((pictures / number).glob(pattern), None):
                return found
        return None

    return [Title(f"steam:{game.id}", game.name, "Steam", game.open, cover(game.id), played=game.played)
            for game in activity.installed_games()]


@lru_cache(maxsize=1)
def _epic_catalog(path: Path, _changed: int) -> dict:
    """Name and cover of what the account owns. It is a big file, so it is only read when it changes."""
    known = {}
    for key, entry in json.loads(path.read_bytes())["items"].items():
        item = entry["item"]
        tall = [image["md5"] for image in item["keyImages"] if image["type"] == "DieselGameBoxTall"]
        known[key] = {"name": item["title"], "cover": tall[0] if tall else "", "game": not item.get("mainGameItem")
                      and "games" in [category["path"] for category in item["categories"]]}
    return known


def _epic() -> list[Title]:
    base = activity.data_folder() / "com.epicgames.eglv2"
    records = {}
    try:
        lines = (base / "installations.jsonl").read_text("utf-8", "replace").splitlines()
    except OSError:
        return []
    for line in lines:  # A journal: the last line of each installation wins.
        try:
            record = json.loads(line)
            if "installationId" in record:
                records[record["installationId"]] = record
        except (ValueError, TypeError):
            continue
    records = {key: record for key, record in records.items() if not record.get("deleted")}
    if not records:
        return []
    try:
        path = base / "cache/prod/catalog-cache.json"
        known = _epic_catalog(path, path.stat().st_mtime_ns)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        known = {}
    pictures = Path(os.getenv("XDG_CACHE_HOME") or Path.home() / ".cache") / "com.epicgames.eglv2/images"
    titles = []
    for record in records.values():
        parts = [record.get(key) for key in ("namespace", "itemId", "artifactId")]
        folder = record.get("dir")
        # "version" is there since the first installation ends, also during an update.
        if (not record.get("version") or not isinstance(folder, str) or not Path(folder).is_dir()
                or not all(isinstance(part, str) and _EPIC_ID.fullmatch(part) for part in parts)):
            continue
        item = known.get(parts[1], {"name": Path(folder).name, "cover": "", "game": True})
        if not item["game"]:
            continue
        cover = pictures / f"{item['cover']}.jpg"
        link = f"com.epicgames.launcher://apps/{':'.join(parts)}?action=launch"
        titles.append(Title(
            f"epic:{parts[2]}", item["name"], "Epic Games",
            lambda session, link=link: run_detached((str(_EPIC), link), launch_environment(session)),
            cover if re.fullmatch(r"[0-9a-f]{32}", item["cover"]) and cover.is_file() else None))
    return titles


def _icon(name: str) -> Path | None:
    if name.startswith("/"):
        return Path(name) if Path(name).is_file() else None
    if not name or "/" in name:
        return None
    paths = (Path("/usr/share") / folder / f"{name}{end}" for folder in _ICON_FOLDERS for end in (".png", ".svg"))
    return next((path for path in paths if path.is_file()), None)


def _system() -> list[Title]:
    titles = []
    for key, app in AppCatalog(_DIRECTORIES).entries.items():
        kinds = app.categories
        if ("Game" not in kinds or key in _STORES or kinds & _OTHER_KINDS
                or ("Emulator" in kinds and not kinds & _GENRES)):
            continue
        titles.append(Title(f"app:{key}", app.localized, "Linux",
                            lambda session, app=app: launch_for(app).apply(session_environment=session),
                            icon=_icon(app.icon)))
    return titles


def installed() -> list[Title]:
    """Last played first and the others by name."""
    return sorted([*_steam(), *_epic(), *_system()], key=lambda title: (-title.played, normalize(title.name)))


def play(wanted: str) -> None:
    title = next((title for title in installed() if title.id == wanted), None)
    if title is None:
        raise AppError("Ese juego ya no está instalado.")
    try:
        title.open(activity.session())
    except subprocess.TimeoutExpired as exc:
        raise AppError("No pude confirmar la apertura. Revisa el escritorio antes de repetir.") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise AppError(f"No se pudo abrir {title.name}. Revisa que {title.store} funcione.") from exc
