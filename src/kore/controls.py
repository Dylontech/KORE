"""Sound, music, brightness, networks and the end-4 shell. A closed vocabulary: no text reaches a shell."""
import json
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .catalog import AppError, normalize
from .desktop import launch_environment
from .hyprland import _ASK, _hyprctl
from .reminders import _NUMBERS as _SMALL_NUMBERS

Operation = Literal[
    "volume_set", "volume_up", "volume_down", "mute", "unmute", "mic_mute", "mic_unmute",
    "play", "pause", "next", "previous",
    "brightness_set", "brightness_up", "brightness_down", "night_on", "night_off", "theme_dark", "theme_light",
    "wifi_on", "wifi_off", "wifi_connect",
    "bluetooth_on", "bluetooth_off", "bluetooth_connect", "bluetooth_disconnect",
    "panel_open", "panel_close", "lock", "screenshot",
    "game_on", "game_off", "power_saver", "power_balanced", "power_performance", "ai_off", "ai_on",
]
OPERATIONS = get_args(Operation)

_SUMMARIES = {
    "volume_set": "Poner el volumen al {value} %.", "volume_up": "Subir el volumen {value} puntos.",
    "volume_down": "Bajar el volumen {value} puntos.", "mute": "Silenciar el sonido.", "unmute": "Activar el sonido.",
    "mic_mute": "Silenciar el micrófono.", "mic_unmute": "Activar el micrófono.",
    "play": "Reproducir la música.", "pause": "Pausar la música.",
    "next": "Pasar a la siguiente canción.", "previous": "Volver a la canción anterior.",
    "brightness_set": "Poner el brillo al {value} %.", "brightness_up": "Subir el brillo {value} puntos.",
    "brightness_down": "Bajar el brillo {value} puntos.",
    "night_on": "Activar la luz nocturna.", "night_off": "Desactivar la luz nocturna.",
    "theme_dark": "Poner el tema oscuro.", "theme_light": "Poner el tema claro.",
    "wifi_on": "Encender el wifi.", "wifi_off": "Apagar el wifi.", "wifi_connect": "Conectar a la red guardada «{name}».",
    "bluetooth_on": "Encender el Bluetooth.", "bluetooth_off": "Apagar el Bluetooth.",
    "bluetooth_connect": "Conectar «{name}» por Bluetooth.", "bluetooth_disconnect": "Desconectar «{name}» del Bluetooth.",
    "panel_open": "Abrir {name} de end-4.", "panel_close": "Cerrar {name} de end-4.",
    "lock": "Bloquear la pantalla.", "screenshot": "Elegir una zona de la pantalla para capturarla.",
    "game_on": "Activar el modo juego de end-4.", "game_off": "Desactivar el modo juego de end-4.",
    "power_saver": "Activar el ahorro de energía.", "power_balanced": "Poner la energía en equilibrado.",
    "power_performance": "Poner la energía en rendimiento.",
    "ai_off": "Parar la IA local (Ollama). Puede pedir tu contraseña.",
    "ai_on": "Arrancar la IA local (Ollama). Puede pedir tu contraseña.",
}
# The same changes as the game mode button of end-4, which has no IPC.
_GAME = {
    "animations:enabled": "0", "decoration:shadow:enabled": "0", "decoration:blur:enabled": "0",
    "general:gaps_in": "0", "general:gaps_out": "0", "general:border_size": "1", "decoration:rounding": "0",
    "general:allow_tearing": "1",
}
_POWER = {"power_saver": "power-saver", "power_balanced": "balanced", "power_performance": "performance"}
_AI_SERVICE = "ollama.service"
# The name the user reads and the IPC target of end-4.
PANELS = {
    "el panel derecho": "sidebarRight", "el panel izquierdo": "sidebarLeft", "los controles multimedia": "mediaControls",
    "el buscador": "search", "los atajos de teclado": "cheatsheet", "el menú de sesión": "session", "la barra": "bar",
}
_SINK, _SOURCE = "@DEFAULT_AUDIO_SINK@", "@DEFAULT_AUDIO_SOURCE@"
_NO_PLAYER = "No hay ningún reproductor abierto. Abre antes tu programa de música."
_NO_BLUETOOTH = "El sistema no encuentra el adaptador Bluetooth."


