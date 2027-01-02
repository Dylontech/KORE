import json
import subprocess

import pytest

from kore import controls, hyprland
from kore.catalog import AppError
from kore.config import ToolSources, save_tool_sources
from kore.controls import ControlQuery, ControlStep, parse_control
from kore.core import Approval
from tests.backend.test_system import client, local, plan, post  # noqa: F401
from tests.backend.test_tasks import act, allow, ask, server  # noqa: F401
from tests.backend.test_tools import says

NETWORKS = "u1:802-11-wireless:Casa\nu2:802-11-wireless:Casa: 5G\nu3:802-3-ethernet:Cable"
DEVICES = "Device AA:BB:CC:DD:EE:01 WH-1000XM4\nDevice AA:BB:CC:DD:EE:02 Xbox Controller"


@pytest.fixture
def system(local, monkeypatch):  # noqa: F811
    """A computer whose programs only change this dictionary."""
    state = {"volume": 0.62, "muted": False, "wifi": "enabled", "players": {"spotify": "Paused", "firefox": "Playing"},
             "light": 100, "theme": "'prefer-dark'", "ipc": "", "bluetooth": "Powered: yes", "calls": []}

    def run(argv, **options):
        assert isinstance(argv, list) and not options.get("shell")
        name, args = argv[0].removeprefix("/usr/bin/"), argv[1:]
        output = ""
        if name == "wpctl" and args[0] == "get-volume":
            output = f"Volume: {state['volume']:.2f}" + (" [MUTED]" if state["muted"] else "")
        elif name == "playerctl" and args[0] == "-a":
            if not state["players"]:
                raise subprocess.CalledProcessError(1, argv)
            output = "\n".join(f"{player}\t{status}" for player, status in state["players"].items())
        elif name == "playerctl" and "metadata" in args:
            output = "Queen\tBohemian Rhapsody"
        elif name == "brightnessctl" and args[0] == "-m":
            output = f"panel,backlight,{state['light']},x%,200"
        elif name == "gsettings":
            output = state["theme"]
        elif args == ["radio", "wifi"]:
            output = state["wifi"]
        elif name == "nmcli" and args[-2:] == ["connection", "show"]:
            output = NETWORKS
        elif name == "nmcli" and "list" in args:
            output = " :40:Vecino\n*:80:Casa\n :90:Casa\n :70:\n :55:Café"
        elif name == "bluetoothctl" and args[0] == "show":
            output = state["bluetooth"]
        elif name == "bluetoothctl" and args[0] == "devices":
            output = DEVICES
        else:
            state["calls"].append([name, *args])
            if name == "wpctl" and args[0] == "set-volume":
                state["volume"] = float(args[2])
            elif name == "brightnessctl":
                state["light"] = int(args[-1][:-1]) * 2
            elif args[:2] == ["radio", "wifi"]:
                state["wifi"] = "enabled" if args[2] == "on" else "disabled"
            elif name == "qs":
                output = state["ipc"]
        return subprocess.CompletedProcess(argv, 0, output, "")

    monkeypatch.setattr(controls.subprocess, "run", run)
    return state


def do(message):
    return parse_control(message).apply()


@pytest.mark.parametrize(("message", "operation", "value"), [
    ("sube el volumen", "volume_up", 10), ("Kore, súbele un poco", "volume_up", 5), ("bájale mucho", "volume_down", 20),
    ("sube el volumen 15%", "volume_up", 15), ("baja el volumen al 30 %", "volume_set", 30),
    ("pon el volumen a setenta y cinco por ciento", "volume_set", 75), ("volumen al máximo", "volume_set", 100),
    ("¿Puedes bajar el volumen a la mitad, por favor?", "volume_set", 50), ("brillo al 80", "brightness_set", 80),
    ("baja un poco el brillo de la pantalla", "brightness_down", 5), ("baja la música", "volume_down", 10),
    ("silencia", "mute", None), ("activa el sonido", "unmute", None), ("silencia el micrófono", "mic_mute", None),
    ("cambia la música", "next", None), ("pon la siguiente canción", "next", None), ("canción anterior", "previous", None),
    ("pausa la música", "pause", None), ("pon música", "play", None), ("apaga el wifi", "wifi_off", None),
    ("prende el wi-fi", "wifi_on", None), ("desactiva el bluetooth", "bluetooth_off", None),
    ("activa la luz nocturna", "night_on", None), ("pon el modo claro", "theme_light", None),
    ("bloquea la pantalla", "lock", None), ("haz una captura de pantalla", "screenshot", None),
])
def test_orders(message, operation, value):
    assert parse_control(message) == ControlStep(operation=operation, value=value)


