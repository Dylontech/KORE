import json
import sqlite3
import sys

import pytest
from httpx import ASGITransport, AsyncClient

from kore import converse, whatsapp, whatsapp_voice
from kore.api import create_app
from kore.config import Settings
from kore.providers import FakeProvider, RoutedProvider
from kore.scheduler import Scheduler
from kore.storage import data_path
from kore.whatsapp_commands import Compose
from tests.backend.test_reminders import FakeDesktop
from tests.backend.test_whatsapp import ANA, GROUP, LUIS, ME, contact, message, until

# Answers in order. Everything it is told goes to the log.
WORKER = """
import json, sys
answers = json.loads(sys.argv[2])
for line in sys.stdin:
    command = json.loads(line)
    action = command["action"]
    with open(sys.argv[1], "a") as log: log.write(line)
    reply = {"event": "done"}
    if action == "check":
        if answers[:1] == ["locked"]: reply = {"event": "locked"}
        elif answers[:1] == ["broken"]: reply = {"event": "error", "text": "Falta Piper."}
        else: reply["dictation"] = answers[:1] != ["mute"]
    elif action == "play": reply["played"] = open(command["path"], "rb").read() == b"OggS"
    elif action in ("choose", "dictate"):
        found = answers.pop(0) if answers else ""
        if found == "hang": sys.stdin.readline()
        reply["answer" if action == "choose" else "text"] = found
    print(json.dumps(reply), flush=True)
"""


class Bridge:
    state = "open"

    def __init__(self):
        self.scheduler, self.sent = Scheduler(FakeDesktop()), []

    async def send(self, message):
        self.sent.append((message.chat.jid, message.text))
        return f"Enviado a {message.chat.name}"

    async def media(self, media):
        if media["seconds"] > 60:
            raise whatsapp.WhatsAppError("Ese archivo es demasiado grande.")
        return b"OggS"


