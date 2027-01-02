"""Mail, WhatsApp, the web and reminders in one answer, and when that needs permission."""
import asyncio
import time
from datetime import datetime, timedelta

import pytest

from kore import core, mail, reminders, tools, whatsapp
from kore.commands import CommandAction
from kore.config import ToolSources, save_tool_sources
from kore.core import Approval
from kore.providers import ExternalProvider, ProviderError, RoutedProvider
from tests.backend.test_tasks import act, allow, ask, run
from tests.backend.test_tools import Server, says
from tests.backend.test_whatsapp import ANA, LUIS, contact, linked, message  # noqa: F401

EVERYTHING = ToolSources(reminders=True, actions=True, mail=True, whatsapp=True, web=True)
TOMORROW = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%dT16:00")
FOUND = "Llueve [1] y hace frío [2].\n\nFuentes web:\n[1] Clima\nhttps://clima.example/a\n[2] Otro\nhttps://otro.example/b"


@pytest.fixture
def server(linked, monkeypatch):  # noqa: F811
    save_tool_sources(EVERYTHING)
    server = Server(monkeypatch)
    server.mails, server.searches, server.sent = [], [], []
    monkeypatch.setattr(mail, "account", lambda: {"address": "yo@example.com"})

    def latest(**query):
        server.mails.append(query)
        return 7, 1, [mail.Message(1, "Ana", "Cita", "01/01/2027 10:00")]
    monkeypatch.setattr(mail, "latest", latest)
    monkeypatch.setattr(mail, "read", lambda _validity, uids: [
        mail.Message(uid, "Ana", "Cita", "01/01/2027 10:00", "Nos vemos mañana a las 5 pm") for uid in uids])

    async def search(api, query):
        server.searches.append((api.name, query))
        return FOUND

    async def send(draft):
        server.sent.append((draft.chat.jid, draft.text))
        return f"Enviado a {draft.chat.name}"
    monkeypatch.setattr(core, "web_search", search)
    monkeypatch.setattr(server.store.assistant.whatsapp, "send", send)
    return server


def names(request):
    return {tool["function"]["name"] for tool in request["tools"]}


async def test_a_message_becomes_a_reminder(server):
    whatsapp.store("messages", [message("¿Y si vamos?", at=-9), message("La cita es mañana a las 5")])
    server.queue = [act("consultar_whatsapp", contacto="Ana López"),
                    act("crear_recordatorio", texto="Cita con Ana", fecha=TOMORROW), says("Listo.")]
    approval = await ask(server, "Mira si Ana me escribió, y si la cita es mañana, recuérdamelo una hora antes")
    found = server.results()[0]
    assert [item["texto"] for item in found["mensajes"]] == ["La cita es mañana a las 5", "¿Y si vamos?"]
    assert "no está conectado" in found["nota"]
    # Someone else's text may be behind it, so it asks.
    assert approval.kind == "reminder" and "Cita con Ana" in approval.describe()[1] and not reminders.pending()
    reply = (await allow(server, approval))[0]
    assert [row["text"] for row in reminders.pending()] == ["Cita con Ana"] and "- Recordatorio 1" in reply
    assert server.store.consulted("panel-1", "r") == ["whatsapp"] and server.store.private("panel-1", "r")


async def test_a_reminder_of_the_user_does_not_ask(server):
    server.queue = [act("crear_recordatorio", texto="Gimnasio", fecha=TOMORROW, tipo="alarma", dias=["lunes", "miércoles"]),
                    says("Listo.")]
    assert "de lunes" not in (await ask(server))[0]
    row = reminders.pending()[0]
    assert (row["kind"], row["repeat"], row["at"]) == ("alarm", "02", "16:00") and row["due"] > time.time()


@pytest.mark.parametrize("arguments", [
    {"fecha": "2020-01-01T10:00"}, {"fecha": "mañana"}, {"fecha": TOMORROW + "+00:00"}, {"fecha": None}, {"texto": " "},
    {"dias": ["luns"]}, {"dias": "lunes"}, {"fecha": "2999-01-01T10:00", "dias": ["lunes"]}])
