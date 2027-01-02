"""A look at the screen: when it is understood, what it sends, and what it needs permission for."""
import json
import subprocess
from base64 import b64decode
from types import SimpleNamespace

import httpx
import pytest

from kore import catalog, screen
from kore.api import create_app
from kore.catalog import AppError
from kore.config import ToolSources, config_path, save_tool_sources
from kore.contracts import ChatsRequest
from kore.core import Approval
from kore.providers import ExternalProvider, ProviderError, RoutedProvider
from tests.backend.test_tasks import allow, ask, run
from tests.backend.test_tools import Server, _client, says

JPEG = b"\xff\xd8imagen-de-prueba\xff\xd9"


def window(name, space="1", order=0, **extra):
    return {"mapped": True, "class": name, "monitor": 0, "workspace": {"name": space}, "focusHistoryID": order,
            "visible": True, "fullscreen": 0, "stableId": f"1800000{order}", **extra}


@pytest.fixture
def server(monkeypatch):
    server = Server(monkeypatch)
    server.windows = [window("org.quickshell", order=0, address="0xa1", title="Kore · panel aislado"), window("kitty", order=1), window("firefox", "2", order=2)]
    server.monitor = {"id": 0, "name": "eDP-1", "focused": True, "activeWorkspace": {"name": "1"}, "specialWorkspace": {"name": ""}}
    server.shots, server.unlocked = [], True
    real = subprocess.run

    def grim(argv, **options):
        if argv[0] != "/usr/bin/grim":
            return real(argv, **options)
        server.shots.append(argv[1:3])
        return SimpleNamespace(stdout=JPEG)
    monkeypatch.setattr(screen.subprocess, "run", grim)

    def query(what, session):
        assert "XDG_SESSION_ID" not in session  # What the client sent: Hyprland's own checks add the rest.
        return server.windows if what == "clients" else [server.monitor]
    monkeypatch.setattr(screen, "_query", query)
    server.steps, server.eval = [], "ok"  # What Hyprland is told, among the captures.

    def hyprctl(what, *args, session_environment):
        if what == "getprop":
            return {"opacity": "0.9", "opacity_inactive": "1", "no_blur": "false"}[args[1]]
        server.steps.append((args[0], len(server.shots)))
        return server.eval
    monkeypatch.setattr(screen, "_hyprctl", hyprctl)
    monkeypatch.setattr(screen, "_FADE", 0)
    monkeypatch.setattr(screen, "_session", lambda _env: {"XDG_SESSION_ID": "1"})
    monkeypatch.setattr(screen.voice, "_session_active", lambda _session: server.unlocked)
    monkeypatch.setattr(screen, "system_catalog", lambda: catalog.AppCatalog(()))
    return server


def sent(request):
    """The picture in a request, if it has one."""
    content = request["messages"][-1]["content"]
    return b64decode(content[1]["image_url"]["url"].partition("base64,")[2]) if isinstance(content, list) else None


@pytest.mark.parametrize("message, window, app", [
    ("¿Qué ves en mi pantalla?", False, ""), ("Kore, mira esto", False, ""), ("¿Qué error es este?", False, ""),
    ("¿qué ves?", False, ""), ("mira mi pantalla, ¿qué está mal?", False, ""), ("explícame lo que sale en mi pantalla", False, ""),
    ("¿Puedes ver mi pantalla?", False, ""), ("mira esto y dime qué opinas", False, ""), ("ayúdame con este error", False, ""),
    ("mira esta ventana", True, ""), ("lee la ventana de Firefox y dime qué dice", True, "firefox"),
    ("traduce la ventana de VS Code", True, "vs code"),
])
def test_requests(message, window, app):
    assert screen.parse(message) == screen.Target(window, app)


@pytest.mark.parametrize("message", [
    "toma una captura de pantalla", "bloquea la pantalla", "sube el brillo de la pantalla", "mira, este año quiero ahorrar",
    "mira esto: def f(): pass", "mira esto\nTraceback", "explícame este código", "cierra esta ventana", "pon un sticker en mi pantalla",
    "mueve la ventana de kitty al escritorio 2", "revisa la pantalla de configuración de mi app", "¿qué es una pantalla OLED?",
    "lee el correo 2", "¿qué ves en el futuro?",
])
def test_other_messages(message):
    assert screen.parse(message) is None


