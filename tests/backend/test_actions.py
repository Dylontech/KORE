import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from kore.api import create_app
from kore.config import Settings, load_settings
from kore.files import FileAction, FileError, Proposal
from kore.providers import ADVANCED_PROMPT, ExternalProvider, FakeProvider, RoutedProvider

REQUEST = {"session_id": "panel", "request_id": "action", "message": "Crea notas.txt con hola"}


@pytest.fixture
async def chat(tmp_path, monkeypatch):
    monkeypatch.setenv("KORE_FILES_ROOT", str(tmp_path))
    monkeypatch.setattr("kore.config._config_path", lambda: tmp_path / "config.toml")
    calls = []
    plan = {"action": "create", "path": "notas.txt", "content": "hola"}

    async def complete(self, turns, *, prompt):
        assert prompt == ADVANCED_PROMPT
        calls.append(turns)
        return json.dumps(plan), "neutral"

    monkeypatch.setattr(ExternalProvider, "complete", complete)
    provider = RoutedProvider(FakeProvider(), ExternalProvider("https://api.example", "large", "secret"), Settings(provider="fake"))
    async with AsyncClient(transport=ASGITransport(app=create_app(provider)), base_url="http://kore") as client:
        yield client, calls, plan


async def post(client, **changes):
    return await client.post("/v1/chat", json={**REQUEST, **changes})


async def propose(client):
    response = (await post(client)).json()
    assert response["approval_kind"] == "apply"
    return response


async def test_changes_need_one_consent_and_run_once(chat, tmp_path):
    client, calls, _ = chat
    await post(client, request_id="previous", message="algo privado")
    assert (await post(client, external_approved=True)).status_code == 409
    second = await propose(client)
    assert "large" in second["approval_reason"] and "secret" not in str(second)
    assert (await post(client)).json() == second
    path = tmp_path / "notas.txt"
    assert str(path) in second["approval_scope"] and "hola" in second["approval_scope"]
    assert calls == [[{"role": "user", "content": REQUEST["message"]}]]
    assert not path.exists()
    approval = {"decision": "apply", "approval_id": second["approval_id"]}
    for change in [
        {"session_id": "another"}, {"request_id": "changed"}, {"message": "otro"},
        {"approval_id": "bad"}, {"decision": "launch"},
    ]:
        assert (await post(client, **{**approval, **change})).status_code == 409
    assert (await post(client, **{**approval, "decision": "send"})).status_code == 422
    assert (await post(client, external_approved=True)).status_code == 409
    assert (await post(client, decision="apply", approval_id=second["approval_id"], path="otro")).status_code == 422
    assert not path.exists()
    result = (await post(client, **approval)).json()
    assert "Cambio realizado" in result["reply"] and path.read_text() == "hola"
    path.write_text("otro")
    assert (await post(client, **approval)).json() == result
    assert path.read_text() == "otro" and len(calls) == 1
    normal = (await post(client, request_id="normal", message="¿qué tal?")).json()
    assert normal["provider"] == "fake" and len(calls) == 1


async def test_rejection_is_final(chat, tmp_path):
    client, calls, _ = chat
    token = (await propose(client))["approval_id"]
    result = (await post(client, decision="cancel", approval_id=token)).json()
    assert "cancelada" in result["reply"]
    assert (await post(client, decision="apply", approval_id=token)).json() == result
    assert len(calls) == 1
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("reason", ["clear", "expire", "settings", "new"])
async def test_approval_invalidation(chat, reason, tmp_path, monkeypatch):
    client, _, _ = chat
    token = (await propose(client))["approval_id"]
    if reason == "clear":
        await client.post("/v1/clear", json={"session_id": "panel"})
    elif reason == "expire":
        import kore.core
        now = kore.core.time.monotonic()
        monkeypatch.setattr(kore.core.time, "monotonic", lambda: now + 301)
    elif reason == "settings":
        await client.put("/v1/settings", json={"provider": "gpt", "model": "small"})
    else:
        await post(client, request_id="other", message="hola")
    assert (await post(client, decision="apply", approval_id=token)).status_code == 409
    assert not (tmp_path / "notas.txt").exists()


