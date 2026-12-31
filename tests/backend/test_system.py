import json
import subprocess

import pytest
from httpx import ASGITransport, AsyncClient

from kore import apps, commands, hyprland
from kore.api import create_app
from kore.catalog import AppError
from kore.commands import CommandAction, parse_command
from kore.config import Settings
from kore.providers import ExternalProvider, FakeProvider, RoutedProvider

CLIENTS = [
    {"address": "0x1", "class": "org.quickshell", "mapped": True, "focusHistoryID": 0},
    {"address": "0x2", "class": "kitty", "mapped": True, "focusHistoryID": 2},
    {"address": "0x3", "class": "kitty", "mapped": True, "focusHistoryID": 1},
    {"address": "0x4", "class": "google-chrome", "mapped": True, "focusHistoryID": 3},
    {"address": "0x5", "class": "Editor.Raro", "mapped": True, "focusHistoryID": 4},
]


@pytest.fixture
def local(tmp_path, monkeypatch):
    for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "HOME", "KORE_FILES_ROOT"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setattr(apps, "_DIRECTORIES", (tmp_path,))
    for name, label, extra in (("google-chrome", "Google Chrome", ""), ("kitty", "kitty", ""),
                               ("editor", "Mi Editor", "StartupWMClass=Editor.Raro\n")):
        (tmp_path / f"{name}.desktop").write_text(
            f"[Desktop Entry]\nType=Application\nName={label}\nExec=x\n{extra}")
    calls = []

    def ipc(*args, session_environment=None):
        if args == ("-j", "clients"):
            return json.dumps(CLIENTS)
        calls.append(args[1])
        return "ok"

    monkeypatch.setattr(hyprland, "_session", lambda *_: {})
    monkeypatch.setattr(hyprland, "_hyprctl", ipc)
    return calls


@pytest.fixture
def plan(monkeypatch):
    reply = {"action": "run", "command": "echo hola"}

    async def complete(self, turns, *, prompt=None):
        return json.dumps(reply), "neutral"

    monkeypatch.setattr(ExternalProvider, "complete", complete)
    # Run the shell directly: CI has no user systemd instance.
    monkeypatch.setattr(CommandAction, "_argv", lambda self: ["/bin/bash", "-c", self.command])
    return reply


def client():
    provider = RoutedProvider(FakeProvider(), ExternalProvider("https://api.example", "m", "k"), Settings(provider="fake"))
    return AsyncClient(transport=ASGITransport(app=create_app(provider)), base_url="http://kore")


async def post(api, rid, text, **extra):
    return (await api.post("/v1/chat", json={"session_id": "s", "request_id": rid, "message": text, **extra})).json()


def closing(*addresses):
    return [f'hl.dsp.window.close({{ window = "address:{a}" }})' for a in addresses]


def moving(space, *addresses):
    return [f'hl.dsp.window.move({{ window = "address:{a}", workspace = "{space}", follow = false }})' for a in addresses]


@pytest.mark.parametrize(("message", "expected"), [
    ("cierra kitty", closing("0x3", "0x2")),
    ("Kore, ¿puedes cerrar Chrome?", closing("0x4")),
    ("cierra la ventana de kitty", closing("0x3")),
    ("cierra esta ventana", closing("0x3")),
    ("cierra Google Chrome y kitty, por favor", closing("0x4", "0x3", "0x2")),
    ("cierra mi editor", closing("0x5")),
    ("cierra la terminal", closing("0x3", "0x2")),
    ("mueve chrome al escritorio 3", moving(3, "0x4")),
    ("mueve la ventana de chrome al escritorio 3", moving(3, "0x4")),
    ("pasa kitty y chrome al escritorio dos", moving(2, "0x3", "0x2", "0x4")),
    ("manda esta ventana al workspace 4", moving(4, "0x3")),
])
def test_windows_are_found_by_application_name(local, message, expected):
    hyprland.parse_desktop(message).apply()
    assert local == expected


@pytest.mark.parametrize("message", ["cierra kitty y gimp", "cierra kore", "mueve gimp al escritorio 2"])
def test_missing_window_changes_nothing(local, message):
    with pytest.raises(AppError, match="No hay ventanas"):
        hyprland.parse_desktop(message).apply()
    assert not local


@pytest.mark.parametrize("message", [
    "cierra sesión", "cierra el archivo notas", "cierra todo", "cierra la pestaña", "mueve notas.txt a documentos", "hola",
])
def test_other_requests_are_not_window_operations(message):
    assert hyprland.parse_desktop(message) is None


