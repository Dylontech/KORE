import asyncio
import json
import sys
import time

import pytest

from kore import whatsapp
from kore.scheduler import Scheduler
from kore.storage import data_path
from tests.backend.test_reminders import FakeDesktop

ME, ANA, LUIS = (f"521555000{n}@s.whatsapp.net" for n in (1111, 2222, 3333))
ANA_LID, GROUP = "998877@lid", "1203@g.us"
NOW = int(time.time())


def message(text, chat=ANA, *, id=None, live=True, mine=False, sender=None, at=0, alias=None, name="", **extra):
    message.count += 1
    return {"id": id or f"M{message.count}", "chat": chat, "sender": sender or chat, "mine": mine, "name": name,
            "time": NOW + at, "text": text, "live": live, "alias": alias, **extra}


message.count = 0


def contact(jid, name="", notify="", alias=None):
    return {"id": jid, "name": name, "notify": notify, "alias": alias}


@pytest.fixture
def linked():
    whatsapp.Bridge._connected({"id": ME, "lid": "1@lid", "name": "Dueño"})
    whatsapp.store("contacts", [contact(ANA, "Ana López", "anita"), contact(LUIS, "Luis")])


def test_history_is_kept_without_notices_and_live_messages_give_one(linked):
    assert whatsapp.store("chats", [{"id": ANA, "unread": 2, "time": NOW - 50, "alias": None}]) == []
    old = message("viejo", live=False, history=True, at=-50)
    assert whatsapp.store("messages", [old, message("caduco", history=True, live=False, at=-40 * 86400)]) == []
    assert whatsapp.chats()[0].unread == 2
    new = message("hola")
    assert whatsapp.store("messages", [new]) == [{"chat": ANA, "name": "Ana López", "text": "hola"}]
    assert whatsapp.store("messages", [new, old]) == []  # Delivered twice.
    assert whatsapp.chats()[0].unread == 3
    assert [m.text for m in whatsapp.read(ANA)] == ["viejo", "hola"]
    whatsapp.store("messages", [message("ya voy", mine=True, live=False, at=1)])
    assert whatsapp.chats(unread=True) == [] and whatsapp.read(ANA)[-1].sender == "Tú"


def test_groups_muted_own_and_offline_messages_are_silent(linked):
    whatsapp.store("chats", [{"id": LUIS, "muted": -1}, {"id": GROUP, "name": "Familia"}])
    quiet = [message("a", LUIS), message("b", GROUP, sender=ANA), message("c", mine=True), message("d", ME),
             message("e", live=False)]
    assert whatsapp.store("messages", quiet) == []
    whatsapp.store("chats", [{"id": LUIS, "muted": (NOW - 60) * 1000}])  # The mute already ended.
    assert len(whatsapp.store("messages", [message("f", LUIS)])) == 1
    whatsapp.set_notify(False)
    assert whatsapp.store("messages", [message("g", LUIS)]) == []
    assert whatsapp.read(GROUP)[0].sender == "Ana López"


def test_both_identities_become_one_chat(linked):
    whatsapp.store("messages", [message("uno", ANA_LID, at=-5), message("dos", ANA, at=-4)])
    assert len(whatsapp.chats()) == 2
    alias = {"lid": ANA_LID, "pn": ANA}
    whatsapp.store("messages", [message("tres", ANA_LID, alias=alias, at=-3)])
    whatsapp.store("messages", [message("cuatro", ANA_LID, at=-2)])
    assert [(c.jid, c.name, c.unread) for c in whatsapp.chats()] == [(ANA, "Ana López", 4)]
    assert [m.text for m in whatsapp.read(ANA)] == ["uno", "dos", "tres", "cuatro"]


def test_edits_deletions_and_limit(linked):
    whatsapp.store("messages", [message("hloa", id="X")])
    whatsapp.store("changes", [{"id": "X", "chat": ANA, "text": "hola"}])
    assert whatsapp.read(ANA)[0].text == "hola"
    whatsapp.store("messages", [message(str(n), at=n) for n in range(1, 231)])
    kept = whatsapp.read(ANA, 1000)
    assert len(kept) == whatsapp.KEEP_MESSAGES and kept[-1].text == "230"
    whatsapp.store("deleted", [{"id": ANA}])
    assert whatsapp.read(ANA) == []


