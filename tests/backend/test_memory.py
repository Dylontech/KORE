import pytest
from httpx import ASGITransport, AsyncClient

from kore import history, memory, whatsapp
from kore.api import create_app
from kore.config import Settings, load_memory_sharing, save_memory_sharing
from kore.contracts import ChatEntry, ChatsRequest
from kore.core import Approval, ConversationStore
from kore.providers import (
    SYSTEM_PROMPT,
    ExternalProvider,
    FakeProvider,
    ProviderError,
    RoutedProvider,
)
from kore.storage import data_path
from kore.whatsapp_commands import Compose
from tests.backend.test_whatsapp import ANA, LUIS, ME, contact

ROSA = "9@s.whatsapp.net"


class Api(ExternalProvider):
    def __init__(self, name="gpt"):
        super().__init__(f"https://{name}.example.com/v1", "modelo", "clave", name)
        self.calls, self.during = [], None

    async def complete(self, turns, *, prompt=SYSTEM_PROMPT):
        self.calls.append((turns, prompt))
        if self.during:
            self.during()
        return f"idea {len(self.calls)}", "neutral"

    def sent(self, text):
        return text in str(self.calls[-1])


class Talk:
    def __init__(self):
        self.api, self.advanced = Api(), Api("grok")
        self.store = ConversationStore(RoutedProvider(self.api, self.advanced))
        self.turns = 0

    async def __call__(self, text, session="panel-1", **kwargs):
        self.turns += 1
        result = await self.store.chat(session, f"t{self.turns}", text, **kwargs)
        return result if isinstance(result, Approval) else result[0]


@pytest.fixture
def say():
    return Talk()


@pytest.mark.parametrize("message, action, text", [
    ("Recuerda que Ana es mi hermana", "add", "Ana es mi hermana"),
    ("Oye Kore, recuerda que soy alérgico a las nueces.", "add", "soy alérgico a las nueces."),
    ("quiero que recuerdes que Ana vive en León", "add", "Ana vive en León"),
    ("guarda en tu memoria: el wifi está en la sala", "add", "el wifi está en la sala"),
    ("¿Qué recuerdas?", "list", ""),
    ("muéstrame mis recuerdos", "list", ""),
    ("¿qué sabes de mí?", "list", ""),
    ("¿Qué recuerdas de Ana?", "maybe", "Ana"),
    ("recuerdos del proyecto Faro", "project", "Faro"),
    ("olvida que Ana es mi hermana", "delete_text", "Ana es mi hermana"),
    ("borra los recuerdos del proyecto Faro", "delete_project", "Faro"),
    ("borra todos mis recuerdos", "delete_all", ""),
    ("¿Quién es mi hermana?", "who", "hermana"),
])
def test_orders(message, action, text):
    order = memory.parse(message)
    assert (order.action, order.text) == (action, text)


def test_orders_with_a_number_or_a_project():
    assert memory.parse("Corrige el recuerdo 2: Ana es mi prima") == memory.Order("edit", "Ana es mi prima", 2)
    assert memory.parse("corrige el recuerdo dos") == memory.Order("edit", number=2)
    assert memory.parse("Olvida el recuerdo dos.") == memory.Order("delete", number=2)
    assert memory.parse("recuerda en el proyecto Faro que usa SQLite") == memory.Order("add", "usa SQLite", project="Faro")


@pytest.mark.parametrize("message", [
    "¿Recuerdas que te hablé de Ana?", "Recuérdame que Ana es mi hermana", "recuérdame mañana a las 5 llamar",
    "olvida rutina trabajo", "borra el recordatorio 2", "borra el proyecto Faro", "olvídalo", "hola",
    "borra notas.txt", "¿quién es Ana?", "cambia el volumen a 20",
])
def test_everything_else_is_not_for_the_memory(message):
    assert memory.parse(message) is None