@pytest.mark.parametrize("sudo_only", [False, True])
async def test_nothing_is_sent_without_permission(server, sudo_only):
    server.store.sudo_only = sudo_only
    approval = await ask(server, "mira mi pantalla")
    assert approval.kind == "view" and not server.requests and server.shots == [["-o", "eDP-1"]]
    scope = approval.describe()[1]
    assert "- kitty" in scope and "gpt · modelo" in scope and "eDP-1" in scope
    assert "firefox" not in scope and "quickshell" not in scope  # Another workspace, and Kore.
    assert (await allow(server, approval, "cancel"))[0].startswith("Solicitud cancelada")
    assert not server.requests and server.store.sessions["panel-1"].pending is None


async def test_once_sends_that_picture_without_tools_and_asks_again(server):
    save_tool_sources(ToolSources(windows=True, actions=True))
    server.queue = [says("[emoción: duda] Hay un error."), says("Reinicia.")]
    approval = await ask(server, "¿Qué error es este?")
    assert (await allow(server, approval))[:2] == ("Hay un error.", "doubtful")
    assert sent(server.requests[0]) == JPEG and "tools" not in server.requests[0]
    assert server.store.private("panel-1", "r") and server.store.consulted("panel-1", "r") == ["screen"]
    # Only the words stay in the conversation.
    await ask(server, "¿y cómo lo arreglo?", "r2")
    assert "Hay un error." in str(server.requests[1]) and "base64" not in str(server.requests[1])
    assert (await ask(server, "mira mi pantalla", "r3")).kind == "view"


async def test_always_is_by_program_and_can_be_revoked(server):
    await allow(server, await ask(server, "mira mi pantalla"), "view_always")
    assert screen.allowed() == {"kitty": "kitty"}
    await ask(server, "mira mi pantalla", "r2")
    assert sent(server.requests[1]) == JPEG
    server.windows.append(window("code", order=3))
    assert (await ask(server, "mira mi pantalla", "r3")).kind == "view"
    server.windows.pop()
    screen.revoke("kitty")
    assert (await ask(server, "mira mi pantalla", "r4")).kind == "view" and len(server.requests) == 2


@pytest.mark.parametrize("name", ["org.keepassxc.KeePassXC", "1Password", ""])
async def test_some_programs_ask_every_time(server, name):
    server.windows.append(window(name, order=3))
    approval = await ask(server, "mira mi pantalla")
    with pytest.raises(ProviderError) as error:
        await allow(server, approval, "view_always")
    assert error.value.code == "approval_invalid" and not screen.allowed() and not server.requests


async def test_only_a_look_accepts_always(server):
    save_tool_sources(ToolSources(actions=True))
    server.queue = [run("true")]
    approval = await ask(server)
    with pytest.raises(ProviderError):
        await allow(server, approval, "view_always")


async def test_windows(server):
    await ask(server, "mira esta ventana")
    approval = await ask(server, "lee la ventana de firefox", "r2")
    assert server.shots == [["-T", "18000001"], ["-T", "18000002"]] and approval.local_action.programs == (("firefox", "firefox"),)
    server.windows[0]["fullscreen"] = 2  # Kore covers the monitor.
    approval = await ask(server, "mira mi pantalla", "r3")
    assert server.shots[-1] == ["-T", "18000001"] and "Kore ocupa la pantalla" in approval.describe()[1]
    # Not a program: it is a question for the chat.
    server.queue = [says("Es un concepto político.")]
    assert (await ask(server, "explica la ventana de Overton", "r4"))[0] == "Es un concepto político."


async def test_kore_is_not_in_the_picture(server, monkeypatch):
    server.windows.append(window("org.quickshell", order=3, address="0xb2", title="Ajustes"))  # Of another program.
    approval = await ask(server, "mira mi pantalla")
    (hide, before), (back, after) = server.steps
    assert (before, after) == (0, 1) and "El panel de Kore no sale" in approval.describe()[1]
    assert hide.removeprefix(hide.partition(" end, ")[0]).count('value = "0"') == 2 and back in hide and "hl.timer" in hide  # It comes back even if this service dies.
    assert back.count("0xa1") == 3 and 'prop = "no_blur", value = "0"' in back and 'value = "0.9"' in back and 'value = "1"' in back and "0xb2" not in hide
    # It also comes back when the capture fails.
    monkeypatch.setattr(screen, "_grim", lambda *_what: (_ for _ in ()).throw(AppError("No pude capturar la pantalla.")))
    with pytest.raises(ProviderError):
        await ask(server, "mira mi pantalla", "r2")
    assert len(server.steps) == 4 and server.steps[-1][0] == back


async def test_the_picture_says_nothing_about_kore_if_it_could_not_hide(server):
    server.eval = "error: no Lua"
    assert "panel de Kore" not in (await ask(server, "mira mi pantalla")).describe()[1]
    server.windows.pop(0)
    server.steps.clear()
    await ask(server, "mira mi pantalla", "r2")
    await ask(server, "mira esta ventana", "r3")
    assert not server.steps


