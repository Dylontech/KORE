"""What the user was playing or working on. Reads local files only; changes nothing."""
import json
import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .apps import run_detached
from .catalog import AppError, normalize
from .desktop import SESSION_OVERRIDE_KEYS, launch_environment

# Programs sold as games: Wallpaper Engine, VRoid Studio, SteamVR, Blender, Krita, Aseprite and OBS Studio.
_NOT_GAMES = {"431960", "1486350", "250820", "365670", "1372280", "431730", "1905180"}
_TOOLS = re.compile(r"Proton (?:\d|-|Experimental|Hotfix|Next|EasyAntiCheat|BattlEye)|Steam Linux Runtime|Steamworks Common")
_INSTALLED = 4  # Bit of StateFlags.
_PAIR = re.compile(r'^\s*"([^"]+)"\s+"((?:[^"\\]|\\.)*)"\s*$', re.MULTILINE)
_LAUNCHING = (b"SteamLaunch", b"steam://rungameid/", b"steam://run/", b"-applaunch")


@dataclass(frozen=True)
class Game:
    id: str
    name: str
    played: int

    def open(self, session: dict[str, str]) -> None:
        if not re.fullmatch(r"\d{1,20}", self.id):
            raise AppError("El juego no tiene un identificador válido.")
        run_detached(("/usr/bin/steam", f"steam://rungameid/{self.id}"), launch_environment(session))


@dataclass(frozen=True)
class Project:
    path: Path

    @property
    def name(self) -> str:
        return self.path.name

    def open(self, session: dict[str, str], *, reuse: bool = False) -> None:
        if not self.path.is_absolute() or not self.path.is_dir():
            raise AppError("La carpeta del proyecto ya no existe.")
        command = ("/usr/bin/code", *(["--reuse-window"] if reuse else []), str(self.path))
        run_detached(command, launch_environment(session))


@dataclass(frozen=True)
class GitState:
    changed: int
    ahead: int

    def summary(self) -> str:
        parts = []
        if self.changed:
            parts.append(f"{self.changed} {'archivo' if self.changed == 1 else 'archivos'} sin commit")
        if self.ahead:
            parts.append(f"{self.ahead} {'commit' if self.ahead == 1 else 'commits'} sin subir")
        return " y ".join(parts)


def session() -> dict[str, str]:
    """The current graphical session. The daemon may be older than the compositor."""
    try:
        lines = subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True,
                               text=True, timeout=5, check=True).stdout.splitlines()
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return {}
    pairs = (line.partition("=")[::2] for line in lines)
    # Quoted values hold characters that no session variable needs.
    return {key: value for key, value in pairs
            if key in SESSION_OVERRIDE_KEYS and value and not value.startswith("$'") and len(value) <= 2048}


def data_folder() -> Path:
    return Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share")


def steam_folder() -> Path:
    return data_folder() / "Steam"


def _text(path: Path) -> str:
    try:
        with path.open("rb") as stream:
            return stream.read(1_000_000).decode("utf-8", "replace")
    except OSError:
        return ""


def installed_games() -> list[Game]:
    """From every Steam library, by last use. "played" is 0 for a game that was never opened."""
    folders = {steam_folder() / "steamapps"}
    for key, value in _PAIR.findall(_text(steam_folder() / "steamapps/libraryfolders.vdf")):
        if key == "path":
            folders.add(Path(value.replace("\\\\", "\\")) / "steamapps")
    games = {}
    for folder in folders:
        for path in folder.glob("appmanifest_*.acf"):
            data = dict(reversed(_PAIR.findall(_text(path))))  # The first of repeated keys wins.
            number, name = data.get("appid", ""), " ".join(data.get("name", "").split())
            played, state = data.get("LastPlayed", ""), data.get("StateFlags", "")
            if (number.isdecimal() and name and number not in _NOT_GAMES and not _TOOLS.match(name)
                    and state.isdecimal() and int(state) & _INSTALLED):
                games[number] = Game(number, name, int(played) if played.isdecimal() else 0)
    return sorted(games.values(), key=lambda game: -game.played)


def recent_games(limit: int = 3) -> list[Game]:
    return [game for game in installed_games() if game.played][:limit]


def game_starting() -> bool:
    """A shortcut opened Steam only to start a game."""
    for path in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if path.stat().st_uid == os.getuid() and any(mark in path.read_bytes() for mark in _LAUNCHING):
                return True
        except OSError:
            continue
    return False


def recent_projects(limit: int = 30) -> list[Project]:
    """Local folders opened in VS Code, most recently used first."""
    base = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "Code/User/workspaceStorage"
    used = {}
    for path in base.glob("*/workspace.json"):
        try:
            uri = urlsplit(json.loads(_text(path))["folder"])
            folder = Path(unquote(uri.path))
            if uri.scheme != "file" or uri.netloc or not folder.name or not folder.is_dir():
                continue
            state = path.with_name("state.vscdb")
            moment = (state if state.exists() else path).stat().st_mtime
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        used[folder] = max(moment, used.get(folder, 0))
    return [Project(folder) for folder in sorted(used, key=used.get, reverse=True)[:limit]]


def project_of(title: str, projects: list[Project]) -> Project | None:
    """The project in a title such as «file - folder - Visual Studio Code»."""
    parts = [normalize(part) for part in re.split(r" [-—] ", title)][:-1]
    for part in reversed(parts):
        part = part.strip("●• ")
        for project in projects:
            if normalize(project.name) == part:
                return project
    return None


def git(path: Path, *arguments: str, limit: float = 5) -> str | None:
    """Output of a git command, without running programs of the repository. None when it fails."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "KORE_"))}
    try:
        if not stat.S_ISDIR(path.stat().st_mode):
            return None
        done = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-C", str(path), *arguments],
            env=env | {"GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, errors="replace", timeout=limit, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout


def git_state(path: Path) -> GitState | None:
    """None when it is not a repository or git cannot tell."""
    output = git(path, "status", "--porcelain=v2", "--branch")
    if output is None:
        return None
    changed = sum(1 for line in output.splitlines() if line[:2] in {"1 ", "2 ", "u ", "? "})
    ahead = re.search(r"^# branch\.ab \+(\d+)", output, re.MULTILINE)
    return GitState(changed, int(ahead[1]) if ahead else 0)
