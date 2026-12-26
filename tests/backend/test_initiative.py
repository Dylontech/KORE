import asyncio
import json
from datetime import date, datetime
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from kore import activity, deadlines, initiative, mail, reminders
from kore.api import create_app
from kore.assistant import Assistant
from kore.catalog import AppError
from kore.config import Suggestions, load_suggestions
from kore.deadlines import Found
from kore.providers import FakeProvider, RoutedProvider
from kore.scheduler import Scheduler
from tests.backend.test_reminders import Clock, FakeDesktop

GAMES = [activity.Game("1", "Alice", 9), activity.Game("2", "Bayonetta", 8)]
PROJECTS = [activity.Project(Path("/p/KORE")), activity.Project(Path("/p/web"))]


async def settle():
    for _ in range(3):
        await asyncio.sleep(0.02)


@pytest.fixture
async def world(monkeypatch):
    clock, desktop = Clock(), FakeDesktop()
    assistant = Assistant(FakeProvider(), Scheduler(desktop, clock))
    engine = assistant.initiative
    engine.settings = Suggestions(enabled=True)
    engine.opened, engine.screen, engine.pointer = [], [], "0, 0"
    monkeypatch.setattr(initiative, "SETTLE", 0)
    monkeypatch.setattr(activity, "recent_games", lambda: GAMES)
    monkeypatch.setattr(activity, "recent_projects", lambda: PROJECTS)
    monkeypatch.setattr(activity, "game_starting", lambda: False)
    monkeypatch.setattr(activity, "git_state", lambda path: activity.GitState(3, 2))
    monkeypatch.setattr(activity.Game, "open", lambda self, session: engine.opened.append(self.name))
    monkeypatch.setattr(activity.Project, "open",
                        lambda self, session, reuse=False: engine.opened.append((self.name, reuse)))
    monkeypatch.setattr(initiative.hyprland, "_query", lambda *_: engine.screen)
    monkeypatch.setattr(initiative.hyprland, "_hyprctl", lambda *_, **__: engine.pointer)
    yield engine, desktop, clock
    for task in list(assistant.scheduler.tasks):
        task.cancel()


async def use(engine, clock, minutes):
    """Moves the pointer once a minute."""
    for _ in range(minutes):
        clock.now += 60
        engine.pointer = str(clock.now)
        await engine.pulse()
    await settle()


async def test_steam_asks_once_and_opens_only_the_chosen_game(world):
    engine, desktop, clock = world
    engine.event("openwindow>>a1,1,steam,Steam")
    engine.event("openwindow>>a2,1,steam,Amigos, chat")
    await settle()
    assert [s[0] for s in desktop.shown] == ["¿A qué vas a jugar?"] and not engine.opened
    assert desktop.shown[0][3] == ("0", "1", "mute")
    desktop.notices[0].reply.set_result("1")
    await settle()
    assert engine.opened == ["Bayonetta"]
    for wait, shown in ((60, 1), (3 * 3600, 2)):
        engine.event("closewindow>>a1")
        engine.event("closewindow>>a2")
        clock.now += wait
        engine.event("openwindow>>a1,1,steam,Steam")
        await settle()
        assert len(desktop.shown) == shown
    desktop.notices[1].reply.set_result("mute")
    await settle()
    clock.now += 4 * 3600
    restarted = Assistant(FakeProvider(), engine.scheduler).initiative
    restarted.settings = engine.settings
    restarted.event("openwindow>>b,1,steam,Steam")
    await settle()
    assert len(desktop.shown) == 2 and engine.opened == ["Bayonetta"]


async def test_a_game_opened_directly_is_not_a_question(world, monkeypatch):
    engine, desktop, _ = world
    monkeypatch.setattr(activity, "game_starting", lambda: True)
    engine.event("openwindow>>a1,1,steam,Steam")
    await settle()
    assert not desktop.shown


async def test_projects_and_unsaved_work(world):
    engine, desktop, clock = world
    engine.event("openwindow>>c,1,com.microsoft.VSCode,Visual Studio Code")
    engine.event("windowtitlev2>>c,api.py - KORE - Visual Studio Code")
    await settle()
    assert desktop.shown[0][0] == "Estás en KORE. ¿Seguimos ahí o cambias?"
    desktop.notices[0].reply.set_result("0")
    await settle()
    assert engine.opened == [("web", False)]
    engine.event("closewindow>>c")
    await settle()
    assert desktop.shown[1][1] == "KORE tiene 3 archivos sin commit y 2 commits sin subir."
    desktop.notices[1].reply.set_result("tomorrow")
    await settle()
    assert datetime.fromtimestamp(reminders.pending()[0]["due"]).hour == 10
    clock.now += 4 * 3600
    engine.event("openwindow>>d,1,com.microsoft.VSCode,Welcome - Visual Studio Code")
    await settle()
    desktop.notices[2].reply.set_result("0")
    await settle()
    assert desktop.shown[2][0] == "¿En qué proyecto trabajamos?" and engine.opened[-1] == ("KORE", True)


async def test_pause_waits_for_real_use_and_full_screen(world):
    engine, desktop, clock = world
    engine.settings = Suggestions(enabled=True, digest=False)
    await use(engine, clock, 100)
    clock.now += 3600  # Suspended.
    await use(engine, clock, 100)
    assert not desktop.shown
    engine.screen = [{"fullscreen": 2, "visible": True}]
    await use(engine, clock, 30)
    assert not desktop.shown
    engine.screen = []
    await use(engine, clock, 2)
    assert [s[0] for s in desktop.shown] == ["¿Hacemos una pausa?"]
    desktop.notices[0].reply.set_result("later")
    await settle()
    await use(engine, clock, 16)
    assert len(desktop.shown) == 2


