import json
import re
import subprocess
import time
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from kore import apps, controls, hyprland, modes
from kore.api import create_app
from kore.providers import FakeProvider, RoutedProvider
from tests.backend.test_system import client, local  # noqa: F401
from tests.backend.test_tasks import act, allow, ask, server  # noqa: F401
from tests.backend.test_tools import says

WORK = ("crea modo programador: abre vscode en los escritorios 1 y 2; abre chrome en el escritorio 3; "
        "abre dolphin y spotify en el escritorio 4")
PLAY = ("crea modo juego: cierra chrome y vscode; para la ia local; activa el modo juego de end-4; modo rendimiento; "
        "abre steam y epic games en el escritorio 1")
PROGRAMS = {"com.microsoft.VSCode": "Visual Studio Code", "google-chrome": "Google Chrome", "org.kde.dolphin": "Dolphin",
            "spotify": "Spotify", "steam": "Steam", "epic-games-launcher": "Epic Games Launcher"}


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """A desktop where each program opens one window, perhaps later."""
    for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "HOME"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setattr(apps, "_DIRECTORIES", (tmp_path,))
    for key, name in PROGRAMS.items():
        (tmp_path / f"{key}.desktop").write_text(f"[Desktop Entry]\nType=Application\nName={name}\nExec=x\n")
    desk = SimpleNamespace(windows=[], launched=[], late={}, never=set(), calls=[], focus=None, number=0,
                           game=False, ai=True, power="balanced", password=True)

    def window(name, space):
        desk.number += 1
        desk.windows.append({"address": f"0x{desk.number:x}", "class": name, "mapped": True, "workspace": {"id": space},
                             "monitor": 0, "focusHistoryID": desk.number})
        return desk.windows[-1]["address"]

    def launch(self, **_):
        name = self.desktop.stem
        desk.launched.append((name, self.new_window))
        if name not in desk.never:
            desk.late[time.monotonic() + desk.delay] = name

    def ipc(*args, session_environment=None):
        if args == ("-j", "clients"):
            for due in [due for due in sorted(desk.late) if due <= time.monotonic()]:
                window(desk.late.pop(due), 9)
            return json.dumps(desk.windows)
        if args == ("-j", "monitors"):
            return '[{"name":"DP-1","id":1}]'
        if args[:2] == ("-j", "getoption"):
            return json.dumps({"option": args[2], "bool": not desk.game, "set": True})
        desk.calls.append(args[1])
        if match := re.search(r'move\(\{ window = "address:(\w+)", workspace = "(\d+)"', args[1]):
            next(row for row in desk.windows if row["address"] == match[1])["workspace"]["id"] = int(match[2])
        elif match := re.search(r'close\(\{ window = "address:(\w+)"', args[1]):
            desk.windows = [row for row in desk.windows if row["address"] != match[1]]
        elif match := re.search(r'focus\(\{ workspace = "(\d+)"', args[1]):
            desk.focus = int(match[1])
        return "ok"

    def run(argv, **_):
        name, args, output = argv[0].removeprefix("/usr/bin/"), argv[1:], ""
        if name == "systemctl" and args[0] == "show":
            output = f"LoadState=loaded\nActiveState={'active' if desk.ai else 'inactive'}"
        elif name == "systemctl":
            if not desk.password:
                raise subprocess.CalledProcessError(1, argv)
            assert args[1] == "ollama.service"
            desk.ai = args[0] == "start"
        elif name == "powerprofilesctl":
            if desk.power is None:
                raise FileNotFoundError
            if args[0] == "set":
                desk.power = args[1]
            output = desk.power
        else:
            pytest.fail(f"Programa inesperado: {argv}")
        return subprocess.CompletedProcess(argv, 0, output, "")

    def set_game(on, *_):
        desk.game = on

    desk.window, desk.delay = window, 0
    desk.places = lambda: sorted((row["class"], row["workspace"]["id"]) for row in desk.windows)
    for kind in (apps.Launch, apps.SiteLaunch):
        monkeypatch.setattr(kind, "apply", launch)
    monkeypatch.setattr(hyprland, "_session", lambda *_: {})
    monkeypatch.setattr(hyprland, "_hyprctl", ipc)
    monkeypatch.setattr(controls, "_hyprctl", ipc)
    monkeypatch.setattr(controls, "_set_game", set_game)
    monkeypatch.setattr(controls.subprocess, "run", run)
    monkeypatch.setattr(modes, "_ANSWER", 0.7)
    monkeypatch.setattr(modes, "_FOLLOW", 4)
    yield desk
    modes._stop_following()
    modes._following = None


