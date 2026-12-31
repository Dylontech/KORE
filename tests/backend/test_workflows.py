import json
import socket
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from httpx import ASGITransport, AsyncClient

from kore import apps, hyprland
from kore.api import create_app
from kore.catalog import AppError
from kore.providers import FakeProvider, RoutedProvider

SAVE = "guarda rutina trabajo: ve al escritorio 2; abre terminal; mueve la ventana de kitty al monitor DP-1"
RUN = "ejecuta rutina trabajo"


def client():
    app = create_app(RoutedProvider(FakeProvider(), None))
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://kore")


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(apps, "_DIRECTORIES", (tmp_path,))
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("DISPLAY", ":99")
    (tmp_path / "kitty.desktop").write_text("[Desktop Entry]\nType=Application\nName=Kitty\nExec=kitty\n")
    calls = []

    async def no_chat(*args, **kwargs):
        pytest.fail("Una rutina no debe consultar el chat")

    def ipc(*args, session_environment=None):
        if args == ("-j", "clients"):
            return '[{"address":"0xabc123","class":"Kitty","mapped":true}]'
        if args == ("-j", "monitors"):
            return '[{"name":"DP-1"}]'
        assert args[0] == "dispatch"
        calls.append(args[1])
        return "ok"

    monkeypatch.setattr(FakeProvider, "complete", no_chat)
    monkeypatch.setattr(hyprland, "_session", dict)
    monkeypatch.setattr(hyprland, "_hyprctl", ipc)
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: calls.append(argv))
    return calls


async def request(api, rid, text, **extra):
    return (await api.post("/v1/chat", json={
        "session_id": "test", "request_id": rid, "message": text, **extra,
    })).json()


async def authorize(api, rid, text):
    prompt = await request(api, rid, text)
    return await request(api, rid, text, approval_id=prompt["approval_id"], decision=prompt["approval_kind"])


async def test_grant_restart_execute_revoke(local, tmp_path, monkeypatch):
    async with client() as api:
        prompt = await request(api, "s", SAVE)
        assert prompt["approval_kind"] == "routine" and "persistente" in prompt["reply"]
        assert "kitty.desktop" in prompt["approval_scope"] and "monitor dp-1" in prompt["approval_scope"]
        wrong = await request(api, "s", SAVE, decision="launch", approval_id=prompt["approval_id"])
        assert wrong["error"]["code"] == "approval_invalid" and not local
        assert (await authorize(api, "s", SAVE))["ok"]
        assert not local
        path = tmp_path / "kore/routines.json"
        assert path.stat().st_mode & 0o777 == 0o600
        assert "command" not in path.read_text() and "approval_id" not in path.read_text()
    async with client() as api:
        assert "kitty.desktop" in (await request(api, "list", "mis rutinas"))["reply"]
        assert (await request(api, "r", RUN))["requires_approval"] is False
        assert (await request(api, "r", RUN))["ok"]  # same turn never doubles the launch
        assert len(local) == 3
        assert local[0] == 'hl.dsp.focus({ workspace = "2" })'
        assert local[1][-3:] == ["/usr/bin/gio", "launch", str(tmp_path / "kitty.desktop")]
        assert local[2] == 'hl.dsp.window.move({ window = "address:0xabc123", monitor = "DP-1", follow = false })'
        assert not (await authorize(api, "new", "guarda rutina trabajo: ve al escritorio 3"))["ok"]
        assert (await authorize(api, "revoke", "olvida rutina trabajo"))["ok"]
        assert not (await request(api, "again", RUN))["ok"] and len(local) == 3

        async def normal(self, turns):
            assert turns == [{"role": "user", "content": "hola"}]
            return "hola", "neutral"

        monkeypatch.setattr(FakeProvider, "complete", normal)
        assert (await request(api, "chat", "hola"))["ok"]


async def test_spoken_routine_asks_every_time(local):
    async with client() as api:
        assert (await authorize(api, "s", SAVE))["ok"]
        prompt = await request(api, "v", RUN, source="voice")
        assert prompt["requires_approval"] and prompt["approval_kind"] == "desktop"
        assert "kitty.desktop" in prompt["approval_scope"] and not local
        cancel = {"source": "voice", "decision": "cancel", "approval_id": prompt["approval_id"]}
        assert (await request(api, "v", RUN, **cancel))["ok"] and not local
        prompt = await request(api, "v2", RUN, source="voice")
        run = {"source": "voice", "decision": "desktop", "approval_id": prompt["approval_id"]}
        assert (await request(api, "v2", RUN, **run))["ok"] and len(local) == 3
        assert (await request(api, "v3", RUN, source="voice"))["requires_approval"]
        assert len(local) == 3


