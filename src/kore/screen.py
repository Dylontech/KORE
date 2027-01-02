"""One look at the screen, only when the user asks. The picture stays in memory: it is never written anywhere."""
import json
import re
import subprocess
import time
from base64 import b64encode
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

from . import voice
from .apps import system_catalog, window_names
from .catalog import AppError, normalize
from .config import config_path, write_private
from .hyprland import _MONITOR, _belongs, _hyprctl, _query, _session, _valid_address

MAX_IMAGE = 16 * 1024 * 1024
_FADE = 0.5  # Seconds Hyprland takes to fade a window.
# Their windows are never allowed for good.
_SECRET = re.compile(r"keepass|bitwarden|1password|secrets|seahorse|kwallet|authenticator|proton-?pass", re.IGNORECASE)

_ASK = r"(?:(?:oye )?kore[, ]+)?(?:por favor[, ]+)?(?:(?:me )?(?:puedes|podrias) |quiero que )?"
_LOOK = (r"(?:(?:mira|ve|observa|revisa|lee|describe|analiza|explica|resume|traduce)(?:me)?"
         r"|ver|mirar|observar|revisar|leer(?:me)?|describir(?:me)?|analizar|explicar(?:me)?|resumir(?:me)?|traducir(?:me)?"
         r"|mires|observes|revises|leas|describas|analices|expliques|resumas|traduzcas"
         r"|ayuda(?:me)? con"
         r"|(?:(?:dime|explica(?:me)?|lee(?:me)?|describe|resume|mira) )?(?:que|lo que) (?:ves|miras|hay|sale|aparece|dice|estoy viendo|tengo|(?:error|mensaje) (?:hay|ves|sale|aparece|dice))(?: en)?)")
_SCREEN = r"(?P<screen>(?:toda )?(?:mi|la|esta) pantalla(?: completa)?|(?:mi|el|este|todo el) monitor)"
_WINDOW = r"(?P<window>(?:la|esta|mi) ventana)(?: (?:activa|actual|abierta)| (?:de|del) (?:el |la )?(?P<app>[^\W_][\w .+-]{0,79}?))?"
_END = r"(?:[,:.;]? (?:y|ahora|ahorita|a ver|por favor|porfa|para) .*|[,:.;] .*| (?:ahora|ahorita|a ver|por favor|porfa))?"
_PLACE = re.compile(rf"{_ASK}{_LOOK} (?:{_SCREEN}|{_WINDOW}){_END}")
# «Esto» is the screen only when nothing after it says what it is.
_THIS = re.compile(
    rf"{_ASK}(?:"
    r"(?:dime )?(?:que ves|que estoy viendo)"
    r"|(?:mira|revisa|lee|leeme|ayudame con) (?:esto|est[ea] (?:error|mensaje|aviso|imagen|foto|pagina|grafica|dialogo))"
    r"|que (?:error|mensaje|aviso) es est[eao]|que dice (?:aqui|esto)"
    r")(?: (?:aqui|ahora|ahorita|a ver|por favor|porfa))?"
    r"(?:,? (?:y )?(?:dime|explicame|ayudame|que (?:es|significa|opinas|hago|ves|dice))\b[^:]*)?")


@dataclass(frozen=True)
class Target:
    """The focused monitor, or a window: the last one used or that of a program."""
    window: bool = False
    app: str = ""


def parse(message: str) -> Target | None:
    if "\n" in message.strip() or len(message) > 300:  # It brings its own text.
        return None
    text = normalize(re.sub(r"[¿?¡!]", " ", message)).strip(" .,")
    if match := _PLACE.fullmatch(text):
        return Target(bool(match["window"]), (match["app"] or "").strip())
    return Target() if _THIS.fullmatch(text) else None


@dataclass(frozen=True)
class ScreenView:
    """What would be sent, and the programs in it: window class and name."""
    image: bytes = field(repr=False)
    programs: tuple[tuple[str, str], ...]
    what: str

    @property
    def lasting(self) -> bool:
        """Whether these programs can be allowed for good."""
        return bool(self.programs) and all(key and not _SECRET.search(f"{key} {label}") for key, label in self.programs)

    @property
    def allowed(self) -> bool:
        return self.lasting and {key for key, _ in self.programs} <= allowed().keys()

    @property
    def url(self) -> str:
        return "data:image/jpeg;base64," + b64encode(self.image).decode()

    def describe(self) -> tuple[str, str]:
        names = "\n".join(f"- {label}" for _, label in self.programs) or "- Ninguno"
        return "¿Envío esta imagen para responderte?", f"{self.what}\n\nProgramas:\n{names}"


def _path():
    return config_path().with_name("screen.json")


def allowed() -> dict[str, str]:
    """Window class and name of what may be sent without asking. Anything unreadable asks."""
    try:
        saved = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(saved, dict) or not all(isinstance(value, str) for value in saved.values()):
        return {}
    return saved


def _save(programs: dict[str, str]) -> None:
    try:
        write_private(_path(), json.dumps(programs, ensure_ascii=False, indent=1) + "\n")
    except OSError as exc:
        raise AppError("No pude guardar los permisos de la pantalla.") from exc


def allow(view: ScreenView) -> None:
    if not view.lasting:
        raise AppError("Estos programas se autorizan cada vez.")
    _save(allowed() | dict(view.programs))


def revoke(program: str) -> None:
    _save({key: label for key, label in allowed().items() if key != program})


def _programs(rows: list[dict]) -> tuple[tuple[str, str], ...]:
    try:
        catalog = system_catalog()
    except AppError:
        catalog = None
    found = {}
    for row in rows:
        name = str(row.get("class") or "")
        entries = catalog.ids.get(normalize(name), ()) if catalog else ()
        app = catalog.entries.get(next(iter(entries))) if len(entries) == 1 else None
        found[normalize(name)] = (app.localized or app.name) if app else name or "Programa sin nombre"
    return tuple(sorted(found.items()))


