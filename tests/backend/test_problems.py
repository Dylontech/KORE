import pytest
from httpx import ASGITransport, AsyncClient
from test_delegate import git, repository

from kore import delegate
from kore.api import create_app
from kore.providers import FakeProvider, RoutedProvider
from kore.scheduler import Scheduler

PROBLEM = {"path": "src/a.py", "line": 2, "severity": "error", "message": "«x» no está\n  definido", "source": "Pylance", "code": "print(x)"}


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(delegate, "executable", lambda: "/usr/bin/false")
    path = repository(tmp_path / "Faro").path
    (path / "src").mkdir()
    (path / "src/a.py").write_text("y = 1\nprint(x)\n")
    (path / ".gitignore").write_text("*.log\n")
    git(path, "add", ".")
    git(path, "commit", "-m", "código")
    return path


@pytest.fixture
def notices(monkeypatch):
    shown = []

    async def announce(self, title, body, limit=0):
        shown.append((title, body))
        return True
    monkeypatch.setattr(Scheduler, "announce", announce)
    return shown


async def send(project, *problems):
    app = create_app(RoutedProvider(FakeProvider(), None))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://kore") as api:
        return (await api.post("/v1/problems", json={"project": str(project), "problems": list(problems)})).json()


async def test_problems_become_a_task_that_has_not_started(repo, notices):
    (repo / "otro.txt").write_text("trabajo mío")  # Unrelated work does not matter.
    answer = await send(repo, PROBLEM, PROBLEM | {"severity": "warning", "source": "", "code": "", "message": "Sin usar"})
    assert answer["ok"] and "tarea 1 con 2 problemas de Faro" in answer["message"]
    task = delegate.public()[0]
    assert task["state"] == "proposed" and not task["started"]
    assert task["goal"] == ("Corrige estos problemas que señala VS Code:\n- src/a.py:2, error (Pylance): «x» no está definido\n"
                            "  Línea: print(x)\n- src/a.py:2, aviso: Sin usar")
    scope = delegate.parse("empieza la tarea 1 de Claude").describe()[1]
    assert "deje de señalar" in scope and "src/a.py:2" in scope
    assert notices == [("Tarea 1 para Claude Code", "2 problemas de Faro. Revísala y empiézala en + → Ver tareas de Claude.")]


@pytest.mark.parametrize("change, path", [
    (lambda repo: (repo / "src/a.py").write_text("print(x)\n"), "src/a.py"),
    (lambda repo: (repo / "nuevo.py").write_text("x"), "nuevo.py"),
    (lambda repo: (repo / "a.log").write_text("x"), "a.log"),
    (lambda repo: None, "../fuera.py"),
    (lambda repo: None, "/etc/passwd"),
])
async def test_what_claude_would_not_see_is_rejected(repo, notices, change, path):
    change(repo)
    answer = await send(repo, PROBLEM | {"path": path})
    assert "último commit" in answer["error"]["message"] and path in answer["error"]["message"]
    assert not delegate.public() and not notices


async def test_projects_that_cannot_be_corrected(repo, tmp_path, notices):
    plain = tmp_path / "Videos"
    plain.mkdir()
    for project, reason in ((plain, "no usa git"), (repo / "src", "carpeta principal"), ("src", "no es una carpeta"),
                            (tmp_path / "nada", "no es una carpeta")):
        assert reason in (await send(project, PROBLEM))["error"]["message"]
    assert not delegate.public()


async def test_limits(repo, notices):
    long = PROBLEM | {"message": "a" * 2000, "code": "b" * 200}
    assert "Elige menos" in (await send(repo, *[long] * 20))["error"]["message"]
    assert (await send(repo, *[PROBLEM] * 21))["error"]["code"] == "invalid_request"
    assert (await send(repo))["error"]["code"] == "invalid_request"
    assert (await send(repo, PROBLEM | {"message": "oculto \u202e"}))["ok"]
    assert "\\u202e" in delegate.public()[0]["goal"]
