import asyncio
import json
import time

import pytest

from kore import core, hyprland, tools
from kore.commands import CommandAction
from kore.config import ToolSources, save_tool_sources
from kore.contracts import ChatEntry, ChatsRequest
from kore.core import Approval
from kore.providers import ADVANCED_PROMPT, ExternalProvider, ProviderError, RoutedProvider
from tests.backend.test_system import local  # noqa: F401
from tests.backend.test_tools import WINDOWS, Server, says

CREATE = {"action": "create", "path": "a.txt", "content": "hola"}


def act(name, number="c0", **arguments):
    return {"role": "assistant", "content": None, "tool_calls": [
        {"id": number, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}]}


def run(command, purpose="probar"):
    return act("ejecutar_comando", command=command, purpose=purpose)


@pytest.fixture
def server(local, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(CommandAction, "_argv", lambda self: ["/bin/bash", "-c", self.command])
    save_tool_sources(ToolSources(actions=True))
    server = Server(monkeypatch)
    server.local, server.home = local, tmp_path
    return server


async def ask(server, text="Hazlo", request="r", session="panel-1", **options):
    return await server.store.chat(session, request, text, **options)


async def allow(server, approval, decision=None, session="panel-1"):
    return await ask(server, approval.message, approval.request_id, session,
                     approval_id=approval.token, decision=decision or approval.kind)


async def test_each_step_asks_and_its_result_leads_to_the_next(server):
    server.queue = [act("cambiar_archivo", **CREATE), run("cat ~/a.txt"), says("Dice hola.")]
    first = await ask(server)
    assert isinstance(first, Approval) and first.kind == "apply" and not (server.home / "a.txt").exists()
    assert "Paso 1 de una tarea que propone gpt · modelo" in first.describe()[1]
    second = await allow(server, first)
    assert (server.home / "a.txt").read_text() == "hola" and second.kind == "command"
    scope = second.describe()[1]
    assert "salida del comando se enviará a esa API" in scope and "Cambio realizado" in scope
    reply = (await allow(server, second))[0]
    assert "hola" in server.results()[1]["resultado"]
    assert reply.startswith("Dice hola.\n\nPasos realizados:\n- Cambio realizado:")
    assert "- cat ~/a.txt → Comando ejecutado." in reply
    assert server.store.private("panel-1", "r")
    assert (await ask(server))[0] == reply and len(server.requests) == 3  # A repeated request runs nothing.
    with pytest.raises(ProviderError):
        await allow(server, first, session="panel-2")


async def test_nothing_is_offered_without_the_permission(server):
    save_tool_sources(ToolSources(windows=True))
    server.queue = [run("touch ~/x"), says("No puedo.")]
    assert (await ask(server))[0] == "No puedo."
    assert [t["function"]["name"] for t in server.requests[0]["tools"]] == ["consultar_ventanas"]
    assert "error" in server.results()[0] and not (server.home / "x").exists()


async def test_programs_and_windows(server, monkeypatch):
    opened, waits = [], []
    monkeypatch.setattr("kore.apps.run_detached", lambda command, env: opened.append(command[-1]))
    apply = hyprland.WindowStep.apply
    monkeypatch.setattr(hyprland.WindowStep, "apply", lambda self, *, wait=False, session_environment=None: (
        waits.append(wait), apply(self))[1])
    server.store.sudo_only = True
    server.queue = [act("abrir_programas", programas=["kitty", "Google Chrome"]),
                    act("cambiar_ventanas", operacion="mover", programas=["kitty"], escritorio=2.0),
                    act("ir_a", escritorio=2), says("Listo.")]
    reply = (await ask(server))[0]
    assert len(opened) == 2 and waits == [True]  # Waits for the window of what it opened.
    assert 'address:0x3", workspace = "2"' in server.local[0] and "hl.dsp.focus" in server.local[1]
    assert reply.count("\n- ") == 3


async def test_programs_open_on_a_workspace(server, monkeypatch):
    opened = []
    monkeypatch.setattr("kore.apps.run_detached", lambda command, env: opened.append(len(server.local)))
    server.store.sudo_only = True
    server.queue = [act("abrir_programas", programas=["kitty"], escritorio=4), says("Listo.")]
    assert (await ask(server))[0].startswith("Listo.")
    assert server.local == ['hl.dsp.focus({ workspace = "4" })'] and opened == [1]  # The workspace goes first.
    for request in (server.requests[0]["messages"][0]["content"], ADVANCED_PROMPT):
        assert """hyprctl dispatch 'hl.dsp.exec_cmd("kitty", { workspace = "4 silent" })'""" in request


@pytest.mark.parametrize("name, arguments", [
    ("abrir_programas", {"programas": ["no existe"]}), ("abrir_programas", {"programas": []}),
    ("abrir_programas", {"programas": "kitty"}), ("abrir_programas", {}),
    ("abrir_programas", {"programas": ["kitty"], "escritorio": 0}),
    ("abrir_programas", {"programas": ["kitty"], "escritorio": 2, "monitor": "DP-1"}),
    ("ir_a", {}), ("ir_a", {"escritorio": 2, "monitor": "DP-1"}), ("ir_a", {"monitor": 'x" })'}),
    ("cambiar_ventanas", {"operacion": "mover"}), ("cambiar_ventanas", {"operacion": "matar"}),
    ("cambiar_ventanas", {"operacion": "cerrar", "programas": ['kitty" })']}),
    ("ejecutar_rutina", {"nombre": "inventada"}), ("ejecutar_rutina", {"nombre": 3}),
    ("cambiar_archivo", {**CREATE, "path": "../a"}), ("cambiar_archivo", {**CREATE, "path": ".bashrc"}),
    ("cambiar_archivo", {"action": "delete", "path": "falta"}), ("cambiar_archivo", {"action": "create", "path": "a"}),
    ("ejecutar_comando", {"command": "echo \x1b[2K", "purpose": ""}), ("ejecutar_comando", {"purpose": "x"}),
])
async def test_invalid_actions_never_reach_the_user(server, name, arguments):
    server.queue = [act(name, **arguments), says("No pude.")]
    assert await ask(server) == ("No pude.", "neutral", "gpt")
    assert "error" in server.results()[0] and not server.local


async def test_a_failed_step_is_told_to_the_model(server):
    (server.home / "a.txt").write_text("x")
    server.store.sudo_only = True
    server.queue = [act("cambiar_ventanas", operacion="cerrar", programas=["gimp"]), run("exit 3"), says("Falló.")]
    reply = (await ask(server))[0]
    assert "No hay ventanas abiertas de gimp" in server.results()[0]["error"]
    assert "código 3" in server.results()[1]["resultado"]
    assert "- No se completó: No hay ventanas" in reply and "código 3" in reply


async def test_cancelling_a_step_ends_the_task(server):
    server.queue = [run("echo uno"), run("echo dos")]
    reply = (await allow(server, await ask(server), "cancel"))[0]
    assert reply == "Solicitud cancelada. No hice cambios." and len(server.requests) == 1
    server.queue = [run("echo uno"), run("echo dos")]
    second = await allow(server, await ask(server, request="s"))
    reply = (await allow(server, second, "cancel"))[0]
    assert "Cancelaste el siguiente paso" in reply and "echo uno" in reply and "echo dos" not in reply


@pytest.mark.parametrize("failure", ["error", "stop", "expired", "replaced"])
async def test_a_retry_never_repeats_what_was_done(server, failure, monkeypatch):
    count = server.home / "count"
    server.queue = [run(f"echo x >> {count}"), 500 if failure == "error" else run("echo dos")]
    first = await ask(server)
    if failure == "stop":
        thinking = asyncio.Event()

        async def hang():
            thinking.set()
            await asyncio.sleep(30)
        server.during = hang
        waiting = asyncio.create_task(allow(server, first))
        await thinking.wait()
        assert server.store.stop("panel-1", "r")
        assert "Detuviste la tarea" in (await waiting)[0]
        server.during = None
    elif failure == "error":
        assert "rechazó la solicitud" in (await allow(server, first))[0]
    else:
        second = await allow(server, first)
        if failure == "expired":
            now = time.monotonic()
            monkeypatch.setattr(core.time, "monotonic", lambda: now + 301)
            assert "sin autorizar" in (await allow(server, second))[0]
        else:
            server.queue = [says("Hola.")]
            await ask(server, "Hola", "otro")
    assert "La tarea quedó sin terminar." in (await ask(server))[0]
    assert count.read_text() == "x\n"
    server.queue = [says("ya")]
    await ask(server, "¿Y ahora?", "after")
    assert "sin terminar" not in str(server.requests[-1])


async def test_a_task_in_a_saved_chat_survives_closing_the_panel(server):
    chat = server.store.manage_chats(ChatsRequest(action="create", title="Tareas"))["chat_id"]
    server.queue = [run("echo uno"), run("echo dos")]
    await allow(server, await ask(server, session=chat), session=chat)
    server.store.manage_chats(ChatsRequest(action="dismiss", chat_id=chat))
    entry = server.store.manage_chats(ChatsRequest(action="open", chat_id=chat))["entries"][0]
    assert "echo uno → Comando ejecutado." in entry["answer"]


async def test_sudo_only_runs_alone_until_it_reads_what_others_wrote(server, monkeypatch):
    server.store.sudo_only = True
    server.queue = [run("echo uno"), run("echo dos"), says("Listo.")]
    second = await ask(server)  # The output of the first one could carry orders.
    assert second.local_action.command == "echo dos"
    assert "Listo." in (await allow(server, second))[0]
    server.queue = [run("echo tres")]
    assert isinstance(await ask(server, "Otra", "s"), Approval)  # Also through the conversation.

    monkeypatch.setattr(hyprland, "_query", lambda *_: WINDOWS)
    save_tool_sources(ToolSources(windows=True, actions=True))
    server.queue = [act("consultar_ventanas"), act("cambiar_archivo", **CREATE)]
    assert (await ask(server, "Mira", "w", "panel-2")).kind == "apply"
    server.queue = [run("sudo true")]
    assert (await ask(server, "Instala", "x", "panel-3")).local_action.elevated


async def test_limits(server):
    server.store.sudo_only = True
    server.queue = [act("ir_a", escritorio=1)] * 20
    reply = (await ask(server))[0]
    assert len(server.local) == tools.MAX_ACTIONS and len(server.requests) == tools.MAX_TASK_STEPS
    assert "límite de pasos" in reply and reply.count("\n- ") == tools.MAX_ACTIONS


async def test_an_order_that_is_more_than_an_app_goes_to_the_task(server):
    server.queue = [act("abrir_programas", programas=["kitty"])]
    assert (await ask(server, "abre kitty y baja el volumen")).kind == "launch"
    direct = await ask(server, "abre kitty", "s")  # Still local: no API.
    assert direct.job is None and len(server.requests) == 1
    save_tool_sources(ToolSources())
    with pytest.raises(ProviderError):
        await ask(server, "abre kitty y baja el volumen", "t")


async def test_another_api_gets_only_the_message(server):
    advanced = ExternalProvider("https://otra.example.com/v1", "grande", "clave", "grok")
    server.store.provider = RoutedProvider(server.api, advanced)
    save_tool_sources(ToolSources(True, True, True, True, True))
    await ask(server, "Hola", "a")
    server.queue = [act("cambiar_archivo", **CREATE), says("Hecho.")]
    approval = await ask(server, "crea un archivo a.txt con hola")
    request = server.requests[-1]
    assert request["model"] == "grande" and len(request["messages"]) == 2
    assert not any("consultar" in tool["function"]["name"] for tool in request["tools"])
    await allow(server, approval)
    await ask(server, "¿Qué tal?", "b")
    assert "Hecho." not in str(server.requests[-1])


async def test_a_model_without_tools_keeps_the_single_operation(server):
    server.queue = [400, says(json.dumps(CREATE))]
    approval = await ask(server, "crea un archivo a.txt con hola")
    assert approval.job is None and approval.kind == "apply"
    assert server.requests[1]["messages"][0]["content"].startswith(ADVANCED_PROMPT)


async def test_revoking_actions_drops_answers_with_output(server):
    server.queue = [run("echo dato"), says("Es dato.")]
    await allow(server, await ask(server))
    chat = server.store.manage_chats(ChatsRequest(action="create", title="T", source_id="panel-1", entries=[
        ChatEntry(turn_id="r", question="Hazlo", answer=server.store.sessions["panel-1"].results["r"].result[0])]))["chat_id"]
    await ask(server, "¿Seguro?", "a", chat)
    assert "Es dato." in str(server.requests[-1])
    save_tool_sources(ToolSources())
    server.store.sessions.clear()
    await ask(server, "¿Y bien?", "b", chat)
    assert "Es dato." not in str(server.requests[-1])
