import httpx
import pytest

from kore.api import create_app
from kore.config import Settings, ToolSources, save_tool_sources
from kore.contracts import ChatEntry, ChatsRequest
from kore.providers import ADVANCED_PROMPT, FEELING_PROMPT, ProviderError, RoutedProvider
from tests.backend.test_tools import Server, _client, asks, says


@pytest.mark.parametrize("content, text, emotion", [
    ("[emoción: alegría]\n¡Listo!", "¡Listo!", "happy"),
    ("[Emocion:Sorpresa] ¿En serio?", "¿En serio?", "surprised"),
    ("**[emoción: pena]** Lo siento.", "Lo siento.", "sad"),
    ("<think>a ver</think>\n\n[emoción: duda.]\n\nNo sé.", "No sé.", "doubtful"),
    ("[emoción: neutral] Hola", "Hola", "neutral"),
    ("[emoción: furia] Hola", "Hola", "neutral"),  # Unknown, but never shown.
    ("Hola", "Hola", "neutral"),
    ("Escribe [emoción: alegría] al inicio", "Escribe [emoción: alegría] al inicio", "neutral"),
    ("[emoción: alegría]\n    código", "    código", "happy"),
])
@pytest.mark.parametrize("name", ["gpt", "gemini"])
async def test_the_mark_becomes_an_emotion(monkeypatch, name, content, text, emotion):
    server = Server(monkeypatch, name)
    server.queue = [{"parts": [{"text": content}]} if name == "gemini" else says(content)]
    reply = await server.store.chat("panel-1", "r", "Hola")
    assert reply == (text, emotion, name)


async def test_a_mark_without_text_is_not_an_answer(monkeypatch):
    server = Server(monkeypatch)
    server.queue = [says("[emoción: alegría]")]
    with pytest.raises(ProviderError):
        await server.say("Hola")


async def test_it_reaches_the_panel_and_never_the_history(monkeypatch):
    server = Server(monkeypatch)
    server.queue = [says("[emoción: alegría] ¡Hola!")]
    app = create_app(RoutedProvider(server.api, server.api, Settings(provider="gpt")))
    async with _client(transport=httpx.ASGITransport(app=app), base_url="http://kore") as panel:
        body = (await panel.post("/v1/chat", json={"session_id": "p", "request_id": "r", "message": "Hola"})).json()
    assert (body["reply"], body["emotion"]) == ("¡Hola!", "happy")
    server.queue = [says("[emoción: pena] Adiós.")]
    await server.say("Me voy")
    chat = server.store.manage_chats(ChatsRequest(action="create", title="T", source_id="panel-1", entries=[
        ChatEntry(turn_id="t1", question="Me voy", answer="Adiós.")]))
    assert chat["entries"][0]["answer"] == "Adiós."
    await server.say("¿Sigues?", chat["chat_id"])
    assert "[emoción: pena]" not in str(server.requests[-1]["messages"][1:])


@pytest.mark.parametrize("sources", [ToolSources(routines=True), ToolSources(actions=True)])
async def test_also_after_using_tools(monkeypatch, sources):
    save_tool_sources(sources)
    server = Server(monkeypatch)
    server.queue = [asks("consultar_rutinas"), says("[emoción: sorpresa] No hay.")]
    assert (await server.store.chat("panel-1", "r", "Hola"))[:2] == ("No hay.", "surprised")
    assert FEELING_PROMPT in server.requests[0]["messages"][0]["content"]


def test_the_api_that_proposes_operations_is_not_asked_for_a_mark():
    assert FEELING_PROMPT not in ADVANCED_PROMPT