async def post(api, rid, text, **extra):
    return (await api.post("/v1/chat", json={"session_id": "s", "request_id": rid, "message": text, **extra})).json()


async def authorize(api, rid, text, **extra):
    prompt = await post(api, rid, text, **extra)
    assert prompt["requires_approval"], prompt
    return await post(api, rid, text, approval_id=prompt["approval_id"], decision=prompt["approval_kind"], **extra)


async def manage(api, **payload):
    return (await api.post("/v1/modes", json=payload)).json()


PLACED = [("com.microsoft.VSCode", 1), ("com.microsoft.VSCode", 2), ("google-chrome", 3), ("org.kde.dolphin", 4), ("spotify", 4)]


async def test_work_mode_opens_places_and_repeats_without_duplicates(desk, tmp_path):
    async with client() as api:
        prompt = await post(api, "a", WORK)
        assert prompt["approval_kind"] == "routine" and "Visual Studio Code en el escritorio 2" in prompt["approval_scope"]
        assert (await authorize(api, "a2", WORK))["ok"] and not desk.launched
        assert (tmp_path / "kore/modes.json").stat().st_mode & 0o777 == 0o600
    async with client() as api:  # It survives a restart.
        done = await post(api, "b", "activa el modo programador")
        assert not done["requires_approval"] and "No pude" not in done["reply"]
        assert desk.places() == PLACED and desk.focus == 1
        assert desk.launched.count(("com.microsoft.VSCode", True)) == 2
        desk.calls.clear()
        again = await post(api, "c", "modo programador")
        assert "ya estaba abierto" in again["reply"] and len(desk.launched) == 5
        assert not any("window.move" in call for call in desk.calls)
        assert "(activo)" in (await post(api, "d", "mis modos"))["reply"]


async def test_open_windows_are_reused_and_only_the_missing_ones_open(desk):
    here = desk.window("com.microsoft.VSCode", 2)  # Already in one of its places.
    desk.window("google-chrome", 7)
    desk.window("org.quickshell", 1)
    async with client() as api:
        await authorize(api, "a", WORK)
        await post(api, "b", "activa el modo programador")
    assert [row for row in desk.places() if row[0] != "org.quickshell"] == PLACED
    assert desk.launched == [("com.microsoft.VSCode", True), ("org.kde.dolphin", False), ("spotify", False)]
    assert not any(here in call for call in desk.calls)


async def test_a_slow_window_is_placed_after_the_answer(desk):
    desk.delay = 1.5
    async with client() as api:
        await authorize(api, "a", "crea modo juego: abre steam en el escritorio 5")
        reply = (await post(api, "b", "activa el modo juego"))["reply"]
    assert "Sigo esperando la ventana de Steam" in reply
    wait_for(lambda: desk.places() == [("steam", 5)])
    desk.windows.clear()  # The update window gives way to the real one.
    desk.window("steam", 8)
    wait_for(lambda: desk.places() == [("steam", 5)])


def wait_for(condition):
    deadline = time.monotonic() + 3
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.05)


async def test_game_mode_and_leaving_put_the_system_back(desk):
    desk.power = "power-saver"
    desk.window("google-chrome", 3)
    desk.window("com.microsoft.VSCode", 1)
    async with client() as api:
        await authorize(api, "a", PLAY)
        assert "No pude" not in (await post(api, "b", "activa el modo juego"))["reply"]
        assert desk.places() == [("epic-games-launcher", 1), ("steam", 1)]
        assert (desk.game, desk.ai, desk.power) == (True, False, "performance")
        await post(api, "b2", "activa el modo juego")  # The original values are not the ones of the mode.
        left = (await post(api, "c", "sal del modo juego"))["reply"]
        assert (desk.game, desk.ai, desk.power) == (False, True, "power-saver")
        assert "Saliste" in left and desk.places() == [("epic-games-launcher", 1), ("steam", 1)]
        assert "No hay ningún modo activo" in (await post(api, "d", "sal del modo"))["reply"]


