import asyncio
import struct
import subprocess

import pytest
from httpx import ASGITransport, AsyncClient

from kore import whatsapp, whatsapp_notices, whatsapp_window
from kore.api import create_app
from kore.config import Settings
from kore.providers import FakeProvider, RoutedProvider
from kore.scheduler import Scheduler
from tests.backend.test_reminders import FakeDesktop
from tests.backend.test_whatsapp import ANA, LUIS, ME, contact, message, until

SILENCE = 0.9  # Longer than SETTLE below: nothing else can come.


@pytest.fixture
async def notices(monkeypatch):
    for name, value in (("READ_WAIT", 0.2), ("SETTLE", 0.6), ("LONGEST", 1.2), ("ACTIVE", 15)):
        monkeypatch.setattr(whatsapp_notices, name, value)
    whatsapp.Bridge._connected({"id": ME, "name": "Dueño"})
    whatsapp.set_notify(True, True)
    whatsapp.store("contacts", [contact(ANA, "Ana"), contact(LUIS, "Luis")])
    desktop, opened = FakeDesktop(), []

    async def open_chat(chat, _name):
        opened.append(chat)
    made = whatsapp_notices.Notices(Scheduler(desktop), open_chat, lambda chat: chat in made.view)
    made.desktop, made.opened, made.view, made.told, made.hushed = desktop, opened, set(), [], []
    made.tell = lambda items: made.told.append([item["text"] for item in items])
    made.hush = lambda chat, unasked: made.hushed.append((chat, unasked))

    def arrive(*items):
        made.add(whatsapp.store("messages", list(items)))

    async def read(item):
        whatsapp.store("reads", [{"id": item["id"], "chat": item["chat"]}])
        await made.elsewhere(item["chat"])
    made.arrive, made.read = arrive, read
    yield made
    made.clear()
    await asyncio.sleep(0)
    for task in list(made.scheduler.tasks):
        task.cancel()


def titles(notices):
    return [shown[0] for shown in notices.desktop.shown]


async def test_many_messages_give_one_notice_and_one_question(notices, monkeypatch):
    monkeypatch.setattr(whatsapp_notices, "LONGEST", 60)  # Only the silence ends this group, however slow the machine.
    notices.arrive(message("0"))
    await until(lambda: notices.shown)
    for number in range(1, 8):
        notices.arrive(message(str(number)))
        await asyncio.sleep(0.12)  # Longer in all than the silence that ends a group.
    assert titles(notices) == ["Ana te mandó un mensaje"] and not notices.told
    await until(lambda: notices.told)
    assert notices.told == [[str(n) for n in range(8)]]
    assert titles(notices) == ["Ana te mandó un mensaje", "Ana te mandó 8 mensajes"]
    await until(lambda: notices.desktop.notices[0].closed)  # The last one replaces the first.
    assert len(notices.desktop.sounds) == 1


async def test_someone_who_never_stops_does_not_delay_it_for_ever(notices):
    # Until the first notice, not for a fixed time: a slow machine could reach the second one.
    for number in range(60):
        notices.arrive(message(str(number)))
        await asyncio.sleep(0.05)
        if notices.told:
            break
    assert len(notices.told) == 1 and 2 <= len(notices.told[0]) <= number + 1 < 60


async def test_people_are_not_mixed_and_one_message_gives_one_notice(notices):
    notices.arrive(message("a"), message("b", LUIS))
    await until(lambda: len(notices.told) == 2)
    assert sorted(notices.told) == [["a"], ["b"]]
    assert sorted(titles(notices)) == ["Ana te mandó un mensaje", "Luis te mandó un mensaje"]


async def test_a_chat_being_read_on_the_phone_gives_no_notice(notices):
    item = message("hola")
    notices.arrive(item)
    await notices.read(item)
    await asyncio.sleep(SILENCE)
    assert not notices.desktop.shown and not notices.told
    # The user is still there: the next one waits for the whole silence.
    item = message("otra", at=1)
    notices.arrive(item)
    await asyncio.sleep(0.3)  # After READ_WAIT, before SETTLE.
    assert not notices.desktop.shown
    await notices.read(item)
    await asyncio.sleep(SILENCE)
    assert not notices.desktop.shown and not notices.told
    notices.arrive(message("ya no estaba", at=2))
    await until(lambda: notices.told)
    assert titles(notices) == ["Ana te mandó un mensaje"]


async def test_reading_it_later_takes_the_notice_away(notices):
    item = message("hola")
    notices.arrive(item)
    await until(lambda: notices.shown)
    await notices.read(item)
    await until(lambda: notices.desktop.notices[0].closed)
    await asyncio.sleep(SILENCE)
    assert not notices.told and notices.hushed == [(ANA, True)] and not notices.groups


async def test_buttons(notices):
    notices.arrive(message("a"), message("b", LUIS))
    await until(lambda: len(notices.shown) == 2)
    for (title, *_), notice in zip(notices.desktop.shown, notices.desktop.notices, strict=True):
        notice.reply.set_result("open" if title.startswith("Ana") else "later")
    await until(lambda: notices.opened)
    await asyncio.sleep(SILENCE)
    assert notices.opened == [ANA] and not notices.told and {c for c, _ in notices.hushed} == {ANA, LUIS}


async def test_a_chat_in_view_and_switched_off_notices(notices):
    notices.view.add(ANA)
    notices.arrive(message("a"))
    assert not notices.groups
    notices.arrive(message("b", LUIS))
    await until(lambda: notices.shown)
    whatsapp.set_notify(True, False)
    await asyncio.sleep(SILENCE)
    assert not notices.told and len(notices.desktop.shown) == 1