@pytest.mark.parametrize(("message", "operation", "name"), [
    ("conéctate a la red Casa", "wifi_connect", "casa"), ("conecta el wifi a Casa: 5G", "wifi_connect", "casa: 5g"),
    ("conecta mis audífonos", "bluetooth_connect", "audifonos"),
    ("desconecta el xbox del bluetooth", "bluetooth_disconnect", "xbox"),
    ("abre el panel de wifi", "panel_open", "el panel derecho"), ("oculta la barra", "panel_close", "la barra"),
])
def test_named_orders(message, operation, name):
    assert parse_control(message) == ControlStep(operation=operation, name=name)


@pytest.mark.parametrize("message", [
    "sube", "para", "siguiente", "continúa", "sigue con el tema", "cambia de tema", "resume el video", "sube la música a la nube",
    "pon la canción Bohemian Rhapsody", "silencia la alarma", "abre steam", "sube el archivo", "notificaciones",
    "apaga el equipo", "¿qué es el volumen?", "sube el volumen y abre steam", "",
])
def test_other_requests_are_not_controls(message):
    assert parse_control(message) is None


def test_volume_reports_what_the_system_says(system):
    assert do("sube el volumen") == "Volumen al 72 %."
    assert do("sube el volumen 90") == "Volumen al 100 %."
    system.update(volume=1.3, muted=True)
    assert do("sube el volumen").startswith("Volumen al 130 %. El sonido sigue silenciado")  # Never lowers it.
    assert do("baja el volumen") == "Volumen al 100 %. El sonido sigue silenciado: di «activa el sonido»."
    with pytest.raises(AppError, match="0 a 100"):
        parse_control("volumen al 150")
    assert do("silencia el micrófono") == "Micrófono silenciado."
    assert system["calls"][-1] == ["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "1"]


def test_music_goes_to_the_player_that_is_playing(system):
    assert do("siguiente canción") == "Siguiente canción."
    assert do("pausa la música") == "Música en pausa."
    assert system["calls"] == [["playerctl", "-p", "firefox", "next"], ["playerctl", "-p", "firefox", "pause"]]
    assert do("pon música") == "La música ya está sonando."
    assert parse_control("¿qué canción está sonando?").read() == "Suena «Bohemian Rhapsody», de Queen."
    system["players"] = {}
    assert ControlQuery("music").read() == "No hay música sonando."
    with pytest.raises(AppError, match="ningún reproductor"):
        do("siguiente canción")


def test_brightness_never_goes_black(system):
    assert do("sube el brillo") == "Brillo al 60 %."
    assert do("baja el brillo 100") == "Brillo al 1 %."


def test_wifi(system):
    assert ControlQuery("wifi").read() == "Estás en la red «Casa», con señal del 80 %."
    listing = ControlQuery("networks").read()
    assert listing.splitlines()[1:] == ["- Casa · 80 % · conectada", "- Café · 55 %", "- Vecino · 40 %"]
    assert do("conéctate a la red casa") == "Conectado a «Casa»."  # The exact name wins.
    assert system["calls"][-1][-2:] == ["uuid", "u1"]
    assert do("conéctate a la red 5g") == "Conectado a «Casa: 5G»."
    with pytest.raises(AppError, match="contraseñas"):
        do("conéctate a la red Vecino")
    assert do("apaga el wifi") == "Wifi apagado."
    assert ControlQuery("networks").read() == "El wifi está apagado."


def test_bluetooth(system):
    assert do("conecta el xbox por bluetooth") == "«Xbox Controller» conectado."
    assert system["calls"][-1] == ["bluetoothctl", "connect", "AA:BB:CC:DD:EE:02"]
    with pytest.raises(AppError, match="WH-1000XM4, Xbox"):
        do("conecta mis audífonos")
    system["bluetooth"] = "No default controller available"  # It exits with success.
    for message in ("conecta mis audífonos", "conecta el xbox por bluetooth"):
        with pytest.raises(AppError, match="adaptador"):
            do(message)


def test_end4(system, tmp_path, monkeypatch):
    assert do("abre el panel derecho") == "Solicitud enviada a end-4: Abrir el panel derecho de end-4."
    assert system["calls"][-1] == ["qs", "-c", "ii", "ipc", "--any-display", "call", "sidebarRight", "open"]
    assert do("pon el modo oscuro") == "El tema ya es oscuro." and len(system["calls"]) == 1
    assert "claro" in do("pon el modo claro") and system["calls"][-1][-2:] == ["theme", "toggleLightDark"]
    system["ipc"] = "Target not found."
    with pytest.raises(AppError, match="no tiene esa función"):
        do("bloquea la pantalla")
    sent = []
    monkeypatch.setattr(controls, "_hyprctl", lambda *args, **_: sent.append(args) or "ok")
    config = tmp_path / ".config/illogical-impulse/config.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({"light": {"night": {"colorTemperature": 4200}}}))
    do("activa la luz nocturna")
    do("quita la luz nocturna")
    assert [args[-1] for args in sent] == ["4200", "6000"]


def test_missing_program_and_timeout(local, monkeypatch):  # noqa: F811
    def fail(error):
        def run(*_, **__):
            raise error
        monkeypatch.setattr(controls.subprocess, "run", run)
    fail(FileNotFoundError())
    with pytest.raises(AppError, match="Falta el programa wpctl"):
        do("sube el volumen")
    fail(subprocess.TimeoutExpired("x", 1))
    with pytest.raises(AppError, match="no respondió"):
        do("sube el volumen")


async def test_they_follow_the_permission_without_an_api(system, plan):  # noqa: F811
    plan["command"] = "exit 9"  # The planner must not be reached.
    async with client() as api:
        review = await post(api, "a", "sube el volumen")
        assert review["approval_kind"] == "desktop" and not system["calls"]
        done = await post(api, "a", "sube el volumen", approval_id=review["approval_id"], decision="desktop")
        assert done["reply"] == "Volumen al 72 %."
        assert (await post(api, "b", "¿cuánto volumen hay?"))["reply"] == "El volumen está al 72 %."  # Reading never asks.
        await api.put("/v1/permissions", json={"sudo_only": True})
        for _ in range(2):  # A retry changes nothing.
            assert (await post(api, "c", "sube el volumen"))["reply"] == "Volumen al 82 %."


async def test_routines_can_use_them(system):
    async with client() as api:
        review = await post(api, "a", "guarda rutina estudio: volumen al 20; ve al escritorio 2; apaga el bluetooth")
        assert "1. Poner el volumen al 20 %.\n2. Enfocar el escritorio 2.\n3. Apagar el Bluetooth." in review["approval_scope"]
        await post(api, "a", review.get("message", "guarda rutina estudio: volumen al 20; ve al escritorio 2; apaga el bluetooth"),
                   approval_id=review["approval_id"], decision="routine")
        assert "3 solicitudes" in (await post(api, "b", "ejecuta rutina estudio"))["reply"]
    assert system["volume"] == 0.2 and system["calls"][-1] == ["bluetoothctl", "power", "off"]


async def test_tasks_can_use_them(system, server):  # noqa: F811
    server.queue = [act("controlar_sistema", operacion="volume_set", valor=20.0), says("Listo.")]
    approval = await ask(server, "Prepara todo para estudiar")
    assert isinstance(approval, Approval) and approval.kind == "desktop"
    assert "- Volumen al 20 %." in (await allow(server, approval))[0]
    save_tool_sources(ToolSources(actions=True))
    server.queue = [act("controlar_sistema", operacion=operation, **extra) for operation, extra in (
        ("volume_up", {}), ("volume_set", {"valor": 101}), ("mute", {"valor": 3}), ("apagar", {}),
        ("panel_open", {"nombre": "x"}), ("wifi_connect", {"nombre": "a\nb"}))] + [says("No pude.")]
    await ask(server, "Otra", "s")
    assert all("error" in result for result in server.results()) and len(system["calls"]) == 1
    assert hyprland.parse_desktop("sube el volumen") is None


def test_end4_game_mode_uses_its_own_script(local, tmp_path, monkeypatch):  # noqa: F811
    with pytest.raises(AppError, match="no tiene el modo juego"):
        controls._set_game(True, {"XDG_CONFIG_HOME": str(tmp_path)}, {})
    script = tmp_path / "quickshell/ii/scripts/hyprland/hyprconfigurator.py"
    target = tmp_path / "hypr/hyprland/shellOverrides/main.lua"
    for path in (script, target):
        path.parent.mkdir(parents=True)
        path.write_text("")
    state, calls = {"bool": True}, []

    def run(argv, **_):
        calls.append(argv)
        state["bool"] = "--set" not in argv
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(controls.subprocess, "run", run)
    monkeypatch.setattr(controls, "_hyprctl", lambda *_, **__: json.dumps(state))
    assert do("activa el modo juego de end-4") == "Modo juego de end-4 activado."
    assert calls[0][:5] == ["/usr/bin/python3", "-E", str(script), "--file", str(target)] and calls[0].count("--set") == 8
    do("activa el modo juego de end-4")
    assert len(calls) == 1  # Nothing to change.
    do("quita el modo juego de end-4")
    assert calls[-1].count("--reset") == 8


@pytest.mark.parametrize(("message", "operation"), [
    ("modo rendimiento", "power_performance"), ("activa el ahorro de batería", "power_saver"),
    ("quita el modo ahorro de batería", "power_balanced"), ("para la ia local", "ai_off"), ("arranca ollama", "ai_on"),
])
def test_power_and_local_ai_orders(message, operation):
    assert parse_control(message).operation == operation