@pytest.mark.parametrize("text, subject, relation", [
    ("Ana es mi hermana", "Ana", "hermana"), ("Mi hermana es Ana Ruiz", "Ana Ruiz", "hermana"),
    ("mi hermana mayor se llama ana y vive lejos", "ana", "hermana mayor"),
    ("Ana es mi hermana y vive en León", "Ana", "hermana"),
    ("Mi hermana es alta", "", ""), ("Ana ya no es mi jefa", "", ""), ("Vivo en León", "", ""),
])
def test_relations(text, subject, relation):
    saved, _, _ = memory.add(text)
    assert (saved.subject, saved.relation) == (subject, relation)


def test_projects_keep_one_spelling_and_may_have_several_words():
    assert memory.add("El proyecto Faro usa SQLite")[0].project == "Faro"
    assert memory.add("faro pertenece al equipo Azul")[0].project == "Faro"
    assert memory.add("compila lento", "Casa Verde")[0].project == "Casa Verde"
    assert memory.add("en el proyecto casa verde usamos Go")[0].project == "Casa Verde"
    assert memory.add("El proyecto es aburrido")[0].project == ""
    assert len(memory.of_project("casa verde")) == 2


def test_storage_is_private_and_numbers_are_never_reused():
    first = memory.add("Ana es mi hermana")[0]
    assert data_path("memory.sqlite3").stat().st_mode & 0o777 == 0o600
    assert memory.add("ana es mi hermana.")[1] is False
    memory.delete(first.id)
    assert memory.add("Ana es mi hermana")[0].id > first.id
    with pytest.raises(memory.MemoryStoreError):
        memory.edit(first.id, "otra cosa")


@pytest.mark.parametrize("text", [
    "mi contraseña del correo es perro", "el pin de la tarjeta es 1234", "la tarjeta es 4111 1111 1111 1111", "x" * 501, "..."])
def test_secrets_and_bad_texts_are_refused(text):
    with pytest.raises(memory.MemoryStoreError):
        memory.add(text)
    assert not memory.items()


def test_related_follows_relations_and_keeps_projects_apart():
    memory.add("Faro usa SQLite", "Faro")
    memory.add("Faro pertenece al equipo Azul", "Faro")
    memory.add("Luna usa una base Postgres", "Luna")
    memory.add("Ana es mi hermana")
    memory.add("Ana es alérgica a las nueces")
    assert {m.text for m in memory.related("¿Qué base de datos usa el proyecto Faro?")} == {
        "Faro usa SQLite", "Faro pertenece al equipo Azul"}
    assert "Faro usa SQLite" in {m.text for m in memory.related("¿Qué usa el equipo Azul?")}
    assert {m.text for m in memory.related("¿Qué le cocino a mi hermana?")} == {
        "Ana es mi hermana", "Ana es alérgica a las nueces"}
    assert memory.related("¿Qué hora es?") == []


def test_related_is_bounded():
    for number in range(20):
        memory.add(f"Ana dato {number} " + "x" * 300)
    assert 0 < len(memory.related("Ana")) <= memory.MAX_RELATED
    assert sum(len(m.text) for m in memory.related("Ana")) <= memory.MAX_SHARED


async def test_save_list_correct_and_forget(say):
    assert "Lo recordaré:\n1. Ana es mi hermana" in await say("recuerda que Ana es mi hermana")
    assert "Ya lo recordaba" in await say("recuerda que Ana es mi hermana")
    assert "También recuerdo:\n1. Ana" in await say("recuerda que Rosa es mi hermana")
    assert "Ana y Rosa" in await say("¿quién es mi hermana?")
    assert "1. Ana es mi prima" in await say("corrige el recuerdo 1: Ana es mi prima")
    assert "Rosa" not in await say("¿qué recuerdas de Ana?")
    assert "Olvidé «Ana es mi prima»" in await say("olvida que Ana es mi prima")
    assert "recuérdame" in await say("recuerda que mañana a las 5 tengo cita")
    assert not say.api.calls