async def test_changing_mode_keeps_the_first_values(desk):
    async with client() as api:
        await authorize(api, "a", "crea modo uno: activa el modo juego; modo rendimiento")
        await authorize(api, "b", "crea modo dos: activa el ahorro de bateria")
        await post(api, "c", "activa el modo uno")
        assert desk.game and desk.power == "performance"
        await post(api, "d", "activa el modo dos")
        assert not desk.game and desk.power == "power-saver"
        assert "no está activo" in (await post(api, "e", "sal del modo uno"))["error"]["message"]
        await post(api, "f", "sal del modo")
        assert desk.power == "balanced"


async def test_a_failed_step_does_not_stop_the_rest(desk):
    desk.power, desk.password = None, False
    desk.never.add("steam")
    async with client() as api:
        await authorize(api, "a", PLAY)
        reply = (await post(api, "b", "activa el modo juego"))["reply"]
    problems = reply.split("No pude:")[1]
    assert "power-profiles-daemon" in problems and "Ollama no paró" in problems
    assert desk.game and desk.ai and ("epic-games-launcher", 1) in desk.places() and "ventana de Steam" in reply


async def test_what_could_not_be_put_back_can_be_tried_again(desk):
    async with client() as api:
        await authorize(api, "a", "crea modo juego: para la ia local")
        await post(api, "b", "activa el modo juego")
        desk.password = False
        assert "Para reintentarlo" in (await post(api, "c", "sal del modo"))["reply"] and not desk.ai
        desk.password = True
        assert "Repuse" in (await post(api, "d", "sal del modo"))["reply"] and desk.ai


async def test_dictated_modes_ask_each_time(desk):
    async with client() as api:
        await authorize(api, "a", WORK)
        prompt = await post(api, "b", "activa el modo programador", source="voice")
        assert prompt["approval_kind"] == "desktop" and "Spotify en el escritorio 4" in prompt["approval_scope"]
        assert not desk.launched
        await authorize(api, "c", "activa el modo programador", source="voice")
        assert desk.places() == PLACED
        assert (await post(api, "d", "sal del modo", source="voice"))["requires_approval"]


async def test_saving_asks_even_in_sudo_only_mode(desk):
    async with client() as api:
        await api.put("/v1/permissions", json={"sudo_only": True})
        assert (await post(api, "a", WORK))["approval_kind"] == "routine"


async def test_replace_and_remove(desk):
    async with client() as api:
        await authorize(api, "a", WORK)
        prompt = await post(api, "b", "edita el modo programador: abre steam")
        assert "Sustituir" in prompt["reply"]
        await authorize(api, "b2", "edita el modo programador: abre steam")
        assert "Abrir Steam." in (await post(api, "c", "mis modos"))["reply"]
        assert "Borré" in (await authorize(api, "d", "borra el modo programador"))["reply"]
        assert "No hay un modo" in (await post(api, "e", "activa el modo programador"))["error"]["message"]


async def test_changed_files_are_not_run(desk, tmp_path):
    async with client() as api:
        await authorize(api, "a", WORK)
        launcher = tmp_path / "spotify.desktop"
        launcher.write_text(launcher.read_text() + "Comment=otro\n")
        reply = (await post(api, "b", "activa el modo programador"))["reply"]
        assert "Cambió Spotify" in reply and desk.places() == PLACED[:-1]
        path = tmp_path / "kore/modes.json"
        path.write_text(path.read_text().replace('"workspace":4', '"workspace":5'))
        assert "no coinciden" in (await post(api, "c", "activa el modo programador"))["error"]["message"]


