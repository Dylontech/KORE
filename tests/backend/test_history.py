import pytest
from httpx import ASGITransport, AsyncClient

from kore import history
from kore.api import create_app
from kore.contracts import ChatsRequest
from kore.core import Approval, ConversationStore
from kore.providers import ExternalProvider, FakeProvider, ProviderError, RoutedProvider


@pytest.fixture(autouse=True)
def private_history(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))


class Recorder(FakeProvider):
    def __init__(self):
        self.seen = []

    async def complete(self, turns):
        self.seen.append([turn["content"] for turn in turns])
        return await super().complete(turns)


def client(provider):
    return AsyncClient(transport=ASGITransport(app=create_app(provider)), base_url="http://test")


async def test_temporary_chat_does_not_create_or_modify_history(tmp_path):
    async with client(FakeProvider()) as api:
        request = {"session_id": "panel-temp", "request_id": "first", "message": "privado"}
        assert (await api.post("/v1/chat", json=request)).is_success
        assert (await api.post("/v1/chats", json={"action": "list"})).json()["chats"] == []
        assert (await api.post("/v1/clear", json={"session_id": "panel-temp"})).is_success
        assert not list(tmp_path.iterdir())
        assert (await api.post("/v1/chats", json={"action": "create", "title": "   "})).status_code == 422
        empty_save = {"action": "create", "title": "Temporal", "source_id": "panel-temp", "entries": []}
        assert (await api.post("/v1/chats", json=empty_save)).status_code == 422
        assert not list(tmp_path.iterdir())
        assert (await api.post("/v1/chats", json={"action": "create", "title": "Otro"})).is_success
        path = tmp_path / "kore/chats.sqlite3"
        assert path.stat().st_mode & 0o777 == 0o600
        assert path.parent.stat().st_mode & 0o777 == 0o700
        original = path.read_bytes()
        assert (await api.post("/v1/chat", json=request)).is_success
        assert path.read_bytes() == original


async def test_save_switch_restart_and_delete_are_isolated():
    async with client(FakeProvider()) as api:
        temp = {"session_id": "panel-temp", "request_id": "first", "message": "ideas"}
        reply = (await api.post("/v1/chat", json=temp)).json()["reply"]
        payload = {"action": "create", "title": "  Ideas  ", "source_id": "panel-temp", "entries": [
            {"turn_id": "first", "question": "ideas", "answer": reply, "edited": True}
        ]}
        first = (await api.post("/v1/chats", json=payload)).json()
        assert first["title"] == "Ideas" and first["entries"] == payload["entries"]
        second = (await api.post("/v1/chats", json={"action": "create", "title": "Otro"})).json()
        assert second["chat_id"] != first["chat_id"] and not second["entries"]
        assert history.list_chats() == [
            {"title": "Otro", "chat_id": second["chat_id"], "message_count": 0},
            {"title": "Ideas", "chat_id": first["chat_id"], "message_count": 2},
        ]
        other = {"session_id": second["chat_id"], "request_id": "first", "message": "otro"}
        assert (await api.post("/v1/chat", json=other)).is_success

    provider = Recorder()
    async with client(provider) as api:
        listing = (await api.post("/v1/chats", json={"action": "list"})).json()
        assert [item["title"] for item in listing["chats"]] == ["Otro", "Ideas"]
        opened = {"action": "open", "chat_id": first["chat_id"]}
        assert (await api.post("/v1/chats", json=opened)).json()["entries"] == first["entries"]
        message = {"session_id": first["chat_id"], "request_id": "next", "message": "sigue"}
        for _ in range(2):
            assert (await api.post("/v1/chat", json=message)).is_success
        assert provider.seen == [["ideas", reply, "sigue"]]
        assert len((await api.post("/v1/chats", json=opened)).json()["entries"]) == 2
        assert history.list_chats()[0]["message_count"] == 4
        assert (await api.post("/v1/clear", json={"session_id": first["chat_id"]})).is_success
        assert not (await api.post("/v1/chats", json=opened)).json()["entries"]
        assert history.list_chats()[0]["message_count"] == 0
        assert (await api.post("/v1/chats", json={**opened, "action": "delete"})).is_success
        assert (await api.post("/v1/chats", json=opened)).status_code == 404
        assert (await api.post("/v1/chat", json=message)).status_code == 404
        assert history.open_chat(second["chat_id"])["entries"][0]["question"] == "otro"


