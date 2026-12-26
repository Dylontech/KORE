import asyncio
import time
from datetime import datetime

import pytest
from httpx import ASGITransport, AsyncClient

from kore import reminders
from kore.api import create_app
from kore.assistant import Assistant
from kore.providers import ExternalProvider, FakeProvider, RoutedProvider
from kore.reminders import Draft, MissingTime, ReminderError, parse, parse_answer
from kore.scheduler import Scheduler


@pytest.fixture(autouse=True)
def mexico(monkeypatch):
    monkeypatch.setenv("TZ", "America/Mexico_City")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def at(text):
    return datetime.fromisoformat(text).astimezone().timestamp()


NOW = "2026-12-25T10:00"  # Friday.


@pytest.mark.parametrize(("message", "text", "due"), [
    ("Recuérdame mañana a las 5 pm pagar la luz", "pagar la luz", "2026-12-26T17:00"),
    ("recuérdame pagar la luz mañana a las 5 p. m.", "pagar la luz", "2026-12-26T17:00"),
    ("Kore, ¿puedes recordarme en 20 minutos sacar el pan?", "sacar el pan?", "2026-12-25T10:20"),
    ("recuérdame en media hora llamar", "llamar", "2026-12-25T10:30"),
    ("recuérdame en una hora y media llamar", "llamar", "2026-12-25T11:30"),
    ("recuérdame dentro de dos días ir al banco", "ir al banco", "2026-12-27T10:00"),
    ("recuérdame en una semana a las 8 am ir al banco", "ir al banco", "2027-01-01T08:00"),
    ("recuérdame que el lunes a las 9 de la mañana tengo cita", "tengo cita", "2026-12-28T09:00"),
    ("recuérdame el viernes a las 8 am correr", "correr", "2027-01-01T08:00"),
    ("recuérdame a las 5 llamar a Ana", "llamar a Ana", "2026-12-25T17:00"),
    ("recuérdame mañana a las siete y media de la noche cenar", "cenar", "2026-12-26T19:30"),
    ("recuérdame mañana a las ocho menos cuarto de la noche cenar", "cenar", "2026-12-26T19:45"),
    ("recuérdame esta noche a las 9 leer", "leer", "2026-12-25T21:00"),
    ("recuérdame mañana por la tarde a las 4 leer", "leer", "2026-12-26T16:00"),
    ("recuérdame el 15 de marzo a las 17:30 pagar", "pagar", "2027-03-15T17:30"),
    ("recuérdame el día 3 a las 9 am pagar", "pagar", "2027-01-03T09:00"),
    ("recuérdame mañana a las 5 pm la cita de las 7", "la cita de las 7", "2026-12-26T17:00"),
    ("recuérdame mañana a las 5 pm llamar por la cita a las 7", "llamar por la cita a las 7", "2026-12-26T17:00"),
    ("recuérdame que tengo cita mañana a las 5 pm con Ana", "tengo cita mañana a las 5 pm con Ana", "2026-12-26T17:00"),
    ("recuérdame hoy a las 12 de la noche brindar", "brindar", "2026-12-26T00:00"),
    ("recuérdame mañana al mediodía comer", "comer", "2026-12-26T12:00"),
])
def test_spanish_dates(message, text, due):
    draft = parse(message, at(NOW))
    assert (draft.kind, draft.text, draft.due) == ("reminder", text.rstrip("?"), at(due))


@pytest.mark.parametrize(("message", "due", "repeat"), [
    ("pon una alarma a las 7", "2026-12-25T19:00", ""),
    ("pon una alarma para mañana a las 5", "2026-12-26T05:00", ""),
    ("despiértame de lunes a viernes a las 6:30", "2026-12-28T06:30", "01234"),
    ("despiértame a las 8 am todos los días", "2026-12-26T08:00", "0123456"),
    ("pon una alarma cada lunes y miércoles a las 7 am", "2026-12-28T07:00", "02"),
    ("pon un temporizador de 10 minutos", "2026-12-25T10:10", ""),
])
def test_alarms(message, due, repeat):
    draft = parse(message, at(NOW))
    assert (draft.kind, draft.due, draft.repeat) == ("alarm", at(due), repeat)


def test_what_is_not_a_reminder_and_what_needs_more():
    for message in ("hola", "¿Recuérdame qué dijiste ayer?", "programa una app en python"):
        assert parse(message, at(NOW)) is None
    for message in ("recuérdame hoy a las 9 am correr", "recuérdame el 31 de febrero a las 9 am correr",
                    "recuérdame a las 45 correr", "recuérdame cada mes a las 9 pagar"):
        with pytest.raises(ReminderError):
            parse(message, at(NOW))
    with pytest.raises(MissingTime):
        parse("recuérdame mañana pagar la luz", at(NOW))
    pending = "recuérdame mañana pagar la luz"
    for answer in ("a las 5 pm", "5 pm", "a las cinco de la tarde"):
        assert parse_answer(pending, answer, at(NOW)) == Draft("reminder", "pagar la luz", at("2026-12-26T17:00"))
    assert parse_answer(pending, "¿qué hora es en Madrid?", at(NOW)) is None