@pytest.mark.parametrize("bad", [
    "crea modo oscuro: abre steam", "crea modo nocturno: abre steam", "crea modo rendimiento: abre steam",
    "crea modo x: borra datos", "crea modo x: ejecuta el comando ls", "crea modo x: cierra esta ventana",
    "crea modo x: mueve steam al escritorio 2", "crea modo x: ;", "crea modo x", "crea modo x: " + "volumen al 20;" * 25,
    "crea modo x: abre steam en el monitor DP-1\"); otra", "activa el modo inventado",
])
async def test_invalid_orders_fail_locally(desk, bad):
    async with client() as api:
        assert (await post(api, "a", bad))["error"]["code"] == "app_error"
    assert not desk.launched and not desk.calls


@pytest.mark.parametrize("message", ["pon el modo oscuro", "quita el modo nocturno", "explica el modo estricto de javascript",
                                     "crea un modo de autenticacion para mi app", "activa el modo juego de end-4"])
async def test_other_requests_are_not_modes(desk, message):
    assert await modes.parse_mode(message, voice=False) is None


async def test_sentences_with_places_and_lines(desk):
    change = await modes.parse_mode("Kore, crea un modo x para abrir instancias de vscode en los escritorios uno y dos "
                                    "y una instancia de chrome en el escritorio 3", voice=False)
    assert [(step.label, step.workspace) for step in change.mode.steps] == [
        ("Visual Studio Code", 1), ("Visual Studio Code", 2), ("Google Chrome", 3)]
    change = await modes.parse_mode("crea modo x:\nve al escritorio 2\nabre steam\nabre spotify en el monitor DP-1", voice=False)
    assert [(step.workspace, step.monitor) for step in change.mode.steps] == [(2, None), (None, "dp-1")]


async def test_editor_saves_what_it_shows(desk, monkeypatch):
    monkeypatch.setattr(apps.os, "access", lambda *_: True)
    async with client() as api:
        empty = await manage(api, action="list")
        assert empty["modes"] == [] and {"id": "steam", "label": "Steam"} in empty["apps"]
        assert not any(row["operation"] == "wifi_connect" for row in empty["controls"])
        steps = [{"kind": "open", "app": "steam", "workspace": 2}, {"kind": "site", "url": "youtube", "workspace": 3},
                 {"kind": "close", "apps": ["spotify"]}, {"kind": "control", "operation": "volume_set", "value": 30}]
        saved = await manage(api, action="save", name="Tarde", steps=steps)
        assert saved["ok"], saved
        rows = saved["modes"][0]["steps"]
        assert rows[1]["url"] == "https://www.youtube.com/" and rows[0]["summary"] == "Abrir Steam en el escritorio 2."
        assert not (await manage(api, action="save", name="tarde", steps=steps))["ok"]  # Never by accident.
        for row in rows:
            del row["summary"]
        renamed = await manage(api, action="save", name="noche", replaces="tarde", steps=rows[1:])
        assert [(mode["name"], len(mode["steps"])) for mode in renamed["modes"]] == [("noche", 3)]
        assert "sin otro aviso" not in (await post(api, "a", "activa el modo inventado"))["error"]["message"]
        for bad in ({"name": "oscuro", "steps": steps}, {"name": "x", "steps": []},
                    {"name": "x", "steps": [{"kind": "open", "app": "no-existe"}]},
                    {"name": "x", "steps": [{"kind": "site", "url": "javascript:alert(1)"}]},
                    {"name": "x", "steps": [{"kind": "site", "label": "x", "url": "file:///etc/passwd"}]},
                    {"name": "x", "steps": [{"kind": "control", "operation": "volume_set"}]}):
            assert not (await manage(api, action="save", **bad))["ok"], bad
        assert (await manage(api, action="remove", name="noche"))["modes"] == []


async def test_the_api_can_enter_but_not_create(server, desk):  # noqa: F811
    await modes_saved("crea modo juego: abre steam en el escritorio 2")
    server.queue = [act("activar_modo", nombre="juego"), says("Listo.")]
    approval = await ask(server)
    assert approval.kind == "desktop"
    await allow(server, approval)
    assert modes.active() == "juego"


async def modes_saved(text):
    app = create_app(RoutedProvider(FakeProvider(), None))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://kore") as api:
        assert (await authorize(api, "save", text))["ok"]