async def test_saved_edit_can_rewind_beyond_context_window():
    provider = Recorder()
    store = ConversationStore(provider)
    chat_id = store.manage_chats(ChatsRequest(action="create", title="Prueba"))["chat_id"]
    for i in range(14):
        await store.chat(chat_id, str(i), str(i))
    await store.chat(chat_id, "edit", "nuevo", resume_after="0")
    assert provider.seen[-1] == ["0", "Prueba local: 0", "nuevo"]
    entries = history.open_chat(chat_id)["entries"]
    assert [entry["question"] for entry in entries] == ["0", "nuevo"]
    assert entries[-1]["edited"]


async def test_failed_edit_keeps_saved_history_until_retry_succeeds(monkeypatch):
    provider = Recorder()
    store = ConversationStore(provider)
    chat_id = store.manage_chats(ChatsRequest(action="create", title="Prueba"))["chat_id"]
    await store.chat(chat_id, "first", "original")
    await store.chat(chat_id, "second", "continuación")
    original = history.open_chat(chat_id)

    async def timeout(turns):
        raise TimeoutError

    with monkeypatch.context() as patch:
        patch.setattr(provider, "complete", timeout)
        with pytest.raises(ProviderError, match="tiempo"):
            await store.chat(chat_id, "edit", "corregido", resume_after="")
    assert store.manage_chats(ChatsRequest(action="open", chat_id=chat_id)) == original
    assert list(store.sessions[chat_id].results) == ["first", "second"]
    await store.chat(chat_id, "edit", "corregido", resume_after="")
    assert provider.seen[-1] == ["corregido"]
    assert [r["question"] for r in history.open_chat(chat_id)["entries"]] == ["corregido"]


async def test_saved_history_is_not_forwarded_to_a_different_destination():
    source = Recorder()
    source.url = "https://original.invalid"
    store = ConversationStore(source)
    chat_id = store.manage_chats(ChatsRequest(action="create", title="Privado"))["chat_id"]
    await store.chat(chat_id, "original", "privado")
    target = Recorder()
    target.url = "https://other.invalid"
    await ConversationStore(target).chat(chat_id, "other", "nuevo")
    assert target.seen == [["nuevo"]]
    assert len(history.open_chat(chat_id)["entries"]) == 2


async def test_permissions_are_never_restored_or_sent_as_context():
    provider = Recorder()
    store = ConversationStore(RoutedProvider(provider, ExternalProvider("https://test.invalid", "m", None)))
    chat_id = store.manage_chats(ChatsRequest(action="create", title="Tareas"))["chat_id"]
    request = (chat_id, "one", "Crea un archivo ejemplo.txt")
    approval = await store.chat(*request)
    assert isinstance(approval, Approval)
    assert not store.manage_chats(ChatsRequest(action="open", chat_id=chat_id))["entries"]
    with pytest.raises(ProviderError, match="Autorización"):
        await store.chat(*request, decision="send", approval_id=approval.token)
    approval = await store.chat(*request)
    await store.chat(*request, decision="cancel", approval_id=approval.token)
    await ConversationStore(provider).chat(chat_id, "two", "hola")
    assert provider.seen == [["hola"]]
    assert approval.token not in str(history.open_chat(chat_id))


async def test_hiding_discards_temp_and_revokes_pending_permission_but_keeps_saved_chat():
    provider = RoutedProvider(FakeProvider(), ExternalProvider("https://test.invalid", "m", None))
    store = ConversationStore(provider)
    chat_id = store.manage_chats(ChatsRequest(action="create", title="Tareas"))["chat_id"]
    await store.chat("panel-temp", "one", "temporal")
    await store.chat(chat_id, "one", "guardado")
    request = (chat_id, "two", "Crea un archivo ejemplo.txt")
    pending = await store.chat(*request)
    store.manage_chats(ChatsRequest(action="dismiss", chat_id=chat_id, source_id="panel-temp"))
    assert "panel-temp" not in store.sessions
    with pytest.raises(ProviderError, match="Autorización"):
        await store.chat(*request, decision="send", approval_id=pending.token)
    assert [row["question"] for row in history.open_chat(chat_id)["entries"]] == ["guardado"]