def _run(*argv: str, env: dict[str, str], timeout: float = 5, failure: str = "") -> str:
    name = argv[0]
    try:
        return subprocess.run(
            [f"/usr/bin/{name}", *argv[1:]], env=env, stdin=subprocess.DEVNULL, capture_output=True,
            encoding="utf-8", errors="replace", check=True, timeout=timeout,
        ).stdout.strip()
    except FileNotFoundError as exc:
        package = "el paquete power-profiles-daemon" if name == "powerprofilesctl" else f"el programa {name}"
        raise AppError(f"Falta {package}. Instálalo para usar esta función.") from exc
    except subprocess.TimeoutExpired as exc:
        raise AppError(f"{name} no respondió a tiempo. No sé si el cambio se aplicó.") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise AppError(failure or f"{name} rechazó la operación.") from exc


def _environment(session_environment: dict[str, str] | None) -> dict[str, str]:
    return launch_environment(session_environment) | {"LC_ALL": "C.UTF-8"}


def _volume(env, node: str = _SINK) -> tuple[int, bool]:
    match = re.match(r"Volume: ([\d.]+)( \[MUTED\])?", _run(
        "wpctl", "get-volume", node, env=env, failure="No encontré el dispositivo de sonido."))
    if not match:
        raise AppError("No pude leer el volumen.")
    return round(float(match[1]) * 100), bool(match[2])


def _brightness(env) -> int:
    # device,class,current,percent,maximum
    fields = _run("brightnessctl", "-m", "-c", "backlight", env=env,
                  failure="Esta pantalla no permite cambiar el brillo.").split("\n")[0].split(",")
    try:
        return round(int(fields[2]) * 100 / int(fields[4]))
    except (IndexError, ValueError, ZeroDivisionError) as exc:
        raise AppError("No pude leer el brillo.") from exc


def _players(env) -> list[tuple[str, str]]:
    """Every player and its status, the one playing first."""
    rows = [row.partition("\t") for row in _run(
        "playerctl", "-a", "status", "-f", "{{playerInstance}}\t{{status}}", env=env, failure=_NO_PLAYER).splitlines()]
    order = {"Playing": 0, "Paused": 1}
    return sorted(((name, status) for name, _, status in rows if name), key=lambda row: order.get(row[1], 2))


def _choose(name: str, rows: list[tuple[str, str]], what: str) -> tuple[str, str]:
    """The (id, label) that the user named. An exact name wins over a part of it."""
    wanted = normalize(name)
    matches = [row for row in rows if normalize(row[1]) == wanted] or [row for row in rows if wanted in normalize(row[1])]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise AppError(f"Hay varios nombres con «{name}»: {', '.join(row[1] for row in matches[:6])}.")
    raise AppError(f"No encontré «{name}» entre {what}.")


def _connect_wifi(name: str, env) -> str:
    rows = [row.split(":", 2) for row in _run(
        "nmcli", "-t", "-e", "no", "-f", "UUID,TYPE,NAME", "connection", "show", env=env).splitlines()]
    saved = [(row[0], row[2]) for row in rows if len(row) == 3 and row[1] == "802-11-wireless"]
    uuid, label = _choose(name, saved, "tus redes guardadas. La primera vez, conéctate desde el panel derecho de end-4: "
                                       "Kore no maneja contraseñas de wifi")
    _run("nmcli", "-w", "25", "connection", "up", "uuid", uuid, env=env, timeout=30,
         failure=f"No pude conectar a «{label}». Comprueba que el wifi está encendido y la red, cerca.")
    return f"Conectado a «{label}»."


def _bluetooth(*args: str, env, timeout: float = 8, failure: str = "") -> str:
    # It can report a missing adapter and still exit with success.
    output = _run("bluetoothctl", *args, env=env, timeout=timeout, failure=failure or _NO_BLUETOOTH)
    if "No default controller" in output:
        raise AppError(_NO_BLUETOOTH)
    return output