def _windows(session_environment) -> list[dict]:
    return [row for row in _query("clients", session_environment) if row.get("mapped") is True]


def _shown(monitor: dict, rows: list[dict]) -> list[dict]:
    """The windows of the workspaces on that monitor. Hyprland says «visible» also for those of others."""
    spaces = {(monitor.get(key) or {}).get("name") for key in ("activeWorkspace", "specialWorkspace")} - {None, ""}
    return [row for row in rows if row.get("monitor") == monitor.get("id")
            and (row.get("pinned") is True or (row.get("workspace") or {}).get("name") in spaces)]


def _monitor(session_environment) -> dict:
    found = [row for row in _query("monitors", session_environment) if row.get("focused") is True]
    if len(found) != 1 or not re.fullmatch(_MONITOR, str(found[0].get("name"))):
        raise AppError("No pude identificar el monitor que estás usando.")
    return found[0]


def _opacity(address: str, values: dict[str, str]) -> str:
    return " ".join(f'hl.dispatch(hl.dsp.window.set_prop({{ window = "address:{address}", prop = "{name}", value = "{value}" }}))'
                    for name, value in values.items())


@contextmanager
def _without_kore(shown: list[dict], session_environment):
    """Kore's panel, transparent for a moment so that it does not cover the rest. Says whether it worked.

    Hiding the window would discard its temporary chat and move it."""
    def run(code: str) -> bool:
        try:
            return _hyprctl("eval", code, session_environment=session_environment) == "ok"
        except AppError:
            return False

    def usual(address: str, name: str) -> str:
        try:
            value = _hyprctl("getprop", f"address:{address}", name, session_environment=session_environment)
        except AppError:
            value = ""
        if name == "no_blur":
            return "1" if value == "true" else "0"
        return value if re.fullmatch(r"0?\.[0-9]*[1-9][0-9]*", value) else "1"

    windows = [row["address"] for row in shown if _belongs(row, {"quickshell"}) and _valid_address(row.get("address"))
               and str(row.get("title")).startswith("Kore")]  # Other programs also use Quickshell.
    gone = {"opacity": "0", "opacity_inactive": "0", "no_blur": "1"}  # A transparent window still blurs what is behind.
    back = " ".join(_opacity(address, {name: usual(address, name) for name in gone}) for address in windows)
    try:
        # Hyprland itself brings it back if this service dies meanwhile.
        hidden = bool(windows) and run(f'hl.timer(function() {back} end, {{ timeout = 6000, type = "oneshot" }}) '
                                       + " ".join(_opacity(address, gone) for address in windows))
        if hidden:
            time.sleep(_FADE)
        yield hidden
    finally:
        if windows:
            run(back)


def _grim(env, *what: str) -> bytes:
    try:
        image = subprocess.run(["/usr/bin/grim", *what, "-t", "jpeg", "-q", "80", "-"], env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=5).stdout
    except FileNotFoundError as exc:
        raise AppError("Falta «grim», que captura la pantalla. Instálalo y repite la petición.") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise AppError("No pude capturar la pantalla.") from exc
    if not image.startswith(b"\xff\xd8") or len(image) > MAX_IMAGE:
        raise AppError("No pude capturar la pantalla.")
    return image


def capture(target: Target, session_environment: dict[str, str] | None = None) -> ScreenView | None:
    """None when the user named something that is not a program: «explica la ventana de Overton»."""
    env = _session(session_environment)
    try:
        if not voice._session_active(env.get("XDG_SESSION_ID")):
            raise AppError("La sesión está bloqueada: no miré la pantalla.")
    except RuntimeError as exc:
        raise AppError(str(exc)) from exc
    note = ""
    if not target.window:
        monitor, rows = _monitor(session_environment), _windows(session_environment)
        shown = _shown(monitor, rows)
        # Kore in full screen covers the rest: the picture would only show Kore.
        if any(_belongs(row, {"quickshell"}) and isinstance(row.get("fullscreen"), int) and row["fullscreen"] & 2
               for row in shown):
            target, note = replace(target, window=True), " Kore ocupa la pantalla, así que miré la última ventana que usaste."
        else:
            with _without_kore(shown, session_environment) as hidden:
                image = _grim(env, "-o", monitor["name"])
            # Both lists: another window may have appeared meanwhile.
            shown += _shown(_monitor(session_environment), _windows(session_environment))
            return ScreenView(image, _programs([row for row in shown if not _belongs(row, {"quickshell"})]),
                              f"Todo el monitor {monitor['name']}, con la barra y las notificaciones visibles."
                              + (" El panel de Kore no sale." if hidden else ""))
    rows = [row for row in _windows(session_environment) if not _belongs(row, {"quickshell"})]
    if target.app:
        names = window_names(target.app)
        rows = [row for row in rows if _belongs(row, names)]
        catalog = system_catalog()
        if not rows and not names & (catalog.ids.keys() | catalog.names.keys()):
            return None
    if not rows:
        raise AppError(f"No hay ventanas abiertas de {target.app}." if target.app else "No hay ninguna ventana abierta.")
    row = min(rows, key=lambda row: row["focusHistoryID"] if isinstance(row.get("focusHistoryID"), int) else 9999)
    if not re.fullmatch(r"[0-9a-f]{1,32}", str(row.get("stableId"))):
        raise AppError("Esta versión de Hyprland no permite capturar una sola ventana. Pide «mira mi pantalla».")
    programs = _programs([row])
    return ScreenView(_grim(env, "-T", row["stableId"]), programs, f"Solo una ventana de {programs[0][1]}.{note}")