@pytest.fixture
def talk(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(whatsapp_voice.activity, "session", dict)
    monkeypatch.setattr(whatsapp_voice.hyprland, "fullscreen", lambda _session: False)
    monkeypatch.setattr(whatsapp_voice, "PANEL_RETRY", 0.01)
    whatsapp.Bridge._connected({"id": ME, "name": "Dueño"})
    whatsapp.store("contacts", [contact(ANA, "Ana López"), contact(LUIS, "", "Ana López")])
    script, log = tmp_path / "worker.py", tmp_path / "log"
    script.write_text(WORKER)
    log.touch()

    class Talk:
        bridge, answers, held, busy, quiet, windows, answer = Bridge(), [], [], 0, False, [], "ok"

        def __init__(self):
            async def panel(_session, seconds):
                self.held.append(seconds)
                self.busy -= 1
                return "busy" if self.busy >= 0 else self.answer

            async def opened(chat, _name):
                self.windows.append(chat)
            self.voice = whatsapp_voice.Conversations(
                self.bridge, lambda: self.quiet, opened,
                lambda: [sys.executable, str(script), str(log), json.dumps(self.answers)], panel)

        def arrive(self, *items):
            self.voice.add(whatsapp.store("messages", list(items)))

        async def tell(self, *items, answers=()):
            self.answers = list(answers)
            self.arrive(*items)
            await self.end()
            return self.said()

        async def write(self, name="", text="", *answers):
            self.answers = list(answers)
            log.write_text("")
            self.voice.compose(Compose(name, text))
            await self.end()
            return self.said()

        async def end(self):
            await until(lambda: self.voice.task is None)

        def commands(self):
            return [json.loads(line) for line in log.read_text().splitlines()]

        def said(self):
            return [c["text"] for c in self.commands() if c["action"] == "say"]
    Talk.held, Talk.windows = [], []
    return Talk()


def voice_note(seconds=20):
    media = {"url": "", "directPath": "/v/x", "mediaKey": "AQI=", "seconds": seconds}
    return message("[audio]", media=media)


async def test_hear_and_answer(talk):
    said = await talk.tell(message("¿Vienes a cenar?"), answers=["hear", "dictate", "Voy en camino", "send"])
    assert said == ["Ana López te mandó un mensaje. ¿Lo leo, lo abro o nada?", "¿Vienes a cenar?",
                    "¿Quieres responder, abrirlo o nada?",
                    "Dime tu mensaje.", "Para Ana López: «Voy en camino». Di envíalo, repetir o cancelar.", "Enviado."]
    assert talk.bridge.sent == [(ANA, "Voy en camino")]
    assert talk.held[-1] == 0 and all(talk.held[:-1])  # The panel gets its microphone back.


async def test_audio_is_played_only_after_a_yes(talk, tmp_path):
    said = await talk.tell(voice_note(), answers=["no"])
    assert said == ["Ana López te mandó un audio de 20 segundos. ¿Lo reproduzco, lo abro o nada?"]
    await talk.tell(voice_note(), answers=["hear", "no"])
    assert [c["action"] for c in talk.commands()].count("play") == 1
    assert not list((tmp_path / "kore").iterdir())
    assert "demasiado grande" in (await talk.tell(voice_note(90), answers=["hear", "no"]))[-2]


@pytest.mark.parametrize("answers", [
    [], ["", ""], ["no"], ["hear", "no"], ["hear", "", ""], ["hear", "dictate", "Hola", "no"],
    ["hear", "dictate", "Hola", "", ""], ["hear", "dictate", "", "", ""], ["mute"], ["open"], ["hear", "open"],
])
async def test_silence_and_doubt_send_nothing(talk, answers):
    await talk.tell(message("hola"), answers=answers)
    assert not talk.bridge.sent


def test_a_plain_yes_does_not_send():
    assert [word for word, meaning in whatsapp_voice.SEND.items() if meaning == "send"] == ["envíalo"]


async def test_repeat_replaces_the_text(talk):
    await talk.tell(message("hola"), answers=["hear", "dictate", "Mal", "repeat", "Bien", "send"])
    assert talk.bridge.sent == [(ANA, "Bien")]


async def test_a_stranger_cannot_pass_for_a_contact(talk):
    said = await talk.tell(message("hola", LUIS, name="Ana López"), answers=["no"])
    assert said[0].startswith("Alguien que no tienes guardado y se hace llamar Ana López")


async def test_several_people_take_turns_and_deleted_messages_are_not_read(talk):
    talk.busy = 3
    talk.answers = ["no", "no"]
    gone = message("secreto")
    talk.arrive(message("uno"), gone, message("dos"))
    talk.arrive(message("hola", LUIS))
    whatsapp.store("removed", [{"id": gone["id"], "chat": ANA}])
    await talk.end()
    assert [text.split("te mandó")[1].split(".")[0] for text in talk.said()] == [" 2 mensajes", " un mensaje"]


async def test_opening_instead_of_listening(talk):
    await talk.tell(message("uno"), message("dos"), answers=["open"])
    assert talk.windows == [ANA] and talk.said() == ["Ana López te mandó 2 mensajes. ¿Los leo, los abro o nada?"]
    await talk.tell(message("foto"), answers=["hear", "open"])
    assert talk.windows == [ANA, ANA]


async def test_without_a_panel_it_does_not_offer_a_window(talk):
    talk.answer = ""
    said = await talk.tell(message("hola"), answers=["hear", "no"])
    assert said[0].endswith("¿Quieres oírlo?") and said[2] == "¿Quieres responder?" and not talk.windows
    assert all("abrir" not in c["words"] for c in talk.commands() if c["action"] == "choose")


@pytest.mark.parametrize("unasked", [True, False])
async def test_a_chat_attended_elsewhere_gives_way_to_the_next(talk, unasked):
    talk.answers = ["hang"]
    talk.arrive(message("hola"), message("hey", LUIS))
    await until(lambda: any(c["action"] == "choose" for c in talk.commands()))
    talk.answers = ["no"]
    talk.voice.drop(ANA, unasked)
    await until(lambda: len(talk.said()) == 2 and talk.voice.task is None)
    assert "se hace llamar" not in talk.said()[0] and "un mensaje" in talk.said()[1]


async def test_silencing_ends_it_at_once(talk):
    talk.answers = ["hang"]
    talk.arrive(message("hola"))
    await until(lambda: any(c["action"] == "choose" for c in talk.commands()))
    talk.voice.stop()
    await talk.end()
    assert talk.held[-1] == 0 and not talk.bridge.sent and talk.voice.process is None


async def test_it_stays_quiet_when_it_would_disturb(talk, monkeypatch):
    talk.quiet = True
    assert await talk.tell(message("a")) == []
    talk.quiet = False
    monkeypatch.setattr(whatsapp_voice.hyprland, "fullscreen", lambda _session: True)
    assert await talk.tell(message("b")) == []
    monkeypatch.setattr(whatsapp_voice.hyprland, "fullscreen", lambda _session: False)
    assert await talk.tell(message("c"), answers=["locked"]) == [] and talk.voice.failure == ""
    assert await talk.tell(message("d"), answers=["broken"]) == [] and talk.voice.failure == "Falta Piper."


async def test_writing_confirms_the_name_and_takes_the_text(talk):
    assert await talk.write("Ana López", "", "1", "Voy en camino", "send") == [
        "¿Le escribo a Ana López? Di sí, cambiar o cancelar.", "Dime tu mensaje.",
        "Para Ana López: «Voy en camino». Di envíalo, repetir o cancelar.", "Enviado."]
    assert talk.bridge.sent == [(ANA, "Voy en camino")] and talk.held[-1] == 0


async def test_writing_with_the_text_already_said(talk):
    said = await talk.write("Ana López", "Ya voy", "1", "repeat", "Ya casi", "send")
    assert said[1].startswith("Para Ana López: «Ya voy»") and said[2] == "Dime tu mensaje."
    assert talk.bridge.sent == [(ANA, "Ya casi")]


@pytest.mark.parametrize("answers", [
    [], ["", ""], ["no"], ["other", ""], ["other", "Cancelar."], ["1"], ["1", "Hola"], ["1", "Hola", "", ""],
    ["1", "Hola", "no"], ["mute"], ["locked"], ["broken"],
])
async def test_writing_sends_nothing_without_the_last_word(talk, answers):
    await talk.write("Ana López", "", *answers)
    assert not talk.bridge.sent
    # The user is told, aloud or on screen.
    assert "envié" in (talk.said() or [""])[-1] or talk.bridge.scheduler.desktop.shown[-1][0] == "No envié tu WhatsApp"


async def test_writing_to_one_of_several(talk):
    whatsapp.store("contacts", [contact("5215550004444@s.whatsapp.net", "Ana López"), contact("8@lid", "Ana Ruiz")])
    said = await talk.write("ana", "Hola", "2", "send")
    assert said[0].startswith("Encontré 4. Primero, ") and "número terminado en 2 2 2 2" in said[0]
    assert "se hace llamar Ana López" in said[0] and len(talk.bridge.sent) == 1
    words = next(c["words"] for c in talk.commands() if c["action"] == "choose")
    assert "cuarto" in words and "quinto" not in words and "sí" not in words


async def test_a_badly_transcribed_name(talk):
    whatsapp.store("chats", [{"id": GROUP, "name": "Familia"}])
    said = await talk.write("Anna Lopes", "Hola", "1", "send")
    assert said[0].startswith("¿Le escribo a Ana López?") and talk.bridge.sent == [(ANA, "Hola")]
    said = await talk.write("", "", "Zutano", "A Ana Lopez.", "other", "grupo familia", "1", "Hey", "send")
    assert [said[i] for i in (0, 1, 3, 4)] == [
        "¿A quién le escribo?", "No encontré a Zutano. Dime el nombre otra vez.", "Dime el nombre.",
        "¿Le escribo al grupo Familia? Di sí, cambiar o cancelar."]
    assert talk.bridge.sent[1:] == [(GROUP, "Hey")]
    assert "tu propio chat" in (await talk.write("mí"))[0]
    assert (await talk.write("Zutano", "", "Fulano", "Mengano", "Perengano"))[-1] == "No envié nada."


async def test_writing_goes_first_and_works_when_notices_are_quiet(talk):
    talk.quiet = True
    talk.busy = 2
    talk.answers = ["no"]
    talk.arrive(message("hola"))
    assert (await talk.write("Ana López", "", "no"))[-1] == "No envié nada." and len(talk.said()) == 2
    talk.quiet = False
    talk.answers = ["no", "no"]
    talk.arrive(message("hola"))
    talk.voice.compose(Compose("Ana López"))
    await talk.end()
    assert ["Le escribo" in text or "te mandó" in text for text in talk.said()[2:]] == [True, False, True]


async def test_unlinking_ends_the_writing(talk):
    talk.answers = ["hang"]
    talk.voice.compose(Compose("Ana López"))
    await until(lambda: any(c["action"] == "choose" for c in talk.commands()))
    talk.voice.drop(ANA, False)  # Attending the chat elsewhere does not interrupt it.
    assert not talk.voice.task.cancelling()
    talk.voice.stop()
    await talk.end()
    assert not talk.bridge.sent and not talk.bridge.scheduler.desktop.shown and talk.voice.request is None


async def test_the_outcome_is_shown_when_it_cannot_be_said(talk):
    say = talk.voice._say

    async def broken(text, *args):
        if text == "Enviado.":
            raise whatsapp_voice.Ended("La voz se detuvo.")
        await say(text, *args)
    talk.voice._say = broken
    await talk.write("Ana López", "Hola", "1", "send")
    assert [notice[:2] for notice in talk.bridge.scheduler.desktop.shown] == [("WhatsApp", "Enviado.")]


def test_only_certain_answers_count():
    def heard(text, conf=1.0):
        return {"text": text, "result": [{"word": w, "conf": conf} for w in text.split()]}
    assert converse._meaning(heard("sí"), whatsapp_voice.HEAR) == "hear"
    assert converse._meaning(heard("ábrelo"), whatsapp_voice.REPLY) == "open"
    assert converse._meaning(heard("envíalo", 0.8), whatsapp_voice.SEND) == ""
    for doubtful in (heard("sí", 0.7), heard("sí no"), heard("[unk] sí"), {"text": "sí"}, {}):
        assert converse._meaning(doubtful, whatsapp_voice.HEAR) == ""


async def test_older_database_and_setting():
    path = data_path("whatsapp.sqlite3")
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as db:
        db.executescript(f"""
            CREATE TABLE account (id INTEGER PRIMARY KEY, jid TEXT NOT NULL, name TEXT NOT NULL, notify INTEGER NOT NULL);
            INSERT INTO account VALUES (1, '{ME}', 'Dueño', 1);
            CREATE TABLE messages (chat TEXT NOT NULL, id TEXT NOT NULL, sender TEXT NOT NULL, mine INTEGER NOT NULL,
                                   time INTEGER NOT NULL, text TEXT NOT NULL, PRIMARY KEY (chat, id));
            INSERT INTO messages VALUES ('{ANA}', 'V', '{ANA}', 0, 1, 'viejo');""")
    assert whatsapp.account()["voice"] == 0 and whatsapp.stored(ANA, ["V"]) == [{"text": "viejo", "media": None}]
    provider = RoutedProvider(FakeProvider(), None)
    provider.configure(Settings(provider="fake"))
    async with AsyncClient(transport=ASGITransport(create_app(provider)), base_url="http://kore") as client:
        async def put(**data):
            return (await client.put("/v1/whatsapp", json=data)).json()["whatsapp"]["voice"]
        assert await put(action="notify", notify=True, voice=True)
        assert await put(action="notify", notify=True)  # An older panel does not turn it off.
        assert await put(action="hush")
        assert not await put(action="notify", notify=True, voice=False)
