import asyncio
import os
import shutil
import socket
import subprocess
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from test_delegate import repository
from test_review import make

from kore import agents, delegate, trials
from kore.api import create_app
from kore.catalog import AppError
from kore.providers import FakeProvider, RoutedProvider


def _works() -> bool:
    if not shutil.which("bwrap"):
        return False
    folder = Path(__file__).parent
    return subprocess.run(trials.isolated("true", folder), capture_output=True, check=False).returncode == 0


real = pytest.mark.skipif(not _works(), reason="bubblewrap no disponible")


def alive(name) -> bool:
    return subprocess.run(["pgrep", "-f", f"^{name}"], capture_output=True, check=False).returncode == 0


class Service:
    def __init__(self):
        self.notices = []
        self.runner = agents.Runner(self.announce)
        self.tests = self.runner.tests

    async def announce(self, title, body):
        self.notices.append(title)

    async def run(self, command, number=1):
        await self.tests.start(number, command)
        await self.tests.work
        return delegate.public()[0]["trial"]


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setattr(delegate, "executable", lambda: "/usr/bin/false")
    service = Service()
    service.project = repository(tmp_path / "Faro").path
    _, service.folder = make(service.project)
    (service.folder / "a.txt").write_text("hola\n")
    return service


@pytest.fixture
def direct(monkeypatch):
    """Without isolation, to check the rest on any computer."""
    monkeypatch.setattr(trials, "isolated", lambda command, folder: ["/usr/bin/bash", "-c", f"cd '{folder}'; {command}"])


async def test_result_is_kept_with_the_version_it_tested(service, direct, monkeypatch):
    monkeypatch.setenv("KORE_API_KEY", "privada")
    passed = await service.run("cat a.txt; echo $PROYECTO; echo [$KORE_API_KEY]; printf '\\033[31mrojo\\033[0m'")
    assert (passed["state"], passed["summary"]) == ("passed", "Pasaron.")
    assert passed["output"] == f"hola\n{service.project}\n[]\nrojo"
    assert passed["digest"] == delegate.review_of(1).digest
    (service.folder / "a.txt").write_text("otra cosa")
    assert "Los archivos cambiaron después" in delegate.parse("muestra la tarea 1 de Claude")
    failed = await service.run("yes | head -c 50000; exit 3")
    assert failed["summary"] == "Fallaron, con código 3." and len(failed["output"]) <= trials.MAX_OUTPUT + 4
    assert service.notices == ["Pruebas de la tarea 1: pasaron", "Pruebas de la tarea 1: fallaron"]


async def test_running_tests_block_the_decision(service, direct):
    await service.tests.start(1, "sleep 60")
    for action in (lambda: delegate.accept(1, delegate.review_of(1).digest), lambda: delegate.RemoveTask(1).apply(),
                   lambda: delegate.parse("borra la tarea 1 de Claude")):
        with pytest.raises(AppError, match="siguen en marcha"):
            action()
    with pytest.raises(AppError, match="siguen en marcha"):
        await service.tests.start(1, "true")
    order = delegate.parse("detén las pruebas de la tarea 1 de Claude")
    assert order.tests and "Detuve" in await service.tests.stop(order.number)
    assert delegate.public()[0]["trial"]["state"] == "stopped" and not service.notices
    assert "No hay pruebas" in await service.tests.stop(1)
    delegate.accept(1, delegate.review_of(1).digest)
    with pytest.raises(AppError, match="nada que probar"):
        await service.tests.start(1, "true")
    assert not service.tests.number


async def test_time_limit_and_shutdown(service, direct, monkeypatch):
    life = asyncio.create_task(service.runner.run())
    await asyncio.sleep(0.05)
    await service.tests.start(1, "sleep 60")
    life.cancel()
    await asyncio.gather(life, return_exceptions=True)
    assert delegate.public()[0]["trial"]["state"] == "stopped"
    monkeypatch.setattr(trials, "TIME_LIMIT", 0.3)
    assert "detuve" in (await service.run("sleep 60"))["summary"]


async def test_missing_bubblewrap_is_explained(service, monkeypatch):
    monkeypatch.setattr(trials.shutil, "which", lambda *args, **kwargs: None)
    with pytest.raises(AppError, match="bubblewrap"):
        await service.tests.start(1, "true")
    assert not service.tests.number and delegate.public()[0]["trial"] is None


async def test_panel_and_chat(service, direct):
    app = create_app(RoutedProvider(FakeProvider(), None))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://kore") as api:
        async def tasks(**request):
            return (await api.post("/v1/tasks", json=request)).json()

        async def finished():
            for _ in range(200):
                if (found := (await tasks(action="list"))["tasks"][0])["trial"]["state"] != "running":
                    return found
                await asyncio.sleep(0.02)
            pytest.fail("Las pruebas no terminaron")
        assert "Escribe el comando" in (await tasks(action="test", id=1, command=" "))["error"]["message"]
        with pytest.raises(AppError, match="Con qué comando"):
            delegate.parse("prueba la tarea 1 de Claude")
        assert (await tasks(action="test", id=1, command="cat a.txt"))["ok"]
        assert (await finished())["command"] == "cat a.txt"
        assert delegate.parse("pasa las pruebas de la tarea 1 de Claude").command == "cat a.txt"  # The usual one.
        order = {"session_id": "s", "request_id": "r", "message": "Prueba la tarea 1 de Claude con `echo HOLA`"}
        asked = (await api.post("/v1/chat", json=order)).json()
        assert asked["approval_kind"] == "agent" and asked["approval_scope"].startswith("echo HOLA\n")
        await api.post("/v1/chat", json=order | {"approval_id": asked["approval_id"], "decision": "agent"})
        assert (await finished())["trial"]["output"] == "HOLA"
        assert "No hay pruebas" in (await tasks(action="stop_test", id=1))["message"]


@real
async def test_isolation(service):
    before = delegate.review_of(1)
    with socket.socket() as web:
        path = Path.home() / f".cache/kore-prueba-{os.getpid()}"
        web.bind(("127.0.0.1", 0))
        web.listen()
        result = await service.run(
            f"echo basura > basura.txt; echo mas >> a.txt; cat a.txt; touch '{path}' 2>/dev/null && echo ESCRIBIO; "
            f"ls -A /run; (echo > /dev/tcp/127.0.0.1/{web.getsockname()[1]}) 2>/dev/null && echo RED; "
            "(echo > /dev/tcp/1.1.1.1/443) 2>/dev/null && echo INTERNET; touch /tmp/x \"$XDG_RUNTIME_DIR/y\" && echo temporal")
    assert result["state"] == "passed" and result["output"] == "hola\nmas\ntemporal"
    assert not path.exists() and delegate.review_of(1) == before


@real
async def test_nothing_survives_the_run(service):
    name = f"kore-{os.getpid()}"
    await service.run(f"(exec -a {name} sleep 60) & echo listo")
    assert not alive(name)
    await service.tests.start(1, f"exec -a {name} sleep 60")
    await asyncio.sleep(0.3)
    await service.tests.stop(1)
    await asyncio.sleep(0.2)
    assert not alive(name)