def test_find_never_guesses(linked):
    whatsapp.store("contacts", [contact("5@s.whatsapp.net", "Ana López"), contact("6@s.whatsapp.net", "", "Luis")])
    exact, _ = whatsapp.find("ana lopez")
    assert len(exact) == 2 and len({c.detail for c in exact}) == 2
    exact, partial = whatsapp.find("Luis")  # A stranger who calls themself Luis is not Luis.
    assert [c.jid for c in exact] == [LUIS] and [c.jid for c in partial] == ["6@s.whatsapp.net"]
    exact, partial = whatsapp.find("ana")
    assert not exact and len(partial) == 2
    assert whatsapp.find("mí")[0][0].jid == ME
    assert whatsapp.find("¿?") == ([], [])


BRIDGE = """
import json, sys
def emit(**event): print(json.dumps(event), flush=True)
print("basura que no es JSON", flush=True)
emit(event="state", state="open", id="OWN", lid="1@lid", name="Dueño")
for line in sys.stdin:
    command = json.loads(line)
    with open(sys.argv[1], "a") as log: log.write(line)
    if command["action"] == "logout":
        emit(event="state", state="logged_out"); break
    if command["text"] == "cae": sys.exit(1)
    if command["text"] == "cierra": emit(event="state", state="logged_out"); break
    if command["text"] != "calla": emit(event="result", request=command["request"], outcome=command["text"])
""".replace("OWN", ME)


@pytest.fixture
async def bridge(tmp_path):
    script, log = tmp_path / "bridge.py", tmp_path / "log"
    script.write_text(BRIDGE)
    log.touch()
    whatsapp.Bridge._connected({"id": ME, "name": "Dueño"})
    whatsapp.credentials().mkdir(parents=True)
    desktop = FakeDesktop()
    made = whatsapp.Bridge(Scheduler(desktop), lambda: [sys.executable, str(script), str(log)])
    made.desktop, made.log = desktop, lambda: [json.loads(line) for line in log.read_text().splitlines()]
    task = asyncio.create_task(made.run())
    await until(lambda: made.state == "open")
    yield made
    task.cancel()
    for pending in [task, *made.scheduler.tasks]:
        pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
    assert made.process is None


async def until(condition):
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


def draft(text):
    return whatsapp.SendMessage(whatsapp.Chat(ANA, "Ana"), text)


async def test_send_reports_only_what_is_known(bridge, monkeypatch):
    assert "Enviado a Ana" in await bridge.send(draft("sent"))
    assert whatsapp.read(ANA)[0].mine
    with pytest.raises(whatsapp.WhatsAppError, match="rechazó"):
        await bridge.send(draft("rejected"))
    monkeypatch.setattr(whatsapp, "SEND_TIMEOUT", 0.1)
    assert "No pude confirmar" in await bridge.send(draft("calla"))
    assert "No pude confirmar" in await bridge.send(draft("cae"))
    assert [c["text"] for c in bridge.log()] == ["sent", "rejected", "calla", "cae"]  # Each one once.
    await until(lambda: bridge.state == "waiting")
    with pytest.raises(whatsapp.WhatsAppError, match="No envié"):
        await bridge.send(draft("sent"))
    assert len(bridge.log()) == 4


async def test_unlink_erases_everything(bridge):
    await bridge.send(draft("sent"))
    assert await bridge.unlink()
    assert bridge.state == "off" and whatsapp.account() is None and not whatsapp.credentials().exists()
    with whatsapp._database() as db:
        assert not any(db.execute(f"SELECT 1 FROM {t}").fetchone() for t in ("messages", "chats", "contacts", "aliases"))
    assert data_path("whatsapp.sqlite3").stat().st_mode & 0o777 == 0o600


async def test_session_closed_from_the_phone_does_not_retry(bridge):
    assert "No pude confirmar" in await bridge.send(draft("cierra"))
    await until(lambda: bridge.idle.is_set())
    assert bridge.state == "logged_out" and bridge.stopped and whatsapp.account() is None
    assert bridge.desktop.shown[-1][0] == "WhatsApp desconectado"


async def test_burst_is_one_notice(bridge, monkeypatch):
    monkeypatch.setattr(whatsapp, "BURST", 0.05)
    for text in ("uno", "dos", "https://malo.example/x", "cuatro"):
        await bridge._event({"event": "messages", "items": [message(text, name="Ana")]})
    await until(lambda: bridge.desktop.shown)
    title, body, *_ = bridge.desktop.shown[0]
    assert title == "WhatsApp · Ana" and body == "4 mensajes\ndos\n[enlace omitido]\ncuatro"


async def test_missing_bridge_stops_quietly(monkeypatch, tmp_path):
    monkeypatch.setenv("KORE_WHATSAPP_BRIDGE", str(tmp_path))
    made = whatsapp.Bridge(Scheduler(FakeDesktop()))
    made.link()
    task = asyncio.create_task(made.run())
    await until(lambda: made.state == "missing")
    task.cancel()