async def test_questions_without_a_memory_go_to_the_chat(say):
    await say("recuerda que Python me gusta")
    for number, message in enumerate(("¿qué sabes de Python?", "¿quién es mi jefe?", "olvida que te dije eso"), 1):
        await say(message)
        assert len(say.api.calls) == number


async def test_erasing_many_is_confirmed_in_writing(say):
    memory.add("usa SQLite", "Faro")
    memory.add("Vivo en León")
    assert "ventana Memoria" in await say("borra todos mis recuerdos", voice=True)
    await say("sí")
    assert len(memory.items()) == 2
    await say("borra todos mis recuerdos")
    assert "no borré" in await say("no")
    await say("borra todos mis recuerdos")
    await say("sí", voice=True)  # Somebody else may be speaking.
    assert len(memory.items()) == 2
    assert "Faro" in await say("borra los recuerdos del proyecto Faro")
    assert "Borré 1 recuerdo." in await say("sí")
    assert [m.text for m in memory.items()] == ["Vivo en León"]


async def test_only_related_memories_reach_the_chat_api(say):
    memory.add("Ana es mi hermana")
    memory.add("Vivo en León")
    await say("¿Qué le regalo a mi hermana?")
    assert say.api.sent("Ana es mi hermana") and not say.api.sent("León")
    assert say.store.memories("panel-1", "t1") == [1] and say.store.private("panel-1", "t1")
    await say("¿Cuánto es dos más dos?", "panel-2")
    assert say.api.calls[-1][1] == SYSTEM_PROMPT and not say.store.private("panel-2", "t2")
    save_memory_sharing(False)
    await say("¿Y otra cosa para mi hermana?")
    # Neither the memory nor the answer that used it.
    assert not say.api.sent("Ana es mi") and not say.api.sent("idea 1")


async def test_the_advanced_api_never_receives_memories(say):
    memory.add("Ana es mi hermana")
    await say("/api analiza qué le regalo a mi hermana")
    assert len(say.advanced.calls) == 1 and not say.advanced.sent("Ana es mi hermana")


async def test_a_damaged_setting_or_store_sends_nothing(say, monkeypatch):
    memory.add("Ana es mi hermana")
    save_memory_sharing(True)
    data_path("memory.sqlite3").write_bytes(b"roto" * 500)
    assert "idea" in await say("¿Qué le regalo a mi hermana?")
    assert say.api.calls[-1][1] == SYSTEM_PROMPT
    from kore.config import config_path
    config_path().with_name("memory.toml").write_text("share = quizá")
    assert load_memory_sharing() is False


@pytest.mark.parametrize("change", [
    lambda: memory.delete(1), lambda: memory.edit(1, "Ana es mi prima"), memory.delete_many])
async def test_answers_that_used_a_changed_memory_are_not_context_again(say, change):
    memory.add("Ana es mi hermana")
    await say("¿Qué le regalo a mi hermana?")
    await say("¿Y algo más barato?")  # Uses it through the previous answer.
    assert say.api.sent("idea 1")
    change()
    await say("¿Cómo sigo?")
    assert not say.api.sent("idea ") and not say.api.sent("hermana")


async def test_a_memory_deleted_while_the_api_answers(say):
    memory.add("Ana es mi hermana")
    say.api.during = lambda: memory.delete_many()
    await say("¿Qué le regalo a mi hermana?")
    say.api.during = None
    await say("¿Cómo sigo?")
    assert not say.api.sent("idea ") and not say.api.sent("hermana")