def test_pictures_are_known_by_their_content(tmp_path):
    def made(name, *options):
        path = tmp_path / name
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=64x48:d=0.5:r=4", *options, str(path)],
                       check=True, timeout=20)
        return path.read_bytes()
    try:
        jpeg = made("a.jpg", "-frames:v", "1")
    except FileNotFoundError:
        pytest.skip("ffmpeg no instalado")
    assert whatsapp_window.picture(jpeg) == ("image/jpeg", 64, 48, False)
    assert whatsapp_window.picture(made("a.png", "-frames:v", "1")) == ("image/png", 64, 48, False)


def test_hostile_pictures_are_refused():
    def webp(flags, side):
        return b"RIFF\0\0\0\0WEBPVP8X\0\0\0\0" + bytes([flags, 0, 0, 0]) + (side - 1).to_bytes(3, "little") * 2
    assert whatsapp_window.picture(webp(2, 512)) == ("image/webp", 512, 512, True)
    huge = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II", 60000, 60000)
    for bad in (b"", b"<svg/>", b"MZ" * 40, huge, webp(2, 4000), webp(0, 9000), b"\xff\xd8\xff\xe0\0\x10" + b"\0" * 40):
        with pytest.raises(whatsapp.WhatsAppError):
            whatsapp_window.picture(bad)
    assert whatsapp_window._thumbnail("no es base64") == whatsapp_window._thumbnail("PHN2Zy8+") == ""


JPEG = b"\xff\xd8\xff\xc0\0\x11\x08\0\x30\0\x40" + b"\0" * 20


async def test_window(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    whatsapp.Bridge._connected({"id": ME, "name": "Dueño"})
    whatsapp.store("contacts", [contact(ANA, "Ana")])
    files = {"kind": "image", "url": "", "directPath": "/v", "mediaKey": "AQI=", "seconds": 0}
    whatsapp.store("messages", [message("hola", id="T"), message("[foto] playa", id="F", at=1, media=files),
                                message("[video]", id="V", at=2, media=files | {"kind": "video", "seconds": 9})])
    provider = RoutedProvider(FakeProvider(), None)
    provider.configure(Settings(provider="fake"))
    app = create_app(provider)
    windows = next(cell.cell_contents for route in app.routes if route.path == "/v1/whatsapp/chat"
                   for cell in route.endpoint.__closure__).assistant.windows
    tokens, sent, outcome = [], [], ["Enviado a Ana"]

    async def show(token):
        tokens.append(token)
        return "ok"

    async def send(item):
        sent.append((item.chat.jid, item.text))
        return outcome[0]

    async def media(_media):
        return JPEG
    windows.show, windows.bridge.send, windows.bridge.media, windows.bridge.state = show, send, media, "open"
    assert not windows.watching(ANA)
    await windows.start(ANA, "Ana")
    async with AsyncClient(transport=ASGITransport(app), base_url="http://kore") as client:
        async def post(path="chat", token=None, **data):
            return await client.post(f"/v1/whatsapp/{path}", json={"token": token or tokens[0], **data})
        chat = (await post()).json()["chat"]
        assert chat["name"] == "Ana" and [m["text"] for m in chat["messages"]] == ["hola", "[foto] playa", "[video]"]
        assert chat["messages"][2]["seconds"] == 9 and "mediaKey" not in str(chat) and "5215" not in str(chat)
        assert windows.watching(ANA) and not windows.watching(LUIS)
        assert (await post(text="voy")).json()["sent"] is True and sent == [(ANA, "voy")]
        outcome[0] = "No pude confirmar"
        doubt = (await post(text="eh")).json()
        assert doubt["sent"] is False and doubt["reason"] == "No pude confirmar" and len(sent) == 2  # Never repeated.
        file = (await post("media", message="F")).json()["media"]
        saved = tmp_path / "kore/media"
        assert file["width"] == 64 and file["path"].startswith(str(saved)) and file["path"].endswith(".jpg")
        assert [path.stat().st_mode & 0o777 for path in saved.rglob("*.jpg")] == [0o600]
        assert (await post("media", message="F")).json()["media"] == file  # Downloaded once.
        assert (await post("media", message="V")).status_code == 409  # Not a video at all.
        assert (await post("media", message="T")).status_code == 409
        for token in ("falso", tokens[0] + "x"):
            assert (await post(token=token, text="hola")).status_code == 409
        await post(close=True)
        assert not list(saved.iterdir()) and (await post()).status_code == 409
        await windows.start(ANA, "Ana")
        with monkeypatch.context() as patch:
            patch.setattr(whatsapp_window, "EXPIRES", -1)
            assert (await post(token=tokens[1])).status_code == 409
        await windows.start(ANA, "Ana")
        # Temporary database of this test: no account is touched.
        await client.put("/v1/whatsapp", json={"action": "unlink"})
        assert (await post(token=tokens[2], text="hola")).status_code == 409 and len(sent) == 2


async def test_window_needs_a_panel(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    bridge = whatsapp.Bridge(Scheduler(FakeDesktop()))

    async def show(_token):
        return ""
    windows = whatsapp_window.Windows(bridge, show)
    with pytest.raises(whatsapp.WhatsAppError):
        await windows.start(ANA, "Ana")
    assert not windows.open and bridge.scheduler.desktop.shown[0][0] == "No pude abrir el chat"