@pytest.mark.parametrize("plan", [
    {"action": "shell", "command": "id"},
    {"action": "create", "path": "../escape", "content": "x"},
    {"action": "create", "path": "/etc/notas", "content": "x"},
    {"action": "create", "path": "notas", "content": "x", "extra": "y"},
    {"action": "move", "path": "notas"},
    {"action": "delete", "path": "folder"},
    {"action": "delete", "path": "link"},
    {"action": "create", "path": "linked/notas", "content": "x"},
])
async def test_unsafe_proposals_fail_closed(chat, plan, tmp_path):
    client, _, reply = chat
    reply.clear()
    reply.update(plan)
    (tmp_path / "folder").mkdir()
    (tmp_path / "link").symlink_to("folder")
    (tmp_path / "linked").symlink_to(tmp_path.parent)
    response = await post(client)
    assert response.json()["error"]["code"] == "file_error"
    assert (tmp_path / "link").is_symlink()


def test_file_operations(monkeypatch, tmp_path):
    monkeypatch.setenv("KORE_FILES_ROOT", str(tmp_path))

    def run(action, path, **kwargs):
        proposal = Proposal.prepare(FileAction(action=action, path=path, **kwargs))
        assert str(tmp_path / path) in proposal.preview()
        return proposal.apply()

    run("mkdir", "work")
    run("create", "work/a", content="uno")
    run("append", "work/a", content=" dos")
    run("replace", "work/a", find="uno", content="1")
    run("copy", "work/a", destination="b")
    assert (tmp_path / "b").read_text() == "1 dos"
    with pytest.raises(FileError):
        run("move", "work/a", destination="b")
    run("move", "work/a", destination="work/c")
    assert not (tmp_path / "work/a").exists()
    run("write", "work/c", content="tres")
    deleted = run("delete", "work/c")
    assert not (tmp_path / "work/c").exists()
    recovered = Path(deleted.split(" → ")[1])
    assert recovered.parent == tmp_path / ".kore-trash" and recovered.read_text() == "tres"


@pytest.mark.parametrize("change", ["edit", "symlink", "parent"])
def test_conflict_prevents_writes(monkeypatch, tmp_path, change):
    monkeypatch.setenv("KORE_FILES_ROOT", str(tmp_path))
    folder = tmp_path / "folder"
    folder.mkdir()
    path = folder / "file"
    path.write_text("original")
    proposal = Proposal.prepare(FileAction(action="write", path="folder/file", content="new"))
    if change == "edit":
        path.write_text("other")
    elif change == "symlink":
        path.rename(folder / "old")
        path.symlink_to("old")
    else:
        folder.rename(tmp_path / "old")
        folder.symlink_to("old")
    with pytest.raises((FileError, OSError)):
        proposal.apply()
    assert path.read_text() != "new"


async def test_advanced_settings_keep_chat_and_custom_key(chat, monkeypatch):
    client, _, _ = chat
    monkeypatch.delenv("KORE_PROVIDER", raising=False)
    await client.put("/v1/settings", json={"provider": "deepseek", "model": "small"})
    response = await client.put("/v1/settings", json={
        "provider": "gemini", "model": "advanced", "endpoint": "https://api.example/v1",
        "api_key": "dummy", "advanced_only": True,
    })
    assert response.json()["provider"] == "deepseek" and response.json()["advanced_key_set"]
    assert "dummy" not in response.text
    provider = RoutedProvider(FakeProvider(), None)
    provider.configure(load_settings())
    assert provider.chat.model == "small"
    assert provider.external.name == "gemini" and provider.external.api_key == "dummy"
    for message in ("hola", "¿Qué crees que significa esto?"):
        assert provider.planner(message) is None
    for message in ("Borra datos.txt", "renombra a.txt", "analiza este algoritmo", "/api ayuda"):
        assert provider.planner(message) is provider.external


@pytest.mark.parametrize(("extra", "expected"), [
    ('advanced_provider = "gemini"\nadvanced_model = "pro"\nadvanced_url = "https://api.example/v1"\n',
     ("gemini", "pro", "https://api.example/v1")),
    ("", ("deepseek", None, "https://api.deepseek.com/v1")),
])
def test_unsupported_saved_provider_moves_to_the_saved_api(tmp_path, monkeypatch, extra, expected):
    monkeypatch.setattr("kore.config._config_path", lambda: tmp_path / "config.toml")
    monkeypatch.delenv("KORE_PROVIDER", raising=False)
    (tmp_path / "config.toml").write_text('provider = "retirado"\nmodel = "viejo"\n' + extra)
    settings = load_settings()
    assert (settings.provider, settings.external_model, settings.external_url) == expected
    assert settings.model is None