async def test_unknown_app_in_spoken_routine_does_not_start_a_question(local, monkeypatch):
    async def normal(self, turns):
        return "respuesta", "neutral"

    async with client() as api:
        result = await request(api, "s", "guarda rutina prueba: abre seta rara", source="voice")
        assert result["error"]["code"] == "app_error"
        monkeypatch.setattr(FakeProvider, "complete", normal)
        assert (await request(api, "n", "kitty"))["reply"] == "respuesta"


async def test_cancel_or_changed_launcher_never_grants(local, tmp_path):
    async with client() as api:
        prompt = await request(api, "s", SAVE)
        await request(api, "s", SAVE, decision="cancel", approval_id=prompt["approval_id"])
        assert not (await request(api, "r", RUN))["ok"]
        await request(api, "s2", SAVE)
        launcher = tmp_path / "kitty.desktop"
        launcher.write_text(launcher.read_text() + "Comment=changed\n")
        assert not (await authorize(api, "s2", SAVE))["ok"]
        assert (await authorize(api, "s3", SAVE))["ok"]
        launcher.unlink()
        assert not (await request(api, "r2", RUN))["ok"]
        assert not local  # even the preceding workspace switch is skipped


@pytest.mark.parametrize("bad", [
    "abre terminal; abre terminal", "abre terminal; /web noticias", "ejecuta rutina trabajo",
    "borra datos", "abre /usr/bin/kitty", "abre terminal; ", "ve al escritorio 1; " * 8 + "abre terminal",
    'mueve la ventana de kitty al monitor DP-1");', "ve al escritorio 0", "ve al escritorio 1000",
])
async def test_invalid_plans_fail_locally(local, bad):
    async with client() as api:
        response = await request(api, "bad", "guarda rutina prueba: " + bad)
        assert response["error"]["code"] == "app_error"
        assert not local


@pytest.mark.parametrize("change", [{"command": "untrusted"}, {"workspace": 3}])
async def test_invalid_registry_does_not_issue_commands(local, tmp_path, change):
    async with client() as api:
        await authorize(api, "s", SAVE)
        path = tmp_path / "kore/routines.json"
        data = json.loads(path.read_text())
        next(iter(data["routines"].values()))["steps"][0].update(change)
        path.write_text(json.dumps(data))
        assert not (await request(api, "r", RUN))["ok"] and not local


async def test_spoken_routine_preflights_monitors_before_launch(local):
    async with client() as api:
        text = "guarda rutina trabajo para abrir terminal y luego mueve el escritorio dos al monitor DP-2"
        prompt = await request(api, "s", text, source="voice")
        assert "escritorio 2" in prompt["approval_scope"]
        assert (await authorize(api, "s", text))["ok"]
        assert not (await request(api, "r", RUN))["ok"] and not local


async def test_revocation_stops_subsequent_steps(local, tmp_path, monkeypatch):
    def revoke_on_first_step(*args, session_environment=None):
        assert args[0] == "dispatch"
        (tmp_path / "kore/routines.json").unlink()
        return "ok"

    async with client() as api:
        text = "guarda rutina trabajo: ve al escritorio 3; abre terminal"
        assert (await authorize(api, "save", text))["ok"]
        monkeypatch.setattr(hyprland, "_hyprctl", revoke_on_first_step)
        result = await request(api, "run", RUN)
        assert "Paso 2" in result["error"]["message"] and not local


@pytest.mark.parametrize(("message", "expected"), [
    ("enfoca el monitor DP-1", 'hl.dsp.focus({ monitor = "DP-1" })'),
    ("mueve el workspace 3 al monitor DP-1", 'hl.dsp.workspace.move({ workspace = "3", monitor = "DP-1" })'),
    ("mueve la ventana de kitty al escritorio 4",
     'hl.dsp.window.move({ window = "address:0xabc123", workspace = "4", follow = false })'),
])
async def test_direct_dispatch_needs_a_fresh_approval(local, message, expected):
    async with client() as api:
        assert (await request(api, "r", message))["approval_kind"] == "desktop"
        assert not local
        assert (await authorize(api, "r", message))["ok"]
        assert (await request(api, "other", message))["requires_approval"]
        assert local == [expected]