async def test_digest_then_deadline_with_a_gap(world):
    engine, desktop, clock = world
    reminders.add(reminders.Draft("reminder", "Pagar la luz", int(clock.now + 3600)))
    message = mail.Message(1, "Cine", "Aviso", "")
    deadlines._store(message, Found("trial", date(2026, 12, 27)))
    await use(engine, clock, 2)
    title, body = desktop.shown[0][:2]
    assert title == "Buenos días" and "1 recordatorio y 1 vencimiento cercano" in body and "Pagar la luz" in body
    await use(engine, clock, 15)
    assert len(desktop.shown) == 1  # The digest already told it.
    deadlines._store(message, Found("payment", date(2026, 12, 26)))
    await use(engine, clock, 1)
    assert desktop.shown[1][1].startswith("Según un correo de Cine, tienes un pago que vence mañana.")
    desktop.notices[1].reply.set_result("done")
    await settle()
    assert [row["kind"] for row in deadlines.pending(engine.today())] == ["trial"]


async def test_voice_uses_the_panel_and_respects_private_replies(world, monkeypatch):
    engine, desktop, _ = world
    from kore.config import SpeechOutput
    runs, answers = [], ["ok", "busy", ""]

    async def run(*command, limit, line=""):
        runs.append((command, line))
        return answers.pop(0) if command[0].endswith("qs") else ""

    monkeypatch.setattr(engine, "_run", run)
    monkeypatch.setattr(initiative, "load_speech_output", lambda: SpeechOutput(True, 0.5, False))
    await engine._sound("Hola", False)
    await engine._sound("Hola", False)
    assert [r[0][-3:] for r in runs] == [("say", "Hola", "0.5")] * 2 and not desktop.sounds
    await engine._sound("Hola", False)
    assert json.loads(runs[-1][1]) == {"text": "Hola", "volume": 0.5}
    await engine._sound("Privado", True)
    assert len(runs) == 4 and len(desktop.sounds) == 1


async def test_reconnects_and_ignores_what_was_open(world, monkeypatch, tmp_path):
    engine, desktop, _ = world
    folder = tmp_path / "hypr/firma"
    folder.mkdir(parents=True)
    ready, connections = asyncio.Event(), 0

    async def serve(_reader, writer):
        nonlocal connections
        connections += 1
        await asyncio.sleep(0.05)
        writer.write(b"openwindow>>a2,1,steam,Steam\n" if connections == 1 else b"openwindow>>c,1,code,x\n")
        await writer.drain()
        writer.close()
        if connections == 2:
            ready.set()

    monkeypatch.setattr(activity, "session", lambda: {
        "XDG_RUNTIME_DIR": str(tmp_path), "HYPRLAND_INSTANCE_SIGNATURE": "firma"})
    engine.screen = [{"address": "0xa1", "class": "steam", "title": "Steam"}]
    real = asyncio.sleep
    monkeypatch.setattr(initiative.asyncio, "sleep", lambda seconds: real(min(seconds, 0.01)))
    async with await asyncio.start_unix_server(serve, folder / ".socket2.sock"):
        task = asyncio.create_task(engine.listen())
        await asyncio.wait_for(ready.wait(), 5)
        await real(0.1)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    assert [s[0] for s in desktop.shown] == ["¿En qué proyecto trabajamos?"]


async def test_off_means_no_watching_and_no_mail(world, monkeypatch):
    engine, _, _ = world
    started = []

    async def work():
        started.append(1)
        await asyncio.Event().wait()

    for name in ("listen", "pulses", "scans"):
        monkeypatch.setattr(engine, name, work)
    engine.settings = Suggestions()
    task = asyncio.create_task(engine.run())
    await settle()
    assert not started
    engine.configure(Suggestions(enabled=True))
    await settle()
    assert len(started) == 3
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_a_failed_launch_is_explained(world, monkeypatch):
    engine, desktop, _ = world

    def fail(self, session):
        raise AppError("no")

    monkeypatch.setattr(activity.Game, "open", fail)
    await engine._open(GAMES[0])
    assert desktop.shown[0][1] == "No pude abrir Alice."


async def test_settings_and_chat(world):
    engine, _, _ = world
    deadlines._store(mail.Message(1, "Cine", "Aviso", ""), Found("trial", date(2026, 12, 27)))
    say = engine.assistant.handle
    assert "1. Cine: tu prueba gratis caduca en 2 días" in await say({}, "mis vencimientos")
    assert "Listo" in await say({}, "borra el vencimiento 1")
    assert "No tengo" in await say({}, "¿qué vencimientos tengo?")
    assert "hoy no" in await say({}, "no me sugieras nada hoy")
    assert initiative._muted("games", engine.today())
    assert "activadas" in await say({}, "activa las sugerencias") and load_suggestions().enabled
    assert "desactivadas" in await say({}, "desactiva las sugerencias") and not load_suggestions().enabled
    provider = RoutedProvider(FakeProvider(), None)
    from kore.config import Settings
    provider.settings = Settings(provider="fake")
    async with AsyncClient(transport=ASGITransport(app=create_app(provider)), base_url="http://kore") as client:
        current = (await client.get("/v1/settings")).json()["initiative"]
        assert current["enabled"] is False
        saved = await client.put("/v1/initiative", json=current | {"enabled": True, "breaks": False})
        assert saved.json()["initiative"] == current | {"enabled": True, "breaks": False}
        assert (await client.put("/v1/initiative", json={"enabled": True})).status_code == 422
    assert load_suggestions().enabled and not load_suggestions().breaks