async def test_cancelled_change_never_reaches_later_history(chat, monkeypatch):
    client, calls, _ = chat
    await client.put("/v1/settings", json={"provider": "gpt", "model": "chat-model"})
    token = (await propose(client))["approval_id"]
    await post(client, decision="cancel", approval_id=token)
    calls.clear()

    async def normal_chat(self, turns):
        calls.append(turns)
        return "hola", "neutral"

    monkeypatch.setattr(ExternalProvider, "complete", normal_chat)
    await post(client, request_id="later", message="hola")
    assert calls == [[{"role": "user", "content": "hola"}]]


@pytest.mark.parametrize("message", [
    "puedes hacer un login de ejemplo de html",
    "¿Me puedes hacer una página web?",
    "Hazme un formulario de inicio de sesión",
    "Genera un ejemplo de código en Python",
])
async def test_code_requests_use_advanced_api_directly(chat, message, monkeypatch):
    client, calls, _ = chat

    async def answer(self, turns, *, prompt):
        calls.append(turns)
        return "listo", "neutral"

    monkeypatch.setattr(ExternalProvider, "complete", answer)
    response = (await post(client, message=message)).json()
    assert response["reply"] == "listo" and not response["requires_approval"]
    assert calls == [[{"role": "user", "content": message}]]


async def test_advanced_task_keeps_context_only_on_the_same_api(chat, monkeypatch):
    client, calls, _ = chat

    async def answer(self, turns, *, prompt=None):
        calls.append((self.url, [turn["content"] for turn in turns]))
        return "listo", "neutral"

    monkeypatch.setattr(ExternalProvider, "complete", answer)
    await client.put("/v1/settings", json={"provider": "gpt", "model": "chat"})
    await post(client, request_id="1", message="hola")
    await post(client, request_id="2", message="genera un script")
    await post(client, request_id="3", message="gracias")
    assert calls[1][1] == ["hola", "listo", "genera un script"]
    assert calls[2][1] == ["hola", "listo", "genera un script", "listo", "gracias"]
    calls.clear()
    await client.put("/v1/settings", json={"provider": "gemini", "model": "pro", "advanced_only": True})
    await post(client, request_id="4", message="privado")
    await post(client, request_id="5", message="genera un script")
    await post(client, request_id="6", message="gracias")
    assert "googleapis" in calls[1][0] and calls[1][1] == ["genera un script"]
    assert calls[2][1] == ["privado", "listo", "gracias"]


async def test_edit_rewinds_context_and_retries_without_repeating(chat, monkeypatch):
    client, _, _ = chat
    seen = []

    async def complete(self, turns):
        seen.append([turn["content"] for turn in turns])
        return "respuesta", "neutral"

    monkeypatch.setattr(FakeProvider, "complete", complete)
    for turn in ("antes", "original", "posterior"):
        await post(client, request_id=turn, message=turn)
    edit = {"request_id": "correccion", "message": "corregido", "resume_after": "antes"}
    assert (await post(client, **edit)).is_success
    assert seen[-1] == ["antes", "respuesta", "corregido"]
    await post(client, **edit)
    assert len(seen) == 4
    await post(client, request_id="otro", message="continúa")
    assert seen[-1] == ["antes", "respuesta", "corregido", "respuesta", "continúa"]
    await post(client, request_id="inicio", message="nuevo inicio", resume_after="")
    assert seen[-1] == ["nuevo inicio"]


async def test_edit_needs_fresh_approvals(chat, tmp_path):
    client, calls, _ = chat
    old = await propose(client)
    edit = {"request_id": "correccion", "message": "Crea otro.txt", "resume_after": ""}
    new = (await post(client, **edit)).json()
    assert new["approval_kind"] == "apply" and new["approval_id"] != old["approval_id"]
    assert (await post(client, decision="apply", approval_id=old["approval_id"])).status_code == 409
    assert len(calls) == 2 and not list(tmp_path.iterdir())


