import asyncio
from datetime import datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from kore import initiative, mail, memory, reminders, room
from kore.api import create_app
from kore.catalog import AppError
from kore.config import Suggestions
from kore.providers import FakeProvider
from tests.backend.test_initiative import settle, use, world  # noqa: F401


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(create_app(FakeProvider())), base_url="http://test") as api:
        yield api


async def look(client, **payload):
    response = await client.post("/v1/room", json=payload)
    assert response.status_code == 200
    return response.json()


async def test_the_room_shows_what_is_pending_without_private_text(client):
    empty = await look(client)
    assert empty == {"ok": True, "resting": False, "reminders": [], "routines": [], "modes": [], "mode": "", "projects": [], "games": [],
                     "achievements": []}
    memory.add("Ana es mi hermana", None, "panel")
    memory.add("usa SQLite", "Faro", "panel")
    reminders.add(reminders.Draft("alarm", "Alarma", 4_000_000_000))
    data = await look(client)
    assert data["projects"] == ["Faro"] and data["achievements"] == ["memory", "reminder"]
    assert [(row["kind"], row["due"]) for row in data["reminders"]] == [("alarm", 4_000_000_000)]
    assert "hermana" not in str(data) and "SQLite" not in str(data)


async def test_figures_stay_after_their_origin_is_deleted(client):
    number = reminders.add(reminders.Draft("reminder", "agua", 4_000_000_000))
    await look(client)
    reminders.remove(number)
    data = await look(client)
    assert data["achievements"] == ["reminder"] and not data["reminders"]
    async with AsyncClient(transport=ASGITransport(create_app(FakeProvider())), base_url="http://test") as again:
        assert (await look(again))["achievements"] == ["reminder"]


async def test_the_mail_figure_does_not_reveal_the_address(client, monkeypatch):
    monkeypatch.setattr(mail, "account", lambda: {"address": "ana@example.com"})
    data = await look(client)
    assert data["achievements"] == ["mail"] and "example" not in str(data)


async def test_a_broken_source_does_not_empty_the_room(monkeypatch):
    def broken():
        raise AppError("roto")
    monkeypatch.setattr(room.workflows, "_load", broken)
    memory.add("usa SQLite", "Faro", "panel")
    data = await asyncio.to_thread(room.state)
    assert data["routines"] == [] and data["projects"] == ["Faro"]


async def test_resting_is_kept_until_it_is_turned_off(client):
    assert (await look(client, resting=True))["resting"]
    assert (await look(client))["resting"]
    assert not (await look(client, resting=False))["resting"]
    assert (await client.post("/v1/room", json={"resting": "sí"})).status_code == 422


async def test_resting_stops_suggestions_until_it_expires(world):  # noqa: F811
    engine, desktop, clock = world
    engine.settings = Suggestions(enabled=True)
    engine.set_resting(True)
    assert engine.silenced()
    engine.event("openwindow>>a1,1,steam,Steam")
    await settle()
    await use(engine, clock, 3 * 60)
    assert not desktop.shown
    clock.now += initiative.REST_LIMIT
    assert not engine.resting() and not engine.silenced()
    engine.event("closewindow>>a1")
    engine.event("openwindow>>a2,1,steam,Steam")
    await settle()
    assert desktop.shown


def test_every_hour_of_the_alarm_clock_is_understood():
    # RoomPanel.qml writes the hour like this. Without am or pm, 10:05 could mean 22:05.
    for now in (datetime(2026, 12, 29, 9), datetime(2026, 12, 29, 17), datetime(2026, 12, 29, 23, 30)):
        for hour in range(24):
            text = f"pon una alarma a las {hour % 12 or 12}:05 {'pm' if hour >= 12 else 'am'}"
            draft = reminders.parse(text, now.timestamp())
            due = datetime.fromtimestamp(draft.due)
            assert (due.hour, due.minute) == (hour, 5) and timedelta() < due - now <= timedelta(days=1), text
