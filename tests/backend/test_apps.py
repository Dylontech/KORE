import subprocess

import pytest
from httpx import ASGITransport, AsyncClient

from kore import apps
from kore.api import create_app
from kore.providers import ExternalProvider, FakeProvider, RoutedProvider


REQUEST = {"session_id": "p", "request_id": "r", "message": "kore puedes abrir steam"}


@pytest.fixture
async def desktop(tmp_path, monkeypatch):
    launches = []
    monkeypatch.setattr(apps, "_DIRECTORIES", (tmp_path,))
    monkeypatch.setenv("WAYLAND_DISPLAY", "test")
    monkeypatch.setenv("KORE_EXTERNAL_API_KEY", "private")
    monkeypatch.setitem(apps._NEW_WINDOWS, "com.microsoft.VSCode", ("/usr/bin/true", "--new-window"))
    for filename, name in (
        ("steam", "Steam"), ("clonehero", "Clone Hero"),
        ("google-chrome", "Google Chrome"),
        ("com.microsoft.VSCode", "Visual Studio Code"),
    ):
        (tmp_path / f"{filename}.desktop").write_text(
            f"[Desktop Entry]\nType=Application\nName={name}\nExec=/usr/bin/true %U\n"
        )

    def run(command, **kwargs):
        launches.append((command, kwargs))

    async def no_model(*args, **kwargs):
        pytest.fail("No se debe contactar un modelo para abrir aplicaciones")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(FakeProvider, "complete", no_model)
    monkeypatch.setattr(ExternalProvider, "complete", no_model)
    provider = RoutedProvider(FakeProvider(), None)
    async with AsyncClient(transport=ASGITransport(app=create_app(provider)), base_url="http://kore") as client:
        yield client, provider, launches


async def post(client, **changes):
    return await client.post("/v1/chat", json={**REQUEST, **changes})


async def test_local_steam_approval_without_api_and_single_launch(desktop, tmp_path):
    client, _, launches = desktop
    response = (await post(client)).json()
    assert response["approval_kind"] == "launch" and response["requires_approval"]
    assert "Steam" in response["approval_reason"] and "steam.desktop" in response["approval_scope"]
    assert (await post(client)).json() == response
    approval = dict(approval_id=response["approval_id"], decision="launch")
    for change in (
        {"approval_id": "bad"}, {"decision": "send"}, {"decision": "apply"},
        {"session_id": "other"}, {"request_id": "other"}, {"message": "abre otra terminal"},
        {"external_approved": True},
    ):
        assert (await post(client, **{**approval, **change})).status_code == 409
    assert (await post(client, external_approved=True)).status_code == 409
    assert (await post(client, **approval, command="other")).status_code == 422
    assert not launches
    result = (await post(client, **approval)).json()
    assert "Steam" in result["reply"] and not result["requires_approval"]
    assert (await post(client, **approval)).json() == result
    assert len(launches) == 1
    command, kwargs = launches[0]
    assert command[-3:] == ["/usr/bin/gio", "launch", str(tmp_path / "steam.desktop")]
    assert not kwargs.get("shell") and "KORE_EXTERNAL_API_KEY" not in kwargs["env"]


async def test_multiple_apps_share_one_approval(desktop):
    client, _, launches = desktop
    message = "abre Steam Clone Hero y Chrome"
    approval = (await post(client, message=message)).json()
    assert approval["approval_kind"] == "launch" and approval["requires_approval"]
    assert "3 aplicaciones" in approval["approval_reason"]
    assert all(
        name in approval["approval_scope"]
        for name in ("Steam", "Clone Hero", "Google Chrome")
    )
    assert not launches

    result = await post(
        client, message=message, decision="launch", approval_id=approval["approval_id"]
    )
    assert result.is_success
    assert len(launches) == 3


async def test_multiple_apps_are_all_validated_before_launch(desktop, tmp_path):
    client, _, launches = desktop
    message = "abre Steam, Clone Hero y Chrome"
    approval = (await post(client, message=message)).json()
    assert approval["requires_approval"]
    (tmp_path / "clonehero.desktop").write_text("changed")

    result = await post(
        client, message=message, decision="launch", approval_id=approval["approval_id"]
    )
    assert result.json()["error"]["code"] == "app_error"
    assert not launches