@pytest.mark.parametrize("folder", ["documentos", "~/documentos", "Documents", "absolute"])
async def test_documents_alias_uses_real_path_only_after_confirmation(chat, tmp_path, monkeypatch, folder):
    client, calls, plan = chat
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    (tmp_path / ".config").mkdir()
    (tmp_path / ".config/user-dirs.dirs").write_text('XDG_DOCUMENTS_DIR="$HOME/Documentos"\n')
    docs = tmp_path / "Documentos"
    docs.mkdir()
    if folder == "absolute":
        folder = str(tmp_path / "documentos")
    plan.update(path=f"{folder}/login.html", content="<form></form>")
    message = f"crea un archivo html con un login de ejemplo en {folder}"
    review = (await post(client, message=message)).json()
    assert review["approval_kind"] == "apply"
    target = docs / "login.html"
    assert str(target) in review["approval_scope"] and not target.exists()
    result = await post(client, message=message, decision="apply", approval_id=review["approval_id"])
    assert result.is_success and target.read_text() == "<form></form>"
    assert not (tmp_path / "documentos").exists() and len(calls) == 1


def test_documents_respects_custom_xdg_exact_paths_and_confinement(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KORE_FILES_ROOT", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    config = tmp_path / "user-dirs.dirs"
    config.write_text('XDG_DOCUMENTS_DIR="$HOME/Mis documentos"\n')
    (tmp_path / "Mis documentos").mkdir()
    action = FileAction(action="create", path="documentos/demo.html", content="demo")
    assert Proposal.prepare(action).path == tmp_path / "Mis documentos/demo.html"
    for outside in ("$HOME/../escape", "/etc", "$HOME/"):
        config.write_text(f'XDG_DOCUMENTS_DIR="{outside}"\n')
        with pytest.raises(FileError):
            Proposal.prepare(action)
    (tmp_path / "documentos").mkdir()
    assert Proposal.prepare(action).path == tmp_path / "documentos/demo.html"


def test_alias_cannot_follow_symlinks_or_redirect_nested_folders(tmp_path, monkeypatch):
    monkeypatch.setenv("KORE_FILES_ROOT", str(tmp_path))
    (tmp_path / "Documentos").symlink_to(tmp_path.parent)
    (tmp_path / "proyecto").mkdir()
    with pytest.raises(FileError, match="enlaces"):
        Proposal.prepare(FileAction(action="create", path="documentos/a.txt", content="hola"))
    with pytest.raises(FileError, match="No existe la carpeta .*proyecto/documentos"):
        Proposal.prepare(FileAction(action="create", path="proyecto/documentos/a.txt", content="hola"))


async def test_missing_folder_is_reported_without_creating_it(chat, tmp_path):
    client, _, plan = chat
    plan["path"] = "nueva/login.html"
    response = await post(client)
    assert f"No existe la carpeta {tmp_path / 'nueva'}" in response.json()["error"]["message"]
    assert not (tmp_path / "nueva").exists()


@pytest.mark.parametrize("name", [".config/kore/config.toml", ".bashrc", ".ssh/id_ed25519",
                                  "work/.env", ".local/share/applications/test.desktop"])
def test_private_paths_are_denied_for_both_operands(monkeypatch, tmp_path, name):
    monkeypatch.setenv("KORE_FILES_ROOT", str(tmp_path))
    (tmp_path / "notes").write_text("safe")
    with pytest.raises(FileError, match="privadas"):
        Proposal.prepare(FileAction(action="create", path=name, content="new"))
    with pytest.raises(FileError, match="privadas"):
        Proposal.prepare(FileAction(action="copy", path="notes", destination=name))


async def test_execution_log_contains_no_user_data(chat, capsys):
    client, _, _ = chat
    step = await propose(client)
    await post(client, decision="apply", approval_id=step["approval_id"])
    output = capsys.readouterr().err
    assert not any(secret in output for secret in (step["approval_id"], "notas.txt", "hola", "secret"))
    records = [json.loads(line) for line in output.splitlines()]
    assert [item["kind"] for item in records] == ["advanced", "apply"]
    assert all(item["status"] == "completed" and item["request_id"] == "action" for item in records)