def _bluetooth_device(operation: str, name: str, env) -> str:
    _bluetooth("show", env=env)
    rows = [row.split(" ", 2) for row in _bluetooth("devices", "Paired", env=env).splitlines()]
    paired = [(row[1], row[2]) for row in rows
              if len(row) == 3 and row[0] == "Device" and re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", row[1])]
    known = ", ".join(label for _, label in paired[:8]) or "ninguno"
    address, label = _choose(name, paired, f"los dispositivos emparejados ({known})")
    connect = operation == "bluetooth_connect"
    _bluetooth("connect" if connect else "disconnect", address, env=env, timeout=25,
               failure=f"No pude {'conectar' if connect else 'desconectar'} «{label}». Comprueba que está encendido y cerca.")
    return f"«{label}» conectado." if connect else f"«{label}» desconectado."


def _end4(target: str, function: str, env) -> None:
    output = _run("qs", "-c", "ii", "ipc", "--any-display", "call", target, function, env=env,
                  failure="end-4 no respondió. Comprueba que su barra está en marcha.")
    if "not found" in output:  # An unknown target still exits with success.
        raise AppError("Tu versión de end-4 no tiene esa función.")


def _game(session_environment) -> bool:
    try:
        option = json.loads(_hyprctl("-j", "getoption", "animations:enabled", session_environment=session_environment))
        return not (option["bool"] if "bool" in option else option["int"])
    except (ValueError, KeyError, TypeError) as exc:
        raise AppError("No pude leer el modo juego de end-4.") from exc


def _set_game(on: bool, env, session_environment) -> None:
    config = Path(env.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    script = config / "quickshell/ii/scripts/hyprland/hyprconfigurator.py"
    target = config / "hypr/hyprland/shellOverrides/main.lua"
    if not script.is_file() or not target.is_file():
        raise AppError("Tu versión de end-4 no tiene el modo juego.")
    changes = [item for key, value in _GAME.items() for item in (("--set", key, value) if on else ("--reset", key))]
    _run("python3", "-E", str(script), "--file", str(target), *changes, env=env, failure="end-4 no aceptó el cambio.")
    deadline = time.monotonic() + 4  # Hyprland reloads the file by itself.
    while _game(session_environment) != on:
        if time.monotonic() >= deadline:
            raise AppError("Guardé el modo juego de end-4, pero Hyprland no lo aplicó.")
        time.sleep(0.2)


def _ai(env) -> bool:
    lines = _run("systemctl", "show", "-p", "LoadState", "-p", "ActiveState", _AI_SERVICE, env=env).splitlines()
    if "LoadState=loaded" not in lines:
        raise AppError("No encontré el servicio de Ollama.")
    return not {"ActiveState=inactive", "ActiveState=failed"} & set(lines)


def _power(env) -> str:
    profile = _run("powerprofilesctl", "get", env=env, failure="No pude leer el modo de energía.")
    return next((operation for operation, name in _POWER.items() if name == profile), "power_balanced")


def family(operation: str) -> str | None:
    """The settings that a mode can put back: their state is one of their own operations."""
    name = operation.split("_")[0]
    return name if name in {"game", "power", "ai"} else None


def current(name: str, session_environment: dict[str, str] | None = None) -> str:
    """The operation that would leave that setting as it is now."""
    env = _environment(session_environment)
    if name == "power":
        return _power(env)
    return f"{name}_{'on' if (_ai(env) if name == 'ai' else _game(session_environment)) else 'off'}"


def _night_temperature() -> int:
    """What the user chose in end-4."""
    try:
        path = Path.home() / ".config/illogical-impulse/config.json"
        value = json.loads(path.read_text("utf-8"))["light"]["night"]["colorTemperature"]
        return min(6000, max(1000, int(value)))
    except (OSError, KeyError, TypeError, ValueError):
        return 5000


class ControlStep(BaseModel):
    """One change to the system. The value is a percentage and the name, a network, a device or a panel."""
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    operation: Operation
    value: int | None = Field(None, ge=0, le=100)
    name: str | None = Field(None, min_length=1, max_length=64)

    @model_validator(mode="after")
    def validate_details(self):
        level = self.operation.startswith(("volume_", "brightness_"))
        named = self.operation.startswith("panel_") or self.operation.endswith("connect")
        if (self.value is not None) != level or (self.name is not None) != named:
            raise ValueError("Faltan o sobran datos.")
        if self.name and not (self.name.isprintable() and self.name.strip()):
            raise ValueError("El nombre no es válido.")
        if self.operation.startswith("panel_") and self.name not in PANELS:
            raise ValueError("Ese panel no existe.")
        return self

    def summary(self) -> str:
        return _SUMMARIES[self.operation].format(value=self.value, name=self.name)

    def describe(self) -> tuple[str, str]:
        return "¿Autorizas este cambio en el sistema?", self.summary()

    def preflight(self, session_environment: dict[str, str] | None = None) -> None:
        launch_environment(session_environment)

    def _level(self, current: int, lowest: int = 0) -> int:
        change = {"set": self.value - current, "up": self.value, "down": -self.value}[self.operation.split("_")[1]]
        # Sound may already be above 100. Raising it must not lower it.
        return max(lowest, min(max(100, current) if change > 0 else 100, current + change))

    def apply(self, *, wait: bool = False, session_environment: dict[str, str] | None = None) -> str:
        env = _environment(session_environment)
        operation = self.operation
        if operation.startswith("volume_"):
            _run("wpctl", "set-volume", _SINK, f"{self._level(_volume(env)[0]) / 100:.2f}", env=env)
            level, muted = _volume(env)
            return f"Volumen al {level} %." + (" El sonido sigue silenciado: di «activa el sonido»." if muted else "")
        if operation in {"mute", "unmute", "mic_mute", "mic_unmute"}:
            node, off = _SOURCE if operation.startswith("mic") else _SINK, not operation.endswith("unmute")
            _run("wpctl", "set-mute", node, str(int(off)), env=env, failure="No encontré el dispositivo de sonido.")
            what = "Micrófono" if node == _SOURCE else "Sonido"
            return f"{what} {'silenciado' if off else 'activado'}."
        if operation in {"play", "pause", "next", "previous"}:
            return self._media(env)
        if operation.startswith("brightness_"):
            # Never fully black.
            _run("brightnessctl", "-q", "-c", "backlight", "set", f"{self._level(_brightness(env), 1)}%", env=env,
                 failure="No pude cambiar el brillo.")
            return f"Brillo al {_brightness(env)} %."
        if operation.startswith("night_"):
            on = operation == "night_on"
            reply = _hyprctl("hyprsunset", "temperature", str(_night_temperature() if on else 6000),
                             session_environment=session_environment)
            if reply not in {"ok", ""}:
                raise AppError("La luz nocturna no está disponible: hyprsunset no responde.")
            return f"Luz nocturna {'activada' if on else 'desactivada'}."
        if operation.startswith("theme_"):
            scheme = _run("gsettings", "get", "org.gnome.desktop.interface", "color-scheme", env=env)
            dark, name = operation == "theme_dark", "oscuro" if operation == "theme_dark" else "claro"
            if ("dark" in scheme) == dark:
                return f"El tema ya es {name}."
            _end4("theme", "toggleLightDark", env)
            return f"Pedí a end-4 el tema {name}."
        if operation in {"wifi_on", "wifi_off"}:
            on = operation == "wifi_on"
            _run("nmcli", "radio", "wifi", "on" if on else "off", env=env, failure="No pude cambiar el wifi.")
            if (_run("nmcli", "radio", "wifi", env=env) == "enabled") != on:
                raise AppError("El wifi no cambió. Comprueba el modo avión.")
            return "Wifi encendido." if on else "Wifi apagado."
        if operation == "wifi_connect":
            return _connect_wifi(self.name, env)
        if operation in {"bluetooth_on", "bluetooth_off"}:
            on = operation == "bluetooth_on"
            _bluetooth("power", "on" if on else "off", env=env)
            return "Bluetooth encendido." if on else "Bluetooth apagado."
        if operation.startswith("bluetooth_"):
            return _bluetooth_device(operation, self.name, env)
        if operation.startswith("game_"):
            on = operation == "game_on"
            if _game(session_environment) != on:
                _set_game(on, env, session_environment)
            return f"Modo juego de end-4 {'activado' if on else 'desactivado'}."
        if operation in _POWER:
            _run("powerprofilesctl", "set", _POWER[operation], env=env, failure="Tu equipo no aceptó ese modo de energía.")
            return {"power_saver": "Ahorro de energía activado.", "power_balanced": "Energía en equilibrado.",
                    "power_performance": "Energía en rendimiento."}[operation]
        if operation.startswith("ai_"):
            on = operation == "ai_on"
            if _ai(env) != on:
                # The system itself asks for the password.
                _run("systemctl", "start" if on else "stop", _AI_SERVICE, env=env, timeout=60,
                     failure=f"Ollama no {'arrancó' if on else 'paró'}: falta la autorización del sistema.")
            return "IA local en marcha." if on else "IA local parada."
        if operation.startswith("panel_"):
            _end4(PANELS[self.name], operation.removeprefix("panel_"), env)
        elif operation == "lock":
            _end4("lock", "activate", env)
        else:
            _end4("region", "screenshot", env)
        return "Solicitud enviada a end-4: " + self.summary()

    def _media(self, env) -> str:
        players = _players(env)
        if not players:
            raise AppError(_NO_PLAYER)
        playing = [name for name, status in players if status == "Playing"]
        if self.operation == "pause":
            if not playing:
                return "No hay nada sonando."
            for name in playing:
                _run("playerctl", "-p", name, "pause", env=env, failure="El reproductor no permite pausar.")
            return "Música en pausa."
        if self.operation == "play" and playing:
            return "La música ya está sonando."
        _run("playerctl", "-p", players[0][0], self.operation, env=env,
             failure="El reproductor no aceptó la orden. Puede que no haya más canciones.")
        return {"play": "Reproduciendo.", "next": "Siguiente canción.", "previous": "Canción anterior."}[self.operation]


@dataclass(frozen=True)
class ControlQuery:
    """A question about the system. It only reads, and the answer never goes to an API."""
    about: Literal["volume", "brightness", "music", "wifi", "networks", "bluetooth"]

    def read(self, session_environment: dict[str, str] | None = None) -> str:
        env = _environment(session_environment)
        if self.about == "volume":
            level, muted = _volume(env)
            return f"El volumen está al {level} %" + (", silenciado." if muted else ".")
        if self.about == "brightness":
            return f"El brillo está al {_brightness(env)} %."
        if self.about == "music":
            return self._music(env)
        if self.about == "bluetooth":
            powered = "Powered: yes" in _bluetooth("show", env=env)
            names = [row.split(" ", 2)[2] for row in _bluetooth("devices", "Connected", env=env).splitlines()
                     if row.startswith("Device ") and row.count(" ") >= 2] if powered else []
            return "El Bluetooth está apagado." if not powered else \
                f"Bluetooth encendido. Conectados: {', '.join(names) or 'ninguno'}."
        if _run("nmcli", "radio", "wifi", env=env) != "enabled":
            return "El wifi está apagado."
        rows = [row.split(":", 2) for row in _run(
            "nmcli", "-t", "-e", "no", "-f", "IN-USE,SIGNAL,SSID", "device", "wifi", "list",
            "--rescan", "auto" if self.about == "networks" else "no", env=env, timeout=20).splitlines()]
        rows = [row for row in rows if len(row) == 3 and row[2]]
        current = next((row for row in rows if row[0] == "*"), None)
        if self.about == "wifi":
            return f"Estás en la red «{current[2]}», con señal del {current[1]} %." if current else \
                "El wifi está encendido, sin conexión a ninguna red."
        # One line for each name, with its strongest signal. The connected one goes first.
        rows.sort(key=lambda row: (row[0] != "*", -int(row[1])))
        best = {row[2]: row for row in reversed(rows)}
        lines = [f"- {row[2]} · {row[1]} %" + (" · conectada" if row is current else "") for row in rows if best[row[2]] is row]
        return "Redes wifi cercanas:\n" + "\n".join(lines[:12]) if lines else "No veo redes wifi cerca."

    @staticmethod
    def _music(env) -> str:
        try:
            players = _players(env)
        except AppError as exc:
            if str(exc) != _NO_PLAYER:
                raise
            players = []
        if not players or players[0][1] not in {"Playing", "Paused"}:
            return "No hay música sonando."
        artist, _, title = _run("playerctl", "-p", players[0][0], "metadata", "-f", "{{artist}}\t{{title}}",
                                env=env, failure="El reproductor no dice qué suena.").partition("\t")
        what = f"«{title.strip() or 'sin título'}»" + (f", de {artist.strip()}" if artist.strip() else "")
        return f"Suena {what}." if players[0][1] == "Playing" else f"En pausa: {what}."


_NUMBERS = _SMALL_NUMBERS | {"cien": 100, "ciento": 100}
for _tens, _word in ((60, "sesenta"), (70, "setenta"), (80, "ochenta"), (90, "noventa")):
    _NUMBERS[_word] = _tens
    _NUMBERS.update({f"{_word} y {unit}": _tens + n for unit, n in _SMALL_NUMBERS.items() if 1 <= n <= 9 and unit != "primero"})
_NUM = r"(?:\d{1,3}|" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + ")"
_LEVELS = {"maximo": 100, "tope": 100, "mitad": 50, "medio": 50, "minimo": None}
_SIZES = {"un poco": 5, "un poquito": 5, "poco": 5, "mucho": 20, "bastante": 20}

_WHAT = (r"(?:(?:el |la |al |a la |del |de la )?(?:(?P<volume>volumen|audio|sonido|musica)|(?P<brightness>brillo))"
         r"(?: (?:del? |de la )(?:sistema|equipo|computadora|pc|laptop|musica|pantalla|monitor))?)")
_LEVEL = rf"(?:(?P<n>{_NUM})(?: ?%| por ciento)?|(?P<word>{'|'.join(_LEVELS)}))"
_SIZE = "|".join(_SIZES)
_UP = r"sube|subir|subas|aumenta|aumentar|incrementa|incrementar"
_DOWN = r"baja|bajar|bajes|reduce|reducir|disminuye|disminuir"
_ADJUST = re.compile(
    rf"(?:(?P<up>{_UP}|(?P<bare1>subele))|{_DOWN}|(?P<bare2>bajale))(?: (?P<size1>{_SIZE}))?(?: {_WHAT})?(?: (?P<size2>{_SIZE}))?"
    rf"(?:(?: (?P<to>al?|a la|hasta|hasta el|hasta la)| en| un| en un)? {_LEVEL})?")
_SET = re.compile(
    rf"(?:(?:pon|poner|ponme|ponle|pongas|ajusta|ajustar|deja|dejar|cambia|cambiar|fija|establece) )?"
    rf"{_WHAT} (?:al?|en|a la|en la|hasta el) {_LEVEL}")
_ON = r"(?:enciende|encender|prende|prender|activa|activar|habilita|pon|poner|conecta|conectar)"
_OFF = r"(?:apaga|apagar|desactiva|desactivar|deshabilita|quita|quitar|desconecta|desconectar)"
_SONG = r"(?:cancion|musica|pista|rola)"  # Not «tema»: it is also what a chat is about.
_WIFI = r"(?:el |la )?(?:wi-?fi|wi fi|red wi-?fi|red inalambrica)"
_BLUETOOTH = r"(?:el )?(?:bluetooth|blutu|blutuz)"
_MIC = r"(?:el )?(?:microfono|micro)"
_SOUND = r"(?:el |la )?(?:sonido|audio|volumen)"
_NIGHT = r"(?:la )?(?:luz nocturna|filtro (?:de luz )?azul|modo nocturno)|el (?:filtro (?:de luz )?azul|modo nocturno)"
_GADGET = r"(?:audifonos|auriculares|cascos|bocina|altavoz|parlante|mando)"
_GAME_MODE = r"(?:el )?(?:modo (?:juego|gaming|game) de end-?4|game ?mode)"
_SAVING = r"(?:el )?(?:modo )?(?:de )?ahorro(?: de (?:bateria|energia))?"
_AI = r"(?:la |el )?(?:ia local|inteligencia artificial local|(?:servicio (?:de )?)?ollama)"
_SIMPLE = [(operation, re.compile(pattern)) for operation, pattern in (
    ("mic_unmute", rf"(?:{_ON}|desilencia|desmutea) {_MIC}"),
    ("mic_mute", rf"(?:{_OFF}|silencia|silenciar|mutea) {_MIC}"),
    ("unmute", rf"{_ON} {_SOUND}|(?:desilencia|desmutea)(?: {_SOUND})?|quita(?:r)? el (?:silencio|mute)"),
    ("mute", (rf"{_OFF} {_SOUND}|(?:silencia|silenciar|mutea)(?: (?:{_SOUND}|(?:el |la )?(?:equipo|computadora|pc|musica)))?"
              r"|pon(?:er)?(?:lo)? en (?:silencio|mute)")),
    ("pause", (rf"(?:pausa|pausar|pauses|deten|detener|para|parar|apaga|apagar|quita|quitar) (?:la |el )?{_SONG}"
               rf"|pausa(?:la|lo)?|pon(?:er)? (?:la |el )?{_SONG} en pausa")),
    ("next", (rf"(?:(?:pon|poner|pasa|pasar|salta|saltar|ve|cambia|cambiar) )?(?:a |de )?(?:la |el )?(?:siguiente|proxim[ao]|otr[ao]) {_SONG}"
              rf"|(?:pasa|pasar|salta|saltar|cambia|cambiar)(?:le)? (?:a |de )?(?:la |el )?{_SONG}|{_SONG} siguiente")),
    ("previous", (rf"(?:(?:pon|poner|vuelve|volver|regresa|regresar|ve) )?(?:a |de )?(?:la |el )?(?:anterior {_SONG}|{_SONG} anterior)"
                  rf"|(?:regresa|regresar|retrocede) (?:la |el )?{_SONG}")),
    ("play", (rf"(?:reproduce|reproducir|continua|continuar|reanuda|reanudar|sigue|pon|poner|ponme|despausa|quita la pausa de)"
              rf"(?: con)? (?:la |el |algo de )?{_SONG}|reanuda|despausa|play")),
    ("wifi_on", rf"{_ON} {_WIFI}"), ("wifi_off", rf"{_OFF} {_WIFI}"),
    ("bluetooth_on", rf"{_ON} {_BLUETOOTH}"), ("bluetooth_off", rf"{_OFF} {_BLUETOOTH}"),
    ("night_on", rf"{_ON} (?:{_NIGHT})"), ("night_off", rf"{_OFF} (?:{_NIGHT})"),
    ("theme_dark", rf"(?:{_ON}|cambia a|cambia al|usa) (?:el )?(?:tema|modo) (?:oscuro|dark)"),
    ("theme_light", rf"(?:{_ON}|cambia a|cambia al|usa) (?:el )?(?:tema|modo) (?:claro|light)"),
    ("game_on", rf"{_ON} {_GAME_MODE}"), ("game_off", rf"{_OFF} {_GAME_MODE}"),
    ("power_saver", rf"{_ON} {_SAVING}|modo (?:de )?ahorro(?: de (?:bateria|energia))?"),
    ("power_balanced", rf"{_OFF} {_SAVING}|(?:{_ON} (?:el )?)?modo (?:equilibrado|balanceado)"),
    ("power_performance", rf"(?:{_ON} (?:el )?)?modo (?:de )?(?:alto |maximo )?rendimiento"),
    ("ai_off", rf"(?:{_OFF}|para|parar|deten|detener|cierra|cerrar) {_AI}"),
    ("ai_on", rf"(?:{_ON}|arranca|arrancar|inicia|iniciar) {_AI}"),
    ("lock", r"(?:bloquea|bloquear|bloquees) (?:la |el |mi )?(?:pantalla|equipo|computadora|pc|laptop|sesion)"),
    ("screenshot", (r"(?:(?:toma|tomar|haz|hacer|saca|sacar) (?:una )?)?captura(?:r)?(?: de| la)? pantalla"
                    r"|(?:toma|haz|saca) (?:una )?captura")),
)]
_LINK = r"(?:(?:de|del|llamad[ao]|que se llama) )?"
_NAMED = [(operation, re.compile(pattern)) for operation, pattern in (
    ("wifi_connect", (r"(?:conecta(?:te|me)?|conectar(?:te|me)?|cambia(?:te|me)?|cambiar(?:te|me)?) "
                      rf"(?:a la red(?: wi-?fi)?|al wi-?fi|el wi-?fi a(?: la red)?) {_LINK}(?P<name>.+)")),
    ("bluetooth_disconnect", (r"(?:desconecta|desconectar) (?:(?:el |la |los |las |mi |mis )?(?P<name>.+) (?:del|por) bluetooth"
                              rf"|(?:el |la |los |las |mi |mis )?(?P<gadget>{_GADGET}))")),
    ("bluetooth_connect", (r"(?:conecta|conectar) (?:el bluetooth (?:a|al|con) (?:el |la |los |las |mi |mis )?(?P<name>.+)"
                           r"|(?:el |la |los |las |mi |mis |a |al )?(?P<name2>.+) (?:por|al|con el|con) bluetooth"
                           rf"|(?:el |la |los |las |mi |mis )?(?P<gadget>{_GADGET}))")),
)]
_PANEL_NAMES = [(name, re.compile(pattern)) for name, pattern in (
    ("el panel derecho", (r"(?:panel|barra lateral|sidebar) (?:lateral )?derech[oa]|panel (?:de|del) (?:wi-?fi|red|redes|bluetooth|notificaciones|control)"
                          r"|centro de (?:control|notificaciones)|ajustes rapidos|notificaciones")),
    ("el panel izquierdo", r"(?:panel|barra lateral|sidebar) (?:lateral )?izquierd[oa]"),
    ("los controles multimedia", r"controles (?:multimedia|de (?:la )?(?:musica|reproduccion))|panel de (?:la )?musica"),
    ("el buscador", r"buscador|vista general|lanzador(?: de aplicaciones)?"),
    ("los atajos de teclado", r"atajos(?: de teclado| del teclado)?|lista de atajos"),
    ("el menú de sesión", r"menu de (?:sesion|apagado|energia)"),
    ("la barra", r"barra(?: de end-?4| superior| de tareas)?"),
)]
_PANEL = re.compile(r"(?:(?P<open>abre|abreme|abrir|muestra|muestrame|mostrar|ensename)|cierra|cerrar|oculta|ocultar|esconde) "
                    r"(?:el |la |los |las )?(?P<panel>.+)")
_NOW = r"(?: (?:ahora|ahorita|ahora mismo|actual|actualmente))?"


def _how_much(what: str) -> str:
    return (rf"(?:cuanto {what}(?: (?:hay|tengo|tiene))?|(?:a )?que {what} (?:hay|tengo|tiene|esta)|cual es el {what}"
            rf"|(?:a|en) (?:cuanto|que) (?:esta|tengo) el {what}|como esta el {what}){_NOW}")


_QUERIES = [(about, re.compile(pattern)) for about, pattern in (
    ("volume", _how_much("volumen")),
    ("brightness", _how_much("brillo")),
    ("music", (rf"(?:que|cual)(?: es)?(?: la)?(?: {_SONG})? (?:esta (?:sonando|puesta)|suena|se escucha|estoy escuchando|escucho){_NOW}"
              rf"|como se llama (?:esta|la) {_SONG}|(?:que|cual) {_SONG} es (?:esta|esa)")),
    ("wifi", (rf"(?:a )?(?:que|cual) (?:red|wi-?fi|red wi-?fi) (?:estoy conectad[oa]|estoy usando|tengo|uso){_NOW}|en que (?:red|wi-?fi) estoy{_NOW}"
             rf"|(?:estado del wi-?fi|(?:esta|tengo) (?:el )?wi-?fi (?:encendido|activado|conectado|prendido))")),
    ("networks", (r"(?:(?:que|cuales|muestra(?:me)?|lista|busca|ver|dime)(?: las| los)? )?(?:redes(?: wi-?fi)?|wi-?fis)"
                  r"(?: (?:hay|disponibles|cercanas|cerca|hay disponibles|hay cerca|ves))")),
    ("bluetooth", (r"que (?:hay|tengo|esta) conectado (?:por|al) bluetooth|estado del bluetooth"
                   r"|(?:esta|tengo) (?:el )?bluetooth (?:encendido|activado|prendido)")),
)]


def _amount(match: re.Match, absolute: bool) -> int | None:
    if match["n"]:
        value = int(match["n"]) if match["n"].isdigit() else _NUMBERS[match["n"]]
        if value > 100:
            raise AppError("Indica un valor de 0 a 100.")
        return value
    if match["word"] == "minimo":
        return 1 if match["brightness"] else 5  # Low, but still there.
    return _LEVELS[match["word"]] if absolute else None


def _parse_level(text: str) -> ControlStep | None:
    if match := _SET.fullmatch(text):
        return ControlStep(operation="volume_set" if match["volume"] else "brightness_set", value=_amount(match, True))
    match = _ADJUST.fullmatch(text)
    if not match or not (match["volume"] or match["brightness"] or match["bare1"] or match["bare2"]):
        return None
    size = match["size1"] or match["size2"]
    level = match["n"] or match["word"]
    if (match["word"] and not match["to"]) or (size and level):
        return None
    what = "brightness" if match["brightness"] else "volume"
    if match["to"]:
        return ControlStep(operation=f"{what}_set", value=_amount(match, True))
    return ControlStep(operation=f"{what}_{'up' if match['up'] else 'down'}",
                       value=_amount(match, False) if level else _SIZES.get(size, 10))


def parse_control(message: str) -> ControlStep | ControlQuery | None:
    text = re.sub(r"^(?:(?:oye |hola )?kore[, :]+)?[¿¡]?", "", normalize(message).strip("¿?¡!., "))
    text = re.sub(r",? (?:por favor|porfa)$", "", re.sub(rf"^{_ASK}", "", text))
    if step := _parse_level(text):
        return step
    for operation, pattern in _SIMPLE:
        if pattern.fullmatch(text):
            return ControlStep(operation=operation)
    for operation, pattern in _NAMED:
        if match := pattern.fullmatch(text):
            name = next(value for value in match.groupdict().values() if value).strip(" «»\"'")
            if not 1 <= len(name) <= 64:
                return None
            return ControlStep(operation=operation, name=name)
    if match := _PANEL.fullmatch(text):
        for name, pattern in _PANEL_NAMES:
            if pattern.fullmatch(match["panel"]):
                return ControlStep(operation="panel_open" if match["open"] else "panel_close", name=name)
    for about, pattern in _QUERIES:
        if pattern.fullmatch(text):
            return ControlQuery(about)
    return None
