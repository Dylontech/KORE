"""Resolve desktop requests locally. No model output or chat arguments are executable."""
import asyncio
import json
import os
import re
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path

from . import browser
from .catalog import AppCatalog, AppEntry, AppError, identity, normalize
from .config import write_private
from .desktop import launch_environment
from .speech_aliases import SPEECH_ALIASES

MAX_LAUNCHES = 8
_ANYWHERE = browser.Choice()
_CHROME = "/usr/bin/google-chrome-stable"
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
    "navegador": tuple(key for ids in browser.BROWSERS.values() for key, _ in ids),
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
    r"(?P<target>(?!(?:el |la |un |una |este )?(?:comandos?|scripts?|orden|actualizacion)\b).+?)(?:,? (?:por favor|porfa))?"
)
_NEW = re.compile(
    r"(?:(?:una )?(?:nueva |otra )?(?:ventana|instancia)(?: nueva)? de |otr[oa] )(.+)"
    r"|(.+?) en (?:una )?(?:otra |nueva )?(?:ventana|instancia)(?: nueva)?"
)


def run_detached(command: tuple[str, ...], env: dict[str, str]) -> None:
    # A scope keeps GUI children independent of kored. For a direct program,
    # wait only until systemd confirms exec, not until the window is closed.
    mode = ("--scope",) if command[0] == "/usr/bin/gio" else (
        "--service-type=exec", "--property=ExitType=cgroup",
        *(f"--setenv={key}" for key in env),
    )
    subprocess.run(
        ["/usr/bin/systemd-run", "--user", "--quiet", "--collect", *mode, "--", *command],
        env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        check=True, timeout=12,
    )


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

    def validate(self, session_environment: dict[str, str] | None = None) -> dict[str, str]:
        if identity(self.desktop) != self.identity:
            raise AppError("El lanzador cambió. Vuelve a solicitar la apertura.")
        return launch_environment(session_environment)

    def apply(self, *, session_environment: dict[str, str] | None = None) -> str:
        try:
            env = self.validate(session_environment)
            run_detached(self.command, env)
        except subprocess.TimeoutExpired as exc:
            raise AppError("No pude confirmar la apertura. Revisa el escritorio antes de repetir.") from exc
        except (OSError, subprocess.CalledProcessError) as exc:
            raise AppError(f"No se pudo iniciar {self.name}. Revisa el lanzador y la sesión gráfica.") from exc
        return f"Envié al escritorio la solicitud de abrir {self.name}."


@dataclass(frozen=True)
class SiteLaunch(Launch):
    """A web page in an installed browser."""
    site: browser.Site
    account: str = ""  # As the user said it.
    profile: str = ""
    play: bool = False

    def describe(self) -> tuple[str, str]:
        where = self.desktop.stem + (f" · cuenta «{self.profile}»" if self.profile else "")
        return f"¿Autorizas abrir {self.name}?", f"Abrir {self.site.url}" + (" y reproducir el primer resultado" if self.play else "") + f"\n\nNavegador: {where}"

    def apply(self, *, session_environment: dict[str, str] | None = None) -> str:
        from . import pages  # It needs the modules that import this one.
        super().apply(session_environment=session_environment)
        if self.play and (played := pages.play_first(self.site.url)):
            return played
        return f"Abriendo {self.name}" + (f" con la cuenta «{self.profile}»." if self.profile else ".")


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

    def apply(self, *, session_environment: dict[str, str] | None = None) -> str:
        for launch in self.launches:
            launch.validate(session_environment)
        started: list[str] = []
        for launch in self.launches:
            try:
                launch.apply(session_environment=session_environment)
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


class UnknownAppError(AppError):
    """An unknown dictated name that can be confirmed and learned locally."""

    def __init__(self, term: str):
        self.term = term
        super().__init__(
            f'No reconocí «{term}». ¿A qué aplicación te refieres? '
            "Elígela o responde con su nombre."
        )