def test_repetition_keeps_the_wall_time_across_a_clock_change(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Madrid")
    time.tzset()
    due = reminders.next_repetition("0123456", "09:00", at("2026-03-28T09:00"))
    assert due == at("2026-03-29T09:00") and due - at("2026-03-28T09:00") == 23 * 3600


class FakeNotice:
    def __init__(self):
        self.reply = asyncio.get_running_loop().create_future()
        self.closed = False

    async def release(self):
        pass

    async def answer(self):
        return await self.reply

    async def close(self):
        self.closed = True


class FakeDesktop:
    def __init__(self):
        self.shown, self.notices, self.sounds, self.available = [], [], [], True

    async def show(self, title, body, *, critical=False, actions=None):
        if not self.available:
            return None
        self.shown.append((title, body, critical, tuple(actions or ())))
        self.notices.append(FakeNotice())
        return self.notices[-1]

    async def play(self, sound):
        self.sounds.append(sound)
        await asyncio.sleep(0)


class Clock:
    def __init__(self, text=NOW):
        self.now = at(text)

    def __call__(self):
        return self.now


@pytest.fixture
async def world():
    clock, desktop = Clock(), FakeDesktop()
    assistant = Assistant(FakeProvider(), Scheduler(desktop, clock))
    yield assistant, desktop, clock
    for task in list(assistant.scheduler.tasks):
        task.cancel()


async def test_reminder_fires_once_and_retries_until_shown(world):
    assistant, desktop, clock = world
    reply = await assistant.handle({}, "recuérdame en 20 minutos sacar <b>pan</b>")
    assert "viernes 25 de diciembre, 10:20 a. m." in reply
    await assistant.scheduler.tick()
    assert not desktop.shown
    clock.now += 1200
    desktop.available = False
    await assistant.scheduler.tick()
    assert len(reminders.pending()) == 1
    desktop.available = True
    await assistant.scheduler.tick()
    await assistant.scheduler.tick()
    assert [(s[0], s[2]) for s in desktop.shown] == [("Recordatorio", False)]
    assert not reminders.pending()


async def test_missed_items_are_told_once_without_ringing(world):
    assistant, desktop, clock = world
    await assistant.handle({}, "despiértame todos los días a las 8 am")
    clock.now = at("2026-12-29T12:00")
    await assistant.scheduler.tick()
    await assistant.scheduler.tick()
    assert [s[0] for s in desktop.shown] == ["Alarma pendiente"] and not assistant.scheduler.ringing
    assert reminders.pending()[0]["due"] == at("2026-12-30T08:00")


async def test_alarm_rings_until_stopped_or_snoozed(world):
    assistant, desktop, clock = world
    await assistant.handle({}, "pon una alarma en 5 minutos")
    clock.now += 300
    await assistant.scheduler.tick()
    await asyncio.sleep(0.01)
    assert desktop.shown[0][2:] == (True, ("stop", "snooze")) and desktop.sounds
    assert "10:15 a. m." in await assistant.handle({}, "pospón 10 minutos")
    assert desktop.notices[0].closed and not assistant.scheduler.ringing
    clock.now += 600
    await assistant.scheduler.tick()
    desktop.notices[1].reply.set_result("snooze")
    await asyncio.gather(*assistant.scheduler.tasks)
    assert reminders.pending()[0]["due"] == clock.now + 600
    clock.now += 600
    await assistant.scheduler.tick()
    await asyncio.sleep(0)
    assert "detenida" in await assistant.handle({}, "detén la alarma")
    assert "No hay ninguna" in await assistant.handle({}, "detén la alarma")
    assert not reminders.pending()


async def test_question_list_and_removal(world):
    assistant, _, _ = world
    memo = {}
    assert "¿Para cuándo" in await assistant.handle(memo, "recuérdame pagar la luz")
    assert "sábado 26" in await assistant.handle(memo, "mañana a las 5 pm")
    memo = {"reminder": "recuérdame pagar"}
    assert await assistant.handle(memo, "¿cómo estás?") is None and not memo
    await assistant.handle({}, "pon una alarma a las 7 am")
    assert "pagar la luz" in await assistant.handle({}, "¿Qué recordatorios tengo?")
    assert "pagar la luz" not in await assistant.handle({}, "mis alarmas")
    assert "No encontré" in await assistant.handle({}, "borra la alarma 1")
    assert "Borré" in await assistant.handle({}, "borra el recordatorio 1")
    assert [row["kind"] for row in reminders.pending()] == ["alarm"]


async def test_only_an_unclear_date_reaches_the_api(world, monkeypatch):
    assistant, _, _ = world
    calls = []
    reply = '{"due":"2026-12-31T20:00","text":"brindar"}'

    async def complete(self, turns, *, prompt):
        calls.append(turns)
        return reply, "neutral"

    monkeypatch.setattr(ExternalProvider, "complete", complete)
    assistant.provider = RoutedProvider(FakeProvider(), ExternalProvider("https://api.example", "m", "k"))
    await assistant.handle({}, "recuérdame mañana a las 5 pm pagar")
    assert not calls
    assert "jueves 31" in await assistant.handle({}, "recuérdame brindar la noche de fin de año")
    assert len(calls) == 1
    for reply in ('{"due":null,"text":"x"}', '{"due":"2020-01-01T00:00","text":"x"}', '{"action":"run","command":"id"}'):
        assert "¿Para cuándo" in await assistant.handle({}, "recuérdame brindar a fin de año")
    assert len(reminders.pending()) == 2


async def test_chat_creates_it_locally_even_with_a_planner():
    provider = RoutedProvider(FakeProvider(), None)
    async with AsyncClient(transport=ASGITransport(app=create_app(provider)), base_url="http://kore") as client:
        response = (await client.post("/v1/chat", json={
            "session_id": "p", "request_id": "r", "message": "programa una alarma en 10 minutos"})).json()
    assert response["ok"] and not response["requires_approval"] and response["reply"].startswith("Alarma 1")
