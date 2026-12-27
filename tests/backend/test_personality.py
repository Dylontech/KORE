import pytest
from httpx import ASGITransport, AsyncClient

from kore import mail, memory, personality, web, whatsapp_commands
from kore.api import create_app
from kore.config import Settings, config_path
from kore.core import Approval
from kore.personality import IDENTITY, Personality
from kore.providers import (
    ADVANCED_PROMPT,
    SYSTEM_PROMPT,
    FakeProvider,
    ProviderError,
    RoutedProvider,
)
from tests.backend.test_memory import Talk


@pytest.fixture
def say():
    return Talk()


@pytest.mark.parametrize("message, changes", [
    ("Sé más breve", {"length": "short"}), ("oye kore, sé breve, por favor", {"length": "short"}),
    ("Quiero que respondas de forma más detallada", {"length": "long"}), ("responde con más detalle", {"length": "long"}),
    ("dame respuestas más cortas", {"length": "short"}), ("sé menos breve", {"length": "normal"}),
    ("quiero respuestas normales", {"length": "normal"}),
    ("háblame de usted", {"tone": "formal"}), ("tutéame", {"tone": "friendly"}), ("sé menos formal", {"tone": "friendly"}),
    ("ve al grano", {"tone": "direct"}), ("sé más directa y divertida", {"tone": "direct", "humor": "playful"}),
    ("no hagas bromas", {"humor": "none"}), ("haz más bromas", {"humor": "playful"}),
    ("Llámame Ana", {"name": "Ana"}), ("quiero que me llames ana maría de ahora en adelante", {"name": "Ana María"}),
    ("no me llames Ana", {"name": ""}), ("olvida mi nombre", {"name": ""}),
])
def test_orders(message, changes):
    order = personality.parse(message)
    assert order.action == "set" and dict(order.changes) == changes


@pytest.mark.parametrize("message, action", [
    ("¿Cuál es tu personalidad?", "show"), ("muéstrame tu personalidad", "show"),
    ("Reinicia tu personalidad", "reset"), ("¿Cómo me llamo?", "who"),
])
def test_other_orders(message, action):
    assert personality.parse(message).action == action


@pytest.mark.parametrize("message", [
    "habla más alto", "sé honesto conmigo", "más breve", "hazlo más corto", "responde el correo 2",
    "responde a Ana que ya llegué", "llámame mañana a las 5", "llámame un taxi", "llámame cuando termines",
    "llámame luego", "llama a Ana", "sé breve: explica qué es Rust", "haz un chiste", "cuéntame un chiste",
    "reinicia el sistema", "escribe un correo formal", "hola", "¿cómo se llama tu creador?",
])
def test_everything_else_is_not_about_the_personality(message):
    assert personality.parse(message) is None


async def test_the_default_adds_nothing_and_every_api_has_one_identity(say):
    await say("Hola")
    assert say.api.calls[-1][1] == SYSTEM_PROMPT
    for prompt in (SYSTEM_PROMPT, ADVANCED_PROMPT, mail.ANALYSIS_PROMPT, whatsapp_commands.SUMMARY_PROMPT):
        assert prompt.startswith(IDENTITY)
    assert not whatsapp_commands.DRAFT_PROMPT.startswith(IDENTITY)  # It writes as the user.


async def test_a_change_reaches_the_apis_without_being_context(say):
    assert "breves" in await say("sé más breve")
    assert "Te llamo: Ana" in await say("llámame Ana", voice=True)
    assert not say.api.calls
    await say("Hola")
    turns, prompt = say.api.calls[-1]
    assert len(turns) == 1 and "pocas frases" in prompt and '"Ana"' in prompt
    memory.add("Luis es mi hermano")
    await say("¿Qué le regalo a mi hermano?")
    assert "pocas frases" in say.api.calls[-1][1] and say.api.sent("Luis es mi hermano")
    await say("/api analiza este problema")
    assert "pocas frases" in say.advanced.calls[-1][1] and not say.advanced.sent("Ana")
    _, _, body = web._request(say.api, "Linux")
    assert "pocas frases" in str(body) and IDENTITY in str(body) and "Ana" not in str(body)


async def test_show_name_and_reset(say):
    assert "idea" in await say("¿Cómo me llamo?")  # Without a name, the chat may know it from the memory.
    await say("sé más formal y breve")
    await say("llámame Ana")
    assert await say("¿Cómo me llamo?") == "Te llamo Ana."
    assert "formal" in await say("¿cuál es tu personalidad?")
    assert "Ya era así" in await say("háblame de usted")
    await say("reinicia tu personalidad")
    assert personality.load() == Personality()


async def test_it_does_not_change_permissions(say):
    personality.save(Personality("direct", "short", "playful", "Ana"))

    async def propose(*_args, **_kwargs):
        return '{"action":"run","command":"uptime","purpose":"Ver"}', "neutral"
    say.advanced.complete = propose
    assert isinstance(await say("ejecuta el comando uptime"), Approval)


async def test_a_failed_save_is_reported(say, monkeypatch):
    def fail(*_):
        raise OSError
    monkeypatch.setattr(personality, "write_private", fail)
    with pytest.raises(ProviderError, match="No pude guardar"):
        await say("sé más breve")


@pytest.mark.parametrize("content", ["roto", 'tone = "malo"\nlength = 3\nname = "x\\n{1}"', "tone = []"])
def test_damaged_values_are_the_default(content):
    personality.save(Personality(tone="formal"))
    config_path().with_name("personality.toml").write_text(content)
    assert personality.load() == Personality()


async def test_api():
    transport = ASGITransport(app=create_app(RoutedProvider(FakeProvider(), None, Settings())))
    async with AsyncClient(transport=transport, base_url="http://kore") as client:
        assert (await client.get("/v1/settings")).json()["personality"]["tone"] == "friendly"
        wanted = {"tone": "formal", "length": "long", "humor": "none", "name": "José Ñu"}
        assert (await client.put("/v1/personality", json=wanted)).json()["personality"] == wanted
        assert personality.load() == Personality("formal", "long", "none", "José Ñu")
        for wrong in ({"tone": "otro"}, {"name": "Ana 2"}, {"name": "a" * 41}):
            assert (await client.put("/v1/personality", json=wrong)).status_code == 422
        assert personality.load().name == "José Ñu"