async def test_saved_chats_forget_too_but_keep_their_text(say):
    memory.add("Ana es mi hermana")
    await say("¿Qué le regalo a mi hermana?")
    chat = say.store.manage_chats(ChatsRequest(action="create", title="Regalos", source_id="panel-1", entries=[
        ChatEntry(turn_id="t1", question="¿Qué le regalo a mi hermana?", answer="idea 1")]))["chat_id"]
    await say("¿Y algo más barato?", chat)
    assert say.api.sent("idea 1")
    say.store.sessions.clear()  # As after a restart.
    await say("¿Cuál prefieres?", chat)
    assert say.api.sent("idea 2")
    memory.delete(1)
    say.store.sessions.clear()
    await say("¿Cómo sigo?", chat)
    assert not say.api.sent("idea ") and not say.api.sent("hermana")
    assert len(history.open_chat(chat)["entries"]) == 4
    history.delete(chat)
    assert not history.used(chat)


@pytest.fixture
def people(say):
    whatsapp.Bridge._connected({"id": ME, "name": "Dueño"})
    whatsapp.store("contacts", [contact(ANA, "Ana"), contact(LUIS, "Luis Pérez"), contact(ROSA, "Rosa")])
    say.store.assistant.whatsapp.state = "open"
    memory.add("Ana es mi hermana")
    return say


@pytest.mark.parametrize("order", [
    "manda mensaje a mi hermana que ya llegué", "Manda mensaje a mi hermana. Ya llegué",
    "manda un mensaje a mi hermana Ana que ya llegué", "manda un whatsapp a mi hermana: ya llegué"])
async def test_whatsapp_to_a_relation(people, order):
    asked = await people(order)
    assert isinstance(asked, Approval) and asked.local_action.chat.jid == ANA
    assert asked.local_action.text.lower() == "ya llegué" and "Ana" in asked.describe()[0]


async def test_a_contact_with_that_name_comes_first(people):
    whatsapp.store("contacts", [contact(ROSA, "Mi hermana")])
    assert (await people("manda mensaje a mi hermana que hola")).local_action.chat.jid == ROSA


async def test_several_people_are_asked(people):
    memory.add("Rosa es mi hermana")
    reply = await people("manda mensaje a mi hermana que hola")
    assert "1. " in reply and "Ana" in reply and "Rosa" in reply
    memory.delete(2)
    whatsapp.store("contacts", [contact(ROSA, "Mi hermana Rosa")])
    assert "¿A cuál" in await people("manda mensaje a mi hermana: hola")


async def test_an_unknown_relation_sends_nothing(people):
    with pytest.raises(ProviderError, match="recuerda que Ana es mi prima"):
        await people("manda un whatsapp a mi prima: hola")


async def test_dictated_relation_is_still_confirmed_aloud(people, monkeypatch):
    asked = []
    monkeypatch.setattr(people.store.assistant.voice, "available", lambda: True)
    monkeypatch.setattr(people.store.assistant.voice, "compose", asked.append)
    await people("Manda mensaje a mi hermana que ya llegué", voice=True)
    assert asked == [Compose("mi hermana", "ya llegué")]
    assert [chat.jid for chat in whatsapp.candidates("mi hermana")] == [ANA]


async def test_api():
    transport = ASGITransport(app=create_app(RoutedProvider(FakeProvider(), None, Settings())))
    async with AsyncClient(transport=transport, base_url="http://kore") as client:
        async def call(status=200, **payload):
            response = await client.post("/v1/memories", json=payload)
            assert response.status_code == status, response.text
            return response.json()
        assert (await call(action="list"))["memories"] == []
        saved = (await call(action="add", text="usa SQLite", project="Faro"))["memories"][0]
        assert saved["project"] == "Faro" and saved["source"] == "panel"
        edited = (await call(action="edit", id=saved["id"], text="usa Go", project=""))["memories"][0]
        assert (edited["text"], edited["project"], edited["id"]) == ("Usa Go", "", saved["id"])
        assert (await call(action="share", share=False))["share"] is False
        assert (await call(409, action="delete", id=99))["error"]["code"] == "memory_error"
        await call(422, action="delete")
        await call(422, action="delete_project")
        assert (await call(action="delete_all"))["memories"] == []