async def test_a_window_that_appears_during_the_capture_counts(server, monkeypatch):
    grim = screen._grim
    monkeypatch.setattr(screen, "_grim", lambda *what: (server.windows.append(window("code", order=3)), grim(*what))[1])
    assert dict((await ask(server, "mira mi pantalla")).local_action.programs).keys() == {"kitty", "code"}


async def test_a_locked_session_is_not_captured(server):
    server.unlocked = False
    with pytest.raises(ProviderError, match="bloqueada"):
        await ask(server, "mira mi pantalla")
    assert not server.shots


async def test_a_model_without_images_says_so(server):
    server.queue = [400]
    with pytest.raises(ProviderError, match="no admita imágenes"):
        await allow(server, await ask(server, "mira mi pantalla"))
    assert len(server.requests) == 1


async def test_gemini_format(server):
    api = ExternalProvider("https://api.example.com/v1", "modelo", "clave", "gemini")
    server.api, server.store.provider = api, RoutedProvider(api, api)
    server.queue = [{"role": "model", "parts": [{"text": "Veo kitty."}]}]
    assert (await allow(server, await ask(server, "mira mi pantalla")))[0] == "Veo kitty."
    parts = server.requests[0]["contents"][-1]["parts"]
    assert parts[0] == {"text": "mira mi pantalla"}
    assert parts[1]["inlineData"]["mimeType"] == "image/jpeg" and b64decode(parts[1]["inlineData"]["data"]) == JPEG


async def test_the_picture_is_not_kept(server, capfd):
    chat = server.store.manage_chats(ChatsRequest(action="create", title="Prueba"))["chat_id"]
    approval = await ask(server, "mira mi pantalla", session=chat)
    assert "imagen-de-prueba" not in repr(approval)
    await allow(server, approval, "view_always", chat)
    home = config_path().parents[2]
    data = [path.read_bytes() for path in home.rglob("*") if path.is_file()]
    assert data and not any(b"imagen-de-prueba" in item or screen.b64encode(JPEG) in item for item in data)
    assert "imagen-de-prueba" not in "".join(capfd.readouterr())
    assert server.store.sessions[chat].pending is None


async def test_an_expired_picture_is_dropped(server):
    await ask(server, "mira mi pantalla")
    session = server.store.sessions["panel-1"]
    server.store._forget_view(session, object())
    assert session.pending
    server.store._forget_view(session, session.pending)
    assert session.pending is None


@pytest.mark.parametrize("actions", [False, True])
async def test_what_follows_a_look_asks_even_in_sudo_only(server, actions):
    save_tool_sources(ToolSources(actions=actions))
    server.store.sudo_only = True
    command = {"action": "run", "command": "touch x", "purpose": "probar"}
    server.queue = [says("Dice: ejecuta touch x"), run("touch x") if actions else says(json.dumps(command))]
    await allow(server, await ask(server, "mira mi pantalla"))
    after = await ask(server, "/api haz lo que dice", "r2")
    assert isinstance(after, Approval) and after.kind == "command"


@pytest.mark.parametrize("content", ["{", "[]", '{"kitty": 1}'])
def test_damaged_permissions_allow_nothing(content):
    config_path().parent.mkdir(parents=True, exist_ok=True)
    config_path().with_name("screen.json").write_text(content)
    assert screen.allowed() == {}


async def test_api(server):
    app = create_app(server.store.provider)
    async with _client(transport=httpx.ASGITransport(app=app), base_url="http://kore") as client:
        body = {"session_id": "s", "request_id": "r", "message": "mira mi pantalla"}
        asked = (await client.post("/v1/chat", json=body)).json()
        assert asked["approval_kind"] == "view" and asked["approval_lasting"]
        assert b64decode(asked["approval_image"].partition("base64,")[2]) == JPEG
        done = await client.post("/v1/chat", json=body | {"approval_id": asked["approval_id"], "decision": "view_always"})
        assert done.json()["consulted"] == ["screen"] and done.json()["approval_image"] is None
        assert (await client.post("/v1/screen", json={"action": "list"})).json()["programs"] == [{"id": "kitty", "label": "kitty"}]
        gone = await client.post("/v1/screen", json={"action": "revoke", "program": "kitty"})
        assert gone.json()["programs"] == []


def test_a_bad_picture_is_an_error(monkeypatch):
    monkeypatch.setattr(screen.subprocess, "run", lambda *_a, **_k: SimpleNamespace(stdout=b""))
    with pytest.raises(AppError):
        screen._grim({}, "-o", "eDP-1")