def _aliases_path() -> Path:
    base = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share")
    return base / "kore" / "app_aliases.json"


def _learned_aliases() -> dict[str, str]:
    path = _aliases_path()
    try:
        info = path.lstat()
        if (path.parent.is_symlink() or path.is_symlink() or not path.is_file()
                or info.st_uid != os.getuid() or info.st_mode & 0o077
                or info.st_size > 64_000):
            return {}
        values = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError, TypeError):
        return {}
    if not isinstance(values, dict):
        return {}
    return {
        normalize(alias): desktop_id for alias, desktop_id in values.items()
        if isinstance(alias, str) and isinstance(desktop_id, str)
        and 1 <= len(alias) <= 80 and 1 <= len(desktop_id) <= 255
    }


def learn_alias(alias: str, desktop_id: str) -> None:
    """Persist one user-confirmed voice alias without involving a remote model."""
    key = normalize(alias)
    if not key or len(key) > 80 or any(char in key for char in "\n\r\x00"):
        raise AppError("La corrección de voz no es válida.")
    aliases = _learned_aliases()
    aliases[key] = desktop_id
    try:
        write_private(_aliases_path(), json.dumps(aliases, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError as exc:
        raise AppError("No pude guardar la corrección de voz local.") from exc


def _resolve(
    catalog: AppCatalog, target: str, *, voice: bool, aliases: dict[str, str] | None = None,
) -> AppEntry:
    # An actual launcher, even one called CRM, always wins over a correction.
    candidates = [target]
    if voice and target in SPEECH_ALIASES:
        candidates.append(SPEECH_ALIASES[target])
    if voice:
        learned = _learned_aliases() if aliases is None else aliases
        if target in learned:
            candidates.append(learned[target])
    for candidate in candidates:
        # Learned corrections store the launcher ID with its original case.
        if app := catalog.entries.get(candidate) or catalog.exact(candidate):
            return app
        for preferred in _ALIASES.get(candidate, ()):
            if preferred in catalog.entries:
                return catalog.entries[preferred]
    matches = catalog.variants(target)
    if len(matches) == 1:
        return catalog.entries[next(iter(matches))]
    if voice:
        if not matches and (key := catalog.similar(target)):
            return catalog.entries[key]
        raise UnknownAppError(target)
    if matches:
        raise AppError(f"Varias aplicaciones coinciden con «{target}»: "
                       + ", ".join(sorted(catalog.entries[key].localized for key in matches))
                       + ". Escribe el nombre completo.")
    raise AppError(
        "No encontré esa aplicación. Usa solo el nombre del menú, sin rutas ni argumentos."
    )


def launch_site(catalog: AppCatalog, site: browser.Site, choice: browser.Choice = _ANYWHERE,
                new_window: bool = False) -> SiteLaunch:
    options = [choice.browser] if choice.browser else browser.BROWSERS
    app, program = next(((catalog.entries[key], program) for name in options for key, program in browser.BROWSERS[name]
                         if key in catalog.entries and os.access(program, os.X_OK)), (None, ""))
    if app is None:
        raise AppError(f"No encontré {choice.browser.capitalize() or 'un navegador'} para abrir {site.label}.")
    profile = None
    if program == _CHROME:
        profile = browser.profile_for(choice.account, site.label)
    elif choice.account:
        raise AppError("Solo puedo elegir la cuenta en Chrome.")
    command = (program, *([f"--profile-directory={profile.folder}"] if profile else []),
               *(["--new-window"] if new_window else []), site.url)
    return SiteLaunch(site.label, app.desktop, app.identity, new_window, command, site, choice.account,
                      profile.name if profile else "", choice.play and site.label.split(":")[0] in browser.PLAYABLE)


def open_site(label: str, search: str = "", account: str = "") -> SiteLaunch:
    """For the API: only a site of the list."""
    site = next((site for site in browser.SITES.values() if site.label == label), None)
    if site is None:
        raise AppError("No conozco ese sitio.")
    return launch_site(system_catalog(), site.find(search) if search.strip() else site, browser.Choice(account))


async def parse_site_search(message: str) -> SiteLaunch | None:
    if not (found := browser.parse_search(message)):
        return None
    return launch_site(await asyncio.to_thread(system_catalog), *found)


def launch_for(app: AppEntry, new_window: bool = False, account: str = "") -> Launch:
    command = _NEW_WINDOWS.get(app.desktop.stem) if new_window else None
    # Without an account, Chrome stops at «¿Quién usa Chrome?».
    if app.desktop.stem in {key for key, _ in browser.BROWSERS["chrome"]} and os.access(_CHROME, os.X_OK):
        if profile := browser.profile_for(account):
            command = (*(command or (_CHROME,)), f"--profile-directory={profile.folder}")
    elif account:
        raise AppError("Solo puedo elegir la cuenta en Chrome.")
    if not command or not os.access(command[0], os.X_OK):
        command = ("/usr/bin/gio", "launch", str(app.desktop))
    return Launch(app.name, app.desktop, app.identity, new_window, command)


def launch_named(names: list[str]) -> Launch | LaunchGroup:
    """Applications by the names of the menu. An unknown or ambiguous one opens nothing."""
    if not 1 <= len(names) <= MAX_LAUNCHES:
        raise AppError(f"Puedes abrir de 1 a {MAX_LAUNCHES} aplicaciones por solicitud.")
    catalog = system_catalog()
    found = {app.desktop: app for app in (_resolve(catalog, normalize(name), voice=False) for name in names)}
    launches = tuple(launch_for(app) for app in found.values())
    return launches[0] if len(launches) == 1 else LaunchGroup(launches)


def resolve_app_answer(catalog: AppCatalog, answer: str) -> AppEntry | None:
    """Resolve the answer to a clarification, or None if it is not an application."""
    target = normalize(answer).strip("¿?¡!., ")
    if not target:
        return None
    try:
        return _resolve(catalog, target, voice=True)
    except UnknownAppError:
        return None


def system_catalog() -> AppCatalog:
    return AppCatalog(_DIRECTORIES)


def window_names(target: str) -> set[str]:
    """Window classes that may belong to an application the user named."""
    target = normalize(target)
    catalog = system_catalog()
    names = {target}
    for alias in (SPEECH_ALIASES.get(target), _learned_aliases().get(target)):
        if alias:
            names.add(normalize(alias))
    for name in tuple(names):
        names.update(normalize(key) for key in _ALIASES.get(name, ()))
    if not names & (catalog.ids.keys() | catalog.names.keys()):
        variants = catalog.variants(target)
        if len(variants) == 1:
            names.update(normalize(key) for key in variants)
    for name in tuple(names):
        for key in catalog.ids.get(name, set()) | catalog.names.get(name, set()):
            names.update((normalize(key), normalize(catalog.entries[key].wm_class)))
    return names - {""}


def _variant_prefix(catalog: AppCatalog, text: str) -> str:
    """The longest run of leading words that is part of some application name."""
    match = re.match(r"\w+(?: \w+)*", text)
    words = match[0].split() if match else []
    for count in range(min(len(words), 8), 0, -1):
        prefix = " ".join(words[:count])
        # One word must be the whole item: «visual estudio» is not «visual».
        if count == 1 and not re.match(r"\s*(?:$|,|(?:y|e|and)\b)", text[len(prefix):]):
            return ""
        if catalog.variants(prefix):
            return prefix
    return ""


def _parse_targets(
    catalog: AppCatalog, target: str, new_window: bool, voice: bool, confirmed: dict[str, str],
    choice: browser.Choice = _ANYWHERE,
) -> Launch | LaunchGroup:
    aliases = {**_learned_aliases(), **confirmed} if voice else {}

    def launch(name: str) -> Launch:
        site = browser.SITES.get(name)
        # An installed application goes first, unless the user asked for the browser.
        if site and (choice.explicit or not (catalog.exact(name) or len(catalog.variants(name)) == 1)) and name not in aliases:
            return launch_site(catalog, site, choice, new_window)
        try:
            app = _resolve(catalog, name, voice=voice, aliases=aliases)
        except UnknownAppError:
            if site := browser.similar(name):
                return launch_site(catalog, site, choice, new_window)
            raise
        return launch_for(app, new_window, choice.account)

    if new_window:
        return launch(target)

    names = catalog.names.keys() | catalog.ids.keys() | _ALIASES.keys() | browser.SITES.keys()
    if voice:
        names.update(SPEECH_ALIASES)
        names.update(aliases)
    targets = sorted(names, key=lambda name: (-len(name), name))
    launches: list[Launch] = []
    seen = set()
    # Dictation adds full stops between sentences: «Abre Steam. Abre Chrome.»
    remaining = re.sub(r"[.;](?=\s)", ",", target) if voice else target
    while remaining:
        if len(launches) >= MAX_LAUNCHES:
            raise AppError(f"Puedes abrir hasta {MAX_LAUNCHES} aplicaciones por solicitud.")
        candidate = next((name for name in targets if remaining.startswith(name)
                          and (len(remaining) == len(name) or remaining[len(name)] in " ,")), None)
        variant = _variant_prefix(catalog, remaining)
        if len(variant) > len(candidate or ""):
            candidate = variant
        if candidate is None:
            if not voice:
                raise AppError("No encontré una aplicación de la lista. Usa los nombres del menú del sistema.")
            candidate = re.split(r"\s+(?:y|e|and)\s+|,", remaining, maxsplit=1)[0].strip()
        found = launch(candidate)
        # Several names for one application open it once.
        key = found.site.url if isinstance(found, SiteLaunch) else found.desktop
        if key not in seen:
            seen.add(key)
            launches.append(found)
        remaining = remaining[len(candidate):].lstrip()
        if remaining:
            # Also allow space-separated names, as Vosk often omits punctuation.
            remaining = remaining.removeprefix(",").lstrip()
            remaining = re.sub(r"^(?:y|e|and)\b\s*", "", remaining)
            if voice:
                remaining = re.sub(r"^[¿¡]?(?:abre|abreme|lanza|inicia|ejecuta) (?:el |la )?", "", remaining)
            if not remaining or re.match(r"^(?:y|e|and)\b|^,", remaining):
                raise AppError("Falta una aplicación después del separador.")
    if not launches:
        raise AppError("Indica al menos una aplicación del menú del sistema.")
    return launches[0] if len(launches) == 1 else LaunchGroup(tuple(launches))


async def parse_launch(
    message: str, *, voice: bool = False, catalog: AppCatalog | None = None,
    confirmed: dict[str, str] | None = None,
) -> Launch | LaunchGroup | None:
    match = _OPEN.fullmatch(normalize(message).strip("¿?¡!., "))
    if not match:
        return None
    target = match["target"]
    window = _NEW.fullmatch(target)
    if window:
        target = window[1] or window[2]
    target = re.sub(r"^(?:la (?:aplicacion|app|pagina|web) (?:de )?|el (?:programa|sitio(?: de)?) |el |la |una? )", "", target)
    if catalog is None:
        catalog = await asyncio.to_thread(system_catalog)
    whole, (target, choice) = target, browser.split_choice(target)
    if whole in catalog.names or whole in catalog.ids:
        target, choice = whole, browser.Choice()
    if not catalog.exact(target) and (site := browser.address(target, message)):
        return launch_site(catalog, site, choice, bool(window))
    if (search := re.fullmatch(r"(.+?) (?:y|e) (?:(?:busca|buscame)|(pon|ponme|reproduce)) (.+)", target)) and search[1] in browser.SITES:
        return launch_site(catalog, browser.SITES[search[1]].find(search[3]), replace(choice, play=bool(search[2])), bool(window))
    return _parse_targets(catalog, target, bool(window), voice, confirmed or {}, choice)