async def test_multiple_apps_report_partial_start(desktop, monkeypatch):
    client, _, launches = desktop
    message = "abre Steam, Clone Hero y Chrome"
    approval = (await post(client, message=message)).json()

    def fail_clone_hero(command, **kwargs):
        if "clonehero.desktop" in command[-1]:
            raise subprocess.CalledProcessError(1, command)
        launches.append(command)

    monkeypatch.setattr(apps.subprocess, "run", fail_clone_hero)
    result = await post(
        client, message=message, decision="launch", approval_id=approval["approval_id"]
    )
    assert result.json()["error"]["code"] == "app_error"
    assert "Steam" in result.json()["error"]["message"]
    assert len(launches) == 1


@pytest.mark.parametrize("message", [
    "Kore, ¿podrías abrir otra ventana de VS Code?",
    "abre una nueva instancia de Visual Studio Code",
    "ábreme vscode en una ventana nueva, por favor",
])
async def test_fixed_new_window_and_no_external_call(desktop, message):
    client, provider, launches = desktop
    provider.external = ExternalProvider("https://example.invalid", "advanced", "key")
    provider.local = provider.external
    first = (await post(client, message=message)).json()
    assert first["approval_kind"] == "launch" and "ventana nueva" in first["approval_scope"]
    assert not launches
    response = await post(client, message=message, decision="launch", approval_id=first["approval_id"])
    assert response.is_success
    assert launches[0][0][-2:] == ["/usr/bin/true", "--new-window"]


async def test_cancel_single_instance_and_no_history_leak(desktop, monkeypatch):
    client, provider, launches = desktop
    message = "abre otra instancia de Steam"
    response = (await post(client, message=message)).json()
    assert "reutilizar" in response["approval_scope"]
    args = dict(message=message, approval_id=response["approval_id"])
    cancelled = (await post(client, decision="cancel", **args)).json()
    assert "cancelada" in cancelled["reply"]
    assert (await post(client, decision="launch", **args)).json() == cancelled
    assert not launches

    async def normal(turns):
        assert turns == [{"role": "user", "content": "hola"}]
        return "hola", "neutral"

    monkeypatch.setattr(provider.local, "complete", normal)
    assert (await post(client, request_id="later", message="hola")).is_success


@pytest.mark.parametrize("message", [
    "abre steam; otra cosa", "abre /usr/bin/steam", "abre steam --help",
    "abre desconocida", "abre steam y abre Visual Studio Code", "abre oculta",
    "abre Steam y", "abre y Chrome", "abre Steam, desconocida y Chrome",
])
async def test_no_unknown_apps_arguments_chains_or_hidden_entries(desktop, tmp_path, message):
    client, _, launches = desktop
    (tmp_path / "oculta.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Oculta\nNoDisplay=true\nExec=true\n"
    )
    response = await post(client, message=message)
    assert response.json()["error"]["code"] == "app_error"
    assert not launches


async def test_launcher_changed_between_review_and_approval(desktop, tmp_path):
    client, _, launches = desktop
    response = (await post(client)).json()
    (tmp_path / "steam.desktop").write_text("changed")
    result = await post(client, decision="launch", approval_id=response["approval_id"])
    assert result.json()["error"]["code"] == "app_error" and not launches


async def test_failed_launch_consumes_token(desktop, monkeypatch):
    client, _, _ = desktop
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "systemd-run")
    monkeypatch.setattr(subprocess, "run", fail)
    first = (await post(client)).json()
    decision = dict(decision="launch", approval_id=first["approval_id"])
    assert (await post(client, **decision)).json()["error"]["code"] == "app_error"
    assert (await post(client, **decision)).json()["error"]["code"] == "approval_invalid"


@pytest.mark.parametrize("text", ["No abras Steam", "¿Qué es Steam?", "Ayer pude abrir Steam"])
async def test_no_launch_for_conversation(text):
    assert await apps.parse_launch(text) is None