@pytest.mark.parametrize(("message", "target"), [
    ("abre kitty en el escritorio 4", 'workspace = "4"'),
    ("Kore, ¿puedes abrir kitty en el workspace cuatro, por favor?", 'workspace = "4"'),
    ("abre otra ventana de kitty en el monitor dp-1", 'monitor = "DP-1"'),
])
@pytest.mark.parametrize("source", ["text", "voice"])
async def test_open_on_a_workspace_without_a_model(local, message, target, source):
    async with client() as api:
        prompt = await request(api, "r", message, source=source)
        assert prompt["approval_kind"] == "launch" and "Enfocar el" in prompt["approval_scope"] and not local
        done = await request(api, "r", message, source=source, approval_id=prompt["approval_id"], decision="launch")
    assert done["ok"] and len(local) == 2
    assert local[0] == f"hl.dsp.focus({{ {target} }})" and "kitty" in local[1][-1]


async def test_open_on_a_missing_place_opens_nothing(local):
    async with client() as api:
        assert not (await authorize(api, "r", "abre kitty en el monitor HDMI-9"))["ok"]
        assert not (await request(api, "s", "abre kitty en el escritorio 0"))["ok"]
    assert not local


@pytest.mark.parametrize(("message", "names"), [
    ("mueve a chrome a el escritorio 5", ("chrome",)),
    ("Kore, mueve a Chrome y a la terminal al escritorio cinco", ("chrome", "terminal")),
    ("pasa a la ventana de chrome en el escritorio 5", ("chrome",)),
    ("manda a esta ventana hacia el escritorio 5", ()),
    ("mueve audacity a escritorio 5", ("audacity",)),
])
def test_personal_a_is_not_part_of_the_name(message, names):
    step = hyprland.parse_desktop(message)
    assert (step.operation, step.apps, step.workspace) == ("move", names, 5)


@pytest.mark.parametrize("message", ["cierra a esta pestaña", "mueve a el archivo notas al escritorio 5"])
def test_personal_a_does_not_turn_other_things_into_programs(message):
    assert hyprland.parse_desktop(message) is None


@pytest.mark.parametrize("addresses", [[], ["0x12", "0x22"], ['0x1"; bad'], [None]])
def test_window_requires_a_unique_verified_address(monkeypatch, addresses):
    def ipc(*args, session_environment=None):
        assert args == ("-j", "clients")
        return json.dumps([dict(mapped=True, address=a, **{"class": "kitty"}) for a in addresses])

    monkeypatch.setattr(hyprland, "_hyprctl", ipc)
    with pytest.raises(AppError, match="una sola ventana"):
        hyprland.parse_desktop("mueve la ventana de kitty al escritorio 2").apply()


def test_hyprctl_uses_current_instance_only(monkeypatch):
    calls = []

    def dispatch(argv, **kwargs):
        assert "KORE_STT_API_KEY" not in kwargs["env"]
        assert kwargs["timeout"] == 2 and not kwargs.get("shell")
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "ok\n")

    monkeypatch.setattr(subprocess, "run", dispatch)
    monkeypatch.setenv("KORE_STT_API_KEY", "private")
    monkeypatch.setenv("WAYLAND_DISPLAY", "w")
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
    with TemporaryDirectory() as root, socket.socket(socket.AF_UNIX) as display, socket.socket(socket.AF_UNIX) as ipc:
        monkeypatch.setenv("XDG_RUNTIME_DIR", root)
        display.bind(root + "/w")
        step = hyprland.parse_desktop("ve al escritorio 2")
        with pytest.raises(AppError):
            step.apply()
        monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "test")
        with pytest.raises(AppError):
            step.apply()
        assert not calls
        (Path(root) / "hypr/test").mkdir(parents=True)
        ipc.bind(root + "/hypr/test/.socket.sock")
        step.apply()
        assert calls == [["/usr/bin/hyprctl", "dispatch", 'hl.dsp.focus({ workspace = "2" })']]