async def test_wrong_reminders_are_not_created(server, arguments):
    server.queue = [act("crear_recordatorio", **{"texto": "Algo", "fecha": TOMORROW} | arguments), says("No pude.")]
    assert (await ask(server))[0] == "No pude."
    assert "error" in server.results()[0] and not reminders.pending()


async def test_a_reminder_that_waited_too_long_is_not_created(server, monkeypatch):
    server.queue = [act("consultar_correo"), act("crear_recordatorio", texto="Algo", fecha=TOMORROW), says("Ya pasó.")]
    approval = await ask(server)
    monkeypatch.setattr(server.store.assistant.scheduler, "clock", lambda: time.time() + 3 * 86400)
    assert "No se completó: La hora de ese aviso ya pasó." in (await allow(server, approval))[0]
    assert not reminders.pending()


async def test_mail(server):
    server.queue = [act("consultar_correo", remitente="Ana", sin_leer=True, con_texto=True),
                    act("consultar_correo", remitente="Ana", palabras="cita"), says("Es mañana.")]
    assert (await ask(server, "¿Qué sabes de la cita?"))[0] == "Es mañana."
    assert server.mails == [{"unread": True, "about": ("FROM", "Ana")}]
    assert server.results(1)[0]["correos"][0]["texto"] == "Nos vemos mañana a las 5 pm"
    assert "error" in server.results(2)[1]


@pytest.mark.parametrize("sudo_only", [False, True])
async def test_a_whatsapp_always_asks_and_goes_to_who_was_shown(server, sudo_only):
    server.store.sudo_only = sudo_only
    server.queue = [act("enviar_whatsapp", contacto="Ana", texto="Voy"),
                    act("enviar_whatsapp", contacto="Ana López", texto="Voy"), says("Enviado.")]
    approval = await ask(server, "Avísale a ella que voy")
    assert "Ana López" in server.results()[0]["error"]  # Not exact: it does not guess.
    assert approval.kind == "message" and "Para: Ana López" in approval.describe()[1] and not server.sent
    await allow(server, approval)
    assert server.sent == [(ANA, "Voy")]
    server.queue = [act("enviar_whatsapp", contacto="Luis", texto="Hola")]
    await allow(server, await ask(server, "Otro", "s"), "cancel")
    assert len(server.sent) == 1


async def test_an_account_that_is_gone_takes_its_message_and_answers(server):
    server.queue = [act("consultar_whatsapp"), says("Te escribió Ana.")]
    await ask(server, "¿Quién me habló?", "a")
    server.queue = [act("enviar_whatsapp", contacto="Luis", texto="Hola")]
    approval = await ask(server, "Salúdalo", "b")
    whatsapp.forget()
    server.store._forget_whatsapp()
    with pytest.raises(ProviderError):
        await allow(server, approval)
    server.queue = [says("No sé.")]
    await ask(server, "¿Entonces?", "c")
    assert not server.sent and "Te escribió Ana." not in str(server.requests[-1])
    assert not {"consultar_whatsapp", "enviar_whatsapp"} & names(server.requests[-1])


async def test_sources_of_several_searches_share_one_list(server):
    save_tool_sources(ToolSources(web=True))  # Without tasks.
    server.queue = [act("buscar_en_web", consulta="clima hoy"), act("buscar_en_web", consulta="clima mañana"), says("Frío [4].")]
    reply = (await ask(server, "¿Qué me pongo?"))[0]
    assert server.searches == [("gpt", "clima hoy"), ("gpt", "clima mañana")]  # Reading a page does not make the next one ask.
    assert server.results()[1]["resultado"].startswith("Llueve [3] y hace frío [4].")
    assert reply.endswith("[3] Clima\nhttps://clima.example/a\n[4] Otro\nhttps://otro.example/b") and reply.count("Fuentes web") == 1
    assert "- Búsqueda web: «clima hoy»" in reply
    assert server.store.consulted("panel-1", "r") == ["web"] and not server.store.private("panel-1", "r")


