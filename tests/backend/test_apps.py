import configparser
import socket
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from kore import apps
from kore.api import create_app
from kore.catalog import _writable_by_others
from kore.providers import ExternalProvider, FakeProvider, RoutedProvider

REQUEST = {"session_id": "p", "request_id": "r", "message": "kore puedes abrir steam"}


@pytest.fixture
async def desktop(tmp_path, monkeypatch):
    launches = []
    monkeypatch.setattr(apps, "_DIRECTORIES", (tmp_path,))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setenv("KORE_EXTERNAL_API_KEY", "private")
    monkeypatch.setitem(apps._NEW_WINDOWS, "com.microsoft.VSCode", ("/usr/bin/true", "--new-window"))
    for filename, name in (
        ("steam", "Steam"), ("clonehero", "Clone Hero"),
        ("google-chrome", "Google Chrome"),
        ("com.microsoft.VSCode", "Visual Studio Code"),
        ("org.kde.dolphin", "Dolphin"),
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
    approval = {"approval_id": response["approval_id"], "decision": "launch"}
    for change in (
        {"approval_id": "bad"}, {"decision": "desktop"}, {"decision": "apply"},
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


@pytest.mark.parametrize(
    ("recognized", "app_name"),
    [
        ("stim", "Steam"),
        ("es tim", "Steam"),
        ("ting", "Steam"),
        ("sean", "Steam"),
        ("clon hero", "Clone Hero"),
        ("clon jiro", "Clone Hero"),
        ("crom", "Google Chrome"),
        ("crome", "Google Chrome"),
    ],
)
async def test_speech_aliases_resolve_to_installed_apps(desktop, recognized, app_name):
    client, _, launches = desktop
    response = (await post(client, source="voice", message=f"abre {recognized}")).json()
    assert response["requires_approval"]
    assert app_name in response["approval_reason"]
    assert not launches


async def test_speech_aliases_work_in_application_groups(desktop):
    client, _, launches = desktop
    response = (await post(client, source="voice", message="abre stim, clon jiro y crom")).json()
    assert response["requires_approval"]
    assert "3 aplicaciones" in response["approval_reason"]
    assert all(name in response["approval_scope"] for name in ("Steam", "Clone Hero", "Google Chrome"))
    assert not launches


async def test_folder_name_alias_resolves_after_open_command_prefix(desktop):
    client, _, launches = desktop
    response = (await post(client, source="voice", message="abre la carpeta proyectos")).json()
    assert response["requires_approval"]
    assert "Dolphin" in response["approval_reason"]
    assert not launches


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
    provider.chat = provider.external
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
    args = {"message": message, "approval_id": response["approval_id"]}
    cancelled = (await post(client, decision="cancel", **args)).json()
    assert "cancelada" in cancelled["reply"]
    assert (await post(client, decision="launch", **args)).json() == cancelled
    assert not launches

    async def normal(turns):
        assert turns == [{"role": "user", "content": "hola"}]
        return "hola", "neutral"

    monkeypatch.setattr(provider.chat, "complete", normal)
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
    decision = {"decision": "launch", "approval_id": first["approval_id"]}
    assert (await post(client, **decision)).json()["error"]["code"] == "app_error"
    assert (await post(client, **decision)).json()["error"]["code"] == "approval_invalid"


@pytest.mark.parametrize("text", ["No abras Steam", "¿Qué es Steam?", "Ayer pude abrir Steam"])
async def test_no_launch_for_conversation(text):
    assert await apps.parse_launch(text) is None


def add_launcher(directory, key, name):
    path = directory / f"{key}.desktop"
    path.write_text(f"[Desktop Entry]\nType=Application\nName={name}\nExec=true\n")
    return path


async def test_exact_match_and_semantic_fallbacks_win_over_speech(desktop, tmp_path):
    add_launcher(tmp_path, "kitty", "Kitty")
    add_launcher(tmp_path, "crm", "CRM")
    add_launcher(tmp_path, "org.gnome.Nautilus", "Files")
    (tmp_path / "org.kde.dolphin.desktop").unlink()
    for voice in (True, False):
        group = await apps.parse_launch("abre terminal, CRM y explorador de archivos", voice=voice)
        assert [app.name for app in group.launches] == ["Kitty", "CRM", "Files"]


async def test_only_dictation_accepts_speech_aliases_and_normalizes_accents(desktop, tmp_path):
    client, _, launches = desktop
    add_launcher(tmp_path, "subnautica", "Subnautica")
    for text in ("su náutica", "su nautica", "stim", "crm"):
        assert (await post(client, message="abre " + text)).status_code == 409
    response = await post(client, message="abre su náutica y stim", source="voice")
    assert "Subnautica" in response.json()["approval_scope"]
    assert "Steam" in response.json()["approval_scope"]
    assert not launches


async def test_ambiguity_requires_id(desktop, tmp_path):
    add_launcher(tmp_path, "org.second", "Steam")
    add_launcher(tmp_path, "other1", "Editor")
    add_launcher(tmp_path, "other2", "Editor")
    assert (await apps.parse_launch("abre Steam")).desktop.stem == "steam"
    with pytest.raises(apps.AppError, match="varios lanzadores"):
        await apps.parse_launch("abre Editor")
    assert (await apps.parse_launch("abre other2.desktop")).desktop.stem == "other2"


@pytest.mark.parametrize("text", ["steam y y chrome", "steam, ,chrome", "steam y, chrome"])
async def test_reject_bad_separators(desktop, text):
    client, _, launches = desktop
    result = await post(client, message="abre " + text, source="voice")
    assert result.status_code == 409 and not launches


@pytest.mark.parametrize("text", [
    "Abre Visual Studio Code. Abre Visual Studio Code.", "abre visual studio code y vscode",
    "abre visual studio", "abre visual code", "abre studio code", "abre visual estudio code",
    "abre visual code, visual studio y code", "abre otra ventana de visual code",
])
async def test_many_names_open_one_app(desktop, text):
    action = await apps.parse_launch(text, voice=True)
    assert isinstance(action, apps.Launch) and action.name == "Visual Studio Code"


async def test_repeated_dictated_sentences_open_each_app_once(desktop):
    group = await apps.parse_launch("Abre Steam. Abre clone. Abre stim y google.", voice=True)
    assert [app.name for app in group.launches] == ["Steam", "Clone Hero", "Google Chrome"]


async def test_variants_never_guess_between_apps_or_from_generic_words(desktop, tmp_path):
    add_launcher(tmp_path, "epic", "Epic Games Launcher")
    add_launcher(tmp_path, "heroic", "Heroic Games Launcher")
    add_launcher(tmp_path, "org.kde.kmenuedit", "Menu Editor")
    assert (await apps.parse_launch("abre heroic")).desktop.stem == "heroic"
    with pytest.raises(apps.AppError, match="Epic Games Launcher, Heroic Games Launcher"):
        await apps.parse_launch("abre games launcher")
    with pytest.raises(apps.UnknownAppError):
        await apps.parse_launch("abre games launcher", voice=True)
    for text in ("abre el menú", "abre studio", "abre visual estudio code"):
        with pytest.raises(apps.AppError):
            await apps.parse_launch(text)


async def test_answering_a_repeated_name_does_not_fail(desktop):
    client, _, launches = desktop
    message = "Abre cosa rara. Abre cosa rara."
    assert "«cosa rara»" in (await ask(client, "1", message))["reply"]
    prompt = await ask(client, "2", "Visual Studio Code")
    assert prompt["approval_scope"].count("VSCode.desktop") == 1 and not launches


async def test_window_actions_accept_name_variants(desktop):
    assert "com.microsoft.vscode" in apps.window_names("visual code")


async def test_bounded_group_reads_each_launcher_once(desktop, tmp_path, monkeypatch):
    names = [f"app{i}" for i in range(apps.MAX_LAUNCHES + 1)]
    for name in names:
        add_launcher(tmp_path, name, name)
    reads = []
    original = configparser.ConfigParser.read

    def read(parser, path, **kwargs):
        reads.append(path)
        return original(parser, path, **kwargs)

    monkeypatch.setattr(configparser.ConfigParser, "read", read)
    group = await apps.parse_launch("abre " + " ".join(names[:-1]))
    assert len(group.launches) == apps.MAX_LAUNCHES
    assert sorted(reads) == sorted(tmp_path.glob("*.desktop"))
    with pytest.raises(apps.AppError, match="hasta"):
        await apps.parse_launch("abre " + " ".join(names))


async def test_removed_launcher_cancels_entire_group(desktop, tmp_path):
    client, _, launches = desktop
    message = "abre Steam y Chrome"
    approval = (await post(client, message=message)).json()
    (tmp_path / "google-chrome.desktop").unlink()
    result = await post(client, message=message, decision="launch", approval_id=approval["approval_id"])
    assert result.status_code == 409 and result.json()["error"]["code"] == "app_error"
    assert not launches


async def test_group_writable_launcher_is_not_eligible(desktop, tmp_path):
    (tmp_path / "steam.desktop").chmod(0o664)
    with pytest.raises(apps.AppError):
        await apps.parse_launch("abre steam")


async def test_wayland_and_direct_environment(desktop, monkeypatch):
    _, _, launches = desktop
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-test")
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "test-instance")
    monkeypatch.setenv("OTHER_API_KEY", "private")
    app = await apps.parse_launch("abre otra ventana de VS Code")
    with TemporaryDirectory() as runtime, socket.socket(socket.AF_UNIX) as display:
        monkeypatch.setenv("XDG_RUNTIME_DIR", runtime)
        with pytest.raises(apps.AppError, match="socket Wayland"):
            app.apply()
        assert not launches
        display.bind(runtime + "/wayland-test")
        app.apply()
    command, kwargs = launches[0]
    assert "--setenv=WAYLAND_DISPLAY" in command
    assert "--setenv=HYPRLAND_INSTANCE_SIGNATURE" in command
    assert kwargs["env"]["WAYLAND_DISPLAY"] == "wayland-test"
    assert "OTHER_API_KEY" not in kwargs["env"]


async def ask(client, rid, message, **extra):
    return (await post(client, request_id=rid, message=message, source="voice", **extra)).json()


async def test_unknown_dictated_app_is_learned_only_after_approval(desktop, tmp_path):
    client, _, launches = desktop
    path = tmp_path / "data/kore/app_aliases.json"
    question = await ask(client, "1", "abre seta rara")
    assert "seta rara" in question["reply"] and not question["requires_approval"]

    prompt = await ask(client, "2", "Steam")
    assert prompt["approval_kind"] == "launch" and "steam.desktop" in prompt["approval_scope"]
    await ask(client, "2", "Steam", decision="cancel", approval_id=prompt["approval_id"])
    assert not launches and not path.exists()

    await ask(client, "3", "abre seta rara")
    prompt = await ask(client, "4", "Steam")
    result = await ask(client, "4", "Steam", decision="launch", approval_id=prompt["approval_id"])
    assert result["ok"] and len(launches) == 1
    assert path.stat().st_mode & 0o777 == 0o600
    assert "Steam" in (await ask(client, "5", "abre seta rara"))["approval_reason"]
    assert (await post(client, request_id="6", message="abre seta rara")).status_code == 409


async def test_alias_question_never_traps_the_chat(desktop, monkeypatch):
    client, provider, launches = desktop

    async def normal(turns):
        assert turns == [{"role": "user", "content": "qué hora es"}]
        return "respuesta", "neutral"

    monkeypatch.setattr(provider.chat, "complete", normal)
    await ask(client, "1", "abre seta rara")
    assert "no abrí nada" in (await ask(client, "2", "Cancelar."))["reply"]
    await ask(client, "3", "abre seta rara")
    assert (await ask(client, "4", "qué hora es"))["reply"] == "respuesta"
    assert not launches


async def test_several_unknown_apps_are_asked_one_by_one(desktop):
    client, _, launches = desktop
    assert "seta rara" in (await ask(client, "1", "abre seta rara y cosa nueva"))["reply"]
    assert "cosa nueva" in (await ask(client, "2", "Steam"))["reply"]
    prompt = await ask(client, "3", "Chrome")
    assert "Steam" in prompt["approval_scope"] and "Google Chrome" in prompt["approval_scope"]
    assert not launches
    result = await ask(client, "3", "Chrome", decision="launch", approval_id=prompt["approval_id"])
    assert result["ok"] and len(launches) == 2


async def test_unsaved_alias_does_not_hide_a_successful_launch(desktop, monkeypatch):
    client, _, launches = desktop

    def full(*args):
        raise OSError("disk full")

    monkeypatch.setattr(apps, "write_private", full)
    await ask(client, "1", "abre seta rara")
    prompt = await ask(client, "2", "Steam")
    result = await ask(client, "2", "Steam", decision="launch", approval_id=prompt["approval_id"])
    assert result["ok"] and "No pude guardar" in result["reply"] and len(launches) == 1


async def test_question_offers_options_and_learns_the_choice(desktop, tmp_path):
    client, _, launches = desktop
    question = (await ask(client, "1", "abre visual estudio"))["question"]
    first = question["options"][0]
    assert first == {"id": "com.microsoft.VSCode", "label": "Visual Studio Code"} and question["suggested"] >= 1
    assert len(question["options"]) == 5  # Every launcher can still be found.
    for bad in ({"question_id": "otra"}, {"answer": "no-instalada"}, {"question_id": None}):
        assert not (await ask(client, "2", first["label"], **{
            "question_id": question["id"], "answer": first["id"], **bad}))["ok"]
    prompt = await ask(client, "2", first["label"], question_id=question["id"], answer=first["id"])
    assert "com.microsoft.VSCode.desktop" in prompt["approval_scope"] and prompt["question"] is None
    assert (await ask(client, "2", first["label"], decision="launch", approval_id=prompt["approval_id"]))["ok"]
    assert len(launches) == 1
    # The learned ID keeps its case and works without asking again.
    assert "Visual Studio Code" in (await ask(client, "3", "abre visual estudio"))["approval_reason"]


async def test_partial_name_asks_again_instead_of_reaching_the_chat(desktop):
    client, _, launches = desktop
    await ask(client, "1", "abre seta rara")
    again = await ask(client, "2", "visual stud")
    assert again["question"]["options"][0]["id"] == "com.microsoft.VSCode" and not launches
    assert "Visual Studio Code" in (await ask(client, "3", "vscode"))["approval_reason"]


@pytest.mark.parametrize(("mode", "gid", "writable"), [
    (0o100775, 0, False), (0o100775, 1000, True), (0o100666, 0, True), (0o100644, 1000, False),
])
def test_root_group_launchers_are_trusted(mode, gid, writable):
    assert _writable_by_others(SimpleNamespace(st_mode=mode, st_gid=gid)) is writable