@pytest.mark.parametrize(("command", "elevated"), [
    ("sudo pacman -Syu --noconfirm", True), ("cd /etc && sudo tee x", True), ("yay -S x --sudo pkexec", True),
    ("bash -c 'sudo id'", True), ("/usr/bin/sudo id", True), ("true; su -c id", True), ("run0 id", True),
    ("wpctl set-volume @DEFAULT_AUDIO_SINK@ 50%", False), ("notify-send 'su equipo'", False), ("cat sudoers.txt", False),
])
def test_sudo_detection(command, elevated):
    action = CommandAction(command=command)
    assert action.elevated is elevated
    # Whatever the pattern misses still cannot gain privileges.
    assert "--expand-environment=no" in action._argv()
    assert ("--no-new-privs" in action._argv()) is not elevated


def test_sudo_asks_for_the_password_outside_kore():
    script = CommandAction(command="cd /etc && sudo cat a | sudo tee b; echo 'usa sudo ya'")._argv()[-1]
    assert script == "cd /etc && pkexec --keep-cwd cat a | pkexec --keep-cwd tee b; echo 'usa sudo ya'"


@pytest.mark.parametrize("reply", [
    '{"action":"run"}', '{"action":"run","command":" "}', '{"action":"run","command":"id\\u001b[2K"}',
    '{"action":"run","command":"id\\u202e"}', '{"action":"run","command":"id","sudo":false}',
])
def test_invalid_commands_are_rejected(reply):
    with pytest.raises(AppError):
        parse_command(reply)
    assert parse_command("usa " + reply) is None


async def test_every_command_asks_by_default(local, plan):
    async with client() as api:
        plan["command"] = "echo hola; echo mal >&2; exit 3"
        text = "ejecuta el comando de prueba"
        review = await post(api, "r", text)
        assert review["approval_kind"] == "command" and plan["command"] in review["approval_scope"]
        done = await post(api, "r", text, approval_id=review["approval_id"], decision="command")
        assert "código 3" in done["reply"] and "hola\nmal" in done["reply"]


async def test_sudo_only_mode_persists_and_skips_other_approvals(local, plan, tmp_path):
    async with client() as api:
        assert (await api.get("/v1/settings")).json()["sudo_only"] is False
        assert (await post(api, "a", "cierra chrome"))["requires_approval"] and not local
        assert (await api.put("/v1/permissions", json={"sudo_only": "yes"})).status_code == 422
        assert (await api.put("/v1/permissions", json={"sudo_only": True})).json()["sudo_only"] is True
    async with client() as api:  # restart
        assert (await api.get("/v1/settings")).json()["sudo_only"] is True
        assert (await post(api, "b", "cierra chrome"))["requires_approval"] is False
        await post(api, "b", "cierra chrome")
        assert local == closing("0x4")
        plan["command"] = "echo x >> veces"
        for _ in range(2):  # A retried request never runs twice.
            assert "Comando ejecutado" in (await post(api, "c", "ejecuta el comando de prueba"))["reply"]
        assert (tmp_path / "veces").read_text() == "x\n"
        plan["command"] = "sudo touch raiz"
        review = await post(api, "d", "actualiza el sistema")
        assert review["approval_kind"] == "command" and "sudo" in review["approval_reason"]
        assert (await post(api, "e", "guarda rutina x: cierra kitty"))["approval_kind"] == "routine"
        plan.clear()
        plan.update(action="create", path="nota.txt", content="hola")
        assert not (await post(api, "f", "crea nota.txt"))["requires_approval"]
        assert (tmp_path / "nota.txt").read_text() == "hola"


async def test_unreadable_permissions_keep_asking(local, tmp_path):
    (tmp_path / "kore").mkdir()
    (tmp_path / "kore/permissions.toml").write_text('sudo_only = "true"')
    async with client() as api:
        assert (await api.get("/v1/settings")).json()["sudo_only"] is False


def test_long_command_is_left_running(local, plan, monkeypatch, tmp_path):
    monkeypatch.setattr(commands, "COMMAND_WAIT", 0.2)
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    reply = CommandAction(command="echo inicio; sleep 0.6; touch fin").apply()
    assert "sigue en ejecución" in reply and "inicio" in reply
    log = next(tmp_path.glob("kore-*.log"))
    assert str(log) in reply
    subprocess.run(["sleep", "1"], check=True)
    assert (tmp_path / "fin").exists()


@pytest.mark.parametrize("message", [
    "desactiva la webcam", "sube el volumen de Spotify", "ejecuta el comando ls", "reinicia el servicio nginx", "cierra sesión",
])
async def test_system_requests_reach_the_planner(local, plan, message):
    async with client() as api:
        assert (await post(api, "r", message))["approval_kind"] == "command"