@pytest.mark.parametrize("sudo_only", [False, True])
async def test_a_search_asks_after_reading_private_data(server, sudo_only):
    server.store.sudo_only = sudo_only
    server.queue = [act("consultar_correo"), act("buscar_en_web", consulta="Ana 5 pm"), says("Nada.")]
    approval = await ask(server)
    assert approval.kind == "search" and "«Ana 5 pm»" in approval.describe()[1] and not server.searches
    assert "Nada." in (await allow(server, approval))[0] and len(server.searches) == 1
    server.queue = [act("buscar_en_web", consulta="otra")]
    assert (await ask(server, "¿Y ahora?", "s")).kind == "search"  # Also through the conversation.


@pytest.mark.parametrize("lookup", ["consultar_correo", "consultar_whatsapp", "buscar_en_web"])
async def test_sudo_only_asks_after_reading_what_others_wrote(server, lookup, monkeypatch):
    monkeypatch.setattr(CommandAction, "apply", lambda *_args, **_kwargs: pytest.fail("ran"))
    server.store.sudo_only = True
    server.queue = [act(lookup, consulta="x"), run("echo uno")]
    assert (await ask(server)).kind == "command"


async def test_a_search_can_be_stopped_and_repeated(server, monkeypatch):
    searching = asyncio.Event()

    async def hang(*_):
        searching.set()
        await asyncio.sleep(30)
    monkeypatch.setattr(core, "web_search", hang)
    server.queue = [act("buscar_en_web", consulta="x")]
    waiting = asyncio.create_task(ask(server))
    await searching.wait()
    assert server.store.stop("panel-1", "r")
    with pytest.raises(ProviderError) as error:
        await waiting
    assert error.value.code == "cancelled" and len(server.requests) == 1


async def test_a_failed_search_and_the_limit_are_told_to_the_model(server, monkeypatch):
    async def fail(*_):
        raise ProviderError("timeout", "Se agotó el tiempo.")
    monkeypatch.setattr(core, "web_search", fail)
    server.queue = [act("buscar_en_web", consulta="x")] * 4 + [act("buscar_en_web", consulta="a\nb"), says("No pude.")]
    assert "No pude." in (await ask(server))[0]
    errors = [result["error"] for result in server.results()]
    assert errors[:3] == ["Se agotó el tiempo."] * 3 and all("límite" in error for error in errors[3:])


async def test_each_permission_offers_only_its_tools(server):
    save_tool_sources(ToolSources(actions=True))
    await ask(server, "Hola", "a")
    assert "crear_recordatorio" in names(server.requests[-1])
    assert not {"enviar_whatsapp", "consultar_correo", "buscar_en_web"} & names(server.requests[-1])
    assert "no puedes leer correo ni leer ni enviar WhatsApp" in server.requests[-1]["messages"][0]["content"]
    save_tool_sources(ToolSources(whatsapp=True))
    await ask(server, "Hola", "b")
    assert names(server.requests[-1]) == {"consultar_whatsapp"}


async def test_another_api_never_gets_mail_nor_whatsapp(server):
    server.store.provider = RoutedProvider(
        server.api, ExternalProvider("https://otra.example.com/v1", "grande", "clave", "grok"))
    server.queue = [act("enviar_whatsapp", contacto="Ana", texto="x"), act("consultar_correo"), says("No puedo.")]
    await ask(server, "crea un archivo a.txt con mis correos")
    assert server.requests[0]["model"] == "grande" and "buscar_en_web" in names(server.requests[0])
    assert not any("correo" in name or "whatsapp" in name for name in names(server.requests[0]))
    assert all("error" in result for result in server.results()) and "Ana López" not in str(server.requests)


async def test_orders_that_kore_knows_stay_local(server):
    await ask(server, "recuérdame mañana a las 5 pm pagar la luz")
    await ask(server, "mis whatsapps", "s")
    assert not server.requests and not isinstance(await ask(server, "mis recordatorios", "t"), Approval)


def test_damaged_accounts_offer_nothing(server, monkeypatch):
    def fail():
        raise mail.MailError("roto")
    monkeypatch.setattr(mail, "account", fail)
    assert "mail" not in tools.enabled() and "whatsapp" in tools.enabled()
