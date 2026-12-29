import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from kore.api import create_app
from kore.providers import FakeProvider
from kore.scheduler import Scheduler


def test_private_socket_survives_second_instance():
    # pytest's nested tmp_path can exceed the Unix socket path limit.
    with TemporaryDirectory() as runtime:
        check_daemon(Path(runtime))


def check_daemon(tmp_path):
    env = dict(os.environ, XDG_RUNTIME_DIR=str(tmp_path), XDG_CONFIG_HOME=str(tmp_path),
               KORE_PROVIDER="fake")
    daemon = [sys.executable, "-m", "kore.kored"]
    client = [sys.executable, "-m", "kore.korectl"]
    path = tmp_path / "kore" / "kored.sock"
    with subprocess.Popen(daemon, env=env, stderr=subprocess.PIPE, text=True) as server:
        try:
            for _ in range(100):
                if path.is_socket() or server.poll() is not None:
                    break
                time.sleep(0.05)
            if server.poll() is not None:
                raise AssertionError(server.stderr.read())
            assert path.stat().st_mode & 0o777 == 0o600
            assert path.parent.stat().st_mode & 0o777 == 0o700
            second = subprocess.run(daemon, env=env, capture_output=True, timeout=5, check=False)
            assert second.returncode != 0
            request = {"session_id": "p", "request_id": "r", "message": "mensaje privado"}
            chat = subprocess.run([*client, "chat"], env=env, input=json.dumps(request) + "\n",
                                  capture_output=True, text=True, timeout=5, check=True)
            assert json.loads(chat.stdout)["reply"] == "Prueba local: mensaje privado"
        finally:
            server.terminate()
            server.wait(timeout=5)
        assert "mensaje privado" not in server.stderr.read()
    assert not path.exists()


async def test_shutdown_waits_for_every_cleanup(monkeypatch):
    cleaned = []

    async def slow(_self):
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0.1)
            cleaned.append(True)
    monkeypatch.setattr(Scheduler, "run", slow)
    app = create_app(FakeProvider())
    async with app.router.lifespan_context(app):
        await asyncio.sleep(0.01)
    assert cleaned
