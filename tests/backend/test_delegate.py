import asyncio
import subprocess

import pytest
from httpx import ASGITransport, AsyncClient

from kore import activity, delegate
from kore.api import create_app
from kore.catalog import AppError
from kore.config import save_permissions
from kore.providers import FakeProvider, RoutedProvider

ORDER = "Encárgale a Claude que arregle el Panel en Faro. Límites: no toques la CI. Criterios: pasa pytest"


def git(path, *args):
    subprocess.run(["git", "-C", str(path), "-c", "user.name=x", "-c", "user.email=x@example.com", *args],
                   check=True, capture_output=True)


def repository(path):
    path.mkdir(parents=True)
    git(path, "init", "-b", "main")
    git(path, "commit", "--allow-empty", "-m", "x")
    return activity.Project(path)


@pytest.fixture
def projects(tmp_path, monkeypatch):
    found = [repository(tmp_path / "Faro"), repository(tmp_path / "mi-web")]
    monkeypatch.setattr(activity, "recent_projects", lambda limit=30: found)
    monkeypatch.setattr(delegate, "executable", lambda: "/usr/bin/false")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    return found


@pytest.fixture
def api(monkeypatch):
    async def no_chat(*args, **kwargs):
        pytest.fail("La tarea no debe llegar a la API del chat")

    monkeypatch.setattr(FakeProvider, "complete", no_chat)
    save_permissions(True)  # A task is reviewed also in sudo-only mode.
    app = create_app(RoutedProvider(FakeProvider(), None))
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://kore")


async def say(api, rid, text, **extra):
    return (await api.post("/v1/chat", json={"session_id": "s", "request_id": rid, "message": text, **extra})).json()


async def finished(api):
    for _ in range(200):
        if "en marcha" not in (await say(api, f"wait-{_}", "mis tareas de Claude"))["reply"]:
            return
        await asyncio.sleep(0.02)
    pytest.fail("La tarea no terminó")


def test_reads_goal_project_limits_and_criteria(projects):
    task = delegate.parse(ORDER)
    assert (task.path, task.branch, task.goal) == (projects[0].path, "main", "Arregle el Panel")
    assert (task.limits, task.criteria) == ("no toques la CI", "pasa pytest")
    assert "pruebas" in delegate.parse("pídele a claude que mejore X en Faro").criteria


@pytest.mark.parametrize("text, name, goal", [
    ("encárgale a Claude Code que revise los textos en el proyecto mi web", "mi-web", "Revise los textos"),
    ("Kore, delega a Claude en mi-web: ordenar el CSS en móviles", "mi-web", "Ordenar el CSS en móviles"),
    ("encarga una tarea a claude: corregir los errores en Python en este proyecto", "Faro", "Corregir los errores en Python"),
    ("encargarle a claude  hacer un guion de las verciones  en Faro. usa kore-iceberg", "Faro",
     "Hacer un guion de las verciones. usa kore-iceberg"),
    ("encárgale a Claude que copie el estilo en Faro, y lo adapte en mi-web", "mi-web", "Copie el estilo en Faro, y lo adapte"),
])
def test_ways_to_ask(projects, text, name, goal):
    task = delegate.parse(text)
    assert (task.path.name, task.goal) == (name, goal)


@pytest.mark.parametrize("text", ["¿qué es Claude?", "dile a Claudia que ya voy en Faro", "abre claude", "encárgale a Ana la cena"])
def test_other_messages_are_not_tasks(projects, text):
    assert delegate.parse(text) is None and delegate.parse(text, voice=True) is None


def test_dictated_name_is_only_accepted_by_voice(projects):
    text = "encárgale a cloud que arregle el panel en faro"
    assert delegate.parse(text) is None
    assert delegate.parse(text, voice=True).path == projects[0].path


def test_never_guesses_the_project(projects, tmp_path):
    with pytest.raises(AppError, match="Faro, mi-web"):
        delegate.parse("encárgale a Claude que arregle el panel")
    with pytest.raises(AppError, match="cuál de estos"):
        delegate.parse("encárgale a Claude que una lo de en Faro, lo de en mi-web, y lo ordene")
    projects.append(repository(tmp_path / "otro" / "Faro"))
    with pytest.raises(AppError, match="cuál de estos"):
        delegate.parse(ORDER)
    assert delegate.parse(f"encárgale a Claude que arregle el panel en {projects[2].path}").path == projects[2].path


def test_refuses_what_cannot_be_a_starting_point(projects, tmp_path):
    (projects[0].path / "src").mkdir()
    projects.append(activity.Project(projects[0].path / "src"))
    with pytest.raises(AppError, match="carpeta principal"):
        delegate.parse("encárgale a Claude que arregle el panel en src")
    git(projects[0].path, "checkout", "--detach")
    with pytest.raises(AppError, match="ninguna rama"):
        delegate.parse(ORDER)
    empty = tmp_path / "nuevo"
    empty.mkdir()
    git(empty, "init")
    projects.append(activity.Project(empty))
    with pytest.raises(AppError, match="ningún commit"):
        delegate.parse("encárgale a Claude que arregle el panel en nuevo")


async def test_review_start_list_and_remove(api, projects):
    (projects[0].path / "suelto").write_text("x")
    async with api:
        review = await say(api, "a", ORDER)
        assert review["approval_kind"] == "agent"
        for text in (str(projects[0].path), "main", "Arregle el Panel", "no toques la CI", "pasa pytest", "1 archivo sin commit", "Anthropic"):
            assert text in review["approval_scope"]
        assert "No hay tareas" in (await say(api, "b", "mis tareas de Claude"))["reply"]
        review = await say(api, "c", ORDER)
        done = await say(api, "c", ORDER, approval_id=review["approval_id"], decision="agent")
        assert "empezó la tarea 1" in done["reply"]
        await finished(api)
        assert "1. Arregle el Panel · Faro, rama main · fallida" in (await say(api, "d", "mis tareas de Claude"))["reply"]
        erase = "borra la tarea 1 de Claude"
        review = await say(api, "e", erase)
        assert "sin papelera" in review["approval_scope"] and delegate.workspace(1).exists()
        await say(api, "e", erase, approval_id=review["approval_id"], decision="agent")
        assert not delegate.workspace(1).exists()
        assert "No hay ninguna" in (await say(api, "f", erase))["error"]["message"]


async def test_cancelled_or_outdated_proposals_are_not_saved(api, projects):
    async with api:
        review = await say(api, "a", ORDER)
        await say(api, "a", ORDER, approval_id=review["approval_id"], decision="cancel")
        review = await say(api, "b", ORDER)
        git(projects[0].path, "commit", "--allow-empty", "-m", "y")
        late = await say(api, "b", ORDER, approval_id=review["approval_id"], decision="agent")
        assert "cambiaron" in late["error"]["message"]
        assert "No hay tareas" in (await say(api, "c", "mis tareas de Claude"))["reply"]
